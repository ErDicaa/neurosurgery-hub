"""Focused AI Clinical Summary service for Neurosurgery Hub.

Clearly answers:
1. What the study is about (population, intervention/topic, design)
2. Main conclusions (highlighted bottom-line clinical findings)
3. Key quantitative results (exact numbers/outcomes from the abstract)
"""

import asyncio
import hashlib
import json
import re
from typing import Any

import httpx

from app.config import get_settings

_SUMMARY_CACHE: dict[tuple[str, str], dict[str, Any]] = {}


def _cache_key(title: str, abstract: str, lang: str) -> tuple[str, str]:
    h = hashlib.sha256(f"v4||{title}||{abstract}".encode("utf-8")).hexdigest()[:24]
    return (h, lang)


async def generate_article_ai_summary(
    title: str,
    abstract: str,
    journal: str = "",
    study_type: str = "",
    subspecialty: str = "",
    authors: str = "",
    year_or_date: str = "",
    lang: str = "en",
) -> dict[str, Any]:
    """Return a crisp, conclusion-first summary for the AI popup modal."""
    lang = "it" if lang.lower().startswith("it") else "en"
    key = _cache_key(title, abstract, lang)
    if key in _SUMMARY_CACHE:
        return _SUMMARY_CACHE[key]

    settings = get_settings()
    if settings.gemini_api_key:
        ai_result = await _call_gemini_structured(
            api_key=settings.gemini_api_key,
            title=title,
            abstract=abstract,
            journal=journal,
            study_type=study_type,
            subspecialty=subspecialty,
            year_or_date=year_or_date,
            lang=lang,
        )
        if ai_result:
            _SUMMARY_CACHE[key] = ai_result
            return ai_result

    structured = await _build_focused_summary(
        title=title,
        abstract=abstract,
        journal=journal,
        study_type=study_type,
        subspecialty=subspecialty,
        year_or_date=year_or_date,
        lang=lang,
    )
    _SUMMARY_CACHE[key] = structured
    return structured


async def _call_gemini_structured(
    api_key: str,
    title: str,
    abstract: str,
    journal: str,
    study_type: str,
    subspecialty: str,
    year_or_date: str,
    lang: str,
) -> dict[str, Any] | None:
    language_name = "Italian" if lang == "it" else "English"
    prompt = f"""You are a senior adult neurosurgeon summarizing a paper for a colleague in 15 seconds.
Respond ONLY with valid JSON in {language_name} with these exact 3 keys:
- "what_it_is_about": 2 clear, direct sentences explaining what the study investigates (patient population, condition, surgical/clinical intervention or comparison, and study design).
- "main_conclusions": 2-3 crisp, concrete sentences stating the exact conclusions and clinical bottom line of the study. Be specific, never vague.
- "key_results": array of 2 to 3 short bullet strings with the most important quantitative outcomes (sample size, survival, resection rate, complication rate, p-values, HR/OR) directly from the abstract.

Article:
Title: {title}
Journal: {journal} ({year_or_date}) | Subspecialty: {subspecialty} | Type: {study_type}
Abstract: {abstract[:3800] if abstract else "No abstract available; describe clearly what the title indicates without inventing numbers."}
"""
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    try:
        async with httpx.AsyncClient(timeout=18.0) as client:
            resp = await client.post(
                url,
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.15,
                        "responseMimeType": "application/json",
                    },
                },
            )
            if resp.status_code != 200:
                return None
            raw_text = (
                resp.json()
                .get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )
            parsed = json.loads(raw_text)
            return {
                "engine": "Gemini AI",
                "is_live_llm": True,
                "lang": lang,
                "what_it_is_about": str(parsed.get("what_it_is_about", "")).strip(),
                "main_conclusions": str(parsed.get("main_conclusions", "")).strip(),
                "key_results": [str(x).strip() for x in parsed.get("key_results", []) if str(x).strip()][:4],
                "metrics_detected": _extract_quantitative_chips(abstract),
            }
    except Exception:
        return None


