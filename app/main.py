"""Main FastAPI application for Neurosurgery Hub."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.auth import (
    SESSION_COOKIE_NAME,
    create_session,
    get_optional_user,
    hash_password,
    verify_password,
)
from app.config import get_settings
from app.database import Base, SessionLocal, engine, get_db
from app.models import (
    Article,
    Bookmark,
    Collection,
    DigestSubscription,
    SessionToken,
    SyncRun,
    User,
)
from app.services.ai_summary import generate_article_ai_summary
from app.services.constants import ADULT_SUBSPECIALTIES, CORE_NSGY_JOURNALS
from app.services.digest import build_digest_html, select_articles_for_digest, send_daily_digests
from app.services.ingestion import get_rome_today, run_daily_sync
from app.services.landmarks import search_landmark_papers

STATIC_DIR = Path(__file__).resolve().parent / "static"
settings = get_settings()
scheduler = AsyncIOScheduler()


async def scheduled_morning_job() -> None:
    """Automatic 07:00 Europe/Rome ingestion + email digest dispatch."""
    db = SessionLocal()
    try:
        await run_daily_sync(db, days_back=7, max_results=90, trigger_type="scheduled_0700")
        await send_daily_digests(db)
    finally:
        db.close()


async def _auto_seed_if_empty() -> None:
    """On fresh cloud deployments with an empty DB, automatically populate the last 30 days."""
    db = SessionLocal()
    try:
        if (db.query(func.count(Article.id)).scalar() or 0) == 0:
            await run_daily_sync(db, days_back=30, max_results=110, trigger_type="first_boot_seed")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    asyncio.create_task(_auto_seed_if_empty())
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:
        tz = timezone.utc

    if not scheduler.running:
        scheduler.add_job(
            scheduled_morning_job,
            CronTrigger(
                hour=settings.daily_sync_hour,
                minute=settings.daily_sync_minute,
                timezone=tz,
            ),
            id="daily_0700_neurosurgery_sync",
            replace_existing=True,
        )
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="Caffè e Giro Sulcale",
    version="2.0.0",
    description="Caffè e Giro Sulcale — Briefing Neurochirurgico delle 07:00 & Archivio Landmark",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class AuthPayload(BaseModel):
    email: str = Field(..., min_length=4, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(default="", max_length=128)


class BookmarkPayload(BaseModel):
    item_key: str = Field(..., min_length=2, max_length=128)
    collection_name: str = Field(default="Saved Reading", max_length=128)
    payload: dict[str, Any]


class CollectionPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)


class DigestSubscribePayload(BaseModel):
    email: str = Field(..., min_length=4, max_length=255)
    full_name: str = Field(default="", max_length=128)
    subspecialties: list[str] = Field(default_factory=lambda: ["ALL"])


class AISummaryPayload(BaseModel):
    title: str = Field(..., min_length=2, max_length=800)
    abstract: str = Field(default="", max_length=15000)
    journal: str = Field(default="", max_length=255)
    study_type: str = Field(default="", max_length=128)
    subspecialty: str = Field(default="", max_length=128)
    authors: str = Field(default="", max_length=500)
    year_or_date: str = Field(default="", max_length=64)
    pmid: str = Field(default="", max_length=32)
    doi: str = Field(default="", max_length=255)
    lang: str = Field(default="it", pattern="^(en|it)$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def serialize_article(a: Article) -> dict[str, Any]:
    return {
        "id": a.id,
        "item_key": a.pmid or a.nct_id or a.doi or f"art-{a.id}",
        "pmid": a.pmid,
        "doi": a.doi,
        "pmcid": a.pmcid,
        "nct_id": a.nct_id,
        "title": a.title,
        "authors": a.authors,
        "journal": a.journal,
        "journal_tier": a.journal_tier,
        "published_date": a.published_date.isoformat(),
        "edition_date": a.edition_date.isoformat(),
        "abstract": a.abstract,
        "takeaway": a.takeaway,
        "takeaway_source": a.takeaway_source,
        "subspecialty": a.subspecialty,
        "study_type": a.study_type,
        "source_name": a.source_name,
        "relevance_score": a.relevance_score,
        "citation_count": a.citation_count,
        "is_open_access": a.is_open_access,
        "is_clinical_trial": a.is_clinical_trial,
        "pubmed_url": a.pubmed_url,
        "doi_url": a.doi_url,
        "oa_url": a.oa_url,
    }


def _next_sync_iso() -> str:
    job = scheduler.get_job("daily_0700_neurosurgery_sync")
    if job and job.next_run_time:
        return job.next_run_time.isoformat()
    return ""


# ---------------------------------------------------------------------------
# Frontend & PWA Shell
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/manifest.webmanifest", include_in_schema=False)
def serve_manifest():
    return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
def serve_sw():
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


# ---------------------------------------------------------------------------
# System Metadata & Sync APIs
# ---------------------------------------------------------------------------
@app.get("/api/meta")
def get_meta(db: Session = Depends(get_db)):
    last_run = db.query(SyncRun).order_by(SyncRun.started_at.desc()).first()
    total_articles = db.query(func.count(Article.id)).scalar() or 0
    return {
        "app_name": "Caffè e Giro Sulcale",
        "scope": "Adult Neurosurgery",
        "timezone": settings.app_timezone,
        "daily_sync_time": f"{settings.daily_sync_hour:02d}:{settings.daily_sync_minute:02d}",
        "next_scheduled_sync": _next_sync_iso(),
        "edition_date": get_rome_today().isoformat(),
        "total_articles": total_articles,
        "subspecialties": ADULT_SUBSPECIALTIES,
        "monitored_journals": CORE_NSGY_JOURNALS,
        "ai_takeaways_enabled": bool(settings.gemini_api_key),
        "email_delivery_enabled": bool(settings.resend_api_key),
        "last_sync": {
            "status": last_run.status,
            "started_at": last_run.started_at.isoformat(),
            "finished_at": last_run.finished_at.isoformat() if last_run.finished_at else None,
            "articles_saved": last_run.articles_saved,
            "trials_saved": last_run.trials_saved,
            "trigger_type": last_run.trigger_type,
            "notes": last_run.notes,
        }
        if last_run
        else None,
    }


@app.post("/api/sync")
async def trigger_manual_sync(
    days_back: int = Query(default=30, ge=1, le=60),
    db: Session = Depends(get_db),
):
    """Trigger an on-demand sync from PubMed, Europe PMC, and ClinicalTrials.gov."""
    run = await run_daily_sync(db, days_back=days_back, max_results=110, trigger_type="manual_ui")
    return {
        "status": run.status,
        "edition_date": run.edition_date.isoformat(),
        "articles_fetched": run.articles_fetched,
        "articles_saved": run.articles_saved,
        "trials_saved": run.trials_saved,
        "notes": run.notes,
    }


@app.post("/api/cron/daily-sync")
async def trigger_cron_sync(
    x_cron_secret: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Protected endpoint for external cloud cron (e.g. GitHub Actions / Render Cron at 07:00 Europe/Rome)."""
    if settings.cron_secret and x_cron_secret != settings.cron_secret:
        raise HTTPException(status_code=401, detail="Invalid cron secret")
    run = await run_daily_sync(db, days_back=7, max_results=100, trigger_type="external_cron")
    digest_stats = await send_daily_digests(db)
    return {
        "status": run.status,
        "articles_saved": run.articles_saved,
        "trials_saved": run.trials_saved,
        "digest": digest_stats,
    }


