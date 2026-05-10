#!/usr/bin/env python3
"""
Seed script — pre-populates the top 20 searched passport→destination pairs
so the site has real data immediately on launch.

Usage:
    python seed.py                  # uses DB_PATH env var or visa_data.db
    DB_PATH=/data/visa.db python seed.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(levelname)s — %(message)s")
log = logging.getLogger("seed")

# ── Load env before importing app modules ─────────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Allow running from project root
sys.path.insert(0, str(Path(__file__).parent))

import app.database as _db_module  # noqa: E402 (must be after sys.path change)

# Honour DB_PATH env var that may have been set after importing database
db_path = os.getenv("DB_PATH", "visa_data.db")
_db_module.DB_PATH = db_path

from app.database import (  # noqa: E402
    count_visa_records,
    get_country_by_code,
    get_visa,
    init_db,
)
from app.scraper import load_initial_data, scrape_wikipedia_for_passport  # noqa: E402

# Top 20 most searched passport → destination pairs
POPULAR_PAIRS_FILE = Path(__file__).parent / "data" / "popular_pairs.json"


async def seed():
    log.info("=== VisaCheck seed script ===")
    log.info("Database: %s", db_path)

    log.info("Initialising database schema…")
    init_db()

    log.info("Loading base Passport Index data (this downloads a CSV the first time)…")
    await load_initial_data()

    log.info("Total visa pairs after base load: %d", count_visa_records())

    # Load the list of popular pairs
    try:
        pairs = json.loads(POPULAR_PAIRS_FILE.read_text())
    except FileNotFoundError:
        log.warning("popular_pairs.json not found — using hardcoded defaults.")
        pairs = [
            {"passport": "NG", "destination": "US"},
            {"passport": "IN", "destination": "US"},
            {"passport": "GH", "destination": "US"},
            {"passport": "PK", "destination": "GB"},
            {"passport": "US", "destination": "FR"},
        ]

    # Deduplicate passport codes for Wikipedia scraping
    passport_codes = list(dict.fromkeys(p["passport"] for p in pairs))

    log.info("Enriching %d passport countries via Wikipedia…", len(passport_codes))
    for code in passport_codes:
        country = get_country_by_code(code)
        if not country:
            log.warning("  Skipping unknown passport code: %s", code)
            continue
        log.info("  Scraping Wikipedia for %s (%s)…", country["name"], code)
        ok = await scrape_wikipedia_for_passport(code)
        if not ok:
            log.warning("  Wikipedia scrape returned no data for %s.", code)

    # Summary
    log.info("\n=== Seeded pairs summary ===")
    for pair in pairs:
        pcode, dcode = pair["passport"], pair["destination"]
        pc = get_country_by_code(pcode)
        dc = get_country_by_code(dcode)
        visa = get_visa(pcode, dcode)
        if pc and dc and visa:
            log.info(
                "  %s → %s : %s (%s)",
                pc["name"], dc["name"],
                visa["requirement"],
                visa.get("duration") or "—",
            )
        else:
            log.warning("  %s → %s : NO DATA", pcode, dcode)

    log.info("\nTotal visa pairs in DB: %d", count_visa_records())
    log.info("Seed complete. Start the server with: uvicorn app.main:app --reload")


if __name__ == "__main__":
    asyncio.run(seed())
