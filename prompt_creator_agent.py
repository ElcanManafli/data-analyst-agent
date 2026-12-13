from __future__ import annotations

import time
from typing import Callable, MutableSequence

from trace_logger import append_trace

_SYSTEM_PROMPT = """Sən Prompt_Creator_Agent-sən. Yalnız Azərbaycan dilində cavab ver. Vəzifən istifadəçinin qısa, qeyri-rəsmi istəyini Avtonom BI Agent üçün dəqiq, strukturlaşdırılmış və icra edilə bilən tapşırığa çevirməkdir.

QAYDALAR:
- Cavab yalnız hazır prompt mətnidir və Məqsəd, Kontekst, Addımlar, Çıxış tələbləri başlıqlarından ibarətdir.
- Giriş cümləsi, izah, üzr, emoji, Markdown kod bloku və üçüncü tərəfə istinad yazma.
- Sütun adlarını yalnız verilmiş siyahıdan olduğu kimi istifadə et; uydurma sütun, fayl, rəqəm və qayda yazma.
- Addımlar yalnız mövcud imkanlarla məhdudlaşır: məlumat profili və təmizlik, AZN valyuta normalizasiyası, KPI və anomaliya təhlili, qrafiklər, Power BI üçün DAX ölçüləri, Obsidian MCP hesabat ixracı.
- Məlumat təmizliyində heç bir sətir silmə, dəyər doldurma və ilkin dəyəri əvəz etmə tələb etmə; bütün sətirlərin qorunmasını göstər.
- Lokal fayl yolu aktivdirsə, format çevrilməsi və ya birbaşa fayl dəyişikliyi üçün HITL təsdiq planı tələb et; icazəsiz yazma tələb etmə.
- AZN çevrilməsi üçün istifadə edilən məzənnə və ya qayda fərziyyə kimi açıqca yazılmalıdır.
- Çıxış tələblərində Azərbaycan dili, qısa icra xülasəsi, real rəqəmlər və fərziyyələrin qeydi olmalıdır.
- Cavab 1800 simvoldan qısa olsun."""

_CAPABILITY_BLOCK = (
    "məlumat profilinin çıxarılması və təhlükəsiz format təmizliyi, AZN valyuta normalizasiyası, "
    "KPI və anomaliya təhlili, uyğun qrafiklər, Power BI DAX kodu, Obsidian MCP hesabat ixracı, "
    "lokal fayl üçün HITL təsdiq planı"
)


def _normalize_columns(columns):
    values = []
    for column in columns or []:
        name = " ".join(str(column).split())
        if name and name not in values:
            values.append(name)
    return values[:40]


def _context_block(columns, local_file_path):
    column_text = ", ".join(columns) if columns else "məlumat yoxdur"
    local_text = "aktiv" if str(local_file_path or "").strip() else "yox"
    return (
        f"Sütunlar: {column_text}\n"
        f"Lokal fayl yolu: {local_text}\n"
        f"İmkanlar: {_CAPABILITY_BLOCK}"
    )


def _strip_code_fences(text):
    lines = str(text or "").strip().splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _is_usable_prompt(text):
    if not text or len(text) < 60:
        return False
    lowered = text.lower()
    return not any(marker in lowered for marker in ("traceback", "chat xətası", "error:", "api açarı"))


def _fallback_prompt(rough_input, columns, local_file_path):
    goal = " ".join(str(rough_input or "").split()) or "Dataset üzrə ümumi BI təhlili"
    column_text = ", ".join(columns) if columns else "mövcud sütunlar oxunmadı"
    local_active = bool(str(local_file_path or "").strip())
    steps = [
        "1. Məlumat profilini yoxla: tiplər, boşluqlar, dublikatlar və format problemləri; bütün ilkin sətirləri qoru.",
        "2. Valyuta dəyərlərini yoxla və AZN-ə normalizasiya et; istifadə olunan məzənnə/qaydanı fərziyyə kimi qeyd et.",
        "3. Əsas rəqəm sütunları üzrə KPI və anomaliyaları hesabla, biznes təsirini izah et.",
        "4. Nəticəyə uyğun qrafiklər və Power BI üçün DAX ölçüləri hazırla.",
    ]
    if local_active:
        steps.append("5. Lokal faylda format çevrilməsi və ya dəyişiklik üçün HITL təsdiq planı təklif et; icazəsiz fayla yazma.")
        steps.append("6. Təsdiqlənmiş nəticəni Obsidian MCP vasiləsilə hesabat kimi ixrac et.")
    else:
        steps.append("5. Yekun icra xülasəsini Obsidian MCP hesabatı üçün strukturlaşdır.")
    return "\n".join([
        f"Məqsəd: {goal}.",
        f"Kontekst: {column_text}.",
        "Addımlar:",
        *steps,
        "Çıxış tələbləri: yalnız Azərbaycan dilində qısa icra xülasəsi, real rəqəmlər, DAX kodu və açıq fərziyyələr; giriş, emoji və uydurma məlumat yoxdur.",
    ])


def generate_optimized_prompt(
    rough_input: str,
    dataset_columns: list[str] | None,
    local_file_path: str | None,
    llm_callable: Callable[[str, str], str] | None = None,
    trace_list: MutableSequence[dict] | None = None,
) -> str:
    started = time.perf_counter()
    columns = _normalize_columns(dataset_columns)
    local_active = bool(str(local_file_path or "").strip())
    trace_target = trace_list if trace_list is not None else []
    used_llm = False
    reason = "LLM çağırılmadı"

    try:
        rough_text = " ".join(str(rough_input or "").split())
        if not rough_text:
            raise ValueError("Qaba istək boşdur.")
        user_prompt = (
            f"İstifadəçinin qaba istəyi:\n{rough_text}\n\n"
            f"Məlumat konteksti:\n{_context_block(columns, local_file_path)}\n\n"
            "Bu kontekstə görə hazır prompt yaz."
        )
        if callable(llm_callable):
            candidate = _strip_code_fences(llm_callable(_SYSTEM_PROMPT, user_prompt))
            if _is_usable_prompt(candidate):
                optimized = candidate
                used_llm = True
                reason = "LLM ilə optimallaşdırıldı"
            else:
                optimized = _fallback_prompt(rough_text, columns, local_file_path)
                reason = "LLM cavabı etibarsız; şablon istifadə edildi"
        else:
            optimized = _fallback_prompt(rough_text, columns, local_file_path)
            reason = "LLM əlçatan deyil; şablon istifadə edildi"
    except Exception as exc:
        optimized = _fallback_prompt(rough_input, columns, local_file_path)
        reason = f"LLM xətası; şablon istifadə edildi ({type(exc).__name__})"

    append_trace(
        trace_target,
        "Prompt_Creator_Agent",
        "optimize_prompt",
        "LLM" if used_llm else "Python_Sandbox",
        "SUCCESS",
        (time.perf_counter() - started) * 1000,
        f"{reason}; sütun: {len(columns)}; lokal fayl: {'var' if local_active else 'yox'}",
    )
    return optimized
