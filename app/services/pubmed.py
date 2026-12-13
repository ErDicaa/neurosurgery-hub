"""PubMed E-utilities client for adult neurosurgery literature ingestion."""

import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from app.config import get_settings
from app.services.constants import CORE_NSGY_JOURNALS, HIGH_IMPACT_GENERAL_JOURNALS

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def build_adult_nsgy_pubmed_query() -> str:
    """Build PubMed query targeting Q1 adult neurosurgery journals and high-impact general neurosurgery."""
    core_clause = " OR ".join(f'"{j}"[Journal]' for j in CORE_NSGY_JOURNALS)
    general_journals = " OR ".join(f'"{j}"[Journal]' for j in HIGH_IMPACT_GENERAL_JOURNALS)
    nsgy_terms = (
        '"Neurosurgical Procedures"[MeSH] OR "Neurosurgery"[MeSH] '
        'OR glioblastoma[Title] OR "intracranial aneurysm"[Title] '
        'OR "subarachnoid hemorrhage"[Title] OR "deep brain stimulation"[Title] '
        'OR "decompressive craniectomy"[Title] OR "subdural hematoma"[Title] '
        'OR meningioma[Title] OR "cervical myelopathy"[Title] OR "vestibular schwannoma"[Title]'
    )
    pediatric_exclude = (
        'NOT "Journal of Neurosurgery: Pediatrics"[Journal] '
        'NOT pediatric[Title] NOT paediatric[Title] NOT children[Title] NOT infant[Title] NOT neonatal[Title]'
    )
    return f"(({core_clause}) OR (({general_journals}) AND ({nsgy_terms}))) {pediatric_exclude}"


async def fetch_recent_pubmed_articles(days_back: int = 30, max_results: int = 120) -> list[dict[str, Any]]:
    """Fetch recent adult neurosurgery articles from PubMed E-utilities."""
    settings = get_settings()
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=days_back)

    query = build_adult_nsgy_pubmed_query()
    params: dict[str, Any] = {
        "db": "pubmed",
        "term": query,
        "retmode": "json",
        "retmax": str(max_results),
        "sort": "pub date",
        "datetype": "pdat",
        "mindate": start_dt.strftime("%Y/%m/%d"),
        "maxdate": end_dt.strftime("%Y/%m/%d"),
        "tool": "NeurosurgeryHub",
        "email": settings.ncbi_email,
    }
    if settings.ncbi_api_key:
        params["api_key"] = settings.ncbi_api_key

    async with httpx.AsyncClient(timeout=25.0) as client:
        search_resp = await client.get(ESEARCH_URL, params=params)
        search_resp.raise_for_status()
        id_list: list[str] = search_resp.json().get("esearchresult", {}).get("idlist", [])
        if not id_list:
            return []

        articles: list[dict[str, Any]] = []
        # Fetch in batches of 60
        for i in range(0, len(id_list), 60):
            batch = id_list[i : i + 60]
            fetch_params: dict[str, Any] = {
                "db": "pubmed",
                "id": ",".join(batch),
                "retmode": "xml",
                "tool": "NeurosurgeryHub",
                "email": settings.ncbi_email,
            }
            if settings.ncbi_api_key:
                fetch_params["api_key"] = settings.ncbi_api_key

            fetch_resp = await client.get(EFETCH_URL, params=fetch_params)
            fetch_resp.raise_for_status()
            articles.extend(_parse_pubmed_xml(fetch_resp.text))

    return articles


