"""Daily 07:00 Europe/Rome scientific ingestion and deduplication pipeline."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Article, SyncRun
from app.services.classifier import (
    classify_subspecialty,
    compute_relevance_score,
    detect_study_type,
    is_pediatric_article,
    maybe_generate_ai_takeaway,
)
from app.services.clinicaltrials import fetch_recent_neurosurgery_trials
from app.services.europepmc import enrich_with_europepmc
from app.services.pubmed import fetch_recent_pubmed_articles


def get_rome_today() -> date:
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:
        tz = timezone.utc
    return datetime.now(tz).date()


async def run_daily_sync(
    db: Session,
    days_back: int = 30,
    max_results: int = 120,
    trigger_type: str = "manual",
) -> SyncRun:
    """Ingest, filter (adult-only), enrich, score, and persist neurosurgery literature."""
    edition_date = get_rome_today()
    run = SyncRun(
        edition_date=edition_date,
        status="running",
        trigger_type=trigger_type,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        raw_articles = await fetch_recent_pubmed_articles(days_back=days_back, max_results=max_results)
        pmids = [a["pmid"] for a in raw_articles if a.get("pmid")]
        epmc_map = await enrich_with_europepmc(pmids)

        saved_count = 0
        for item in raw_articles:
            title = item.get("title", "").strip()
            journal = item.get("journal", "").strip()
            abstract = item.get("abstract", "").strip()
            if not title or is_pediatric_article(title, journal, abstract):
                continue

            pmid = item.get("pmid")
            doi = item.get("doi")

            # Merge Europe PMC enrichment
            epmc = epmc_map.get(pmid or "", {})
            pmcid = item.get("pmcid") or epmc.get("pmcid")
            is_oa = bool(item.get("is_open_access") or epmc.get("is_open_access"))
            oa_url = item.get("oa_url") or epmc.get("oa_url")
            citations = int(epmc.get("citation_count") or 0)

            subspecialty = classify_subspecialty(title, abstract, journal)
            study_type = detect_study_type(title, abstract, item.get("pub_types"))
            pub_date: date = item.get("published_date") or edition_date

            tier_label, rel_score = compute_relevance_score(
                journal=journal,
                study_type=study_type,
                abstract=abstract,
                published_date=pub_date,
                reference_date=edition_date,
                is_open_access=is_oa,
                citation_count=citations,
            )

            # Check existing by PMID or DOI
            existing = None
            if pmid:
                existing = db.query(Article).filter(Article.pmid == pmid).first()
            if not existing and doi:
                existing = db.query(Article).filter(Article.doi == doi).first()

            if existing:
                existing.relevance_score = rel_score
                existing.citation_count = max(existing.citation_count, citations)
                existing.is_open_access = existing.is_open_access or is_oa
                if oa_url and not existing.oa_url:
                    existing.oa_url = oa_url
                if pmcid and not existing.pmcid:
                    existing.pmcid = pmcid
                if abstract and not existing.abstract:
                    existing.abstract = abstract
                continue

            takeaway, takeaway_src = await maybe_generate_ai_takeaway(title, abstract)

            article = Article(
                pmid=pmid,
                doi=doi,
                pmcid=pmcid,
                title=title,
                authors=item.get("authors", ""),
                journal=journal,
                journal_tier=tier_label,
                published_date=pub_date,
                edition_date=edition_date,
                abstract=abstract,
                takeaway=takeaway,
                takeaway_source=takeaway_src,
                subspecialty=subspecialty,
                study_type=study_type,
                source_name="PubMed + Europe PMC" if epmc else "PubMed",
                relevance_score=rel_score,
                citation_count=citations,
                is_open_access=is_oa,
                is_clinical_trial=False,
                pubmed_url=item.get("pubmed_url"),
                doi_url=item.get("doi_url"),
                oa_url=oa_url,
            )
            db.add(article)
            saved_count += 1

        # Also ingest recent active adult neurosurgery trials
        trials = await fetch_recent_neurosurgery_trials(max_results=10)
        trials_saved = 0
        for tr in trials:
            nct_id = tr.get("nct_id")
            if not nct_id or is_pediatric_article(tr["title"], tr["journal"], tr.get("abstract", "")):
                continue
            existing_tr = db.query(Article).filter(Article.nct_id == nct_id).first()
            if existing_tr:
                existing_tr.published_date = tr["published_date"]
                continue

            subspecialty = classify_subspecialty(tr["title"], tr.get("abstract", ""), tr["journal"])
            tier_label, rel_score = compute_relevance_score(
                journal=tr["journal"],
                study_type="Clinical Trial",
                abstract=tr.get("abstract", ""),
                published_date=tr["published_date"],
                reference_date=edition_date,
                is_open_access=True,
                citation_count=0,
            )
            takeaway, takeaway_src = await maybe_generate_ai_takeaway(tr["title"], tr.get("abstract", ""))

            art_tr = Article(
                nct_id=nct_id,
                title=tr["title"],
                authors=tr["authors"],
                journal=tr["journal"],
                journal_tier="Clinical Trial",
                published_date=tr["published_date"],
                edition_date=edition_date,
                abstract=tr.get("abstract", ""),
                takeaway=takeaway,
                takeaway_source=takeaway_src,
                subspecialty=subspecialty,
                study_type="Clinical Trial",
                source_name="ClinicalTrials.gov",
                relevance_score=max(rel_score, 68.0),
                citation_count=0,
                is_open_access=True,
                is_clinical_trial=True,
                oa_url=tr.get("oa_url"),
            )
            db.add(art_tr)
            trials_saved += 1

        db.commit()

        run.status = "completed"
        run.articles_fetched = len(raw_articles)
        run.articles_saved = saved_count
        run.trials_saved = trials_saved
        run.finished_at = datetime.now(timezone.utc)
        run.notes = f"Synced {saved_count} new PubMed articles and {trials_saved} clinical trials."
        db.commit()
        db.refresh(run)
        return run

    except Exception as exc:
        db.rollback()
        run.status = "failed"
        run.finished_at = datetime.now(timezone.utc)
        run.notes = str(exc)[:500]
        db.commit()
        db.refresh(run)
        return run
