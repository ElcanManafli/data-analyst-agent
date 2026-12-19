"""ASGI authorization and isolated, encrypted persistence for opt-in shared service."""
import base64
import hashlib
import json
import os
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3

import anyio
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
import jwt
from starlette.requests import Request
from starlette.responses import JSONResponse

workspace = ContextVar("workspace", default=None)
principal = ContextVar("principal", default="local")
READ = {"/api/datasets/rows", "/api/datasets/original", "/api/inspect"}
DENIED = ("/api/artifacts/", "/api/obsidian/", "/api/voice-command", "/api/chat/summary-preview",
          "/api/chat/explain-approved", "/api/schedules")
LOCAL = {"127.0.0.1", "::1", "testclient"}


def identity(request):
    token = request.headers.get("authorization", "")
    if not token.startswith("Bearer "):
        raise ValueError("Bearer token required")
    claims = jwt.decode(token[7:], Path(os.environ["ROWVAULT_JWT_PUBLIC_KEY"]).read_bytes(),
                        algorithms=["RS256"], issuer=os.environ["ROWVAULT_ISSUER"],
                        audience=os.environ["ROWVAULT_AUDIENCE"],
                        options={"require": ["exp", "iat", "sub", "org", "role", "aud", "iss"]})
    if not all(isinstance(claims[k], str) and claims[k].strip() for k in ["org", "sub", "role"]):
        raise ValueError("Incomplete identity")
    return hashlib.sha256(json.dumps([claims["iss"], claims["org"], claims["sub"]]).encode()).hexdigest(), claims["role"]


def allowed(method, path, role):
    if role not in {"viewer", "analyst", "owner"} or path.startswith(DENIED):
        return False
    if method == "DELETE":
        return role == "owner"
    if method in {"GET", "HEAD"} or path in READ or path.startswith("/api/datasets/export/"):
        return True
    return role in {"owner", "analyst"}


class Vault:
    """Serialize requests per principal. Commit only successful writes before acknowledging them."""
    def __init__(self, user):
        parent = Path(os.environ["ROWVAULT_VAULT_ROOT"]).resolve() / user
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root = parent / "working"
        key = base64.urlsafe_b64decode(os.environ["ROWVAULT_STORAGE_KEY"])
        if len(key) != 32:
            raise ValueError("Invalid key length")
        derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=user.encode(), info=b"RowVault v1").derive(key)
        self.cipher = Fernet(base64.urlsafe_b64encode(derived))
        self.db = sqlite3.connect(parent / "vault.sqlite", isolation_level=None, check_same_thread=False, timeout=30)
        self.owned = False

    def open(self):
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("CREATE TABLE IF NOT EXISTS files (id TEXT PRIMARY KEY, data BLOB NOT NULL)")
        self.db.execute("BEGIN IMMEDIATE")
        self.owned = True
        if self.root.exists():
            shutil.rmtree(self.root)
        (self.root / "uploads").mkdir(parents=True, mode=0o700)
        for (blob,) in self.db.execute("SELECT data FROM files"):
            meta, data = self.cipher.decrypt(blob).split(b"\n", 1)
            name, modified = json.loads(meta)
            path = (self.root / name).resolve()
            if self.root not in path.parents:
                raise ValueError("Invalid vault record")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            os.utime(path, (modified, modified))

    def commit(self):
        self.db.execute("DELETE FROM files")
        for path in self.root.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            if path.stat().st_size > 64 * 1024**2:
                raise ValueError("Shared file limit exceeded")
            name = path.relative_to(self.root).as_posix()
            meta = json.dumps([name, path.stat().st_mtime]).encode()
            blob = self.cipher.encrypt(meta + b"\n" + path.read_bytes())
            self.db.execute("INSERT INTO files VALUES (?,?)", (hashlib.sha256(name.encode()).hexdigest(), blob))
        shutil.rmtree(self.root)
        self.db.commit()
        self.owned = False

    def close(self):
        try:
            if self.owned and self.root.exists():
                shutil.rmtree(self.root)
        finally:
            self.db.close()


class Access:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope)
        path = req.url.path
        mode = os.getenv("ROWVAULT_MODE", "local")
        async def reject(status, message):
            await JSONResponse({"detail": message}, status_code=status)(scope, receive, send)

        if mode == "local":
            if not req.client or req.client.host not in LOCAL or req.url.hostname not in LOCAL | {"localhost", "testserver"}:
                return await reject(403, "Local mode requires loopback.")
            origin = req.headers.get("origin")
            if origin and origin not in {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (3000,3001,8000)}:
                return await reject(403, "Unrecognized local origin.")
            return await self.app(scope, receive, send)
        if mode != "shared":
            return await reject(503, "Invalid deployment mode.")
        try:
            user, role = identity(req)
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, OSError):
            return await reject(401, "Verified identity required.")
        if not allowed(req.method, path, role):
            return await reject(403, "Permission denied.")
        vault = None
        started = False
        status = 500
        token = principal.set(user)
        root_token = workspace.set(None)
        try:
            if path.startswith("/api/jobs/"):
                return await self.app(scope, receive, send)
            vault = Vault(user)
            await anyio.to_thread.run_sync(vault.open)
            workspace.set(vault.root)

            async def respond(message):
                nonlocal started, status
                if message["type"] == "http.response.start":
                    status = message["status"]
                    if status < 300 and req.method in {"POST", "DELETE"} and path not in READ and not path.startswith("/api/datasets/export/"):
                        await anyio.to_thread.run_sync(vault.commit)
                    message["headers"].append((b"cache-control", b"private, no-store"))
                    started = True
                await send(message)

            await self.app(scope, receive, respond)
        except Exception:
            status = 503
            if not started:
                await reject(503, "Shared operation failed. Check service configuration or capacity.")
        finally:
            with anyio.CancelScope(shield=True):
                if vault:
                    await anyio.to_thread.run_sync(vault.close)
            workspace.reset(root_token)
            principal.reset(token)
            if vault:
                with (vault.root.parent / "events.jsonl").open("a", encoding="utf8") as log:
                    log.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "role": role,
                                          "operation": getattr(scope.get("endpoint"), "__name__", "unknown"),
                                          "status": status}) + "\n")
