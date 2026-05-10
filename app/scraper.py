"""
Data loading and scraping pipeline.

Sources:
  1. Passport Index CSV (GitHub) — bulk baseline, ~37k pairs
  2. Wikipedia — on-demand, enriches with notes + documents
  3. Internal computation — passport strength ranking
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

from app.database import (
    compute_and_save_rankings,
    count_visa_records,
    get_country_by_code,
    is_wiki_scraped,
    mark_wiki_scraped,
    upsert_country,
    upsert_visa,
)

log = logging.getLogger(__name__)

COUNTRIES_FILE = Path(__file__).parent.parent / "data" / "countries.json"
DOCUMENTS_FILE = Path(__file__).parent.parent / "data" / "documents.json"
PI_CSV_URL = (
    "https://raw.githubusercontent.com/ilyankou/passport-index-dataset/"
    "master/passport-index-tidy.csv"
)

_HEADERS = {"User-Agent": "VisaCheckerBot/2.0 (https://github.com/visa-checker; educational project)"}

# ── Requirement normalisation ─────────────────────────────────────────────────

_REQ_MAP: dict[str, str] = {
    "visa free": "visa_free",
    "visa-free": "visa_free",
    "vf": "visa_free",
    "freedom of movement": "visa_free",
    "visa on arrival": "visa_on_arrival",
    "voa": "visa_on_arrival",
    "visa on arrival / e-visa": "visa_on_arrival",
    "e-visa": "e_visa",
    "evisa": "e_visa",
    "eta": "e_visa",
    "electronic travel authorisation": "e_visa",
    "electronic travel authorization": "e_visa",
    "eta/evisa": "e_visa",
    "visa required": "visa_required",
    "visa": "visa_required",
    "0": "visa_required",
    "no admission": "no_admission",
    "-1": "no_admission",
    "admission refused": "no_admission",
    "covid-19 ban": "no_admission",
    "banned": "no_admission",
}


def _normalize_requirement(raw: str) -> tuple[str, str | None]:
    raw = raw.strip()
    if re.fullmatch(r"\d+", raw):
        days = int(raw)
        return ("visa_required", None) if days == 0 else ("visa_free", f"{days} days")
    if raw in ("-1", "-"):
        return "no_admission", None
    lower = raw.lower()
    if lower in _REQ_MAP:
        return _REQ_MAP[lower], None
    for key, val in _REQ_MAP.items():
        if key in lower:
            m = re.search(r"(\d+)\s*days?", lower)
            return val, (f"{m.group(1)} days" if m else None)
    return "visa_required", None


# ── Flag emoji ────────────────────────────────────────────────────────────────

def flag_emoji(code: str) -> str:
    if len(code) != 2 or not code.isalpha():
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code.upper())


# ── Country & name-to-code mapping ───────────────────────────────────────────

def _load_countries() -> tuple[dict, dict]:
    with open(COUNTRIES_FILE, encoding="utf-8") as f:
        data = json.load(f)
    name_to_code: dict[str, str] = {}
    for code, info in data.items():
        name_to_code[info["pi_name"].lower()] = code
        name_to_code[info["name"].lower()] = code

    # Extra aliases to catch PI CSV spelling variations
    extras = {
        "united states": "US", "united states of america": "US", "usa": "US",
        "russian federation": "RU", "russia": "RU",
        "democratic republic of the congo": "CD", "dr congo": "CD",
        "congo, democratic republic of the": "CD",
        "republic of the congo": "CG", "congo, republic of the": "CG",
        "czech republic": "CZ", "czechia": "CZ",
        "cabo verde": "CV", "cape verde": "CV",
        "eswatini (swaziland)": "SZ", "swaziland": "SZ",
        "north macedonia (fyrom)": "MK", "fyrom": "MK",
        "myanmar (burma)": "MM", "burma": "MM",
        "south korea": "KR", "republic of korea": "KR",
        "north korea": "KP", "korea, republic of": "KR",
        "korea, democratic people's republic of": "KP",
        "taiwan": "TW", "taiwan, province of china": "TW",
        "syrian arab republic": "SY",
        "iran, islamic republic of": "IR",
        "viet nam": "VN", "vietnam": "VN",
        "lao people's democratic republic": "LA",
        "brunei darussalam": "BN",
        "bolivia, plurinational state of": "BO",
        "venezuela, bolivarian republic of": "VE",
        "tanzania, united republic of": "TZ",
        "moldova, republic of": "MD",
        "micronesia, federated states of": "FM",
        "east timor": "TL",
        "state of palestine": "PS",
        "holy see": "VA",
    }
    name_to_code.update(extras)
    return data, name_to_code


def _load_documents() -> dict:
    try:
        with open(DOCUMENTS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"defaults": {}}


# ── Initial data load ─────────────────────────────────────────────────────────

async def load_initial_data():
    """
    1. Populate countries table from countries.json.
    2. Download Passport Index CSV (if DB is empty) and load visa pairs.
    3. Compute passport rankings.
    """
    countries_data, name_to_code = _load_countries()

    for code, info in countries_data.items():
        upsert_country(
            code=code,
            name=info["name"],
            nationality=info["nationality"],
            slug=info["slug"],
            wiki_adj=info["wiki_adj"],
            flag=flag_emoji(code),
        )
    log.info("Countries table populated (%d countries).", len(countries_data))

    if count_visa_records() > 0:
        log.info("Visa data already cached — skipping CSV download.")
        _ensure_rankings()
        return

    log.info("Downloading Passport Index CSV…")
    try:
        async with httpx.AsyncClient(timeout=60, headers=_HEADERS) as client:
            resp = await client.get(PI_CSV_URL)
            resp.raise_for_status()
    except Exception as exc:
        log.error("Failed to download Passport Index CSV: %s", exc)
        return

    docs_data = _load_documents()

    rows_loaded = 0
    reader = csv.DictReader(io.StringIO(resp.text))
    for row in reader:
        pname = row.get("Passport", "").strip()
        dname = row.get("Destination", "").strip()
        raw = row.get("Requirement", "").strip()

        pcode = name_to_code.get(pname.lower())
        dcode = name_to_code.get(dname.lower())
        if not pcode or not dcode or pcode == dcode:
            continue

        req_type, duration = _normalize_requirement(raw)
        default_docs = docs_data.get("defaults", {}).get(req_type, [])
        upsert_visa(pcode, dcode, req_type,
                    duration=duration, documents=default_docs)
        rows_loaded += 1

    log.info("Loaded %d visa requirement rows.", rows_loaded)
    _ensure_rankings()


def _ensure_rankings():
    from app.database import get_passport_rankings
    if not get_passport_rankings(limit=1):
        log.info("Computing passport strength rankings…")
        compute_and_save_rankings()


# ── Wikipedia on-demand enrichment ────────────────────────────────────────────

async def scrape_wikipedia_for_passport(passport_code: str) -> bool:
    """
    Scrape the Wikipedia 'Visa requirements for X citizens' article for
    one passport country. Enriches existing DB rows with notes + official URL.
    Skips if already scraped within CACHE_TTL_DAYS.
    Returns True on success.
    """
    if is_wiki_scraped(passport_code):
        return True

    country = get_country_by_code(passport_code)
    if not country:
        return False

    wiki_adj = country["wiki_adj"] or country["nationality"]
    article_name = f"Visa requirements for {wiki_adj} citizens"
    url = f"https://en.wikipedia.org/wiki/{article_name.replace(' ', '_')}"

    log.info("Scraping Wikipedia: %s", url)
    try:
        async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
            resp = await client.get(url, follow_redirects=True)
            if resp.status_code != 200:
                mark_wiki_scraped(passport_code)
                return False
    except Exception as exc:
        log.warning("Wikipedia scrape failed for %s: %s", passport_code, exc)
        mark_wiki_scraped(passport_code)
        return False

    _, name_to_code = _load_countries()
    docs_data = _load_documents()
    soup = BeautifulSoup(resp.text, "html.parser")

    parsed = 0
    for table in soup.find_all("table", class_="wikitable"):
        for tr in table.find_all("tr")[1:]:
            cells = tr.find_all(["td", "th"])
            if len(cells) < 2:
                continue

            dest_name = cells[0].get_text(strip=True)
            dcode = name_to_code.get(dest_name.lower())
            if not dcode or dcode == passport_code:
                continue

            req_raw = cells[1].get_text(strip=True) if len(cells) > 1 else ""
            notes_raw = cells[-1].get_text(separator=" ", strip=True) if len(cells) > 2 else ""

            req_type, duration = _normalize_requirement(req_raw)

            # Try to extract duration from notes if not in req cell
            if not duration:
                m = re.search(r"(\d+)\s*days?", notes_raw, re.I)
                if m:
                    duration = f"{m.group(1)} days"

            notes = notes_raw[:600] if notes_raw else None
            default_docs = docs_data.get("defaults", {}).get(req_type, [])

            upsert_visa(
                passport_code, dcode, req_type,
                duration=duration,
                documents=default_docs,
                notes=notes,
                official_url=url,
                source="wikipedia",
            )
            parsed += 1

    mark_wiki_scraped(passport_code)
    log.info("Wikipedia: enriched %d rows for passport %s.", parsed, passport_code)
    return parsed > 0


# ── Bulk scraping ─────────────────────────────────────────────────────────────

# Top 50 passport countries by traveller volume / search interest
TOP_50_PASSPORTS = [
    "US", "GB", "IN", "CN", "NG", "PK", "GH", "PH",
    "DE", "FR", "IT", "ES", "CA", "AU", "JP", "KR",
    "BR", "MX", "ZA", "EG", "NG", "KE", "ET", "TZ",
    "MY", "ID", "TH", "VN", "TR", "SA", "AE", "QA",
    "NL", "SE", "NO", "DK", "FI", "BE", "CH", "AT",
    "PL", "PT", "GR", "RO", "UA", "RU", "NZ", "SG",
    "BD", "LK",
]


async def scrape_all_passports(passports: list[str] | None = None):
    """Scrape Wikipedia for each passport in the list sequentially."""
    targets = passports or TOP_50_PASSPORTS
    for code in targets:
        try:
            await scrape_wikipedia_for_passport(code)
        except Exception as exc:
            log.error("scrape_all: error for %s: %s", code, exc)
    log.info("scrape_all: finished %d passports.", len(targets))
    compute_and_save_rankings()
