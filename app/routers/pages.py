from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates

from app.database import (
    compute_and_save_rankings,
    get_all_countries,
    get_all_visa_pairs,
    get_country_by_code,
    get_country_by_slug,
    get_passport_rank,
    get_passport_rankings,
    get_visa,
    get_visa_free_destinations,
)
from app.scraper import flag_emoji, scrape_wikipedia_for_passport

router = APIRouter()
templates = Jinja2Templates(directory="templates")
templates.env.filters["flag"] = flag_emoji

BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")
ADSENSE_ID = os.getenv("ADSENSE_ID", "")

POPULAR_PAIRS_FILE = Path(__file__).parent.parent.parent / "data" / "popular_pairs.json"

# ── Display helpers ───────────────────────────────────────────────────────────

REQUIREMENT_LABELS = {
    "visa_free": "Visa Free",
    "visa_on_arrival": "Visa on Arrival",
    "e_visa": "eVisa Required",
    "visa_required": "Visa Required",
    "no_admission": "Entry Not Permitted",
}

REQUIREMENT_DESCRIPTIONS = {
    "visa_free": "No visa is required. You can enter with a valid passport.",
    "visa_on_arrival": "You can obtain a visa upon arrival at the port of entry.",
    "e_visa": "An electronic visa (eVisa) must be obtained online before travel.",
    "visa_required": "A visa must be obtained at the embassy or consulate before travel.",
    "no_admission": "Entry is not currently permitted for holders of this passport.",
}

REQUIREMENT_COLORS = {
    "visa_free": "green",
    "visa_on_arrival": "blue",
    "e_visa": "orange",
    "visa_required": "red",
    "no_admission": "dark",
}


def _ctx(request: Request, extra: dict) -> dict:
    return {
        "request": request,
        "base_url": BASE_URL,
        "adsense_id": ADSENSE_ID,
        "year": datetime.now().year,
        **extra,
    }


def _flag(code: str) -> str:
    if len(code) != 2:
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code.upper())


# ── Home ──────────────────────────────────────────────────────────────────────

@router.get("/", response_class=HTMLResponse)
async def home(request: Request):
    countries = get_all_countries()

    popular = []
    try:
        with open(POPULAR_PAIRS_FILE) as f:
            pairs = json.load(f)
        for pair in pairs:
            pc = get_country_by_code(pair["passport"])
            dc = get_country_by_code(pair["destination"])
            visa = get_visa(pair["passport"], pair["destination"])
            if pc and dc and visa:
                popular.append({
                    "passport": pc,
                    "destination": dc,
                    "requirement": visa["requirement"],
                    "label": REQUIREMENT_LABELS.get(visa["requirement"], ""),
                    "color": REQUIREMENT_COLORS.get(visa["requirement"], "gray"),
                })
    except Exception:
        pass

    return templates.TemplateResponse(
        "index.html",
        _ctx(request, {
            "countries": countries,
            "popular": popular,
            "title": "Visa Requirements Checker — Search by Passport & Destination",
            "meta_description": (
                "Instantly check visa requirements for any passport to any country. "
                "See if you need a visa, how long you can stay, required documents, "
                "and official embassy sources."
            ),
            "canonical": BASE_URL + "/",
        }),
    )


# ── Visa result page ──────────────────────────────────────────────────────────

