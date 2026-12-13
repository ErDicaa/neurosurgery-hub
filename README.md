# Neurosurgery Hub

**Neurosurgery Hub** is a responsive web application and installable PWA designed for adult neurosurgeons:

- **Morning Briefing (07:00 Europe/Rome)**: Automatically fetches, filters (adult-only), classifies across 8 subspecialties, and ranks the most relevant neurosurgical publications from **PubMed Q1 journals**, **Europe PMC**, **OpenAlex**, and **ClinicalTrials.gov**. Filterable by **Today**, **Yesterday**, **Last 7 Days**, and **Last 30 Days**.
- **Landmark Archive**: Search any adult neurosurgical topic to retrieve historical and modern practice-changing landmark papers via **OpenAlex + PubMed** combined with curated neurosurgical milestones and an interactive historical timeline.
- **Saved Library & Optional Accounts**: Open reading without login (browser bookmarks + BibTeX/AMA export), with optional account sign-in to sync collections across devices.
- **Daily 07:00 Email Digest**: Personalized morning briefing email with live HTML preview and Resend integration.

## Quick Start (Local)

```powershell
cd C:\Users\dicar\.gemini\antigravity\scratch\neurosurgery-hub
uv sync
uv run python scripts/seed_initial.py
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open **http://127.0.0.1:8000** in your browser.

## Configuration (`.env`)

Copy `.env.example` to `.env` to optionally configure:
- `DATABASE_URL`: Switch from local SQLite (`sqlite:///./neurosurgery_hub.db`) to PostgreSQL (e.g., Supabase) for production.
- `GEMINI_API_KEY`: Enables AI-generated 2-sentence *Clinical Takeaways* (otherwise uses deterministic structured abstract extraction).
- `RESEND_API_KEY`: Enables live daily 07:00 email digest delivery.
- `NCBI_API_KEY`: Optional PubMed key to increase API rate limit to 10 req/s.
- `CRON_SECRET`: Protects `POST /api/cron/daily-sync` for external cloud cron triggers.