# ---------------------------------------------------------------------------
# Morning Briefing API
# ---------------------------------------------------------------------------
@app.get("/api/briefing")
def get_morning_briefing(
    window: str = Query(default="today", pattern="^(today|yesterday|week|month)$"),
    subspecialty: str = Query(default="All"),
    study_type: str = Query(default="All"),
    search: str = Query(default=""),
    include_trials: bool = Query(default=True),
    sort: str = Query(default="relevance", pattern="^(relevance|date)$"),
    db: Session = Depends(get_db),
):
    today = get_rome_today()
    if window == "today":
        # Today's 07:00 edition covers last 48h to handle PubMed indexing lag smoothly
        start_date = today - timedelta(days=2)
        end_date = today
    elif window == "yesterday":
        start_date = today - timedelta(days=3)
        end_date = today - timedelta(days=1)
    elif window == "week":
        start_date = today - timedelta(days=7)
        end_date = today
    else:  # month
        start_date = today - timedelta(days=30)
        end_date = today

    base_q = db.query(Article).filter(
        Article.published_date >= start_date,
        Article.published_date <= end_date,
    )
    if not include_trials:
        base_q = base_q.filter(Article.is_clinical_trial.is_(False))

    # Fallback if 'today' or 'yesterday' has 0 newly indexed articles on weekends/holidays
    fallback_note = ""
    if window in ("today", "yesterday") and base_q.count() == 0:
        fallback_start = today - timedelta(days=7)
        base_q = db.query(Article).filter(Article.published_date >= fallback_start)
        if not include_trials:
            base_q = base_q.filter(Article.is_clinical_trial.is_(False))
        fallback_note = (
            "PubMed indexing is lighter on weekends/holidays; showing the latest high-impact "
            "adult neurosurgery publications from the past 7 days."
        )

    # Counts per subspecialty within selected time window
    counts_rows = (
        base_q.with_entities(Article.subspecialty, func.count(Article.id))
        .group_by(Article.subspecialty)
        .all()
    )
    counts_by_sub = {sub: cnt for sub, cnt in counts_rows}

    q = base_q
    if subspecialty and subspecialty != "All":
        q = q.filter(Article.subspecialty == subspecialty)
    if study_type and study_type != "All":
        q = q.filter(Article.study_type == study_type)
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Article.title.ilike(like),
                Article.abstract.ilike(like),
                Article.journal.ilike(like),
                Article.authors.ilike(like),
            )
        )

    if sort == "date":
        q = q.order_by(Article.published_date.desc(), Article.relevance_score.desc())
    else:
        q = q.order_by(Article.relevance_score.desc(), Article.published_date.desc())

    rows = q.limit(60).all()
    serialized = [serialize_article(r) for r in rows]

    top_story = serialized[0] if serialized else None
    feed = serialized[1:] if len(serialized) > 1 else []

    last_run = db.query(SyncRun).order_by(SyncRun.started_at.desc()).first()

    return {
        "edition_date": today.isoformat(),
        "window": window,
        "fallback_note": fallback_note,
        "total": len(serialized),
        "top_story": top_story,
        "articles": feed,
        "counts_by_subspecialty": counts_by_sub,
        "next_scheduled_sync": _next_sync_iso(),
        "last_sync_at": last_run.finished_at.isoformat() if (last_run and last_run.finished_at) else None,
    }


