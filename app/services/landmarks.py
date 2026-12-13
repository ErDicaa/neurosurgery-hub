"""Hybrid Landmark Archive engine combining curated neurosurgical milestones and live OpenAlex + PubMed search."""

import math
from datetime import date
from typing import Any

from app.services.classifier import classify_subspecialty, detect_study_type, is_pediatric_article
from app.services.constants import CURATED_LANDMARK_CLASSICS
from app.services.openalex import search_openalex_landmarks
from app.services.pubmed import fetch_pubmed_by_pmids


def _era_bounds(era: str | None) -> tuple[int | None, int | None]:
    if not era or era == "all":
        return None, None
    mapping = {
        "classic": (1900, 1989),
        "1990_2005": (1990, 2005),
        "2006_2015": (2006, 2015),
        "modern": (2016, date.today().year),
    }
    return mapping.get(era, (None, None))


def _format_curated_item(c: dict[str, Any]) -> dict[str, Any]:
    current_year = date.today().year
    age = max(1, current_year - c["year"] + 1)
    cites = int(c["citations"])
    return {
        "id": c["id"],
        "pmid": c.get("pmid"),
        "doi": c.get("doi"),
        "title": c["title"],
        "authors": c["authors"],
        "journal": c["journal"],
        "year": c["year"],
        "citations": cites,
        "citations_per_year": round(cites / age, 1),
        "subspecialty": c["subspecialty"],
        "category": c["category"],
        "landmark_note": c["landmark_note"],
        "abstract": c["landmark_note"],
        "is_curated_classic": True,
        "is_open_access": False,
        "pubmed_url": f"https://pubmed.ncbi.nlm.nih.gov/{c['pmid']}/" if c.get("pmid") else None,
        "doi_url": f"https://doi.org/{c['doi']}" if c.get("doi") else None,
        "oa_url": None,
        "landmark_score": round(min(100.0, 78.0 + math.log10(max(10, cites)) * 5.2), 1),
        "source_name": "Curated Classic · PubMed",
    }


def get_curated_classics(subspecialty: str | None = None, era: str | None = None) -> list[dict[str, Any]]:
    from_y, to_y = _era_bounds(era)
    items: list[dict[str, Any]] = []
    for c in CURATED_LANDMARK_CLASSICS:
        if subspecialty and subspecialty != "All" and c["subspecialty"].lower() != subspecialty.lower():
            continue
        if from_y and c["year"] < from_y:
            continue
        if to_y and c["year"] > to_y:
            continue
        items.append(_format_curated_item(c))
    items.sort(key=lambda x: x["citations"], reverse=True)
    return items