async def _build_focused_summary(
    title: str,
    abstract: str,
    journal: str,
    study_type: str,
    subspecialty: str,
    year_or_date: str,
    lang: str,
) -> dict[str, Any]:
    """Extract 'What the study is about', 'Main Conclusions', and 'Key Results' directly from the abstract."""
    cleaned = re.sub(r"\s+", " ", (abstract or "")).strip()
    metrics = _extract_quantitative_chips(cleaned)

    if not cleaned or len(cleaned) < 40:
        if lang == "it":
            return {
                "engine": "Smart Summary",
                "is_live_llm": False,
                "lang": lang,
                "what_it_is_about": f"Questo articolo ({study_type or 'studio clinico'}, {journal or 'rivista peer-reviewed'} {year_or_date}) riguarda: {title}.",
                "main_conclusions": "L'abstract completo non è disponibile nei metadati PubMed/OpenAlex per questo record. Apri il link diretto PubMed o DOI in basso per leggere le conclusioni complete.",
                "key_results": [],
                "metrics_detected": [],
            }
        return {
            "engine": "Smart Summary",
            "is_live_llm": False,
            "lang": lang,
            "what_it_is_about": f"This {study_type or 'clinical study'} published in {journal or 'peer-reviewed literature'} ({year_or_date}) addresses: {title}.",
            "main_conclusions": "The full abstract text is not exposed in public metadata for this record. Use the PubMed or DOI link below to read the authors' full conclusions.",
            "key_results": [],
            "metrics_detected": [],
        }

    sections = _split_structured_abstract(cleaned)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if len(s.strip()) > 22]

    # 1. WHAT THE STUDY IS ABOUT (Objective + Methods context)
    about_parts: list[str] = []
    if sections.get("objective"):
        about_parts.append(_take_sentences(sections["objective"], 2, 260))
    elif sentences:
        about_parts.append(_trim(sentences[0], 240))

    if sections.get("methods"):
        m_sent = _take_sentences(sections["methods"], 1, 210)
        if m_sent and m_sent not in about_parts:
            about_parts.append(m_sent)
    elif len(sentences) >= 3 and not sections.get("objective"):
        # Often sentence 2 describes cohort/methods
        about_parts.append(_trim(sentences[1], 210))

    what_about = " ".join(p for p in about_parts if p).strip()

    # 2. MAIN CONCLUSIONS (the core focus!)
    conclusions = ""
    if sections.get("conclusion"):
        conclusions = _take_sentences(sections["conclusion"], 3, 460)
    else:
        # Look for explicit concluding sentences anywhere in the second half of the abstract
        half = max(1, len(sentences) // 2)
        tail = sentences[half:]
        conclusive_cues = (
            "conclud", "conclusion", "demonstrate", "showed that", "shows that",
            "suggest", "indicate", "associated with", "significantly", "effective",
            "safe", "superior", "inferior", "improves", "improved", "reduces",
            "reduced", "should be", "supports", "highlights", "findings",
        )
        matched_tail = [s for s in tail if any(c in s.lower() for c in conclusive_cues)]
        if matched_tail:
            conclusions = _trim(" ".join(matched_tail[-2:]), 460)
        elif len(sentences) >= 2:
            conclusions = _trim(" ".join(sentences[-2:]), 460)
        else:
            conclusions = _trim(sentences[-1], 360)

    # 3. KEY QUANTITATIVE RESULTS
    key_results: list[str] = []
    seen_res: set[str] = set()
    if sections.get("results"):
        res_sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", sections["results"]) if len(s.strip()) > 20]
        for rs in res_sents[:3]:
            clean_rs = _strip_section_prefix(rs)
            if clean_rs.lower() not in seen_res:
                key_results.append(_trim(clean_rs, 230))
                seen_res.add(clean_rs.lower())
    if len(key_results) < 2:
        quant_pattern = re.compile(
            r"(\bp\s*[<=>]\s*0\.\d+|\b\d+(?:\.\d+)?%|\bn\s*=\s*\d+|\b\d+\s+patients?\b|\bHR\b|\bOR\b|\bCI\b|\bmedian\b|\bmonths?\b|\byears?\b)",
            re.IGNORECASE,
        )
        for s in sentences:
            clean_s = _strip_section_prefix(s)
            if not clean_s or clean_s.lower() in seen_res:
                continue
            if clean_s in what_about or clean_s in conclusions:
                continue
            if quant_pattern.search(clean_s):
                key_results.append(_trim(clean_s, 230))
                seen_res.add(clean_s.lower())
                if len(key_results) >= 3:
                    break

    engine_label = "Smart Summary"
    if lang == "it":
        translated = await _translate_summary_to_italian(what_about, conclusions, key_results[:3])
        if translated:
            what_about, conclusions, key_results = translated
            engine_label = "Smart Summary · IT"

    return {
        "engine": engine_label,
        "is_live_llm": False,
        "lang": lang,
        "what_it_is_about": what_about,
        "main_conclusions": conclusions,
        "key_results": key_results[:3],
        "metrics_detected": metrics,
    }


async def _translate_text_en_to_it(client: httpx.AsyncClient, text: str) -> str:
    """Translate English clinical text into Italian using Google Translate public endpoint with MyMemory fallback."""
    clean = (text or "").strip()
    if not clean:
        return ""

    # 1. Primary: Google Translate lightweight endpoint (handles long paragraphs cleanly)
    try:
        resp = await client.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": "en",
                "tl": "it",
                "dt": "t",
                "q": clean,
            },
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data and isinstance(data[0], list):
                translated = "".join(seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0])
                if translated.strip():
                    return translated.strip()
    except Exception:
        pass

    # 2. Fallback: MyMemory free translation API (chunks <= 480 chars)
    try:
        resp = await client.get(
            "https://api.mymemory.translated.net/get",
            params={"q": clean[:480], "langpair": "en|it"},
        )
        if resp.status_code == 200:
            tr = (resp.json().get("responseData") or {}).get("translatedText", "").strip()
            if tr:
                return tr
    except Exception:
        pass

    return clean


