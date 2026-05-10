# VisaCheck — Visa & Passport Requirements Checker

A fast, SEO-optimised visa requirements website built with FastAPI, SQLite, and vanilla HTML/CSS/JS.

## Features

- **Visa requirement lookup** for any passport → destination pair
- **37,000+ country pairs** sourced from the open Passport Index dataset
- **On-demand Wikipedia enrichment** — notes and detailed requirements added when a page is first visited
- **7-day cache TTL** — stale data is auto-refreshed
- **SEO-optimised pages** — unique title, meta description, H1, FAQ schema, breadcrumb schema, sitemap, robots.txt
- **Passport strength ranking** — computed from live data
- **Visa-free destination pages** per passport country
- **Google AdSense placeholders** — leaderboard (728×90) and rectangle (300×250)
- **Mobile responsive** layout, inline critical CSS for fast LCP

---

## Requirements

- Python 3.11+
- Internet access on first boot (to download the Passport Index CSV, ~2 MB)

---

## Local Setup

```bash
# 1. Clone / copy the project
cd "adsence account 1"

# 2. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Copy and configure environment variables
cp .env.example .env
# Edit .env and set BASE_URL, ADSENSE_ID, DB_PATH (optional)

# 5. Run the seed script (first time only — populates top 20 pairs)
python seed.py

# 6. Start the development server
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000 in your browser.

---

## Environment Variables

Create a `.env` file in the project root (or set these in your hosting dashboard):

| Variable         | Default              | Description                                      |
|------------------|----------------------|--------------------------------------------------|
| `BASE_URL`       | `http://localhost:8000` | Public URL — used for sitemap and canonical tags |
| `DB_PATH`        | `visa_data.db`       | Path to the SQLite database file                 |
| `ADSENSE_ID`     | _(empty)_            | Google AdSense publisher ID (`ca-pub-XXXXXXXX`)  |
| `CACHE_TTL_DAYS` | `7`                  | Days before a cached visa record is refreshed    |
| `SCRAPE_KEY`     | _(empty)_            | Optional API key to protect `/api/scrape-all`    |

---

## Project Structure

```
.
├── app/
│   ├── main.py             # FastAPI app, lifespan hooks, Jinja2 filters
│   ├── database.py         # SQLite schema, CRUD helpers, ranking logic
│   ├── scraper.py          # CSV loader, Wikipedia scraper, normalisation
│   └── routers/
│       ├── pages.py        # HTML routes (home, result, visa-free, ranking)
│       └── api.py          # JSON API + /scrape-all endpoint
├── data/
│   ├── countries.json      # 196 countries — ISO code, name, nationality, slug
│   ├── documents.json      # Default document checklists by visa type
│   └── popular_pairs.json  # Top 20 most-searched pairs (used by seed.py)
├── templates/              # Jinja2 HTML templates
│   ├── base.html           # Layout, inline critical CSS, ad slots
│   ├── index.html          # Homepage — search form + popular searches
│   ├── result.html         # Visa result page — verdict, docs, FAQ, related
│   ├── visa_free.html      # All destinations for one passport
│   ├── passport_ranking.html # Global passport strength table
│   └── 404.html
├── static/
│   ├── css/style.css       # Full stylesheet
│   └── js/main.js          # Autocomplete component
├── seed.py                 # One-time seed script
├── requirements.txt
└── render.yaml             # Render deployment config
```

---

## Key URLs

| URL | Description |
|-----|-------------|
| `/` | Homepage with search |
| `/visa/{passport-slug}/{destination-slug}` | Visa result page |
| `/visa-free-countries/{CODE}` | All destinations for a passport |
| `/passport-ranking` | Global passport strength table |
| `/sitemap.xml` | XML sitemap (all visa pair pages) |
| `/robots.txt` | Robots file |
| `POST /api/scrape-all` | Trigger bulk Wikipedia scrape (background) |
| `POST /api/scrape/{CODE}` | Scrape one passport country |
| `GET /api/visa/{PCODE}/{DCODE}` | Raw JSON visa data |
| `GET /api/search?q=france` | Country search for autocomplete |

---

## Bulk Scraping

To pre-populate Wikipedia data for the top 50 passport countries:

```bash
# Via seed script (recommended for first run)
python seed.py

# Via API (runs in background, server must be running)
curl -X POST "http://localhost:8000/api/scrape-all"

# With optional security key (set SCRAPE_KEY in .env)
curl -X POST "http://localhost:8000/api/scrape-all?key=your-secret-key"
```

---

## Deploy to Render (Free Tier)

1. Push this folder to a GitHub repository.
2. In the Render dashboard → **New Web Service** → connect the repo.
3. Set the following in Render's **Environment** tab:
   - `DB_PATH` = `/data/visa_data.db`
   - `BASE_URL` = `https://your-custom-domain.com`
   - `ADSENSE_ID` = `ca-pub-XXXXXXXXXXXXXXXXXX`
4. Under **Disks**, add a persistent disk mounted at `/data` (1 GB is sufficient).
5. Render will use the `render.yaml` config automatically.
6. **First boot** downloads the Passport Index CSV (~30 seconds) and builds the DB.
   Subsequent restarts skip the download and start in ~5 seconds.

---

## AdSense Setup

1. Create an AdSense account and get your publisher ID (`ca-pub-XXXXXXXXXX`).
2. Set `ADSENSE_ID` in your environment.
3. Replace the placeholder slot IDs in `templates/base.html` and `templates/result.html`:
   - `LEADERBOARD_SLOT_ID` → your leaderboard ad unit slot ID
   - `RECTANGLE_SLOT_ID` → your rectangle ad unit slot ID
   - `MOBILE_RECT_SLOT_ID` → your mobile rectangle slot ID

---

## Data Sources

| Source | What it provides |
|--------|-----------------|
| [Passport Index Dataset](https://github.com/ilyankou/passport-index-dataset) | Baseline visa type for ~37,000 country pairs (MIT licence) |
| Wikipedia | On-demand detailed notes, duration, and official source URLs |
| Internal computation | Passport strength rankings (computed from live DB data) |

---

## SEO Features Implemented

- ✅ Unique `<title>` per page: *"Do Nigerian Citizens Need a Visa for the United States? (2026)"*
- ✅ Unique `<meta description>` per page
- ✅ `<link rel="canonical">` on every page
- ✅ H1 matches natural search intent: *"Do [Nationality] Citizens Need a Visa to Visit [Country]?"*
- ✅ **FAQPage** JSON-LD schema with 4–5 questions per result page
- ✅ **BreadcrumbList** JSON-LD schema
- ✅ **WebSite** JSON-LD schema with `SearchAction`
- ✅ Open Graph tags
- ✅ `/sitemap.xml` — lists all visa pair URLs + passport pages
- ✅ `/robots.txt` — allows all crawlers, references sitemap
- ✅ Inline critical CSS — fast LCP
- ✅ Async full-stylesheet load — no render-blocking CSS
- ✅ `<script defer>` for JS
- ✅ Mobile-responsive layout (tested at 320px, 768px, 1200px)
- ✅ `aria-label` and `role` attributes for accessibility
