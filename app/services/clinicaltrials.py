"""ClinicalTrials.gov API v2 client for active adult neurosurgery Phase II/III clinical trials."""

from datetime import date, datetime
from typing import Any

import httpx

CT_API_URL = "https://clinicaltrials.gov/api/v2/studies"


async def fetch_recent_neurosurgery_trials(max_results: int = 12) -> list[dict[str, Any]]:
    """Fetch recently updated recruiting/active adult neurosurgery trials (Phase 2/3)."""
    params = {
        "query.cond": "glioblastoma OR intracranial aneurysm OR subdural hematoma OR cervical myelopathy OR deep brain stimulation OR meningioma",
        "query.intr": "surgery OR craniotomy OR embolization OR stimulation OR decompression",
        "filter.overallStatus": "RECRUITING,ACTIVE_NOT_RECRUITING",
        "sort": "LastUpdatePostDate:desc",
        "pageSize": str(max_results),
    }
    try:
        async with httpx.AsyncClient(timeout=18.0) as client:
            resp = await client.get(CT_API_URL, params=params)
            if resp.status_code != 200:
                return []
            studies = resp.json().get("studies", [])
    except Exception:
        return []

    results: list[dict[str, Any]] = []
    for s in studies:
        proto = s.get("protocolSection", {})
        ident = proto.get("identificationModule", {})
        status_mod = proto.get("statusModule", {})
        design_mod = proto.get("designModule", {})
        elig_mod = proto.get("eligibilityModule", {})
        desc_mod = proto.get("descriptionModule", {})
        sponsor_mod = proto.get("sponsorCollaboratorsModule", {})

        # Enforce adult-only filter
        std_ages = elig_mod.get("stdAges", [])
        if std_ages and "ADULT" not in std_ages and "OLDER_ADULT" not in std_ages:
            continue

        nct_id = ident.get("nctId")
        title = ident.get("briefTitle") or ident.get("officialTitle") or ""
        if not nct_id or not title:
            continue

        phases = design_mod.get("phases", [])
        phase_str = ", ".join(phases) if phases else "Interventional Trial"
        sponsor = (sponsor_mod.get("leadSponsor") or {}).get("name", "ClinicalTrials.gov")
        overall_status = status_mod.get("overallStatus", "RECRUITING")

        upd_str = (status_mod.get("lastUpdatePostDateStruct") or {}).get("date") or ""
        pub_date = _parse_ct_date(upd_str)
        brief_summary = (desc_mod.get("briefSummary") or "").strip()

        results.append(
            {
                "nct_id": nct_id,
                "title": title,
                "authors": sponsor,
                "journal": f"ClinicalTrials.gov · {phase_str} ({overall_status.replace('_', ' ').title()})",
                "published_date": pub_date,
                "abstract": brief_summary,
                "study_type": "Clinical Trial",
                "is_clinical_trial": True,
                "is_open_access": True,
                "oa_url": f"https://clinicaltrials.gov/study/{nct_id}",
                "source_name": "ClinicalTrials.gov",
            }
        )

    return results


def _parse_ct_date(s: str) -> date:
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            dt = datetime.strptime(s, fmt).date()
            return min(dt, date.today())
        except ValueError:
            continue
    return date.today()
