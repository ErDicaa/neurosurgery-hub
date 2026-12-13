"""Adult-only filtering, subspecialty classification, relevance scoring, and Clinical Takeaway generation."""

import re
from datetime import date

import httpx

from app.config import get_settings
from app.services.constants import (
    JOURNAL_TIER_SCORES,
    PEDIATRIC_EXCLUSION_TERMS,
    SUBSPECIALTY_KEYWORDS,
)


def is_pediatric_article(title: str, journal: str, abstract: str = "") -> bool:
    """Return True if the article is primarily pediatric neurosurgery."""
    title_journal = f"{title} {journal}".lower()
    for term in PEDIATRIC_EXCLUSION_TERMS:
        if term in title_journal:
            return True
    # Also exclude if abstract explicitly states pediatric cohort without adult focus
    abs_low = abstract.lower()
    if ("pediatric patients" in abs_low or "children aged" in abs_low) and "adult" not in abs_low:
        return True
    return False


def classify_subspecialty(title: str, abstract: str = "", journal: str = "") -> str:
    """Classify an adult neurosurgery article into one of the 8 subspecialties."""
    text = f"{title} {title} {journal} {abstract}".lower()
    scores: dict[str, int] = {}
    for sub, keywords in SUBSPECIALTY_KEYWORDS.items():
        score = 0
        for kw in keywords:
            if kw in text:
                # Extra weight if matched in title
                weight = 3 if kw in title.lower() else 1
                score += weight
        if score > 0:
            scores[sub] = score

    if not scores:
        if "spine" in journal.lower():
            return "Spine"
        if "neuro-oncology" in journal.lower():
            return "Neuro-Oncology"
        if "neurointerventional" in journal.lower():
            return "Cerebrovascular & Endovascular"
        if "stereotactic" in journal.lower():
            return "Functional & Stereotactic"
        return "General Adult Neurosurgery"

    return max(scores, key=lambda k: scores[k])


def detect_study_type(title: str, abstract: str = "", pub_types: list[str] | None = None) -> str:
    """Detect clinical evidence tier / study design."""
    pt_text = " ".join(pub_types or []).lower()
    text = f"{title} {abstract}".lower()

    if "randomized controlled trial" in pt_text or "randomized" in title.lower() or "randomised" in title.lower() or "phase iii" in text or "phase 3" in text:
        return "RCT"
    if "practice guideline" in pt_text or "guideline" in title.lower() or "consensus statement" in title.lower():
        return "Clinical Guideline"
    if "meta-analysis" in pt_text or "meta-analysis" in title.lower() or "systematic review" in pt_text or "systematic review" in title.lower():
        return "Meta-Analysis / Review"
    if "multicenter" in text or "multi-center" in text or "prospective cohort" in text or "registry" in text:
        return "Multicenter / Prospective"
    if "technical note" in title.lower() or "operative video" in title.lower() or "how i do it" in title.lower() or "surgical technique" in title.lower():
        return "Operative / Technical"
    if "case report" in pt_text or "case report" in title.lower():
        return "Case Report"
    return "Original Study"


def get_journal_tier(journal: str) -> tuple[str, float]:
    j_low = journal.strip().lower()
    if j_low in JOURNAL_TIER_SCORES:
        return JOURNAL_TIER_SCORES[j_low]
    for key, val in JOURNAL_TIER_SCORES.items():
        if key in j_low:
            return val
    return ("Peer-Reviewed", 18.0)


