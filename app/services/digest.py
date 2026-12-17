"""Daily 07:00 Europe/Rome Email Digest HTML builder and Resend sender."""

from datetime import date, datetime, timedelta, timezone
from html import escape

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Article, DigestSubscription
from app.services.ingestion import get_rome_today


def build_digest_html(articles: list[Article], edition_date: date, recipient_name: str = "") -> str:
    """Render an executive dark-editorial HTML email for the 07:00 Morning Briefing."""
    settings = get_settings()
    greeting = f"Good morning, Dr. {escape(recipient_name)}" if recipient_name else "Good morning, Colleague"
    date_label = edition_date.strftime("%A, %B %d, %Y")

    cards_html: list[str] = []
    for idx, art in enumerate(articles[:8], start=1):
        link = art.pubmed_url or art.doi_url or art.oa_url or settings.app_base_url
        badge = "TOP STORY" if idx == 1 else art.subspecialty.upper()
        cards_html.append(
            f"""
            <tr>
              <td style="padding:16px 20px;background:#0F172A;border:1px solid #1E293B;border-radius:10px;">
                <div style="font-size:11px;font-weight:700;letter-spacing:0.08em;color:{'#EAB308' if idx == 1 else '#38BDF8'};margin-bottom:6px;">
                  {escape(badge)} &nbsp;&middot;&nbsp; {escape(art.study_type)} &nbsp;&middot;&nbsp; {escape(art.journal)}
                </div>
                <a href="{escape(link)}" style="color:#F8FAFC;text-decoration:none;font-size:17px;font-weight:700;line-height:1.35;display:block;margin-bottom:8px;">
                  {escape(art.title)}
                </a>
                <div style="font-size:13px;color:#CBD5E1;line-height:1.5;margin-bottom:10px;">
                  {escape(art.takeaway or art.abstract[:220])}
                </div>
                <div style="font-size:12px;color:#94A3B8;">
                  {escape(art.authors[:120])} &nbsp;&middot;&nbsp; Score {art.relevance_score:.0f}/100
                </div>
              </td>
            </tr>
            <tr><td style="height:12px;"></td></tr>
            """
        )

    if not cards_html:
        cards_html.append(
            """
            <tr>
              <td style="padding:20px;background:#0F172A;border:1px solid #1E293B;border-radius:10px;color:#94A3B8;font-size:14px;">
                No new articles matched your selected subspecialties in this window. Visit Neurosurgery Hub to explore the Last 7 Days and Landmark Archive.
              </td>
            </tr>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="it">
<head><meta charset="utf-8"><title>Caffè e Giro Sulcale — Briefing delle 07:00</title></head>
<body style="margin:0;padding:24px;background:#110E0C;color:#F5EFE6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:640px;margin:0 auto;">
    <tr>
      <td style="padding:20px 0;border-bottom:1px solid #2D2621;">
        <div style="font-size:11px;letter-spacing:0.14em;color:#D9A46C;font-weight:700;">CAFFÈ E GIRO SULCALE &middot; EDIZIONE 07:00 CET</div>
        <h1 style="margin:6px 0 4px;font-size:24px;color:#F5EFE6;">Briefing Neurochirurgico del Mattino</h1>
        <div style="font-size:13px;color:#ABA095;">{escape(greeting)} &mdash; {escape(date_label)}</div>
      </td>
    </tr>
    <tr><td style="height:18px;"></td></tr>
    {''.join(cards_html)}
    <tr>
      <td style="padding:18px 0;text-align:center;border-top:1px solid #2D2621;font-size:12px;color:#857A70;">
        <a href="{escape(settings.app_base_url)}" style="color:#D9A46C;text-decoration:none;font-weight:600;">Apri Caffè e Giro Sulcale</a>
        &nbsp;&middot;&nbsp; Aggiornato ogni mattina alle 07:00 Europe/Rome da PubMed, Europe PMC, OpenAlex &amp; ClinicalTrials.gov
      </td>
    </tr>
  </table>
</body>
</html>"""


def select_articles_for_digest(db: Session, subspecialties_csv: str) -> list[Article]:
    today = get_rome_today()
    cutoff = today - timedelta(days=7)
    query = db.query(Article).filter(Article.published_date >= cutoff)
    if subspecialties_csv and subspecialties_csv.upper() != "ALL":
        subs = [s.strip() for s in subspecialties_csv.split(",") if s.strip()]
        if subs:
            query = query.filter(Article.subspecialty.in_(subs))
    return query.order_by(Article.relevance_score.desc(), Article.published_date.desc()).limit(8).all()


async def send_daily_digests(db: Session) -> dict[str, int]:
    """Send 07:00 morning email digests via Resend if RESEND_API_KEY is configured."""
    settings = get_settings()
    subs = db.query(DigestSubscription).filter(DigestSubscription.is_active.is_(True)).all()
    if not subs or not settings.resend_api_key:
        return {"subscribers": len(subs), "sent": 0}

    edition_date = get_rome_today()
    sent = 0
    async with httpx.AsyncClient(timeout=15.0) as client:
        for sub in subs:
            articles = select_articles_for_digest(db, sub.subspecialties_csv)
            if not articles:
                continue
            html = build_digest_html(articles, edition_date, sub.full_name)
            try:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {settings.resend_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": settings.resend_from_email,
                        "to": [sub.email],
                        "subject": f"Caffè e Giro Sulcale · Briefing 07:00 ({edition_date.strftime('%d/%m')})",
                        "html": html,
                    },
                )
                if 200 <= resp.status_code < 300:
                    sub.last_sent_at = datetime.now(timezone.utc)
                    sent += 1
            except Exception:
                continue
    db.commit()
    return {"subscribers": len(subs), "sent": sent}