async def fetch_pubmed_by_pmids(pmids: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch PubMed details for a list of PMIDs (used to enrich Landmark Archive results)."""
    if not pmids:
        return {}
    settings = get_settings()
    params: dict[str, Any] = {
        "db": "pubmed",
        "id": ",".join(pmids[:40]),
        "retmode": "xml",
        "tool": "NeurosurgeryHub",
        "email": settings.ncbi_email,
    }
    if settings.ncbi_api_key:
        params["api_key"] = settings.ncbi_api_key

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(EFETCH_URL, params=params)
            resp.raise_for_status()
            parsed = _parse_pubmed_xml(resp.text)
            return {a["pmid"]: a for a in parsed if a.get("pmid")}
    except Exception:
        return {}


def _parse_pubmed_xml(xml_text: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return results

    for art in root.findall(".//PubmedArticle"):
        pmid = _text(art.find(".//MedlineCitation/PMID"))
        title_el = art.find(".//Article/ArticleTitle")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""
        if not title:
            continue
        title = title.rstrip(".")

        journal = _text(art.find(".//Article/Journal/Title")) or _text(
            art.find(".//Article/Journal/ISOAbbreviation")
        )

        # Structured or plain abstract
        abstract_parts: list[str] = []
        for ab in art.findall(".//Article/Abstract/AbstractText"):
            label = ab.attrib.get("Label")
            txt = "".join(ab.itertext()).strip()
            if not txt:
                continue
            if label:
                abstract_parts.append(f"{label}: {txt}")
            else:
                abstract_parts.append(txt)
        abstract = "\n".join(abstract_parts).strip()

        # Authors
        authors_list: list[str] = []
        for au in art.findall(".//Article/AuthorList/Author"):
            last = _text(au.find("LastName"))
            initials = _text(au.find("Initials"))
            collective = _text(au.find("CollectiveName"))
            if last:
                authors_list.append(f"{last} {initials}".strip())
            elif collective:
                authors_list.append(collective)
        if len(authors_list) > 6:
            authors = ", ".join(authors_list[:6]) + ", et al."
        else:
            authors = ", ".join(authors_list)

        # Publication types
        pub_types = [
            _text(pt) for pt in art.findall(".//Article/PublicationTypeList/PublicationType") if _text(pt)
        ]

        # IDs (DOI, PMCID)
        doi = None
        pmcid = None
        for aid in art.findall(".//PubmedData/ArticleIdList/ArticleId"):
            id_type = aid.attrib.get("IdType", "")
            if id_type == "doi" and aid.text:
                doi = aid.text.strip()
            elif id_type == "pmc" and aid.text:
                pmcid = aid.text.strip()

        pub_date = _extract_pub_date(art)

        results.append(
            {
                "pmid": pmid,
                "doi": doi,
                "pmcid": pmcid,
                "title": title,
                "authors": authors,
                "journal": journal,
                "published_date": pub_date,
                "abstract": abstract,
                "pub_types": pub_types,
                "pubmed_url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None,
                "doi_url": f"https://doi.org/{doi}" if doi else None,
                "oa_url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/" if pmcid else None,
                "is_open_access": bool(pmcid),
                "source_name": "PubMed",
            }
        )

    return results


def _extract_pub_date(art: ET.Element) -> date:
    # Prefer ArticleDate (electronic publication date) if available, then PubDate
    art_date = art.find(".//Article/ArticleDate")
    if art_date is not None:
        parsed = _parse_date_node(art_date)
        if parsed:
            return parsed

    pub_date = art.find(".//Article/Journal/JournalIssue/PubDate")
    if pub_date is not None:
        parsed = _parse_date_node(pub_date)
        if parsed:
            return parsed

    return date.today()


def _parse_date_node(node: ET.Element) -> date | None:
    y_txt = _text(node.find("Year"))
    if not y_txt or not y_txt.isdigit():
        return None
    year = int(y_txt)

    m_txt = _text(node.find("Month"))
    month = 1
    if m_txt:
        if m_txt.isdigit():
            month = max(1, min(12, int(m_txt)))
        else:
            month = MONTH_MAP.get(m_txt[:3].lower(), 1)

    d_txt = _text(node.find("Day"))
    day = int(d_txt) if d_txt and d_txt.isdigit() else 1
    day = max(1, min(28, day)) if month == 2 else max(1, min(30, day)) if month in (4, 6, 9, 11) else max(1, min(31, day))

    try:
        dt = date(year, month, day)
        # Guard against future cover dates
        if dt > date.today():
            return date.today()
        return dt
    except ValueError:
        return datetime(year, 1, 1).date()


def _text(el: ET.Element | None) -> str:
    return (el.text or "").strip() if el is not None else ""
