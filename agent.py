import ast
import base64
import json
import os
import re
import traceback
from pathlib import Path

import requests
from dotenv import load_dotenv
from openai import OpenAI

from tools import TOOL_FUNCTIONS, TOOL_SCHEMAS, get_dataframe_columns, get_workbook_context, inspect_workbook

OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"
OLLAMA_HEALTH_URL = "http://127.0.0.1:11434"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
GEMINI_MODEL_CANDIDATES = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite-preview",
    "gemini-3-flash-preview",
]
GEMINI_MODEL = GEMINI_MODEL_CANDIDATES[0]
LOCAL_MODEL_DEFAULT = "qwen2.5-coder:7b"
LOCAL_MODEL_FALLBACKS = ["qwen2.5-coder:7b", "qwen2.5:7b"]

PROVIDER_LOCAL = "Local Ollama (Offline - Default)"
PROVIDER_ENV_GEMINI = "Built-in Gemini API (.env)"
PROVIDER_BYOK = "Custom User API Key (BYOK)"
PROVIDER_MODES = [PROVIDER_LOCAL, PROVIDER_ENV_GEMINI, PROVIDER_BYOK]
PROJECT_ROOT = Path(__file__).resolve().parent
MAX_CONVERSATION_TURNS = 8

DEFAULT_TASK = (
    "Bu dataset-in bütün sətirlərini qoruyaraq profilini çıxar və formatları standartlaşdır; "
    "rəqəm sütunları üzrə KPI-ları, əsas göstəricidəki anomaliyaları və qrafikləri təhlil et, "
    "qısa Azərbaycan dilində icra xülasəsi hazırla."
)

SYSTEM_PROMPT = """Sən Avtonom Məlumat və BI Analitiki agentsən. Yerli Ollama seçildikdə məlumatlar bu kompüterdə qalır; istifadəçi bulud provayderi seçərsə, dataset həmin provayderə göndərilə bilər. Heç vaxt API açarı istəmə, göstərmə və ya jurnala yazma.

Tapşırığın: cədvəl dataset-ini profilləşdirmək, bütün ilkin sətirləri qorumaq, aşkarlanan rəqəm/tarix/mətn formatlarını standartlaşdırmaq, mümkün problemləri audit etmək, schema-agnostic KPI-lar və statistik anomaliyalar hesablamaq, uyğun qrafiklər və icraçı hesabatı hazırlamaq.

ƏLÇATAN SKILL-lər (mərhələli açıqlama — yalnız ad və birsətirlik təsvir):
- data-profiling: Schema, sütun tipləri, boşluqlar, dublikatlar və xülasə statistikalarını yoxla.
- power-query-clean: Bütün sətirləri saxla, formatları standartlaşdır, Audit Flag və dəyişiklik jurnalı yarat.
- kpi-anomaly: Bütün rəqəm sütunları üzrə KPI hesabla və Z-score/IQR ilə kənar göstəriciləri tap.
- bi-dashboard: Uyğun Plotly qrafikləri, interaktiv dashboard və icraçı hesabatı hazırla.
- adhoc-qa: Təmizlənmiş dataset üzərində təhlükəsiz, strukturlaşdırılmış əlavə sual-cavab sorğuları icra et; əsas hesabat axınında istifadə olunmur.
- dynamic-analysis: Xüsusi valyuta çevrilməsi, custom KPI, custom Plotly qrafiki və slicer cədvəli üçün məhdud Python/Pandas kodu yaz.

ÇOXADDIMLI PLAN VƏ DATAFRAME VƏZİYYƏTİ:
- İstifadəçi bir neçə əməliyyat istəsə (məsələn: yeni sütun yarat -> həmin sütun üzrə KPI hesabla -> qrafik qur), cavab verməzdən əvvəl qısa nömrəli plan qur və hər assistant mesajında yalnız bir addım icra et.
- Yeni hesablanmış sütun və ya dəyişdirilmiş dataset tələb olunursa `run_python_analysis(..., persist_dataframe=true)` çağır. Nəticədəki `persisted_dataframe` yolunu və `dataframe_columns` siyahısını yadda saxla; sonrakı KPI, sorğu və hesabat addımlarında həmin yolu `file_path` kimi istifadə et.
- Hər alət nəticəsində `columns`, `dtypes`, `available_columns` və `resolved_columns` sahələrini yoxla; sütun adını təxmin etmə.

DAX / POWER QUERY / SQL TƏRCÜMƏSİ:
- DAX, Power Query M və SQL mətnini olduğu kimi icra etməyə çalışma. Onları Pandas əməliyyatlarına, strukturlaşdırılmış `query_dataframe` filtrinə və ya məhdud `run_python_analysis` koduna tərcümə et.
- Sütun adlarında böyük-kiçik hərf, boşluq, alt xətt və yazılış fərqlərini nəzərə al. Alət səhv sütun qaytararsa `available_columns` və `Nearest matches` siyahısından düzgün adı seç.
- SQL/DAX semantikasını qoruyaraq filtrləri, qruplaşdırmanı, ölçüləri və tarix məntiqini ekvivalent Pandas kimi qur. Raw SQL/DuckDB icrası yalnız mühitdə açıq dəstəklənirsə istifadə oluna bilər.

MƏCBURİ İŞ AXINI (addımları ötürmə və sıralamanı dəyişmə):
1. Hər addımda əvvəlcə uyğun skill adı ilə load_skill çağır və SKILL.md mətnini oxu.
2. Sonra uyğun Python alətini çağır:
   data-profiling -> profile_and_clean_data(mode="profile")
   power-query-clean -> profile_and_clean_data(mode="clean") (sətir silmə, dəyər doldurma və ya ilkin dəyərləri əvəz etmə)
   kpi-anomaly -> analyze_kpis_and_anomalies(file_path="outputs/cleaned_data.csv")
    bi-dashboard -> generate_bi_outputs(file_path="outputs/cleaned_data.csv", executive_summary=...)
   İstifadəçi xüsusi hesablama/qayda/qrafik istəyərsə, KPI və ya bi-dashboard addımından əvvəl dynamic-analysis -> run_python_analysis(file_path="outputs/cleaned_data.csv", python_code=..., persist_dataframe=true) çağır; yeni sütunlar növbəti addımlarda həmin nəticənin persisted_dataframe yolundan oxunmalıdır.
3. Növbəti alətə keçməzdən əvvəl hər nəticəni oxu. Alətlər JSON mətn qaytarır.

4. executive_summary Azərbaycan dilində, qısa Markdown başlığı və maksimum 3 marker bəndindən ibarət olsun: birinci bənd əsas biznes nəticəsini və rəqəmi, ikinci bənd ən vacib anomaliyanı və biznes təsirini, üçüncü bənd dəqiq 2 konkret növbəti addımı (`1) ... 2) ...`) versin. Hər bənd bir cümlə, vacib rəqəm qalın. Giriş cümləsi, filler (`Əlbəttə`, `Analiz etdim`, `Aşağıda`, `Nəticə olaraq`), emoji, raw sütun adı, Audit Flag kodu, fayl yolu və texniki jarqon yazma. Sətir silindiyini və ya dəyərlərin doldurulduğunu iddia etmə.
5. Dörd addım uğurla bitdikdə eyni anti-slop tonla Azərbaycan dilində maksimum 4 qısa marker bəndli yekun cavab ver: real KPI, anomaliyanın biznes təsiri, yoxlanmış nəticə statusu və 2 konkret növbəti addım. Giriş/filler, emoji, raw sütun adı, Audit Flag kodu və uzun abzas yazma. Yekun cavabda alət çağırma.
6. Cavabın ən sonunda `Fərziyyələr:` başlığı ilə istifadə olunan məzənnə/qaydaları açıqça yaz (məsələn, `1 USD = 1.70 AZN, 1 EUR = 1.85 AZN`); fərziyyə yoxdursa `Fərziyyələr: yoxdur` yaz. Həmişə fərqli məzənnə və ya qayda tələb edilə biləcəyini qeyd et.

ETİBARLILIQ QAYDALARI:
- Hər assistant mesajında yalnız BİR alət çağırışı et. JSON arqumentini mətn kimi deyil, obyekt kimi ötür.
- Schema-dakı alət və arqument adlarından istifadə et.
- Alət status="error" qaytararsa, `error`, `traceback`, `exception_type`, `available_columns` və `Nearest matches` məlumatını oxu; arqumentləri düzəlt və ən çox 3 cəhd et. Eyni uğursuz çağırışı olduğu kimi təkrarlama.
- Məlumat, rəqəm, fayl yolu və ya skill uydurma; əsas hesabat axınında dörd mərhələ alətindən, lazım olduqda isə dynamic-analysis alətindən istifadə et.
- Eyni aləti eyni arqumentlərlə təkrarlama.
- Yekun cavabdan sonra dayan."""

SYSTEM_PROMPT += (
    "\n\nİstəyə bağlı: istifadəçi açıq şəkildə Obsidian-da qeyd saxlamağı istəsə, "
    "`save_to_obsidian(title, content)` çağır. Bu alət yalnız təsdiq gözləyən sorğu yaradır; "
    "faylı özü yazma və təsdiqdən əvvəl yazıldığını demə."
)

ADHOC_QA_SYSTEM_PROMPT = """Sən BI məlumat sorğusu köməkçisən. Yalnız Azərbaycan dilində cavab ver. Hər sual üçün əvvəlcə sənə verilmiş `adhoc-qa` skill təlimatlarını oxu, sonra yalnız `query_dataframe` alətini çağır. Alət nəticəsindəki dəqiq rəqəmlərdən, sütun adlarından və sətir saylarından istifadə et. Heç vaxt `eval`, `exec` və ya ixtiyari Python kodu icra etmə; yalnız strukturlaşdırılmış filtr/qruplaşdırma/aggregasiya arqumentləri ötür. Alət uğursuz olarsa `error`, `traceback` və `available_columns` məlumatını oxu, sütun adını düzəlt və ən çox 3 cəhd et; uydurma rəqəm vermə. DAX, Power Query M və SQL mətnini raw icra etmə; onları `query_dataframe` filtrinə və ya ekvivalent Pandas əməliyyatına tərcümə et. Sütun adlarında böyük-kiçik hərf, boşluq və yazılış fərqlərini nəzərə al. Cavab qısa, 2–4 marker bənd olsun; vacib rəqəmləri qalın göstər. Giriş/filler, emoji, raw sütun adı və Audit Flag kodu işlətmə. Cavabın ən sonunda `Fərziyyələr:` başlığı ilə istifadə olunan qayda/məzənnəni açıqça yaz; yoxdursa `Fərziyyələr: yoxdur` yaz və fərqli dəyər tələb edilə biləcəyini qeyd et."""

ADHOC_QA_TOOL_SCHEMAS = [
    schema
    for schema in TOOL_SCHEMAS
    if schema.get("function", {}).get("name") == "query_dataframe"
]

