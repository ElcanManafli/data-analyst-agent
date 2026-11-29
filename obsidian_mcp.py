from __future__ import annotations

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP


VAULT_ENV = "OBSIDIAN_VAULT_PATH"
DEFAULT_VAULT = "./obsidian_vault"

mcp = FastMCP("Avtonom BI Agent - Obsidian")


def _vault_root() -> Path:
    configured = os.getenv(VAULT_ENV, DEFAULT_VAULT).strip() or DEFAULT_VAULT
    root = Path(configured).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_resolve(vault_root: Path, rel_path: str) -> Path:
    root = Path(vault_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    candidate = (root / str(rel_path)).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("Path traversal denied: target is outside the Obsidian vault")
    return candidate


@mcp.tool()
def list_notes(subfolder: str = "") -> list[str]:
    root = _vault_root()
    base = _safe_resolve(root, subfolder) if subfolder else root
    if not base.exists() or not base.is_dir():
        return []
    root_resolved = root.resolve()
    notes = []
    for path in sorted(base.rglob("*.md"), key=lambda item: str(item).lower()):
        resolved = path.resolve()
        if resolved == root_resolved or root_resolved not in resolved.parents:
            continue
        if resolved.is_file():
            notes.append(resolved.relative_to(root_resolved).as_posix())
    return notes


@mcp.tool()
def read_note(relative_path: str) -> str:
    root = _vault_root()
    path = _safe_resolve(root, relative_path)
    if path.suffix.lower() != ".md":
        raise ValueError("Only Markdown (.md) notes can be read")
    if not path.is_file():
        raise FileNotFoundError(f"Note not found: {relative_path}")
    return path.read_text(encoding="utf-8")


@mcp.tool()
def search_notes(query: str, max_results: int = 5) -> list[dict]:
    root = _vault_root()
    needle = str(query or "").strip().lower()
    if not needle:
        return []
    limit = max(1, min(int(max_results), 50))
    results = []
    for relative_path in list_notes():
        path = _safe_resolve(root, relative_path)
        content = path.read_text(encoding="utf-8")
        position = content.lower().find(needle)
        if position < 0:
            continue
        start = max(0, position - 90)
        end = min(len(content), position + 180)
        snippet = content[start:end].replace("\n", " ").strip()
        results.append({"path": relative_path, "snippet": snippet})
        if len(results) >= limit:
            break
    return results


@mcp.tool()
def write_note(filename: str, content: str, subfolder: str = "BI_Reports") -> dict:
    root = _vault_root()
    safe_name = Path(str(filename).strip()).name
    if not safe_name:
        raise ValueError("filename cannot be empty")
    if not safe_name.lower().endswith(".md"):
        safe_name += ".md"

    target_dir = _safe_resolve(root, str(subfolder or "").strip())
    target_dir.mkdir(parents=True, exist_ok=True)
    target = _safe_resolve(target_dir, safe_name)
    target.write_text(str(content), encoding="utf-8")
    return {
        "status": "success",
        "path": str(target),
        "bytes_written": len(str(content).encode("utf-8")),
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
