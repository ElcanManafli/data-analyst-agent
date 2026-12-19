import time
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest

from backend import main
from backend.storage import atomic_json


@pytest.fixture
def shared(monkeypatch, tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = tmp_path / "identity.pem"
    pub.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                 serialization.PublicFormat.SubjectPublicKeyInfo))
    for name, value in {"MODE":"shared", "JWT_PUBLIC_KEY": str(pub), "ISSUER":"fixture",
                        "AUDIENCE":"rowvault", "VAULT_ROOT":str(tmp_path / "vaults"),
                        "STORAGE_KEY":Fernet.generate_key().decode()}.items():
        monkeypatch.setenv("ROWVAULT_" + name, value)

    def auth(role="owner", user="one", org="a", ttl=60):
        claims = dict(sub=user, org=org, role=role, iss="fixture", aud="rowvault",
                      exp=int(time.time())+ttl, iat=int(time.time()))
        return {"Authorization": "Bearer " + jwt.encode(claims, key, algorithm="RS256")}
    return auth


def test_authorization_and_restart(shared, tmp_path):
    client = TestClient(main.app)
    url = "/api/datasets/history"
    assert client.get(url).status_code == 401
    assert client.get(url,headers=shared(ttl=-10)).status_code == 401
    assert client.get(url,headers=shared("unknown")).status_code == 403
    original = b"item,amount\nPRIVATE_SENTINEL,3\nPRIVATE_SENTINEL,3\nB,4\n"
    files = {"file":("personal.csv", original)}
    assert client.post("/api/upload", files=files, headers=shared("viewer")).status_code == 403
    upload = client.post("/api/upload", files=files, headers=shared("analyst"))
    assert upload.status_code == 200, upload.text[:100]
    path = upload.json()["dataset"]["file_path"]
    assert not Path(path).exists()
    arg = {"file_path": path}
    result = client.post("/api/analyze",json=arg,headers=shared())
    assert result.status_code == 200, result.text[:100]
    version = result.json()["run"]
    client = TestClient(main.app)
    opened = client.post("/api/datasets/open",json=arg, headers=shared()).json()
    assert opened["analysis"]["run"] == version
    for other in [shared(user="two"), shared(org="b")]:
        assert not client.get(url,headers=other).json()["items"]
        assert client.post("/api/datasets/rows",json=arg,headers=other).status_code == 400
        assert client.get(f"/api/runs/{version}/report.xlsx",headers=other).status_code == 404
    assert client.request("DELETE","/api/datasets/upload",json=arg,headers=shared("analyst")).status_code == 403
    assert client.post("/api/datasets/original",json=arg,headers=shared("viewer")).content == original
    assert client.post("/api/datasets/restore",json={**arg,"version":None},headers=shared()).json()["analysis"] is None
    restored = TestClient(main.app).post("/api/datasets/open",json=arg,headers=shared()).json()
    assert restored["analysis"] is None
    assert restored["versions"][0]["version"] == version
    for file in (tmp_path/"vaults").rglob("*"):
        if file.is_file():
            assert b"PRIVATE_SENTINEL" not in file.read_bytes()
            assert b"personal.csv" not in file.read_bytes()
    assert client.request("DELETE","/api/datasets/upload",json=arg,headers=shared()).status_code == 200
    assert not client.get(url,headers=shared()).json()["items"]


def test_atomic_pointer_failure(tmp_path):
    pointer = tmp_path/"head.json"
    atomic_json(pointer, {"version":"old"})
    with patch.object(Path,"replace",side_effect=OSError("disk unavailable")), pytest.raises(OSError):
        atomic_json(pointer, {"version":"new"})
    assert main._json_load(pointer, {}) == {"version":"old"}
    assert not list(tmp_path.glob("*.pending"))


def test_cancel_during_cleaning(tmp_path, monkeypatch):
    from backend import tools
    monkeypatch.setattr(main,"OUTPUT_DIR", tmp_path)
    client = TestClient(main.app)
    data = b"id,price\nA,1\nB,2\n"
    path = client.post("/api/upload", files={"file":("sample.csv",data)}).json()["dataset"]["file_path"]
    original_clean = tools.clean_frame

    def cancel(frame):
        assert client.post("/api/jobs/demo/cancel").status_code == 200
        return original_clean(frame)

    with patch.object(tools, "clean_frame", side_effect=cancel):
        response = client.post("/api/analyze",json={"file_path":path,"job_id":"demo"})
        assert response.status_code == 409
    assert Path(path).read_bytes() == data
    assert not list((tmp_path/"runs").iterdir())