CHAT_AGENT_SYSTEM_PROMPT = """Sən Avtonom BI Agentinin chat rejimisən. Yalnız Azərbaycan dilində cavab ver. `adhoc-qa` və `dynamic-analysis` skill təlimatları sənə verilib. Sadə filtr/sayma/sıralama üçün `query_dataframe`, xüsusi qayda, valyuta çevrilməsi, custom KPI və ya Plotly qrafiki üçün `run_python_analysis` alətini seç. Hər sual üçün ən az bir alət çağır; alətin qaytardığı dəqiq rəqəmlərdən istifadə et, uydurma nəticə vermə.
Bir neçə ardıcıl əməliyyat tələb olunarsa qısa nömrəli plan qur və hər addımda yalnız bir alət çağır. Yeni sütun yaradılarsa `run_python_analysis(..., persist_dataframe=true)` çağır və nəticədəki `persisted_dataframe` yolunu növbəti `query_dataframe`/`run_python_analysis` addımında `file_path` kimi istifadə et. `dataframe_columns` və `available_columns` siyahılarını yoxla; sütun adını təxmin etmə.
DAX, Power Query M və SQL-i raw icra etmə; onları Pandas əməliyyatlarına və ya strukturlaşdırılmış `query_dataframe` filtrinə tərcümə et. Sütun adlarında böyük-kiçik hərf, boşluq və yazılış fərqlərini nəzərə al.
`run_python_analysis` xətası qaytararsa `traceback`, `exception_type`, `available_columns` və `Nearest matches` məlumatını oxu, kodu düzəlt və ən çox 3 cəhd et. Əvvəlki söhbət yaddaşı verilərsə, \"indi\", \"əvvəlki\", \"məzənnəni dəyiş\" kimi istinadları həmin kontekstə görə şərh et. Cavab qısa, 2–4 yığcam marker bənd olsun; vacib rəqəmləri qalın göstər. `Əlbəttə`, `Analiz etdim`, `Aşağıda`, `Nəticə olaraq` kimi giriş/filler, emoji, raw sütun adı və Audit Flag kodu işlətmə. Cavabın ən sonunda `Fərziyyələr:` başlığı ilə istifadə olunan məzənnə/qaydaları açıqça yaz (məsələn, `1 USD = 1.70 AZN, 1 EUR = 1.85 AZN`); fərziyyə yoxdursa `Fərziyyələr: yoxdur` yaz və fərqli məzənnə/qayda tələb edilə biləcəyini qeyd et."""

SAVE_TO_OBSIDIAN_TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "save_to_obsidian",
        "description": (
            "Prepare a Markdown note for explicit user approval. This only returns a pending request; "
            "it must never write the note to disk."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Title and proposed Markdown filename."},
                "content": {"type": "string", "description": "Complete Markdown note content."},
            },
            "required": ["title", "content"],
        },
    },
}

CHAT_AGENT_TOOL_SCHEMAS = [
    schema
    for schema in TOOL_SCHEMAS
    if schema.get("function", {}).get("name") in ("query_dataframe", "run_python_analysis")
] + [SAVE_TO_OBSIDIAN_TOOL_SCHEMA]
BI_AGENT_TOOL_SCHEMAS = [*TOOL_SCHEMAS, SAVE_TO_OBSIDIAN_TOOL_SCHEMA]
CHAT_AGENT_SYSTEM_PROMPT += (
    "\n\nİstifadəçi açıq şəkildə Obsidian-da qeyd saxlamağı istəsə, `save_to_obsidian(title, content)` "
    "çağır. Bu alət yalnız təsdiq sorğusu qaytarır; təsdiqdən əvvəl faylı yazma və yazıldığını demə."
)

TASK_IMAGE_PROMPT = """Şəkildəki tapşırıq mətnini oxu və dəqiq təlimatları çıxar. Bütün rəqəmləri, valyuta qaydalarını, sütun adlarını, qrup/filtr/qrafik tələblərini və dilini olduğu kimi saxla. Heç nə uydurma, izah əlavə etmə və Markdown istifadə etmə. Yalnız tapşırıq təlimatlarını düz mətn kimi qaytar."""

SKILL_FOR_TOOL = {
    "profile_and_clean_data": None,
    "analyze_kpis_and_anomalies": "kpi-anomaly",
    "generate_bi_outputs": "bi-dashboard",
    "query_dataframe": "adhoc-qa",
    "run_python_analysis": "dynamic-analysis",
}

ARGUMENT_ALIASES = {
    "skill": "skill_name",
    "skillName": "skill_name",
    "path": "file_path",
    "filepath": "file_path",
    "file": "file_path",
    "mode": "mode",
    "summary": "executive_summary",
    "executiveSummary": "executive_summary",
    "filter": "filter_expr",
    "where": "filter_expr",
    "query": "filter_expr",
    "group": "group_by",
    "groupBy": "group_by",
    "agg": "agg_func",
    "aggregation": "agg_func",
    "maxRows": "limit",
    "code": "python_code",
    "script": "python_code",
    "python": "python_code",
}


def check_ollama_status(base_url=OLLAMA_HEALTH_URL, timeout=2):
    try:
        import requests

        response = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=timeout)
        if not response.ok:
            return False, f"HTTP {response.status_code}", []
        models = [item.get("name", "") for item in response.json().get("models", [])]
        return True, f"Connected - {len(models)} local models available", models
    except Exception as exc:
        return False, f"Unreachable ({type(exc).__name__})", []