# ---------------------------------------------------------------------------
# AI Clinical Summary Popup API
# ---------------------------------------------------------------------------
@app.post("/api/ai-summary")
async def get_ai_summary(body: AISummaryPayload):
    """Generate a complete 5-section clinical summary in Italian (default) or English."""
    return await generate_article_ai_summary(
        title=body.title,
        abstract=body.abstract,
        journal=body.journal,
        study_type=body.study_type,
        subspecialty=body.subspecialty,
        authors=body.authors,
        year_or_date=body.year_or_date,
        pmid=body.pmid,
        doi=body.doi,
        lang=body.lang,
    )


# ---------------------------------------------------------------------------
# Landmark Archive API
# ---------------------------------------------------------------------------
@app.get("/api/landmarks")
async def get_landmarks(
    topic: str = Query(default=""),
    subspecialty: str = Query(default="All"),
    era: str = Query(default="all", pattern="^(all|classic|1990_2005|2006_2015|modern)$"),
    sort_by: str = Query(default="landmark_score", pattern="^(landmark_score|citations|year_asc|year_desc)$"),
):
    return await search_landmark_papers(
        topic=topic,
        subspecialty=subspecialty,
        era=era,
        sort_by=sort_by,
    )


# ---------------------------------------------------------------------------
# Optional Authentication APIs
# ---------------------------------------------------------------------------
@app.post("/api/auth/register")
def register_user(payload: AuthPayload, response: Response, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Create default collections
    for default_col in ("Saved Reading", "Journal Club", "Operative Pearls"):
        db.add(Collection(user_id=user.id, name=default_col))
    db.commit()

    session = create_session(db, user.id)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session.token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
    )
    return {"user": {"id": user.id, "email": user.email, "full_name": user.full_name}}


@app.post("/api/auth/login")
def login_user(payload: AuthPayload, response: Response, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    session = create_session(db, user.id)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session.token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
    )
    return {"user": {"id": user.id, "email": user.email, "full_name": user.full_name}}