async def _translate_summary_to_italian(
    what_about: str,
    conclusions: str,
    key_results: list[str],
) -> tuple[str, str, list[str]] | None:
    """Translate all summary fields in parallel to Italian."""
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            tasks = [
                _translate_text_en_to_it(client, what_about),
                _translate_text_en_to_it(client, conclusions),
                *[_translate_text_en_to_it(client, r) for r in key_results],
            ]
            results = await asyncio.gather(*tasks)
            return results[0], results[1], list(results[2:])
    except Exception:
        return None


def _split_structured_abstract(text: str) -> dict[str, str]:
    labels = [
        ("objective", r"(?:BACKGROUND AND OBJECTIVE|OBJECTIVES?|PURPOSE|BACKGROUND|AIM|INTRODUCTION|IMPORTANCE)"),
        ("methods", r"(?:METHODS?|PATIENTS AND METHODS|MATERIALS AND METHODS|DESIGN, SETTING, AND PARTICIPANTS|DESIGN)"),
        ("results", r"(?:RESULTS?|FINDINGS?|MAIN OUTCOMES? AND MEASURES?)"),
        ("conclusion", r"(?:CONCLUSIONS? AND RELEVANCE|CONCLUSIONS?|INTERPRETATION|CLINICAL IMPLICATIONS?)"),
    ]
    out: dict[str, str] = {}
    all_headers = "|".join(p for _, p in labels)
    for key, pat in labels:
        m = re.search(
            rf"\b(?:{pat})\s*:\s*(.+?)(?=\b(?:{all_headers})\s*:|$)",
            text,
            flags=re.IGNORECASE,
        )
        if m:
            out[key] = m.group(1).strip()
    return out


def _extract_quantitative_chips(text: str) -> list[str]:
    if not text:
        return []
    chips: list[str] = []
    n_match = re.search(r"\b(?:n\s*=\s*|total of\s+|included\s+)(\d[\d,]*)\b", text, re.I)
    if n_match:
        chips.append(f"n = {n_match.group(1)}")
    p_match = re.search(r"\bp\s*([<=>]\s*0\.\d+)", text, re.I)
    if p_match:
        chips.append(f"p {p_match.group(1).replace(' ', '')}")
    hr_match = re.search(r"\b(HR|OR|RR)\s*[:=]?\s*(\d+\.\d+)", text)
    if hr_match:
        chips.append(f"{hr_match.group(1)} {hr_match.group(2)}")
    pct_matches = re.findall(r"\b\d+(?:\.\d+)?%", text)
    if pct_matches:
        chips.append(pct_matches[0])
    return chips[:4]


def _take_sentences(text: str, count: int, max_len: int) -> str:
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    joined = " ".join(sents[:count])
    return _trim(joined, max_len)


def _strip_section_prefix(text: str) -> str:
    return re.sub(
        r"^(?:BACKGROUND AND OBJECTIVE|OBJECTIVES?|PURPOSE|BACKGROUND|AIM|INTRODUCTION|IMPORTANCE|METHODS?|PATIENTS AND METHODS|MATERIALS AND METHODS|DESIGN|RESULTS?|FINDINGS?|CONCLUSIONS? AND RELEVANCE|CONCLUSIONS?|INTERPRETATION)\s*:\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    ).strip()


def _trim(text: str, max_len: int) -> str:
    text = text.strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 3].rsplit(" ", 1)[0] + "..."