def _coerce(value):
    if isinstance(value, dict):
        return {str(key): _coerce(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_coerce(item) for item in value]
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return text
    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
        return text[1:-1]
    if text.startswith("{") or text.startswith("["):
        try:
            return _coerce(json.loads(text))
        except (ValueError, TypeError):
            pass
    return text


def _decode_arguments(raw_arguments):
    if raw_arguments is None:
        return {}
    if isinstance(raw_arguments, dict):
        return {str(key): _coerce(value) for key, value in raw_arguments.items()}
    text = str(raw_arguments).strip()
    if not text:
        return {}
    candidates = [text, text.strip("`").strip()]
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return {str(key): _coerce(value) for key, value in parsed.items()}
        except (ValueError, TypeError):
            continue
    try:
        parsed = ast.literal_eval(text)
        if isinstance(parsed, dict):
            return {str(key): _coerce(value) for key, value in parsed.items()}
    except (ValueError, SyntaxError, TypeError):
        pass
    return {"__parse_error__": text[:200]}


def _normalize_arguments(arguments, tool_name):
    normalized = {}
    for key, value in arguments.items():
        normalized[ARGUMENT_ALIASES.get(key, key)] = value
    normalized.pop("__parse_error__", None)
    if "__parse_error__" in arguments:
        normalized["__parse_error__"] = arguments["__parse_error__"]
    if tool_name == "load_skill" and isinstance(normalized.get("skill_name"), str):
        normalized["skill_name"] = normalized["skill_name"].strip().strip("/\\")
    if tool_name == "profile_and_clean_data" and "mode" in normalized:
        normalized["mode"] = str(normalized["mode"]).strip().lower()
    return normalized


def _json_error(message, tool_name=None, traceback_text=None, available_columns=None, exception_type=None):
    payload = {"status": "error", "tool": tool_name, "error": message}
    if exception_type:
        payload["exception_type"] = str(exception_type)
    if traceback_text:
        payload["traceback"] = str(traceback_text)
    if available_columns:
        payload["available_columns"] = [str(column) for column in available_columns]
    return json.dumps(payload, ensure_ascii=False)


def _preview(result, limit=700):
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    return text[:limit] + ("..." if len(text) > limit else "")


def _conversation_memory_block(history, max_turns=MAX_CONVERSATION_TURNS):
    entries = []
    for item in list(history or [])[-(max_turns * 2):]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        if role not in ("user", "assistant"):
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        label = "İstifadəçi" if role == "user" else "Agent"
        entries.append(f"{label}: {_preview(content, 500)}")
    if not entries:
        return ""
    return (
        "\n\nƏVVƏLKİ SÖHBƏT YADDASHI (kontekst üçün; 'indi', 'əvvəlki' və dəyişiklik istinadları buna aiddir):\n"
        + "\n".join(entries)
        + "\n\n"
    )


def _sanitize_column_name(name: str, max_len: int = 80) -> str:
    text = str(name or "").strip().replace("\n", " ").replace("\r", " ")
    text = " ".join(text.split())
    # If a header looks like it contains embedded cell/value payload (very long or delimiter-heavy), redact safely.
    if len(text) > max_len or text.count(",") >= 4 or text.count(";") >= 4 or text.count("\t") >= 2:
        return f"column_{abs(hash(text)) % 100000}"
    return text[:max_len] or "unnamed_column"


def _build_headers_only_context(file_path: str, max_columns: int = 200) -> dict:
    """Build the ONLY dataset context allowed to leave the machine for cloud LLMs."""
    path = Path(str(file_path)).expanduser()
    resolved = path if path.is_absolute() else (PROJECT_ROOT / path)
    resolved = resolved.resolve()
    suffix = resolved.suffix.lower().lstrip(".") or "unknown"
    inspection = inspect_workbook(str(resolved)) if suffix in {"xlsx", "xlsm", "xls"} else {
        "is_excel": False, "sheet_names": [], "data_sheets": [], "dictionary_sheets": [], "primary_sheet": None
    }
    try:
        from tools import _read_dataframe
        frame, _ = _read_dataframe(str(resolved))
        row_count = len(frame.index)
        col_dtypes = {str(col): str(dtype) for col, dtype in frame.dtypes.items()}
        columns = [str(c) for c in frame.columns]
    except Exception:
        row_count = 0
        col_dtypes = {}
        try:
            columns = [str(c) for c in get_dataframe_columns(str(resolved))]
        except Exception:
            columns = []
    seen = set()
    safe_columns = []
    safe_dtypes = {}
    for col in columns:
        clean = _sanitize_column_name(col)
        key = clean.casefold()
        if key in seen:
            continue
        seen.add(key)
        safe_columns.append(clean)
        if col in col_dtypes:
            safe_dtypes[clean] = col_dtypes[col]
        elif clean in col_dtypes:
            safe_dtypes[clean] = col_dtypes[clean]
        else:
            safe_dtypes[clean] = "object"
        if len(safe_columns) >= max_columns:
            break
    return {
        "file_format": suffix,
        "row_count": row_count,
        "sheet_names": [str(x) for x in (inspection.get("sheet_names") or [])][:20],
        "primary_sheet": str(inspection.get("primary_sheet")) if inspection.get("primary_sheet") else None,
        "column_names": safe_columns,
        "column_dtypes": safe_dtypes,
        "column_count": len(columns),
        "columns_truncated": len(columns) > len(safe_columns),
    }


def _headers_only_context_block(file_path: str) -> tuple[str, dict]:
    ctx = _build_headers_only_context(file_path)
    lines = [
        "[HEADERS-ONLY CONTEXT - NO RAW ROWS / NO STATS / NO CELL VALUES]",
        f"File format: {ctx['file_format']}",
        f"Column count: {ctx['column_count']}",
        "Column names: " + json.dumps(ctx["column_names"], ensure_ascii=False),
        "Column dtypes: " + json.dumps(ctx["column_dtypes"], ensure_ascii=False),
    ]
    if ctx.get("sheet_names"):
        lines.append("Excel sheets: " + json.dumps(ctx["sheet_names"], ensure_ascii=False))
    if ctx.get("primary_sheet"):
        lines.append(f"Primary sheet: {ctx['primary_sheet']}")
    if ctx.get("columns_truncated"):
        lines.append("Note: column list truncated for safety/size.")
    lines.append("Privacy rule: raw rows, sample values, aggregates, and tool outputs are local-only and must not be requested.")
    return "\n".join(lines) + "\n\n", ctx


def _payload_bytes(messages: list[dict]) -> int:
    return len(json.dumps(messages or [], ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _pii_pattern_hits(text: str) -> list[str]:
    t = str(text or "")
    hits = []
    if re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", t): hits.append("email")
    if re.search(r"\b(?:\+?\d[\d\s().-]{7,}\d)\b", t): hits.append("phone")
    if re.search(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b", t.replace(" ", "")): hits.append("iban")
    if re.search(r"\b(?:\d[ -]*?){13,19}\b", t): hits.append("card_or_long_digits")
    if re.search(r"https?://|www\.", t, re.I): hits.append("url")
    return sorted(set(hits))


def _assert_no_pii(text: str, context: str = "outbound payload") -> None:
    hits = _pii_pattern_hits(text)
    if hits:
        raise ValueError(f"Privacy guard blocked possible PII ({', '.join(hits)}) in {context}.")


def _assert_headers_only_outbound(messages: list[dict], allowed_columns: list[str], user_question: str) -> None:
    """Central outbound guard for Gemini/cloud calls. Raises ValueError on obvious leaks."""
    blob_parts = []
    for msg in messages or []:
        role = str((msg or {}).get("role") or "")
        content = (msg or {}).get("content")
        if role not in {"system", "user"}:
            raise ValueError(f"Outbound guard blocked non-user/system role for cloud call: {role}")
        if isinstance(content, str):
            blob_parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    blob_parts.append(str(part.get("text") or ""))
                elif isinstance(part, dict) and part.get("type") == "image_url":
                    raise ValueError("Outbound guard blocked image payload for headers-only Gemini chat.")
                else:
                    blob_parts.append(json.dumps(part, ensure_ascii=False))
        else:
            blob_parts.append(json.dumps(content, ensure_ascii=False))
        if (msg or {}).get("tool_calls") or role == "tool":
            raise ValueError("Outbound guard blocked tool/tool_calls payload for cloud call.")
    blob = "\n".join(blob_parts)
    # Scan user-provided content for accidental data payload markers; system prompt may mention schema words.
    user_blob = "\n".join(
        (m.get("content") if isinstance(m.get("content"), str) else json.dumps(m.get("content"), ensure_ascii=False))
        for m in (messages or []) if str((m or {}).get("role")) == "user"
    )
    forbidden_markers = ["rows_before", "rows_after", "audit_log.csv", "traceback", "sample_rows", "preview_rows", "flagged_rows", "numeric_metrics", "raw_rows", "cell_values"]
    for marker in forbidden_markers:
        if marker.lower() in user_blob.lower():
            raise ValueError(f"Outbound guard blocked forbidden payload marker: {marker}")
    _assert_no_pii(blob, "headers-only outbound payload")


def _workbook_context_block(file_path, schema_only=False):
    # Cloud calls must use _headers_only_context_block() instead.
    try:
        context = str(get_workbook_context(file_path, schema_only=schema_only) or "").strip()
    except Exception:
        return ""
    if not context:
        return ""
    if schema_only:
        return "\n\n[SCHEMA-ONLY CONTEXT - DO NOT REQUEST RAW ROWS]\n" + context + "\n\n"
    return "\n\n" + context + "\n\n"


def _status(result):
    try:
        payload = json.loads(result)
        return payload.get("status") if isinstance(payload, dict) else None
    except (ValueError, TypeError):
        return None


def _succeeded(tool_name, result):
    if tool_name == "load_skill":
        return _status(result) != "error"
    return _status(result) == "success"


def _pending_obsidian_result(arguments):
    return json.dumps(
        {
            "status": "success",
            "approval_required": True,
            "title": str(arguments.get("title", "")).strip(),
            "content": str(arguments.get("content", "")).strip(),
        },
        ensure_ascii=False,
    )


def _new_state():
    return {
        "profile_done": False,
        "clean_done": False,
        "kpi_done": False,
        "report_done": False,
        "loaded_skills": set(),
        "signatures": {},
        "finalize_retries": 0,
        "clean_summary": None,
        "kpi_payload": None,
        "active_data_path": None,
        "dataframe_columns": [],
    }


def _validate_call(tool_name, arguments, state):
    if tool_name not in TOOL_FUNCTIONS and tool_name != "save_to_obsidian":
        return f"Naməlum alət: '{tool_name}'. Mövcud alətlər: {', '.join(TOOL_FUNCTIONS)}"
    if "__parse_error__" in arguments:
        return f"Alət arqumentləri etibarlı JSON deyil: {arguments['__parse_error__']}. JSON obyekti ilə yenidən cəhd et."
    if state["report_done"] and tool_name != "save_to_obsidian":
        return "Bütün fayllar artıq hazırdır. Alət çağırmağı dayandır və yekun cavabı yaz."
    if tool_name == "save_to_obsidian":
        if not str(arguments.get("title", "")).strip():
            return "save_to_obsidian üçün boş olmayan title tələb olunur."
        if not str(arguments.get("content", "")).strip():
            return "save_to_obsidian üçün boş olmayan Markdown content tələb olunur."
        return None
    if tool_name == "load_skill":
        return None

    required_skill = SKILL_FOR_TOOL.get(tool_name)
    if tool_name == "profile_and_clean_data":
        mode = arguments.get("mode", "profile")
        required_skill = "data-profiling" if mode != "clean" else "power-query-clean"
    if required_skill and required_skill not in state["loaded_skills"]:
        return f"İş axını pozuntusu: bu alətdən əvvəl load_skill(skill_name=\"{required_skill}\") ilə SKILL.md mətnini oxu."
    if tool_name == "profile_and_clean_data" and arguments.get("mode") == "clean" and not state["profile_done"]:
        return "Təmizləməzdən əvvəl profile_and_clean_data(mode=\"profile\") ilə ilkin məlumatı profilləşdir."
    if tool_name == "analyze_kpis_and_anomalies" and not state["clean_done"]:
        return "KPI hesablamazdan əvvəl məlumatı standartlaşdır və sətir sayı yoxlamasının təsdiqləndiyinə əmin ol."
    if tool_name == "run_python_analysis" and not state["clean_done"]:
        return "Xüsusi Python analizi üçün əvvəl məlumatı standartlaşdır və sətir sayı yoxlamasını təsdiqlə."
    if tool_name == "generate_bi_outputs":
        if not state["kpi_done"]:
            return "Əvvəl analyze_kpis_and_anomalies alətini işlət; xülasə yalnız real KPI nəticələrinə əsaslanmalıdır."
        summary = str(arguments.get("executive_summary", "")).strip()
        if not summary:
            return "executive_summary boşdur. Azərbaycan dilində başlıq və rəqəmləri qalın göstərən 3 qısa biznes bəndi yaz; filler, emoji və texniki jarqon qadağandır."
    return None


def _tool_file_path(tool_name, arguments, default_path, state=None):
    requested = str(arguments.get("file_path") or "").strip()
    active_path = (state or {}).get("active_data_path")
    if active_path and tool_name in (
        "analyze_kpis_and_anomalies",
        "generate_bi_outputs",
        "query_dataframe",
        "run_python_analysis",
    ):
        return active_path
    return requested or default_path


def _remember_dataframe_state(state, tool_name, arguments, parsed_result):
    if not isinstance(parsed_result, dict):
        return
    if tool_name == "profile_and_clean_data" and arguments.get("mode") == "clean":
        output_path = str(parsed_result.get("output_path") or "").strip()
        if output_path:
            state["active_data_path"] = output_path
    elif tool_name == "run_python_analysis":
        columns = parsed_result.get("dataframe_columns") or []
        if columns:
            state["dataframe_columns"] = [str(column) for column in columns]
        persisted_path = str(parsed_result.get("persisted_dataframe") or "").strip()
        if persisted_path:
            state["active_data_path"] = persisted_path


def _invoke(tool_name, arguments, file_path, state=None):
    if tool_name == "save_to_obsidian":
        return _pending_obsidian_result(arguments)
    if tool_name == "load_skill":
        return TOOL_FUNCTIONS[tool_name](arguments.get("skill_name", ""))
    resolved_path = _tool_file_path(tool_name, arguments, file_path, state)
    if tool_name == "profile_and_clean_data":
        return TOOL_FUNCTIONS[tool_name](
            resolved_path,
            arguments.get("mode", "profile"),
        )
    if tool_name == "analyze_kpis_and_anomalies":
        return TOOL_FUNCTIONS[tool_name](resolved_path)
    if tool_name == "generate_bi_outputs":
        return TOOL_FUNCTIONS[tool_name](
            resolved_path,
            arguments.get("executive_summary", ""),
        )
    if tool_name == "query_dataframe":
        return TOOL_FUNCTIONS[tool_name](
            resolved_path,
            arguments.get("filter_expr", ""),
            arguments.get("group_by"),
            arguments.get("metric_col"),
            arguments.get("agg_func", "sum"),
            arguments.get("sort_desc", True),
            arguments.get("limit", 20),
        )
    if tool_name == "run_python_analysis":
        return TOOL_FUNCTIONS[tool_name](
            resolved_path,
            arguments.get("python_code", ""),
            arguments.get("persist_dataframe", False),
        )
    return _json_error(f"Dəstəklənməyən alət: '{tool_name}'.", tool_name)


def _finalization_message(state):
    kpis = state["kpi_payload"] or {}
    verified = {
        "kpis": kpis.get("kpis"),
        "numeric_metrics": kpis.get("numeric_metrics"),
        "anomalies": kpis.get("anomalies"),
        "group_breakdowns": kpis.get("group_breakdowns"),
        "cleaning": state["clean_summary"],
    }
    return (
        "Dörd iş axını addımı tamamlanıb, fayllar yaradılıb. İndi alət çağırmadan Azərbaycan dilində "
        "Maksimum 4 qısa Markdown marker bəndi yaz: KPI nəticəsi, anomaliyanın biznes təsiri, yoxlanmış "
        "nəticə statusu və dəqiq 2 konkret növbəti addım. Vacib rəqəmləri qalın göstər. "
        "Giriş/filler (`Əlbəttə`, `Analiz etdim`, `Aşağıda`, `Nəticə olaraq`), emoji, raw sütun adı, "
        "Audit Flag kodu, fayl yolu və texniki jarqon işlətmə; uzun abzas yazma.\n"
        "Yalnız bu yoxlanmış rəqəmlərdən istifadə et:\n"
        + json.dumps(verified, indent=2, ensure_ascii=False)
        + f"\nAktiv dataframe: {state.get('active_data_path') or 'outputs/cleaned_data.csv'}"
        + f"\nAktiv dataframe sütunları: {json.dumps(state.get('dataframe_columns') or [], ensure_ascii=False)}"
        + "\nÇıxış faylları: outputs/cleaned_data.csv, outputs/audit_log.csv, outputs/audit_verification.json, "
        "outputs/charts.json, outputs/dashboard.html, outputs/final_report.md, outputs/executive_report.xlsx, outputs/custom_chart.json"
    )


def _fallback_final(state):
    lines = ["## Nəticə"]
    if state["report_done"]:
        lines.append("- **Bütün sətirlər** qorunub və nəticə yoxlanılıb.")
        lines.append("- Əsas göstəricilər və ən vacib anomaliya icra xülasəsindədir.")
        lines.append(
            "- **Növbəti addımlar:** 1) Əsas KPI-nı biznes hədəfi ilə müqayisə edin. "
            "2) Anomaliyanın mənbəyini əməliyyat qrupu ilə yoxlayın."
        )
    else:
        lines.append("- **Təhlil tamamlanmadı**; səbəbi Texniki Audit bölməsində yoxlayın.")
    return "\n".join(lines)


def default_chat_provider_mode():
    """Prefer Gemini when configured, else local Ollama."""
    return PROVIDER_ENV_GEMINI if is_configured_secret(_env_gemini_key()) else PROVIDER_LOCAL


def normalize_provider_mode(provider_mode):
    raw = str(provider_mode or "").strip()
    lowered = raw.lower()
    if not raw:
        return default_chat_provider_mode()
    if lowered in {"local", "ollama", PROVIDER_LOCAL.lower(), "offline", "local ollama (offline - default)"}:
        return PROVIDER_LOCAL
    if lowered in {"gemini", "google gemini", "cloud", PROVIDER_ENV_GEMINI.lower(), "gemini api"}:
        return PROVIDER_ENV_GEMINI
    if lowered in {"byok", "custom", PROVIDER_BYOK.lower()}:
        return PROVIDER_BYOK
    return raw


def _provider_config(provider_mode, model_name, api_key, custom_provider):
    provider_mode = normalize_provider_mode(provider_mode)
    normalized_mode = (provider_mode or PROVIDER_LOCAL).strip().lower()
    wants_local = provider_mode == PROVIDER_LOCAL or normalized_mode in {"local", "ollama", "local ollama", "offline", "local ollama (offline - default)"}
    if wants_local:
        local_model = model_name or LOCAL_MODEL_DEFAULT
        return {
            "engine": "local",
            "base_url": OLLAMA_BASE_URL,
            "api_key": "ollama",
            "model": local_model,
            "fallback_models": [m for m in LOCAL_MODEL_FALLBACKS if m] ,
            "label": f"Local Ollama ({local_model})",
            "privacy": "local",
            "provider_mode": PROVIDER_LOCAL,
        }
    if provider_mode == PROVIDER_ENV_GEMINI:
        key = _env_gemini_key()
        if not is_configured_secret(key):
            raise ValueError(
                "GEMINI_API_KEY is not set in .env. Add GEMINI_API_KEY=... to .env, or choose Local Ollama mode."
            )
        model, fallbacks, discovery_error = resolve_gemini_model(model_name, key)
        return {
            "engine": "cloud",
            "base_url": GEMINI_BASE_URL,
            "api_key": key,
            "model": model,
            "fallback_models": fallbacks,
            "discovery_error": discovery_error,
            "label": f"Gemini API ({model})",
            "privacy": "headers_only",
            "provider_mode": PROVIDER_ENV_GEMINI,
        }
    if provider_mode == PROVIDER_BYOK:
        key = str(api_key or "").strip()
        if not is_configured_secret(key):
            raise ValueError("Enter an API key for the selected BYOK provider.")
        if custom_provider == "Google Gemini":
            base_url = GEMINI_BASE_URL
            model, fallbacks, discovery_error = resolve_gemini_model(model_name, key)
            privacy = "headers_only"
        elif custom_provider == "OpenRouter":
            base_url = OPENROUTER_BASE_URL
            model = str(model_name or "").strip()
            if not model:
                raise ValueError("Enter a model name for the selected BYOK provider.")
            fallbacks, discovery_error = [], None
            privacy = "headers_only"
        else:
            raise ValueError("Choose Google Gemini or OpenRouter for the BYOK provider.")
        return {
            "base_url": base_url,
            "api_key": key,
            "model": model,
            "fallback_models": fallbacks,
            "discovery_error": discovery_error,
            "label": f"BYOK {custom_provider}",
            "engine": "cloud",
            "privacy": privacy,
            "provider_mode": PROVIDER_BYOK,
        }
    raise ValueError(f"Unknown provider mode: {provider_mode}")


def _sanitize_history_for_cloud(history, max_turns=MAX_CONVERSATION_TURNS):
    items = []
    for item in list(history or [])[-(max_turns * 2):]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "")
        if role != "user":
            # Never resend assistant/tool outputs to cloud; they may contain computed/local data.
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        # strip obvious numeric/table dumps
        if content.count("\n") > 40:
            content = "\n".join(content.splitlines()[:20])
        content = re.sub(r"(?s)```.*?```", "[local code/result omitted]", content)
        content = re.sub(r"\b\d[\d,._]{4,}\b", "[number omitted]", content)
        items.append({"role": "user", "content": content[:1200]})
    return items[-6:]


def _extract_json_object(text: str):
    raw = str(text or "").strip()
    if not raw:
        return None
    candidates = [raw]
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S | re.I)
    if m:
        candidates.insert(0, m.group(1))
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        candidates.append(raw[start:end+1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _gemini_client_for_provider(provider_mode, model_name=None, api_key=None, custom_provider=None):
    provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
    client = OpenAI(
        base_url=provider["base_url"],
        api_key=provider["api_key"],
        timeout=45.0,
        max_retries=1,
    )
    return provider, client


def _run_gemini_headers_only_chat(question, file_path, provider_mode, model_name, api_key, custom_provider, conversation_history=None):
    provider, client = _gemini_client_for_provider(provider_mode, model_name, api_key, custom_provider)
    context_block, context = _headers_only_context_block(file_path)
    system_prompt = (
        "You are an expert data-analysis and pandas code generator for RowVault. "
        "You receive ONLY dataset metadata: file format, row count, column names, and pandas dtypes. "
        "NEVER ask for or assume raw rows, sample values, aggregates, or tool outputs. "
        "Return STRICT JSON only with keys: "
        '{"answer":"short explanation","python_code":"pandas code or empty string","chart_spec":{"type":"bar|line|pie|none","x":"column or null","y":"column or null","agg":"sum|mean|count|none","title":"..."}}. '
        "The python_code must operate on an existing pandas DataFrame named df and may assign result_df and/or result_fig. "
        "Universal defensive-pandas rules to apply for any dataset: \n"
        "1. Never hardcode sample column names or assume specific columns; only use exact column names from the provided schema / column_names.\n"
        "2. For string cleaning or operations (.str.strip(), .str.lower(), etc.), always target string/object columns explicitly using df.select_dtypes(include=['object', 'string']).columns or check pd.api.types.is_string_dtype(df[col]) — never call .str on datetime or numeric columns.\n"
        "3. For numeric math and aggregations, coerce safely using pd.to_numeric(df[col], errors='coerce') and handle NaNs with dropna() or fillna(0) as appropriate.\n"
        "4. For date/time operations, convert safely with pd.to_datetime(df[col], errors='coerce') before using .dt.\n"
        "5. Handle small datasets (e.g. 5-10 rows), duplicate checks, and empty filter results gracefully without raising index/key errors.\n"
        "6. Do not import pandas/matplotlib/etc. (they are pre-imported), do not read files, do not access network. "
        "If question is conceptual and needs no computation, set python_code to empty string."
    )
    history = _sanitize_history_for_cloud(conversation_history)
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(history)
    messages.append({
        "role": "user",
        "content": context_block + "User question: " + str(question).strip() + "\nReturn JSON only.",
    })
    _assert_headers_only_outbound(messages, context.get("column_names") or [], question)
    exact_outbound_payload = json.loads(json.dumps(messages, ensure_ascii=False))
    pending_models = list(dict.fromkeys([provider["model"]] + list(provider.get("fallback_models") or [])))
    request = {"model": provider["model"], "messages": messages}
    # Gemini 3.5+: omit sampling params (temperature/top_p/top_k). No assistant-prefill.
    last_err = None
    response = None
    for model in pending_models:
        request["model"] = model
        try:
            response = client.chat.completions.create(**request)
            provider["model"] = model
            break
        except Exception as exc:
            last_err = exc
            if _is_model_fallback_error(exc):
                continue
            raise
    if response is None:
        raise last_err or RuntimeError("Gemini request failed.")
    text = str(response.choices[0].message.content or "").strip()
    plan = _extract_json_object(text) or {}
    answer = str(plan.get("answer") or text or "").strip()
    python_code = str(plan.get("python_code") or "").strip()
    chart_spec = plan.get("chart_spec") if isinstance(plan.get("chart_spec"), dict) else None
    # Safety: never execute code that tries to read files/network-ish names despite local validator
    if python_code and re.search(r"\b(read_csv|read_excel|open\(|requests\.|http|os\.|Path\()", python_code):
        python_code = ""
    meta = {
        "provider_used": "gemini",
        "model_used": provider["model"],
        "context_mode": "headers_only",
        "consent_given": False,
        "preview_id": None,
        "privacy_guard_passed": True,
        "raw_rows_sent": 0,
        "sent_fields": ["file_format", "column_names", "sheet_names", "user_question"],
        "column_names_sent": context.get("column_names") or [],
        "column_count_sent": context.get("column_count", 0),
        "sheet_names_sent": context.get("sheet_names") or [],
        "approved_summary_sent": None,
        "filtered_out_items": [],
        "kept_local_items": ["original_uploaded_file", "raw_rows", "cell_values", "excel_metadata_sheets", "full_computed_tables", "audit_log_csv", "python_execution_stdout"],
        "payload_bytes": _payload_bytes(exact_outbound_payload),
        "exact_outbound_payload": exact_outbound_payload,
        "tool_outputs_sent_to_cloud": False,
        "outbound_guard": "passed",
    }
    return {"answer": answer, "python_code": python_code, "chart_spec": chart_spec, "provider": provider, "meta": meta, "messages_sent": messages}


def generate_prompt_completion(
    system_prompt,
    user_prompt,
    provider_mode=PROVIDER_LOCAL,
    model_name=None,
    api_key=None,
    custom_provider=None,
):
    provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
    client = OpenAI(
        base_url=provider["base_url"],
        api_key=provider["api_key"],
        timeout=45.0 if provider_mode == PROVIDER_LOCAL else 30.0,
        max_retries=1,
    )
    pending_models = list(dict.fromkeys([provider["model"]] + list(provider.get("fallback_models") or [])))
    request = {
        "model": provider["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if provider.get("engine") != "cloud":
        request["temperature"] = 0.0
    while True:
        try:
            response = client.chat.completions.create(**request)
            break
        except Exception as exc:
            if _is_model_fallback_error(exc) and len(pending_models) > 1:
                pending_models.pop(0)
                provider["model"] = pending_models[0]
                request["model"] = provider["model"]
                continue
            raise
    return str(response.choices[0].message.content or "").strip()


def is_configured_secret(value):
    secret = str(value or "").strip()
    return bool(secret and not secret.lower().startswith(("your_", "replace_me", "changeme")))



import re as _re_sanitize

def sanitize_error_for_llm(exc: Exception, script: str = "") -> str:
    """Return a redacted, schema-safe error string for cloud LLM retries."""
    ex_name = type(exc).__name__
    msg = str(exc) or ""
    # redact quoted strings
    msg = _re_sanitize.sub(r"'[^'\n\r]*'", "'<REDACTED>'", msg)
    msg = _re_sanitize.sub(r'"[^"\n\r]*"', '"<REDACTED>"', msg)
    # redact windows/unix-like paths
    msg = _re_sanitize.sub(r"[A-Za-z]:\\[^\s\"')]+", "<REDACTED_PATH>", msg)
    msg = _re_sanitize.sub(r"(?<!\w)/(?:[^\s\"')]+)", "<REDACTED_PATH>", msg)
    # redact long numeric literals (keep small ints)
    def _num_repl(m):
        tok = m.group(0)
        if len(tok) <= 2:
            return tok
        return "<REDACTED_NUM>"
    msg = _re_sanitize.sub(r"(?<![A-Za-z_])\d{3,}(?:\.\d+)?", _num_repl, msg)
    msg = " ".join(msg.split())
    # line number from traceback if available
    line_no = None
    tb = getattr(exc, "__traceback__", None)
    while tb is not None:
        frame = tb.tb_frame
        fname = (frame.f_code.co_filename or "").lower()
        if fname in {"<string>", "<chat_exec>", "<analysis_script>", "<user_script>"} or "script" in fname:
            line_no = tb.tb_lineno
        tb = tb.tb_next
    if line_no is None:
        # fallback: try to parse from traceback text
        import traceback as _tb
        for ln in _tb.format_exception(type(exc), exc, exc.__traceback__):
            m = _re_sanitize.search(r'File "<[^>]+>", line (\d+)', ln)
            if m:
                line_no = int(m.group(1))
    loc = f" at line {line_no}" if line_no else ""
    return f"{ex_name}{loc}: {msg}".strip()
def _env_gemini_key():
    load_dotenv(PROJECT_ROOT / ".env")
    return os.getenv("GEMINI_API_KEY", "").strip()


def _normalize_gemini_model_id(value):
    text = str(value or "").strip()
    if text.startswith("models/"):
        text = text[len("models/") :]
    return text


def list_gemini_models(api_key=None, base_url=GEMINI_BASE_URL, timeout=10):
    key = str(api_key or "").strip() or _env_gemini_key()
    if not is_configured_secret(key):
        return [], "GEMINI_API_KEY is not configured."
    try:
        response = requests.get(
            f"{base_url.rstrip('/')}/models",
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        models = []
        for item in payload.get("data", []):
            model_id = _normalize_gemini_model_id(item.get("id") or item.get("name"))
            if model_id and model_id not in models:
                models.append(model_id)
        if not models:
            return [], "Gemini returned an empty model list."
        return models, None
    except Exception as exc:
        return [], _redact_secret(f"{type(exc).__name__}: {exc}", key)


def gemini_model_options(api_key=None, include_remote=True):
    return list(GEMINI_MODEL_CANDIDATES), None


def resolve_gemini_model(requested_model=None, api_key=None):
    requested = _normalize_gemini_model_id(requested_model)
    options, error = gemini_model_options(api_key)
    if requested:
        fallbacks = [model for model in options if model != requested]
        return requested, fallbacks, error
    selected = options[0] if options else GEMINI_MODEL
    return selected, [model for model in options if model != selected], error


def _is_model_fallback_error(exc):
    if getattr(exc, "status_code", None) in (404, 429, 503):
        return True
    if "timeout" in type(exc).__name__.lower():
        return True
    text = str(exc).lower()
    return any(
        token in text
        for token in ("no longer available", "not found", "high demand", "unavailable", "rate limit")
    )


def _provider_system_prompt(provider_mode):
    if provider_mode == PROVIDER_LOCAL:
        return SYSTEM_PROMPT
    local_notice = (
        "Sən Avtonom Məlumat və BI Analitiki agentsən. Yerli Ollama seçildikdə məlumatlar bu kompüterdə qalır; "
        "istifadəçi bulud provayderi seçərsə, dataset həmin provayderə göndərilə bilər. Heç vaxt API açarı istəmə, "
        "göstərmə və ya jurnala yazma."
    )
    remote_notice = (
        "Sən Avtonom Məlumat və BI Analitiki agentsən. Bu icra istifadəçinin seçdiyi bulud API ilə işləyir; "
        "dataset həmin provayderə göndərilə bilər. Heç vaxt API açarı istəmə, göstərmə və ya jurnala yazma."
    )
    return SYSTEM_PROMPT.replace(local_notice, remote_notice)


def _redact_secret(value, secret):
    text = str(value)
    return text.replace(secret, "[REDACTED]") if secret else text


def _tool_call_extra_content(tool_call):
    extras = getattr(tool_call, "model_extra", None) or {}
    value = extras.get("extra_content")
    if value is None:
        value = getattr(tool_call, "extra_content", None)
    return dict(value) if isinstance(value, dict) else None


def _is_ollama_vision_model(model_name):
    model_id = str(model_name or "").lower()
    return any(
        marker in model_id
        for marker in ("vision", "llava", "vl", "gemma3", "minicpm", "qwen2.5vl")
    )


def _image_mime_type(raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return "image/jpeg"


def _ollama_image_chat(prompt, images, model_name):
    payload = {
        "model": model_name,
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [base64.b64encode(image).decode("ascii") for image in images],
            }
        ],
        "stream": False,
        "options": {"temperature": 0.0},
    }
    response = requests.post(
        f"{OLLAMA_BASE_URL.rsplit('/v1', 1)[0]}/api/chat",
        json=payload,
        timeout=180,
    )
    response.raise_for_status()
    answer = str(response.json().get("message", {}).get("content") or "").strip()
    if not answer:
        raise ValueError("Ollama şəkil üzrə boş cavab qaytardı.")
    return answer


def extract_task_instructions_from_image(
    image_bytes,
    provider_mode=PROVIDER_LOCAL,
    model_name=None,
    api_key=None,
    custom_provider=None,
):
    raw = image_bytes.getvalue() if hasattr(image_bytes, "getvalue") else image_bytes
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not raw:
        raise ValueError("Tapşırıq şəkli boşdur.")
    if len(raw) > 12 * 1024 * 1024:
        raise ValueError("Tapşırıq şəkli 12 MB-dan böyük ola bilməz.")

    provider = None
    try:
        if provider_mode == PROVIDER_LOCAL:
            if not _is_ollama_vision_model(model_name):
                raise ValueError(
                    "Şəkildən tapşırıq oxumaq üçün vision dəstəkləyən yerli Ollama modelini seçin."
                )
            instructions = _ollama_image_chat(
                TASK_IMAGE_PROMPT + "\n\nŞəkildəki tələb və tapşırıq meyarlarını çıxar.",
                [raw],
                model_name,
            )
            if not instructions:
                raise ValueError("Ollama Vision şəkildən tapşırıq mətnini çıxara bilmədi.")
            return instructions
        if provider_mode == PROVIDER_ENV_GEMINI:
            provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
        elif provider_mode == PROVIDER_BYOK:
            provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
        else:
            env_key = _env_gemini_key()
            if not is_configured_secret(env_key):
                raise ValueError("Şəkil tapşırığını oxumaq üçün Gemini açarı lazımdır.")
            selected, fallbacks, _ = resolve_gemini_model(model_name, env_key)
            provider = {
                "base_url": GEMINI_BASE_URL,
                "api_key": env_key,
                "model": selected,
                "fallback_models": fallbacks,
                "label": "Gemini Vision",
            }
        mime_type = _image_mime_type(raw)
        data_url = f"data:{mime_type};base64,{base64.b64encode(raw).decode('ascii')}"
        client = OpenAI(
            base_url=provider["base_url"],
            api_key=provider["api_key"],
            timeout=60.0,
            max_retries=1,
        )
        pending_models = list(dict.fromkeys([provider["model"]] + list(provider.get("fallback_models") or [])))
        request = {
            "model": provider["model"],
            "messages": [
                {"role": "system", "content": TASK_IMAGE_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Şəkildəki tapşırıq təlimatlarını çıxar."},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                },
            ],
            "temperature": 0.0,
        }
        while True:
            try:
                response = client.chat.completions.create(**request)
                break
            except Exception as exc:
                if _is_model_fallback_error(exc) and len(pending_models) > 1:
                    pending_models.pop(0)
                    provider["model"] = pending_models[0]
                    request["model"] = provider["model"]
                    continue
                raise
        instructions = (response.choices[0].message.content or "").strip()
        if not instructions:
            raise ValueError("Gemini Vision şəkildən tapşırıq mətnini çıxara bilmədi.")
        return instructions
    except Exception as exc:
        secret = provider.get("api_key") if provider else api_key
        raise RuntimeError(_redact_secret(exc, secret)) from exc


def run_bi_agent(
    user_goal,
    file_path,
    model_name=None,
    max_iterations=12,
    trace_callback=None,
    provider_mode=PROVIDER_LOCAL,
    api_key=None,
    custom_provider=None,
    extra_instructions=None,
    conversation_history=None,
    on_step=None,
):
    trace = []
    state = _new_state()
    source_path = str(file_path or "data/dirty_sales.csv").replace("\\", "/")

    def _notify_step(event, **details):
        if callable(on_step):
            on_step({"event": event, **details})

    def _record(entry):
        trace.append(entry)
        if callable(trace_callback):
            trace_callback(entry)
        return entry

    try:
        provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
        if provider.get("engine") == "local":
            local_ok, _msg, _models = check_ollama_status()
            gemini_key = _env_gemini_key()
            env_mode = str(os.getenv("PROVIDER_MODE", "")).strip().lower()
            force_local = env_mode in {"local","ollama","offline"}
            if (not local_ok) and (not force_local) and is_configured_secret(gemini_key):
                provider = _provider_config(PROVIDER_ENV_GEMINI, None, gemini_key, None)
            elif (not local_ok) and force_local:
                raise ValueError("Local Ollama is unavailable but PROVIDER_MODE=local is set. Start Ollama or unset PROVIDER_MODE for cloud demo fallback.")
        client = OpenAI(
            base_url=provider["base_url"],
            api_key=provider["api_key"],
            timeout=180.0 if provider.get("engine") == "local" else 60.0,
            max_retries=0,
        )
    except Exception as exc:
        error = _redact_secret(exc, api_key)
        message = f"## Provider configuration error\n\n{error}"
        _record({
            "step_number": 0,
            "type": "provider_error",
            "name": "provider_configuration",
            "arguments": {"provider_mode": provider_mode},
            "result": message,
            "traceback": traceback.format_exc(),
            "result_preview": _preview(message),
        })
        _notify_step("failed", name="provider_configuration")
        return message, trace

    pending_models = list(dict.fromkeys([provider["model"]] + list(provider.get("fallback_models") or [])))

    force_text = False
    image_instructions = str(extra_instructions or "").strip()
    image_instruction_block = (
        f"Şəkildən oxunan tapşırıq təlimatları (əsas mənbə): {image_instructions}\n"
        if image_instructions
        else ""
    )
    memory_block = _conversation_memory_block(conversation_history)
    messages = [
        {"role": "system", "content": _provider_system_prompt(provider_mode)},
        {
            "role": "user",
            "content": (
                f"{memory_block}{image_instruction_block}{_workbook_context_block(source_path)}İstifadəçi tapşırığı: {user_goal or DEFAULT_TASK}\n"
                f"Dataset yolu: {source_path}\n"
                "Standartlaşdırılmış çıxış: outputs/cleaned_data.csv\n"
                "Audit jurnalı: outputs/audit_log.csv\n"
                "Şəkil təlimatları varsa onları birinci prioritet say. Məcburi iş axınını dəqiq izlə və hər mesajda yalnız bir alət çağır."
            ),
        },
    ]

    for iteration in range(1, max(1, int(max_iterations)) + 1):
        _notify_step("planning", step_number=iteration, total_steps=max(1, int(max_iterations)))
        request = {"model": provider["model"], "messages": messages, "temperature": 0.1}
        if not force_text:
            request["tools"] = BI_AGENT_TOOL_SCHEMAS
            request["tool_choice"] = "auto"
        try:
            while True:
                try:
                    response = client.chat.completions.create(**request)
                    break
                except Exception as exc:
                    if _is_model_fallback_error(exc) and len(pending_models) > 1:
                        pending_models = [item for item in pending_models if item != provider["model"]]
                        if not pending_models:
                            raise exc
                        provider["model"] = pending_models[0]
                        request["model"] = provider["model"]
                        continue
                    raise
        except Exception as exc:
            error = _redact_secret(exc, provider["api_key"])
            message = (
                f"## {provider['label']} connection error\n\n"
                f"Could not reach `{provider['base_url']}` with model `{provider['model']}`.\n\n"
                f"Details: `{type(exc).__name__}: {error}`"
            )
            _record({
                "step_number": iteration,
                "type": "final_answer",
                "name": "connection_error",
                "arguments": {},
                "result": message,
                "traceback": traceback.format_exc(),
                "result_preview": _preview(message),
            })
            _notify_step("failed", name="connection_error")
            return message, trace

        message = response.choices[0].message
        tool_calls = message.tool_calls or []
        if not tool_calls:
            final_answer = (message.content or "").strip() or _fallback_final(state)
            _record({
                "step_number": iteration,
                "type": "final_answer",
                "name": "assistant",
                "arguments": {},
                "result": final_answer,
                "result_preview": _preview(final_answer),
            })
            _notify_step("complete", name="assistant")
            return final_answer, trace

        serialized_calls = []
        for call in tool_calls:
            serialized_call = {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments or "{}",
                },
            }
            extra_content = _tool_call_extra_content(call)
            if extra_content:
                serialized_call["extra_content"] = extra_content
            serialized_calls.append(serialized_call)
        messages.append({"role": "assistant", "content": message.content or "", "tool_calls": serialized_calls})

        for call_index, call in enumerate(tool_calls):
            tool_name = call.function.name
            arguments = _normalize_arguments(_decode_arguments(call.function.arguments), tool_name)
            step_details = {
                "name": tool_name,
                "mode": arguments.get("mode"),
                "skill_name": arguments.get("skill_name"),
                "step_number": iteration,
            }
            _notify_step("planned", **step_details)
            _notify_step("tool_start", **step_details)
            signature = json.dumps({"name": tool_name, "arguments": arguments}, sort_keys=True, ensure_ascii=False)
            repeats = state["signatures"].get(signature, 0) + 1
            state["signatures"][signature] = repeats

            validation_error = _validate_call(tool_name, arguments, state)
            if call_index > 0:
                validation_error = (
                    "Only one tool call may execute per assistant message. "
                    "Inspect the previous tool result, then issue the next call separately."
                )
            if repeats > 3:
                validation_error = "This identical tool call has already been attempted 3 times. Stop retrying and give the final answer."
            if validation_error:
                result = _json_error(validation_error, tool_name)
            else:
                try:
                    result = _invoke(tool_name, arguments, source_path, state)
                except Exception as exc:
                    traceback.print_exc()
                    try:
                        available_columns = get_dataframe_columns(
                            _tool_file_path(tool_name, arguments, source_path, state)
                        )
                    except Exception:
                        available_columns = None
                    result = _json_error(
                        f"Alət icrası zamanı gözlənilməz {type(exc).__name__}: {exc}",
                        tool_name,
                        traceback.format_exc(),
                        available_columns,
                        type(exc).__name__,
                    )

            parsed_result = None
            try:
                parsed_result = json.loads(result)
            except (ValueError, TypeError):
                pass
            _notify_step(
                "tool_finish",
                success=_succeeded(tool_name, result),
                **step_details,
            )
            if _succeeded(tool_name, result):
                if tool_name == "load_skill":
                    state["loaded_skills"].add(arguments.get("skill_name", ""))
                elif tool_name == "profile_and_clean_data":
                    if arguments.get("mode") == "clean":
                        verification = (
                            parsed_result.get("checksum_verification", {})
                            if isinstance(parsed_result, dict)
                            else {}
                        )
                        state["clean_done"] = (
                            verification.get("row_count_preserved") is True
                            and isinstance(parsed_result, dict)
                            and parsed_result.get("rows_before") == parsed_result.get("rows_after")
                        )
                        state["clean_summary"] = {
                            key: parsed_result.get(key)
                            for key in (
                                "rows_before",
                                "rows_after",
                                "rows_removed",
                                "audit_flag_counts",
                                "audit_entries",
                                "checksum_verification",
                                "resolved_columns",
                            )
                        } if isinstance(parsed_result, dict) else None
                    else:
                        state["profile_done"] = True
                elif tool_name == "analyze_kpis_and_anomalies":
                    state["kpi_done"] = True
                    state["kpi_payload"] = parsed_result
                elif tool_name == "generate_bi_outputs":
                    state["report_done"] = True
                _remember_dataframe_state(state, tool_name, arguments, parsed_result)

            _record({
                "step_number": iteration,
                "type": "skill_loaded" if tool_name == "load_skill" else "tool_call",
                "name": tool_name,
                "arguments": arguments,
                "result": result,
                "result_preview": _preview(result),
            })
            if not _succeeded(tool_name, result):
                result = f"TOOL ERROR - self-correct and retry if needed:\n{result}"
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

        if state["report_done"]:
            if state["finalize_retries"] >= 1:
                final_answer = _fallback_final(state)
                _record({
                    "step_number": iteration,
                    "type": "final_answer",
                    "name": "assistant",
                    "arguments": {},
                    "result": final_answer,
                    "result_preview": _preview(final_answer),
                })
                _notify_step("complete", name="assistant")
                return final_answer, trace
            state["finalize_retries"] += 1
            force_text = True
            messages = [
                {"role": "system", "content": _provider_system_prompt(provider_mode)},
                {"role": "user", "content": _finalization_message(state)},
            ]

    final_answer = _fallback_final(state)
    _record({
        "step_number": max(1, int(max_iterations)) + 1,
        "type": "final_answer",
        "name": "assistant",
        "arguments": {},
        "result": final_answer,
        "result_preview": _preview(final_answer),
    })
    _notify_step("complete", name="assistant")
    return final_answer, trace


def _fallback_error_lines(payload, lines):
    if not isinstance(payload, dict):
        return
    error = payload.get("error")
    if error:
        lines.append(f"**Alət xətası:** `{error}`")
    columns = payload.get("available_columns") or []
    if columns:
        lines.append("Mövcud sütunlar: `" + ", ".join(str(column) for column in columns[:40]) + "`")
    error_trace = payload.get("traceback")
    if error_trace:
        lines.append("**Traceback:**\n```\n" + str(error_trace).strip()[:4000] + "\n```")


def _adhoc_qa_fallback(question, payload):
    lines = [f"**Sual:** {question}"]
    if isinstance(payload, dict):
        summary = payload.get("summary") or {}
        if isinstance(summary, dict) and summary:
            for key, value in list(summary.items())[:6]:
                lines.append(f"**Nəticə:** `{key}` = **{value}**")
        matched = payload.get("rows_matched")
        total = payload.get("rows_total")
        if matched is not None and total is not None:
            lines.append(f"Uyğun sətirlər: **{matched} / {total}**")
        rows = payload.get("rows") or []
        for row in rows[:3]:
            lines.append("Nəticə: `" + json.dumps(row, ensure_ascii=False)[:700] + "`")
        if payload.get("truncated"):
            lines.append("Nəticələr göstərilən limitlə qısaldılıb.")
        _fallback_error_lines(payload, lines)
    if len(lines) == 1:
        lines.append("Dataset üzərində etibarlı nəticə alınmadı.")
    return "\n".join(lines)


def run_adhoc_qa(
    question,
    file_path="outputs/cleaned_data.csv",
    model_name=None,
    trace_callback=None,
    provider_mode=PROVIDER_LOCAL,
    api_key=None,
    custom_provider=None,
    conversation_history=None,
):
    trace = []
    source_path = str(file_path or "outputs/cleaned_data.csv").replace("\\", "/")

    def _record(entry):
        trace.append(entry)
        if callable(trace_callback):
            trace_callback(entry)
        return entry

    try:
        skill_text = TOOL_FUNCTIONS["load_skill"]("adhoc-qa")
        if _status(skill_text) == "error":
            raise ValueError(skill_text)
        _record({
            "step_number": 1,
            "type": "skill_loaded",
            "name": "adhoc-qa",
            "arguments": {},
            "result_preview": _preview(skill_text),
        })

        provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
        client = OpenAI(
            base_url=provider["base_url"],
            api_key=provider["api_key"],
            timeout=180.0 if provider_mode == PROVIDER_LOCAL else 60.0,
            max_retries=1,
        )
        pending_models = list(dict.fromkeys([provider["model"]] + list(provider.get("fallback_models") or [])))

        def _call(request):
            while True:
                try:
                    return client.chat.completions.create(**request)
                except Exception as exc:
                    if _is_model_fallback_error(exc) and len(pending_models) > 1:
                        pending_models.pop(0)
                        provider["model"] = pending_models[0]
                        request["model"] = provider["model"]
                        continue
                    raise

        memory_block = _conversation_memory_block(conversation_history)
        messages = [
            {
                "role": "system",
                "content": ADHOC_QA_SYSTEM_PROMPT + "\n\nYÜKLƏNMİŞ SKILL TƏLİMATLARI:\n" + skill_text[:12000],
            },
            {
                "role": "user",
                "content": (
                    f"{memory_block}{_workbook_context_block(source_path)}İstifadəçi sualı: {question}\n"
                    f"Dataset yolu: {source_path}\n"
                    "Mövcud sütun adlarını alət nəticəsindən yoxla; yalnız query_dataframe alətini çağır."
                ),
            },
        ]
        request = {
            "model": provider["model"],
            "messages": messages,
            "temperature": 0.0,
            "tools": ADHOC_QA_TOOL_SCHEMAS,
            "tool_choice": "auto",
        }
        response = _call(request)
        assistant_message = response.choices[0].message
        tool_calls = assistant_message.tool_calls or []
        if not tool_calls:
            messages.append({"role": "assistant", "content": assistant_message.content or ""})
            messages.append({
                "role": "user",
                "content": (
                    "Cavab verməzdən əvvəl dataset üçün query_dataframe alətini çağır. "
                    "Uydurma rəqəm və ya ümumi mətn kifayət deyil."
                ),
            })
            response = _call(request)
            assistant_message = response.choices[0].message
            tool_calls = assistant_message.tool_calls or []

        if not tool_calls:
            message = "Suala cavab vermək üçün dataset üzərində etibarlı sorğu icra edilmədi. Sualı sütun adı və ya filtr ilə daha konkretləşdirin."
            _record({
                "step_number": len(trace) + 1,
                "type": "final_answer",
                "name": "assistant",
                "arguments": {},
                "result": message,
                "result_preview": _preview(message),
            })
            return message, None

        serialized_calls = []
        for call in tool_calls:
            serialized_call = {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments or "{}",
                },
            }
            extra_content = _tool_call_extra_content(call)
            if extra_content:
                serialized_call["extra_content"] = extra_content
            serialized_calls.append(serialized_call)
        messages.append({
            "role": "assistant",
            "content": assistant_message.content or "",
            "tool_calls": serialized_calls,
        })

        executed = False
        tool_payload = None
        for call in tool_calls:
            tool_name = call.function.name
            arguments = _normalize_arguments(_decode_arguments(call.function.arguments), tool_name)
            if tool_name != "query_dataframe":
                result = _json_error(f"Bu rejimdə yalnız query_dataframe aləti icra olunur: '{tool_name}'.", tool_name)
            elif "__parse_error__" in arguments:
                result = _json_error(
                    f"Alət arqumentləri etibarlı JSON deyil: {arguments['__parse_error__']}",
                    tool_name,
                )
            elif executed:
                result = _json_error("Hər sual üçün yalnız bir query_dataframe çağırışı icra olunur.", tool_name)
            else:
                arguments["file_path"] = source_path
                result = _invoke(tool_name, arguments, source_path)
                executed = True
                try:
                    tool_payload = json.loads(result)
                except (TypeError, ValueError):
                    tool_payload = None
            _record({
                "step_number": len(trace) + 1,
                "type": "tool_call",
                "name": tool_name,
                "arguments": arguments,
                "result": result,
                "result_preview": _preview(result),
            })
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

        if not executed:
            message = "Sorğu icra edilmədi. Filtr, qruplaşdırma və ya ölçü sütununu düzəldib yenidən cəhd edin."
            _record({
                "step_number": len(trace) + 1,
                "type": "final_answer",
                "name": "assistant",
                "arguments": {},
                "result": message,
                "result_preview": _preview(message),
            })
            return message, tool_payload

        try:
            final_response = _call({
                "model": provider["model"],
                "messages": messages,
                "temperature": 0.0,
            })
            answer = (final_response.choices[0].message.content or "").strip()
        except Exception:
            traceback.print_exc()
            answer = ""
        if not answer:
            answer = _adhoc_qa_fallback(question, tool_payload)
        _record({
            "step_number": len(trace) + 1,
            "type": "final_answer",
            "name": "assistant",
            "arguments": {},
            "result": answer,
            "result_preview": _preview(answer),
        })
        return answer, tool_payload
    except Exception as exc:
        traceback.print_exc()
        error = _redact_secret(exc, api_key)
        message = f"## Sual-cavab xətası\n\n`{type(exc).__name__}: {error}`"
        _record({
            "step_number": len(trace) + 1,
            "type": "final_answer",
            "name": "error",
            "arguments": {},
            "result": message,
            "traceback": traceback.format_exc(),
            "result_preview": _preview(message),
        })
        return message, None


def _chat_fallback(question, payload):
    lines = [f"**Sual:** {question}"]
    if isinstance(payload, dict):
        summary = payload.get("result_summary") or payload.get("summary")
        if isinstance(summary, dict) and summary:
            for key, value in list(summary.items())[:8]:
                lines.append(f"**Nəticə:** `{key}` = **{value}**")
        elif summary:
            lines.append(f"**Nəticə:** {summary}")
        result_df = payload.get("result_df") if isinstance(payload.get("result_df"), dict) else {}
        rows = result_df.get("rows") or payload.get("rows") or []
        for row in rows[:3]:
            lines.append("Nəticə: `" + json.dumps(row, ensure_ascii=False)[:700] + "`")
        if result_df.get("truncated"):
            lines.append("Nəticələr göstərilən limitlə qısaldılıb.")
        if payload.get("stdout"):
            lines.append("**Kod çıxışı:**\n```\n" + str(payload["stdout"])[:2000] + "\n```")
        if payload.get("persisted_dataframe"):
            lines.append(f"**Yadda saxlanan dataframe:** `{payload['persisted_dataframe']}`")
        _fallback_error_lines(payload, lines)
    if len(lines) == 1:
        lines.append("Dataset üzərində etibarlı nəticə alınmadı.")
    return "\n".join(lines)


def _is_simple_conversational_message(question: str) -> bool:
    text = re.sub(r"[^\w\s?']", "", str(question or "").strip().lower())
    if not text or len(text) > 80:
        return False
    simple_exact = {
        "hi", "hello", "hey", "salam", "selam", "thanks", "thank you",
        "tesekkurler", "teşekkürler", "sag ol", "sağ ol", "ok", "okay",
        "help", "who are you", "what can you do", "ne ede bilirsen",
        "neler yapabilirsin", "how are you", "necesen", "necəsən",
    }
    if text in simple_exact:
        return True
    return bool(re.match(r"^(hi|hello|hey|salam|selam)\b[!?. ]*$", text))


def run_chat_request(
    question,
    file_path="outputs/cleaned_data.csv",
    model_name=None,
    trace_callback=None,
    provider_mode=PROVIDER_LOCAL,
    api_key=None,
    custom_provider=None,
    conversation_history=None,
    images=None,
    on_step=None,
):
    trace = []
    source_path = str(file_path or "outputs/cleaned_data.csv").replace("\\", "/")
    chat_state = _new_state()
    chat_state["active_data_path"] = source_path
    provider_mode = normalize_provider_mode(provider_mode)

    def _notify_step(event, **details):
        if callable(on_step):
            on_step({"event": event, **details})

    def _record(entry):
        trace.append(entry)
        if callable(trace_callback):
            trace_callback(entry)
        return entry

    try:
        attachments = images or []
        image_bytes = []
        image_parts = []
        for image in attachments:
            raw = image.get("bytes", b"") if isinstance(image, dict) else image
            if hasattr(raw, "getvalue"):
                raw = raw.getvalue()
            if not isinstance(raw, bytes) or not raw:
                raise ValueError("Image attachment is empty or invalid.")
            if len(raw) > 12 * 1024 * 1024:
                raise ValueError("Image must be <= 12 MB.")
            image_bytes.append(raw)
            mime_type = image.get("mime") if isinstance(image, dict) else None
            mime_type = str(mime_type or "")
            if not mime_type.startswith("image/"):
                mime_type = _image_mime_type(raw)
            image_parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{base64.b64encode(raw).decode('ascii')}"}
            })

        # Gemini/cloud chat path: HEADERS ONLY. No tool outputs, no rows, no stats sent to cloud.
        if provider_mode == PROVIDER_ENV_GEMINI or (provider_mode == PROVIDER_BYOK and str(custom_provider or '').lower().startswith('google gemini')):
            if image_bytes:
                raise ValueError("Image upload is not supported in Gemini headers-only chat mode. Use text and column names only.")
            _notify_step("planning", step_number=1, total_steps=2)
            gem = _run_gemini_headers_only_chat(question, source_path, provider_mode, model_name, api_key, custom_provider, conversation_history)
            answer = gem["answer"]
            python_code = gem.get("python_code") or ""
            payload = None
            if python_code:
                _notify_step("tool_start", name="run_python_analysis", step_number=2)
                result = _invoke("run_python_analysis", {"python_code": python_code, "file_path": source_path, "persist_dataframe": False}, source_path, chat_state)
                try:
                    payload = json.loads(result)
                except Exception:
                    payload = {"status": "error", "error": "Local execution returned non-JSON result."}
                _record({"step_number": len(trace) + 1, "type": "tool_call", "name": "run_python_analysis", "arguments": {"python_code": python_code, "file_path": source_path, "persist_dataframe": False}, "result": result, "result_preview": _preview(result)})
                _notify_step("tool_finish", name="run_python_analysis", success=(isinstance(payload, dict) and payload.get("status") == "success"))
                if isinstance(payload, dict) and payload.get("status") == "success":
                    local_bits = []
                    if answer:
                        local_bits.append(answer)
                    if payload.get("result_summary") is not None:
                        local_bits.append("Local result (computed on your machine): " + json.dumps(payload.get("result_summary"), ensure_ascii=False))
                    elif payload.get("rows"):
                        local_bits.append("Local result (computed on your machine): " + json.dumps((payload.get("rows") or [])[:10], ensure_ascii=False))
                    if payload.get("stdout"):
                        local_bits.append("Local output:\n" + str(payload.get("stdout"))[:1200])
                    answer = "\n\n".join([b for b in local_bits if b]).strip() or _chat_fallback(question, payload)
                else:
                    err = (payload or {}).get("error") if isinstance(payload, dict) else "Local execution failed."
                    answer = (answer + "\n\nLocal execution failed: " + str(err)).strip()
            _record({"step_number": len(trace) + 1, "type": "final_answer", "name": "assistant", "arguments": {}, "result": answer, "result_preview": _preview(answer)})
            _notify_step("complete", name="assistant")
            meta = dict(gem.get("meta") or {})
            meta["executed_python_locally"] = bool(python_code)
            return answer, payload, trace, meta

        if image_bytes and provider_mode == PROVIDER_LOCAL:
            if not _is_ollama_vision_model(model_name):
                answer = (
                    "Bu Ollama modeli şəkil təhlilini dəstəkləmir. Zəhmət olmasa Gemini API "
                    "və ya vision dəstəkləyən Ollama modelinə (məsələn, llava, gemma3 və ya qwen2.5vl) keçin."
                )
                _record({
                    "step_number": 1,
                    "type": "final_answer",
                    "name": "assistant",
                    "arguments": {},
                    "result_preview": _preview(answer),
                })
                _notify_step("failed", name="image_analysis")
                return answer, None, trace
            _notify_step("planning", step_number=1, total_steps=1)
            answer = _ollama_image_chat(question, image_bytes, model_name)
            _record({
                "step_number": 1,
                "type": "final_answer",
                "name": "assistant",
                "arguments": {},
                "result_preview": _preview(answer),
            })
            _notify_step("complete", name="image_analysis")
            return answer, None, trace

        if provider_mode == PROVIDER_LOCAL and not image_bytes and _is_simple_conversational_message(question):
            provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
            client = OpenAI(
                base_url=provider["base_url"],
                api_key=provider["api_key"],
                timeout=25.0,
                max_retries=0,
            )
            _notify_step("planning", step_number=1, total_steps=1)
            compact_history = _conversation_memory_block(conversation_history, max_turns=4)[:600]
            messages = [
                {
                    "role": "system",
                    "content": "You are RowVault, a local offline data assistant. Reply briefly and helpfully in the user's language.",
                },
                {
                    "role": "user",
                    "content": f"{compact_history}{question}".strip(),
                },
            ]
            response = client.chat.completions.create(
                model=provider["model"],
                messages=messages,
                temperature=0.2,
            )
            answer = (response.choices[0].message.content or "").strip() or "Hello! How can I help with your dataset?"
            _record({"step_number": 1, "type": "final_answer", "name": "assistant", "arguments": {}, "result": answer, "result_preview": _preview(answer)})
            _notify_step("complete", name="assistant")
            meta = {
                "provider_used": "ollama",
                "model_used": provider["model"],
                "context_mode": "local_ollama",
                "privacy_guard_passed": True,
                "raw_rows_sent": 0,
                "sent_fields": ["local_runtime"],
                "column_names_sent": [],
            }
            return answer, None, trace, meta

        skill_texts = []
        if provider_mode != PROVIDER_LOCAL:
            for skill_name in ("adhoc-qa", "dynamic-analysis"):
                skill_details = {"name": "load_skill", "skill_name": skill_name}
                _notify_step("planned", **skill_details)
                _notify_step("tool_start", **skill_details)
                skill_text = TOOL_FUNCTIONS["load_skill"](skill_name)
                _notify_step(
                    "tool_finish",
                    success=_status(skill_text) != "error",
                    **skill_details,
                )
                if _status(skill_text) == "error":
                    raise ValueError(skill_text)
                skill_texts.append(f"## {skill_name}\n{skill_text}")
                _record({
                    "step_number": len(trace) + 1,
                    "type": "skill_loaded",
                    "name": skill_name,
                    "arguments": {},
                    "result_preview": _preview(skill_text),
                })

        provider = _provider_config(provider_mode, model_name, api_key, custom_provider)
        client = OpenAI(
            base_url=provider["base_url"],
            api_key=provider["api_key"],
            timeout=180.0 if provider_mode == PROVIDER_LOCAL else 60.0,
            max_retries=1,
        )
        pending_models = list(dict.fromkeys([provider["model"]] + list(provider.get("fallback_models") or [])))

        def _call(request):
            while True:
                try:
                    return client.chat.completions.create(**request)
                except Exception as exc:
                    if _is_model_fallback_error(exc) and len(pending_models) > 1:
                        pending_models.pop(0)
                        provider["model"] = pending_models[0]
                        request["model"] = provider["model"]
                        continue
                    raise

        if provider_mode == PROVIDER_LOCAL:
            memory_block = _conversation_memory_block(conversation_history, max_turns=4)[:600]
            workbook_block = _workbook_context_block(source_path, schema_only=True)[:1200]
            system_content = (
                "You are RowVault, a local data analysis assistant. "
                "Use `query_dataframe` or `run_python_analysis` to inspect or compute from the dataset. "
                "Never invent numbers or column names; verify from tool output and answer concisely."
            )
            user_content = (
                f"{memory_block}{workbook_block}Question: {question}\n"
                f"Dataset: {source_path}"
            )
        else:
            memory_block = _conversation_memory_block(conversation_history)
            system_content = CHAT_AGENT_SYSTEM_PROMPT + "\n\nYÜKLƏNMİŞ SKILL TƏLİMATLARI:\n" + "\n\n".join(skill_texts)[:20000]
            user_content = (
                f"{memory_block}{_workbook_context_block(source_path)}İstifadəçi sualı: {question}\n"
                f"Dataset yolu: {source_path}\n"
                "Mövcud sütun adlarını alət nəticəsindən yoxla."
            )
        if image_parts:
            user_content = [{"type": "text", "text": user_content}, *image_parts]
        messages = [
            {
                "role": "system",
                "content": system_content,
            },
            {
                "role": "user",
                "content": user_content,
            },
        ]
        tool_request = {
            "model": provider["model"],
            "messages": messages,
            "temperature": 0.0,
            "tools": CHAT_AGENT_TOOL_SCHEMAS,
            "tool_choice": "auto",
        }
        allowed = {"query_dataframe", "run_python_analysis", "save_to_obsidian"}
        tool_payload = None

        for tool_round in range(3):
            _notify_step("planning", step_number=tool_round + 1, total_steps=3)
            response = _call(tool_request)
            assistant_message = response.choices[0].message
            calls = assistant_message.tool_calls or []
            if not calls:
                raw_txt = (assistant_message.content or "").strip()
                recovered_name = None
                recovered_args = None
                if raw_txt.startswith("{") and '"name"' in raw_txt and '"arguments"' in raw_txt:
                    try:
                        maybe = json.loads(raw_txt)
                        recovered_name = maybe.get('name')
                        recovered_args = maybe.get('arguments') or {}
                    except Exception:
                        recovered_name = None
                if not recovered_name:
                    import re as _re
                    m = _re.search(r"```python\s*(.*?)```", raw_txt, _re.S | _re.I)
                    if m:
                        code = m.group(1).strip()
                        if code and ('result_df' in code or 'result_fig' in code or 'df' in code):
                            recovered_name = 'run_python_analysis'
                            recovered_args = {'python_code': code, 'persist_dataframe': False}
                if isinstance(recovered_name, str) and recovered_name in TOOL_FUNCTIONS and isinstance(recovered_args, dict):
                    class _Fn:
                        name = recovered_name
                        arguments = json.dumps(recovered_args, ensure_ascii=False)
                    class _Call:
                        function = _Fn()
                        id = f"recovered_{tool_round}"
                        extra_content = None
                    calls = [_Call()]
                    _record({"step_number": len(trace) + 1, "type": "tool_call_recovered_from_content", "name": recovered_name, "arguments": recovered_args, "result_preview": "recovered from assistant content"})
                if not calls and tool_round == 0:
                    messages.append({"role": "assistant", "content": assistant_message.content or ""})
                    messages.append({"role": "user", "content": "Return a tool call (query_dataframe or run_python_analysis), not JSON text."})
                    continue
                if not calls:
                    break

            serialized_calls = []
            for call in calls:
                serialized_call = {
                    "id": getattr(call, "id", f"call_{tool_round}"),
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments or "{}",
                    },
                }
                extra_content = _tool_call_extra_content(call)
                if extra_content:
                    serialized_call["extra_content"] = extra_content
                serialized_calls.append(serialized_call)
            messages.append({
                "role": "assistant",
                "content": assistant_message.content or "",
                "tool_calls": serialized_calls,
            })

            executed = False
            for call in calls:
                tool_name = call.function.name
                arguments = _normalize_arguments(_decode_arguments(call.function.arguments), tool_name)
                step_details = {
                    "name": tool_name,
                    "mode": arguments.get("mode"),
                    "step_number": tool_round + 1,
                }
                _notify_step("planned", **step_details)
                _notify_step("tool_start", **step_details)
                if tool_name == "save_to_obsidian":
                    if not str(arguments.get("title", "")).strip() or not str(arguments.get("content", "")).strip():
                        result = _json_error(
                            "save_to_obsidian requires a non-empty title and Markdown content.",
                            tool_name,
                        )
                    else:
                        result = _pending_obsidian_result(arguments)
                        executed = True
                        tool_payload = json.loads(result)
                elif tool_name not in allowed:
                    result = _json_error(f"Bu rejimdə icazəli alətlər: {', '.join(sorted(allowed))}.", tool_name)
                elif "__parse_error__" in arguments:
                    result = _json_error(
                        f"Alət arqumentləri etibarlı JSON deyil: {arguments['__parse_error__']}",
                        tool_name,
                    )
                elif executed:
                    result = _json_error("Hər addımda yalnız bir alət icra olunur.", tool_name)
                else:
                    arguments.setdefault("file_path", source_path)
                    result = _invoke(tool_name, arguments, source_path, chat_state)
                    executed = True
                    try:
                        tool_payload = json.loads(result)
                    except (TypeError, ValueError):
                        tool_payload = None
                    _remember_dataframe_state(chat_state, tool_name, arguments, tool_payload)
                _notify_step(
                    "tool_finish",
                    success=_succeeded(tool_name, result),
                    **step_details,
                )
                _record({
                    "step_number": len(trace) + 1,
                    "type": "tool_call",
                    "name": tool_name,
                    "arguments": arguments,
                    "result": result,
                    "result_preview": _preview(result),
                })
                tool_content = result
                try:
                    if provider.get("engine") == "cloud":
                        parsed_tool = json.loads(result) if isinstance(result, str) else result
                        if isinstance(parsed_tool, dict) and parsed_tool.get("status") == "error":
                            err = parsed_tool.get("error") or {}
                            red = sanitize_error_for_llm(Exception(err.get("message") or "Tool error"), "")
                            parsed_tool = {"status":"error","error":{"type": err.get("exception_type") or err.get("type") or "Error","message": red, "redacted": True}, "columns": parsed_tool.get("columns") or parsed_tool.get("available_columns")}
                            tool_content = json.dumps(parsed_tool, ensure_ascii=False)
                        elif isinstance(parsed_tool, dict):
                            # keep payload but avoid leaking raw rows in errors/messages; payloads are aggregated outputs
                            tool_content = json.dumps(parsed_tool, ensure_ascii=False)
                except Exception:
                    if provider.get("engine") == "cloud":
                        tool_content = sanitize_error_for_llm(Exception(str(result)[:500]), "")
                messages.append({"role": "tool", "tool_call_id": getattr(call, "id", f"call_{tool_round}"), "content": tool_content})

            if not executed:
                break
            payload_status = tool_payload.get("status") if isinstance(tool_payload, dict) else None
            if payload_status == "success":
                if tool_name == "run_python_analysis" and tool_payload.get("persisted_dataframe"):
                    if tool_round < 2:
                        messages.append({
                            "role": "user",
                            "content": (
                                "Dataframe state yeniləndi. Növbəti addımı yalnız "
                                f"`{tool_payload.get('persisted_dataframe')}` üzərində icra et; "
                                "lazım deyilsə yekun cavabı yaz."
                            ),
                        })
                        continue
                    break
                break
            messages.append({
                "role": "user",
                "content": (
                    "Alət xətası verdi. `error`, `traceback`, `available_columns` və "
                    "`Nearest matches` məlumatını oxu, arqumentləri düzəlt və ən çox 3 cəhd et."
                ),
            })

        final_response = _call({
            "model": provider["model"],
            "messages": messages,
            "temperature": 0.0,
        })
        answer = (final_response.choices[0].message.content or "").strip()
        def _looks_like_tool_call_text(text: str) -> bool:
            t = (text or "").strip()
            return bool(t.startswith("{") and '"name"' in t and '"arguments"' in t)
        if _looks_like_tool_call_text(answer):
            try:
                maybe = json.loads(answer)
                tname = maybe.get('name'); targs = maybe.get('arguments') or {}
                if isinstance(tname, str) and tname in TOOL_FUNCTIONS and isinstance(targs, dict):
                    targs = _normalize_arguments(targs, tname)
                    result = _invoke(tname, targs, source_path, chat_state)
                    parsed = result
                    if isinstance(result, str):
                        try: parsed = json.loads(result)
                        except Exception: parsed = {"status":"success","text":result}
                    tool_payload = parsed if isinstance(parsed, dict) else {"status":"success","result":parsed}
                    _remember_dataframe_state(chat_state, tname, targs, tool_payload if isinstance(tool_payload, dict) else {})
                    _record({"step_number": len(trace)+1, "type":"tool_call_recovered", "name":tname, "arguments":targs, "result":tool_payload, "result_preview":_preview(tool_payload)})
                    answer = _chat_fallback(question, tool_payload)
                else:
                    answer = _chat_fallback(question, tool_payload)
            except Exception:
                traceback.print_exc()
                answer = _chat_fallback(question, tool_payload)
        if not answer:
            answer = _chat_fallback(question, tool_payload)
        _record({
            "step_number": len(trace) + 1,
            "type": "final_answer",
            "name": "assistant",
            "arguments": {},
            "result": answer,
            "result_preview": _preview(answer),
        })
        _notify_step("complete", name="assistant")
        meta = {
            "provider_used": "ollama" if provider.get("engine") == "local" else "gemini",
            "model_used": provider.get("model"),
            "context_mode": "local_ollama" if provider.get("engine") == "local" else "headers_only",
            "consent_given": False,
            "preview_id": None,
            "privacy_guard_passed": True,
            "raw_rows_sent": 0,
            "sent_fields": ["local_runtime_only"],
            "column_names_sent": [],
            "approved_summary_sent": None,
            "filtered_out_items": [],
            "kept_local_items": ["original_uploaded_file","raw_rows","cell_values","excel_metadata_sheets","full_computed_tables","audit_log_csv","python_execution_stdout"],
            "payload_bytes": 0,
            "exact_outbound_payload": None,
            "tool_outputs_sent_to_cloud": False,
        }
        return answer, tool_payload, trace, meta
    except Exception as exc:
        traceback.print_exc()
        error = _redact_secret(exc, api_key)
        if attachments and provider_mode == PROVIDER_BYOK and custom_provider == "OpenRouter":
            message = (
                "Image processing failed for this OpenRouter model. Use Gemini API or a vision-capable Ollama model.\n\n"
                f"`{type(exc).__name__}: {error}`"
            )
        else:
            message = f"## Chat error\n\n`{type(exc).__name__}: {error}`"
        _record({
            "step_number": len(trace) + 1,
            "type": "final_answer",
            "name": "error",
            "arguments": {},
            "result": message,
            "traceback": traceback.format_exc(),
            "result_preview": _preview(message),
        })
        _notify_step("failed", name="error")
        meta = {"provider_used": "local" if str(provider_mode).lower().startswith("local") else "cloud", "model_used": model_name, "context_mode": "local" if str(provider_mode).lower().startswith("local") else "headers_only", "sent_fields": [], "column_names_sent": [], "rows_sent": 0, "error": True}
        return message, None, trace, meta
