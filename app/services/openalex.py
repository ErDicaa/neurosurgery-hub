"""OpenAlex API client for Landmark Archive historical search and citation metadata."""

from datetime import date
from typing import Any

import httpx

from app.config import get_settings

OPENALEX_WORKS_URL = "https://api.openalex.org/works"


def reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Reconstruct plain abstract text from OpenAlex abstract_inverted_index."""
    if not inverted_index:
        return ""
    pos_map: dict[int, str] = {}
    for word, positions in inverted_index.items():
        for pos in positions:
            pos_map[pos] = word
    if not pos_map:
        return ""
    return " ".join(pos_map[i] for i in sorted(pos_map.keys()))


async def search_openalex_landmarks(
    topic: str,
    per_page: int = 25,
    from_year: int | None = None,
    to_year: int | None = None,
) -> list[dict[str, Any]]:
    """Query OpenAlex for high-impact historical & modern papers on a neurosurgery topic."""
    settings = get_settings()
    clean_topic = topic.strip()
    if not clean_topic:
        return []

    # Bias query toward neurosurgery / clinical neurology domain if generic
    nsgy_hint_words = (
        "neurosurg", "glioblastoma", "glioma", "meningioma", "aneurysm", "subarachnoid",
        "craniotomy", "craniectomy", "subdural", "hydrocephalus", "schwannoma",
        "pituitary", "myelopathy", "spine", "spinal", "lumbar", "cervical",
        "deep brain stimulation", "trigeminal", "chiari", "avm", "arteriovenous",
        "brachial plexus", "carpal tunnel", "skull base", "tbi", "traumatic brain",
    )
    search_query = clean_topic
    if not any(w in clean_topic.lower() for w in nsgy_hint_words):
        search_query = f"{clean_topic} neurosurgery"

    filters = ["type:article", "is_retracted:false"]
    if from_year:
        filters.append(f"publication_year:>={from_year}")
    if to_year:
        filters.append(f"publication_year:<={to_year}")

    params: dict[str, Any] = {
        "search": search_query,
        "filter": ",".join(filters),
        "sort": "cited_by_count:desc",
        "per-page": str(per_page),
        "mailto": settings.ncbi_email,
    }

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(OPENALEX_WORKS_URL, params=params)
        resp.raise_for_status()
        works = resp.json().get("results", [])

    current_year = date.today().year
    parsed: list[dict[str, Any]] = []
    for w in works:
        title = (w.get("display_name") or "").strip()
        if not title:
            continue

        year = int(w.get("publication_year") or current_year)
        citations = int(w.get("cited_by_count") or 0)
        age = max(1, current_year - year + 1)
        cites_per_year = round(citations / age, 1)

        # Primary journal source
        loc = w.get("primary_location") or {}
        source = loc.get("source") or {}
        journal = (source.get("display_name") or "").strip()

        # Authors
        authorships = w.get("authorships") or []
        author_names = [
            (a.get("author") or {}).get("display_name", "")
            for a in authorships
            if (a.get("author") or {}).get("display_name")
        ]
        if len(author_names) > 6:
            authors = ", ".join(author_names[:6]) + ", et al."
        else:
            authors = ", ".join(author_names)

        # Identifiers
        ids = w.get("ids") or {}
        doi_raw = ids.get("doi") or w.get("doi") or ""
        doi = doi_raw.replace("https://doi.org/", "").strip() if doi_raw else None
        pmid_raw = ids.get("pmid") or ""
        pmid = pmid_raw.rstrip("/").split("/")[-1] if pmid_raw else None

        oa = w.get("open_access") or {}
        oa_url = oa.get("oa_url")
        is_oa = bool(oa.get("is_oa"))

        abstract = reconstruct_abstract(w.get("abstract_inverted_index"))

        parsed.append(
            {
                "id": w.get("id", ""),
                "openalex_id": w.get("id", ""),
                "pmid": pmid,
                "doi": doi,
                "title": title,
                "authors": authors,
                "journal": journal or "Peer-Reviewed Journal",
                "year": year,
                "citations": citations,
                "citations_per_year": cites_per_year,
                "abstract": abstract,
                "is_open_access": is_oa,
                "oa_url": oa_url,
                "pubmed_url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None,
                "doi_url": f"https://doi.org/{doi}" if doi else None,
                "source_name": "OpenAlex",
            }
        )

    return parsed