def compute_relevance_score(
    journal: str,
    study_type: str,
    abstract: str,
    published_date: date,
    reference_date: date,
    is_open_access: bool = False,
    citation_count: int = 0,
) -> tuple[str, float]:
    """Compute transparent Neurosurgery Relevance Score (0-100)."""
    tier_label, journal_pts = get_journal_tier(journal)

    study_pts_map = {
        "RCT": 30.0,
        "Clinical Guideline": 29.0,
        "Meta-Analysis / Review": 24.0,
        "Multicenter / Prospective": 22.0,
        "Operative / Technical": 18.0,
        "Clinical Trial": 24.0,
        "Original Study": 16.0,
        "Case Report": 8.0,
    }
    study_pts = study_pts_map.get(study_type, 15.0)

    # Recency bonus (up to 18 pts)
    age_days = max(0, (reference_date - published_date).days)
    if age_days <= 1:
        recency_pts = 18.0
    elif age_days <= 3:
        recency_pts = 15.0
    elif age_days <= 7:
        recency_pts = 12.0
    elif age_days <= 14:
        recency_pts = 9.0
    else:
        recency_pts = 6.0

    # Abstract richness & OA & early citations (up to 16 pts)
    richness_pts = 8.0 if len(abstract) > 350 else (4.0 if len(abstract) > 80 else 0.0)
    oa_pts = 3.0 if is_open_access else 0.0
    cit_pts = min(5.0, citation_count * 0.5)

    total = min(99.0, round(journal_pts + study_pts + recency_pts + richness_pts + oa_pts + cit_pts, 1))
    return tier_label, total


def build_deterministic_takeaway(title: str, abstract: str) -> str:
    """Extract a concise clinical takeaway directly from structured or unstructured abstract text."""
    if not abstract or len(abstract.strip()) < 40:
        return f"Published clinical article: {title}."

    cleaned = re.sub(r"\s+", " ", abstract).strip()

    # Try to capture CONCLUSIONS / RESULTS sections from structured abstracts
    conc_match = re.search(
        r"(?:CONCLUSIONS?|INTERPRETATION|CLINICAL IMPLICATIONS?)\s*:\s*(.+?)(?=(?:\b[A-Z]{3,}\s*:)|$)",
        cleaned,
        flags=re.IGNORECASE,
    )
    res_match = re.search(
        r"(?:RESULTS?|FINDINGS?)\s*:\s*(.+?)(?=(?:CONCLUSIONS?|INTERPRETATION|DISCUSSION|TRIAL REGISTRATION)\s*:|$)",
        cleaned,
        flags=re.IGNORECASE,
    )

    parts: list[str] = []
    if res_match:
        res_sent = _first_sentence(res_match.group(1).strip(), max_len=210)
        if res_sent:
            parts.append(f"Key finding: {res_sent}")
    if conc_match:
        conc_sent = _first_sentence(conc_match.group(1).strip(), max_len=230)
        if conc_sent:
            parts.append(f"Clinical implication: {conc_sent}")

    if parts:
        return " ".join(parts)

    # Fallback: last 1-2 meaningful sentences of unstructured abstract
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if len(s.strip()) > 30]
    if not sentences:
        return cleaned[:260] + ("..." if len(cleaned) > 260 else "")
    if len(sentences) >= 2:
        summary = f"{sentences[-2]} {sentences[-1]}"
    else:
        summary = sentences[-1]
    return summary[:320] + ("..." if len(summary) > 320 else "")


def _first_sentence(text: str, max_len: int = 220) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if not sentences:
        return ""
    s = sentences[0]
    if len(s) > max_len:
        s = s[: max_len - 3].rsplit(" ", 1)[0] + "..."
    return s


async def maybe_generate_ai_takeaway(title: str, abstract: str) -> tuple[str, str]:
    """Use Gemini API if GEMINI_API_KEY is configured, otherwise return deterministic takeaway."""
    settings = get_settings()
    fallback = build_deterministic_takeaway(title, abstract)
    if not settings.gemini_api_key or not abstract or len(abstract) < 100:
        return fallback, "structured"

    prompt = (
        "You are an adult neurosurgery attending summarizing a newly published paper for a morning briefing. "
        "Provide a crisp, strictly factual 2-sentence Clinical Takeaway (no hype, no em-dashes, preserve key numbers/outcomes).\n\n"
        f"Title: {title}\nAbstract: {abstract[:2200]}"
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={settings.gemini_api_key}"
    )
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                url,
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": 140},
                },
            )
            if resp.status_code == 200:
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
                if text:
                    return text, "gemini-ai"
    except Exception:
        pass

    return fallback, "structured"