@router.get("/visa/{passport_slug}/{destination_slug}", response_class=HTMLResponse)
async def visa_result(request: Request, passport_slug: str, destination_slug: str):
    passport = get_country_by_slug(passport_slug)
    destination = get_country_by_slug(destination_slug)

    if not passport or not destination:
        return templates.TemplateResponse(
            "404.html",
            _ctx(request, {"title": "Country Not Found"}),
            status_code=404,
        )

    pcode, dcode = passport["code"], destination["code"]

    # Enrich with Wikipedia on first visit
    visa = get_visa(pcode, dcode)
    if visa is None or visa.get("source") == "passport_index":
        await scrape_wikipedia_for_passport(pcode)
        visa = get_visa(pcode, dcode)

    if not visa:
        return templates.TemplateResponse(
            "404.html",
            _ctx(request, {"title": "Visa Data Not Found"}),
            status_code=404,
        )

    req = visa["requirement"]
    label = REQUIREMENT_LABELS.get(req, "Unknown")
    description = REQUIREMENT_DESCRIPTIONS.get(req, "")
    color = REQUIREMENT_COLORS.get(req, "gray")

    duration_text = visa.get("duration")
    if not duration_text and req == "visa_free":
        duration_text = "No set limit (check local rules)"

    nat = passport["nationality"]
    dest_name = destination["name"]
    year = datetime.now().year

    title = f"Do {nat} Citizens Need a Visa for {dest_name}? ({year})"
    meta_desc = (
        f"{nat} passport holders travelling to {dest_name}: {label.lower()}. "
        f"{description[:80]} "
        f"Check duration, required documents and official sources for {year}."
    )
    h1 = f"Do {nat} Citizens Need a Visa to Visit {dest_name}?"
    canonical = f"{BASE_URL}/visa/{passport_slug}/{destination_slug}"

    # Related destinations (same passport, different req types if possible)
    all_pairs = get_all_visa_pairs()
    related_codes = [
        p["destination_code"]
        for p in all_pairs
        if p["passport_code"] == pcode and p["destination_code"] != dcode
    ][:8]
    related = []
    for rc in related_codes:
        rc_info = get_country_by_code(rc)
        rv = get_visa(pcode, rc)
        if rc_info and rv:
            related.append({
                "country": rc_info,
                "requirement": rv["requirement"],
                "label": REQUIREMENT_LABELS.get(rv["requirement"], ""),
                "color": REQUIREMENT_COLORS.get(rv["requirement"], "gray"),
                "duration": rv.get("duration"),
            })

    faq = _build_faq(passport, destination, visa, req, label, duration_text)

    return templates.TemplateResponse(
        "result.html",
        _ctx(request, {
            "passport": passport,
            "destination": destination,
            "visa": visa,
            "req": req,
            "label": label,
            "description": description,
            "color": color,
            "duration_text": duration_text,
            "documents": visa.get("documents") or [],
            "title": title,
            "meta_description": meta_desc,
            "h1": h1,
            "canonical": canonical,
            "faq_items": faq,
            "related": related,
            "LABELS": REQUIREMENT_LABELS,
            "COLORS": REQUIREMENT_COLORS,
        }),
    )


def _build_faq(passport, destination, visa, req, label, duration_text):
    nat = passport["nationality"]
    dest = destination["name"]
    items = []

    # Q1: Do they need a visa?
    if req == "visa_free":
        a1 = (
            f"No. {nat} citizens do not need a visa to visit {dest}. "
            f"Entry is visa-free{f' for up to {duration_text}' if duration_text else ''}."
        )
    elif req == "visa_on_arrival":
        a1 = (
            f"{nat} citizens can obtain a visa on arrival at {dest}'s port of entry. "
            f"No advance visa is required, but carry the necessary documents."
        )
    elif req == "e_visa":
        a1 = (
            f"Yes. {nat} citizens must apply for an eVisa online before travelling to {dest}. "
            "The application is typically processed within a few business days."
        )
    elif req == "no_admission":
        a1 = f"{nat} passport holders are currently not permitted to enter {dest}."
    else:
        a1 = (
            f"Yes. {nat} citizens require a {label.lower()} to enter {dest}. "
            "Apply at the embassy or consulate well in advance of travel."
        )
    items.append({"q": f"Do {nat} citizens need a visa to visit {dest}?", "a": a1})

    # Q2: How long can they stay?
    if duration_text and req in ("visa_free", "visa_on_arrival", "e_visa"):
        items.append({
            "q": f"How long can {nat} citizens stay in {dest} without a visa?",
            "a": f"{nat} passport holders can stay in {dest} for up to {duration_text}.",
        })

    # Q3: What documents are needed?
    docs = visa.get("documents") or []
    if docs:
        doc_list = "; ".join(docs[:4])
        items.append({
            "q": f"What documents do {nat} citizens need to travel to {dest}?",
            "a": f"Key requirements include: {doc_list}. Always verify with the {dest} embassy.",
        })

    # Q4: eVisa / visa on arrival?
    if req == "visa_free":
        items.append({
            "q": f"Is {dest} visa-free for {nat} passport holders?",
            "a": f"Yes, {dest} is visa-free for {nat} citizens.",
        })
    elif req == "visa_on_arrival":
        items.append({
            "q": f"Can {nat} citizens get a visa on arrival in {dest}?",
            "a": f"Yes, {nat} passport holders can obtain a visa on arrival at {dest}'s port of entry.",
        })
    elif req == "e_visa":
        items.append({
            "q": f"How do {nat} citizens apply for an eVisa to {dest}?",
            "a": (
                f"{nat} citizens can apply for an eVisa to {dest} online through the "
                "official government portal. Apply at least 3–5 business days before travel."
            ),
        })

    # Q5: How current is the info?
    items.append({
        "q": f"Is the visa information for {nat} citizens visiting {dest} up to date?",
        "a": (
            "This data is sourced from the Passport Index dataset and Wikipedia, updated regularly. "
            "Visa rules change — always verify with the official embassy or consulate before booking."
        ),
    })

    return items


