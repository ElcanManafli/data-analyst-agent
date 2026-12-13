from __future__ import annotations

import asyncio
import os
import re
import sys
from datetime import date
from pathlib import Path

from trace_logger import trace_step


def _safe_resolve(vault_root: str | Path, rel_path: str) -> Path:
    root = Path(vault_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    candidate = (root / str(rel_path)).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("Path traversal denied: target is outside the Obsidian vault")
    return candidate


def build_obsidian_markdown(
    report_title,
    dataset_name,
    kpi_dict,
    summary_bullets,
    dax_snippets,
    audit_summary,
) -> str:
    title = str(report_title or "Avtonom BI Hesabatı").strip()
    source = str(dataset_name or "Unknown").replace('"', '\\"')
    lines = [
        "---",
        f'title: "{title.replace(chr(34), chr(92) + chr(34))}"',
        f'date: "{date.today().isoformat()}"',
        f'source_dataset: "{source}"',
        "tags: [BI, AvtonomAgent, PowerBI, Audit]",
        "status: completed",
        "---",
        "",
        f"# {title}",
        "",
        "## Əsas Göstəricilər (KPI)",
        "",
        "| Göstərici | Dəyər |",
        "|---|---:|",
    ]

    kpis = kpi_dict if isinstance(kpi_dict, dict) else {}
    if kpis:
        for key, value in kpis.items():
            lines.append(f"| {str(key).replace('|', '/')} | {str(value).replace('|', '/')} |")
    else:
        lines.append("| Məlumat | Hesabatda KPI tapılmadı |")

    lines.extend(["", "## İcraçı Xülasəsi", ""])
    bullets = summary_bullets if isinstance(summary_bullets, (list, tuple)) else []
    if bullets:
        for bullet in bullets:
            text = str(bullet).strip()
            if text:
                lines.append(f"- {text}")
    else:
        lines.append("- Təhlil nəticələri hazırdır.")

    lines.extend(["", "## Power BI DAX Kodları", ""])
    dax_text = str(dax_snippets or "").strip()
    lines.extend(["```dax", dax_text or "// DAX ölçüsü hazırlanmadı", "```"])

    lines.extend([
        "",
        "## Data Audit Jurnalı",
        "",
        str(audit_summary or "Audit məlumatı mövcud deyil."),
        "",
        "## Əlaqəli Qeydlər",
        "",
        "- [[BI_Index]]",
    ])
    return "\n".join(lines).rstrip() + "\n"


def _parse_mcp_result(result):
    if hasattr(result, "structuredContent") and result.structuredContent:
        return dict(result.structuredContent)
    content = getattr(result, "content", None)
    if content:
        first = content[0]
        text = getattr(first, "text", None)
        if text:
            try:
                import json
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                return {"status": "success", "text": text}
    return {"status": "success"}


async def _call_mcp_write(vault_path: str, filename: str, markdown_content: str) -> dict:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server_script = Path(__file__).resolve().parent / "obsidian_mcp.py"
    env = dict(os.environ)
    env["OBSIDIAN_VAULT_PATH"] = str(vault_path)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(server_script)],
        env=env,
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(
                "write_note",
                {
                    "filename": filename,
                    "content": markdown_content,
                    "subfolder": "BI_Reports",
                },
            )
            return _parse_mcp_result(result)


def save_report_via_mcp(
    vault_path: str,
    filename: str,
    markdown_content: str,
    trace_list: list,
) -> dict:
    try:
        with trace_step(trace_list, "Obsidian_MCP_Agent", "mcp_tool:write_note", "MCP_STDIO") as event:
            event["details"] = f"Vault: {vault_path}; fayl: {filename}"
            mcp_result = asyncio.run(_call_mcp_write(vault_path, filename, markdown_content))
            if not isinstance(mcp_result, dict) or mcp_result.get("status") != "success":
                raise RuntimeError(str(mcp_result))
            event["details"] = f"Yazıldı: {mcp_result.get('path', '')}"
        last = trace_list[-1] if trace_list else {}
        if last.get("status") == "SUCCESS" and last.get("transport") == "MCP_STDIO":
            return {
                "status": "success",
                "transport": "MCP_STDIO",
                "path": mcp_result.get("path"),
                "bytes_written": mcp_result.get("bytes_written"),
            }
    except Exception as exc:
        mcp_error = str(exc)
    else:
        mcp_error = "MCP STDIO yazma əməliyyatı uğursuz oldu"

    try:
        with trace_step(trace_list, "Obsidian_MCP_Agent", "mcp_tool:write_note", "LOCAL_FALLBACK") as event:
            root = Path(vault_path).expanduser().resolve()
            safe_name = Path(str(filename).strip()).name
            if not safe_name.lower().endswith(".md"):
                safe_name += ".md"
            target_dir = _safe_resolve(root, "BI_Reports")
            target_dir.mkdir(parents=True, exist_ok=True)
            target = _safe_resolve(target_dir, safe_name)
            encoded = str(markdown_content).encode("utf-8")
            target.write_bytes(encoded)
            event["details"] = f"Fallback yazdı: {target}; səbəb: {_truncate(mcp_error, 180)}"
        return {
            "status": "success",
            "transport": "LOCAL_FALLBACK",
            "path": str(target),
            "bytes_written": len(encoded),
        }
    except Exception as exc:
        with trace_step(trace_list, "Obsidian_MCP_Agent", "mcp_tool:write_note", "LOCAL_FALLBACK") as event:
            event["details"] = f"Fallback uğursuz: {type(exc).__name__}: {exc}"
        return {
            "status": "error",
            "transport": "LOCAL_FALLBACK",
            "path": None,
            "bytes_written": 0,
            "error": str(exc),
        }


def _truncate(value: str, limit: int = 300) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[: limit - 3] + "..."


async def _call_mcp_list(vault_path: str) -> list[str]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server_script = Path(__file__).resolve().parent / "obsidian_mcp.py"
    env = dict(os.environ)
    env["OBSIDIAN_VAULT_PATH"] = str(vault_path)
    params = StdioServerParameters(command=sys.executable, args=[str(server_script)], env=env)
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool("list_notes", {"subfolder": ""})
            content = getattr(result, "structuredContent", None)
            if isinstance(content, dict) and isinstance(content.get("result"), list):
                return content["result"]
            text = getattr(result, "content", None)
            if text:
                item_text = getattr(text[0], "text", "")
                import json
                parsed = json.loads(item_text)
                if isinstance(parsed, list):
                    return parsed
            return []


def list_vault_notes_via_mcp(vault_path: str, trace_list: list) -> list[str]:
    try:
        with trace_step(trace_list, "Obsidian_MCP_Agent", "mcp_tool:list_notes", "MCP_STDIO") as event:
            notes = asyncio.run(_call_mcp_list(vault_path))
            event["details"] = f"{len(notes)} qeyd siyahıya alındı"
            return sorted(notes)
    except Exception as exc:
        with trace_step(trace_list, "Obsidian_MCP_Agent", "mcp_tool:list_notes", "LOCAL_FALLBACK") as event:
            root = Path(vault_path).expanduser().resolve()
            root.mkdir(parents=True, exist_ok=True)
            notes = []
            for path in sorted(root.rglob("*.md"), key=lambda item: str(item).lower()):
                resolved = path.resolve()
                if root in (resolved, *resolved.parents):
                    notes.append(resolved.relative_to(root).as_posix())
            event["details"] = f"Fallback siyahısı; səbəb: {type(exc).__name__}: {_truncate(str(exc), 180)}"
            return sorted(notes)
