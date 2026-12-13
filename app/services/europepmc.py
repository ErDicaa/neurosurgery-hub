"""Europe PMC REST API client for Open Access / PMCID and citation enrichment."""

from typing import Any

import httpx

EPMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


async def enrich_with_europepmc(pmids: list[str]) -> dict[str, dict[str, Any]]:
    """Batch-query Europe PMC by PMID to enrich Open Access links and citation counts."""
    if not pmids:
        return {}

    enriched: dict[str, dict[str, Any]] = {}
    async with httpx.AsyncClient(timeout=18.0) as client:
        for i in range(0, len(pmids), 25):
            batch = pmids[i : i + 25]
            query = " OR ".join(f"EXT_ID:{p}" for p in batch)
            try:
                resp = await client.get(
                    EPMC_SEARCH_URL,
                    params={
                        "query": query,
                        "format": "json",
                        "pageSize": str(len(batch)),
                        "resultType": "lite",
                    },
                )
                if resp.status_code != 200:
                    continue
                results = resp.json().get("resultList", {}).get("result", [])
                for item in results:
                    pmid = item.get("pmid")
                    if not pmid:
                        continue
                    pmcid = item.get("pmcid")
                    is_oa = item.get("isOpenAccess") == "Y" or bool(pmcid)
                    enriched[pmid] = {
                        "pmcid": pmcid,
                        "is_open_access": is_oa,
                        "oa_url": f"https://europepmc.org/article/PMC/{pmcid}" if pmcid else None,
                        "citation_count": int(item.get("citedByCount") or 0),
                    }
            except Exception:
                continue

    return enriched