# ── Visa-free countries list ──────────────────────────────────────────────────

@router.get("/visa-free-countries/{code}", response_class=HTMLResponse)
async def visa_free_page(request: Request, code: str):
    code = code.upper()
    country = get_country_by_code(code)
    if not country:
        return templates.TemplateResponse(
            "404.html",
            _ctx(request, {"title": "Country Not Found"}),
            status_code=404,
        )

    groups = get_visa_free_destinations(code)
    rank = get_passport_rank(code)

    nat = country["nationality"]
    name = country["name"]
    year = datetime.now().year
    total_free = len(groups["visa_free"]) + len(groups["visa_on_arrival"])

    title = f"Visa-Free Countries for {nat} Passport Holders ({year})"
    meta_desc = (
        f"{nat} passport holders can access {len(groups['visa_free'])} countries visa-free "
        f"and {len(groups['visa_on_arrival'])} countries with visa-on-arrival. "
        f"Full list of {name} passport destinations for {year}."
    )
    h1 = f"Visa-Free Countries for {nat} ({name}) Passport Holders"

    return templates.TemplateResponse(
        "visa_free.html",
        _ctx(request, {
            "country": country,
            "groups": groups,
            "rank": rank,
            "total_free": total_free,
            "title": title,
            "meta_description": meta_desc,
            "h1": h1,
            "canonical": f"{BASE_URL}/visa-free-countries/{code}",
            "LABELS": REQUIREMENT_LABELS,
            "COLORS": REQUIREMENT_COLORS,
        }),
    )


# ── Passport ranking ──────────────────────────────────────────────────────────

@router.get("/passport-ranking", response_class=HTMLResponse)
async def passport_ranking_page(request: Request):
    rankings = get_passport_rankings(limit=150)
    if not rankings:
        compute_and_save_rankings()
        rankings = get_passport_rankings(limit=150)

    year = datetime.now().year
    title = f"Global Passport Strength Index — Visa-Free Ranking ({year})"
    meta_desc = (
        f"See which passports offer the most visa-free travel in {year}. "
        "Compare passport strength by number of visa-free and visa-on-arrival destinations."
    )

    return templates.TemplateResponse(
        "passport_ranking.html",
        _ctx(request, {
            "rankings": rankings,
            "title": title,
            "meta_description": meta_desc,
            "h1": f"Global Passport Strength Ranking ({year})",
            "canonical": f"{BASE_URL}/passport-ranking",
        }),
    )


# ── Sitemap ───────────────────────────────────────────────────────────────────

@router.get("/sitemap.xml")
async def sitemap():
    pairs = get_all_visa_pairs()
    all_countries = {c["code"]: c for c in get_all_countries()}

    urls = [
        BASE_URL + "/",
        BASE_URL + "/passport-ranking",
    ]
    for c in all_countries.values():
        urls.append(f"{BASE_URL}/visa-free-countries/{c['code']}")

    for pair in pairs:
        pc = all_countries.get(pair["passport_code"])
        dc = all_countries.get(pair["destination_code"])
        if pc and dc:
            urls.append(f"{BASE_URL}/visa/{pc['slug']}/{dc['slug']}")

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for url in urls:
        lines.append(f"  <url><loc>{url}</loc></url>")
    lines.append("</urlset>")
    return Response("\n".join(lines), media_type="application/xml")


# ── Robots ────────────────────────────────────────────────────────────────────

@router.get("/robots.txt")
async def robots():
    return Response(
        f"User-agent: *\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n",
        media_type="text/plain",
    )
