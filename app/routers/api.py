from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from app.database import (
    get_all_countries,
    get_passport_rankings,
    get_visa,
    search_countries,
)
from app.scraper import scrape_all_passports, scrape_wikipedia_for_passport

router = APIRouter()

_SCRAPE_KEY = os.getenv("SCRAPE_KEY", "")  # optional security; empty = open


def _check_key(key: Optional[str]):
    if _SCRAPE_KEY and key != _SCRAPE_KEY:
        raise HTTPException(status_code=403, detail="Invalid scrape key")


@router.get("/countries")
def list_countries():
    return get_all_countries()


@router.get("/search")
def search(q: str = Query(default="", min_length=0)):
    if not q.strip():
        return []
    return search_countries(q.strip(), limit=10)


@router.get("/visa/{passport_code}/{destination_code}")
def visa_data(passport_code: str, destination_code: str):
    row = get_visa(passport_code.upper(), destination_code.upper())
    if not row:
        raise HTTPException(status_code=404, detail="No data for this pair")
    return row


@router.get("/rankings")
def passport_rankings(limit: int = Query(default=100, le=200)):
    return get_passport_rankings(limit=limit)


@router.post("/scrape/{passport_code}")
async def scrape_one(passport_code: str, background_tasks: BackgroundTasks,
                     key: Optional[str] = Query(default=None)):
    _check_key(key)
    background_tasks.add_task(scrape_wikipedia_for_passport, passport_code.upper())
    return {"status": "queued", "passport": passport_code.upper()}


@router.post("/scrape-all")
async def scrape_all(background_tasks: BackgroundTasks,
                     key: Optional[str] = Query(default=None)):
    _check_key(key)
    background_tasks.add_task(scrape_all_passports, None)
    return {
        "status": "started",
        "message": "Bulk scraping of top 50 passport countries started in the background.",
        "note": "This may take 5–10 minutes. Rankings will be recomputed on completion.",
    }