async def search_landmark_papers(
    topic: str,
    subspecialty: str | None = None,
    era: str | None = None,
    sort_by: str = "landmark_score",
) -> dict[str, Any]:
    """Search historical landmark papers for any adult neurosurgery topic."""
    clean_topic = topic.strip()
    from_y, to_y = _era_bounds(era)

    # If no search topic, return curated foundational classics
    if not clean_topic:
        classics = get_curated_classics(subspecialty=subspecialty, era=era)
        return {
            "topic": "",
            "mode": "curated_classics",
            "total": len(classics),
            "papers": classics,
            "timeline": _build_timeline(classics),
        }

    # 1. Match relevant curated classics
    topic_tokens = [t for t in clean_topic.lower().split() if len(t) > 2]
    matched_curated: list[dict[str, Any]] = []
    seen_pmids: set[str] = set()
    seen_dois: set[str] = set()

    for c in CURATED_LANDMARK_CLASSICS:
        haystack = " ".join([c["title"], c["subspecialty"], c["landmark_note"], " ".join(c.get("topics", []))]).lower()
        if clean_topic.lower() in haystack or (topic_tokens and all(tok in haystack for tok in topic_tokens[:3])):
            if from_y and c["year"] < from_y:
                continue
            if to_y and c["year"] > to_y:
                continue
            if subspecialty and subspecialty != "All" and c["subspecialty"].lower() != subspecialty.lower():
                continue
            formatted = _format_curated_item(c)
            matched_curated.append(formatted)
            if c.get("pmid"):
                seen_pmids.add(c["pmid"])
            if c.get("doi"):
                seen_dois.add(c["doi"].lower())

    # 2. Live OpenAlex historical impact search
    live_results: list[dict[str, Any]] = []
    try:
        oa_works = await search_openalex_landmarks(
            topic=clean_topic,
            per_page=28,
            from_year=from_y,
            to_year=to_y,
        )
    except Exception:
        oa_works = []

    # Enrich live PMIDs via PubMed if abstract missing
    missing_abs_pmids = [w["pmid"] for w in oa_works if w.get("pmid") and not w.get("abstract")][:20]
    pubmed_map = await fetch_pubmed_by_pmids(missing_abs_pmids) if missing_abs_pmids else {}

    for w in oa_works:
        pmid = w.get("pmid")
        doi = (w.get("doi") or "").lower()
        if (pmid and pmid in seen_pmids) or (doi and doi in seen_dois):
            continue

        pm_extra = pubmed_map.get(pmid or "", {})
        abstract = w.get("abstract") or pm_extra.get("abstract") or ""
        journal = w.get("journal") or pm_extra.get("journal") or "Peer-Reviewed Journal"
        title = w["title"]

        if is_pediatric_article(title, journal, abstract):
            continue

        detected_sub = classify_subspecialty(title, abstract, journal)
        if subspecialty and subspecialty != "All" and detected_sub.lower() != subspecialty.lower():
            continue

        category = detect_study_type(title, abstract, pm_extra.get("pub_types"))
        citations = int(w.get("citations") or 0)
        cpy = float(w.get("citations_per_year") or 0.0)

        # Landmark Score balances total historical citations and citation velocity
        landmark_score = round(
            min(
                98.5,
                (math.log10(max(1, citations + 1)) * 18.0) + (math.log10(max(1.0, cpy + 1.0)) * 11.0),
            ),
            1,
        )

        live_results.append(
            {
                "id": w.get("id") or pmid or doi or title[:32],
                "pmid": pmid,
                "doi": w.get("doi"),
                "title": title,
                "authors": w.get("authors") or pm_extra.get("authors") or "",
                "journal": journal,
                "year": w["year"],
                "citations": citations,
                "citations_per_year": cpy,
                "subspecialty": detected_sub,
                "category": category,
                "landmark_note": "",
                "abstract": abstract,
                "is_curated_classic": False,
                "is_open_access": bool(w.get("is_open_access") or pm_extra.get("is_open_access")),
                "pubmed_url": w.get("pubmed_url") or pm_extra.get("pubmed_url"),
                "doi_url": w.get("doi_url") or pm_extra.get("doi_url"),
                "oa_url": w.get("oa_url") or pm_extra.get("oa_url"),
                "landmark_score": landmark_score,
                "source_name": "OpenAlex · PubMed" if pm_extra else "OpenAlex",
            }
        )
        if pmid:
            seen_pmids.add(pmid)
        if doi:
            seen_dois.add(doi)

    combined = matched_curated + live_results
    if sort_by == "citations":
        combined.sort(key=lambda x: x["citations"], reverse=True)
    elif sort_by == "year_asc":
        combined.sort(key=lambda x: (x["year"], -x["citations"]))
    elif sort_by == "year_desc":
        combined.sort(key=lambda x: (-x["year"], -x["citations"]))
    else:
        combined.sort(key=lambda x: (x["is_curated_classic"], x["landmark_score"], x["citations"]), reverse=True)

    combined = combined[:24]
    return {
        "topic": clean_topic,
        "mode": "hybrid_search",
        "total": len(combined),
        "papers": combined,
        "timeline": _build_timeline(combined),
    }


def _build_timeline(papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build chronological milestone points for the visual Landmark Timeline."""
    ordered = sorted(papers, key=lambda x: (x["year"], -x["citations"]))
    return [
        {
            "id": p["id"],
            "year": p["year"],
            "short_title": (p["title"][:68] + "...") if len(p["title"]) > 68 else p["title"],
            "journal": p["journal"],
            "citations": p["citations"],
            "is_curated_classic": p["is_curated_classic"],
        }
        for p in ordered[:14]
    ]