@app.post("/api/auth/logout")
def logout_user(
    response: Response,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if user:
        db.query(SessionToken).filter(SessionToken.user_id == user.id).delete()
        db.commit()
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"ok": True}


@app.get("/api/auth/me")
def get_me(user: User | None = Depends(get_optional_user)):
    if not user:
        return {"user": None}
    return {"user": {"id": user.id, "email": user.email, "full_name": user.full_name}}


# ---------------------------------------------------------------------------
# Synced Library & Collections (for logged-in users)
# ---------------------------------------------------------------------------
@app.get("/api/library")
def get_user_library(
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if not user:
        return {"authenticated": False, "collections": ["Saved Reading", "Journal Club", "Operative Pearls"], "bookmarks": []}

    cols = [c.name for c in db.query(Collection).filter(Collection.user_id == user.id).order_by(Collection.id.asc()).all()]
    if not cols:
        cols = ["Saved Reading", "Journal Club", "Operative Pearls"]

    bms = db.query(Bookmark).filter(Bookmark.user_id == user.id).order_by(Bookmark.created_at.desc()).all()
    items = []
    for bm in bms:
        try:
            data = json.loads(bm.payload_json)
        except Exception:
            data = {}
        items.append(
            {
                "item_key": bm.item_key,
                "collection_name": bm.collection_name,
                "created_at": bm.created_at.isoformat(),
                "payload": data,
            }
        )
    return {"authenticated": True, "collections": cols, "bookmarks": items}


@app.post("/api/library/bookmarks")
def save_bookmark(
    body: BookmarkPayload,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to sync bookmarks across devices.")

    existing = (
        db.query(Bookmark)
        .filter(Bookmark.user_id == user.id, Bookmark.item_key == body.item_key)
        .first()
    )
    if existing:
        existing.collection_name = body.collection_name
        existing.payload_json = json.dumps(body.payload)
    else:
        db.add(
            Bookmark(
                user_id=user.id,
                item_key=body.item_key,
                collection_name=body.collection_name,
                payload_json=json.dumps(body.payload),
            )
        )
    db.commit()
    return {"ok": True, "item_key": body.item_key}


@app.delete("/api/library/bookmarks/{item_key:path}")
def delete_bookmark(
    item_key: str,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if not user:
        raise HTTPException(status_code=401, detail="Sign in required.")
    db.query(Bookmark).filter(Bookmark.user_id == user.id, Bookmark.item_key == item_key).delete()
    db.commit()
    return {"ok": True}


@app.post("/api/library/collections")
def create_collection(
    body: CollectionPayload,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to create custom collections.")
    name = body.name.strip()
    existing = (
        db.query(Collection)
        .filter(Collection.user_id == user.id, Collection.name == name)
        .first()
    )
    if not existing:
        db.add(Collection(user_id=user.id, name=name))
        db.commit()
    return {"ok": True, "name": name}


# ---------------------------------------------------------------------------
# Daily 07:00 Email Digest APIs
# ---------------------------------------------------------------------------
@app.post("/api/digest/subscribe")
def subscribe_digest(body: DigestSubscribePayload, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    subs_csv = "ALL" if (not body.subspecialties or "ALL" in body.subspecialties) else ",".join(body.subspecialties)
    existing = db.query(DigestSubscription).filter(DigestSubscription.email == email).first()
    if existing:
        existing.full_name = body.full_name.strip() or existing.full_name
        existing.subspecialties_csv = subs_csv
        existing.is_active = True
    else:
        db.add(
            DigestSubscription(
                email=email,
                full_name=body.full_name.strip(),
                subspecialties_csv=subs_csv,
                is_active=True,
                send_hour_rome=settings.daily_sync_hour,
            )
        )
    db.commit()
    return {
        "ok": True,
        "email": email,
        "subspecialties": subs_csv,
        "delivery_mode": "resend_live" if settings.resend_api_key else "saved_pending_resend_key",
    }


@app.get("/api/digest/preview", response_class=HTMLResponse)
def preview_digest(
    subspecialties: str = Query(default="ALL"),
    name: str = Query(default=""),
    db: Session = Depends(get_db),
):
    articles = select_articles_for_digest(db, subspecialties)
    html = build_digest_html(articles, get_rome_today(), recipient_name=name)
    return HTMLResponse(content=html)
