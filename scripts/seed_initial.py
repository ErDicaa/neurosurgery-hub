"""Initial database seed script: fetches the last 30 days of real adult neurosurgery literature."""

import asyncio
import sys
from pathlib import Path

# Ensure project root is on sys.path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import Base, SessionLocal, engine
from app.services.ingestion import run_daily_sync


async def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        print("Syncing last 30 days of adult neurosurgery literature from PubMed, Europe PMC, and ClinicalTrials.gov...")
        run = await run_daily_sync(db, days_back=30, max_results=110, trigger_type="initial_seed")
        print(f"Status: {run.status}")
        print(f"Fetched from PubMed: {run.articles_fetched}")
        print(f"Saved new articles: {run.articles_saved}")
        print(f"Saved clinical trials: {run.trials_saved}")
        if run.notes:
            print(f"Notes: {run.notes}")
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
