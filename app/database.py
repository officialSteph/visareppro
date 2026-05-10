from __future__ import annotations

import json
import sqlite3
import os
from datetime import datetime, timedelta

DB_PATH = os.getenv("DB_PATH", "visa_data.db")
CACHE_TTL_DAYS = int(os.getenv("CACHE_TTL_DAYS", "7"))


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_db()
    with conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS countries (
                code TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                nationality TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                wiki_adj TEXT DEFAULT '',
                flag TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS visa_requirements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                passport_code TEXT NOT NULL,
                destination_code TEXT NOT NULL,
                requirement TEXT NOT NULL,
                duration TEXT,
                documents TEXT,
                notes TEXT,
                official_url TEXT,
                source TEXT DEFAULT 'passport_index',
                last_updated TEXT DEFAULT (datetime('now')),
                UNIQUE(passport_code, destination_code)
            );

            CREATE TABLE IF NOT EXISTS passport_rankings (
                country_code TEXT PRIMARY KEY,
                rank INTEGER,
                visa_free_score INTEGER,
                visa_on_arrival_score INTEGER,
                total_score INTEGER,
                last_updated TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS wiki_scraped (
                passport_code TEXT PRIMARY KEY,
                scraped_at TEXT DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_visa_passport
                ON visa_requirements(passport_code);
            CREATE INDEX IF NOT EXISTS idx_visa_destination
                ON visa_requirements(destination_code);
            CREATE INDEX IF NOT EXISTS idx_visa_req_type
                ON visa_requirements(requirement);
        """)
    conn.close()


# ── Countries ─────────────────────────────────────────────────────────────────

def upsert_country(code: str, name: str, nationality: str, slug: str,
                   wiki_adj: str, flag: str = ""):
    conn = get_db()
    with conn:
        conn.execute(
            """INSERT INTO countries (code, name, nationality, slug, wiki_adj, flag)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(code) DO UPDATE SET
                 name=excluded.name,
                 nationality=excluded.nationality,
                 slug=excluded.slug,
                 wiki_adj=excluded.wiki_adj,
                 flag=excluded.flag""",
            (code, name, nationality, slug, wiki_adj, flag),
        )
    conn.close()


def get_all_countries() -> list[dict]:
    conn = get_db()
    rows = conn.execute("SELECT * FROM countries ORDER BY name").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_country_by_slug(slug: str) -> dict | None:
    conn = get_db()
    row = conn.execute("SELECT * FROM countries WHERE slug=?", (slug,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_country_by_code(code: str) -> dict | None:
    conn = get_db()
    row = conn.execute("SELECT * FROM countries WHERE code=?", (code,)).fetchone()
    conn.close()
    return dict(row) if row else None


def search_countries(query: str, limit: int = 10) -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM countries WHERE name LIKE ? ORDER BY name LIMIT ?",
        (f"%{query}%", limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Visa Requirements ─────────────────────────────────────────────────────────

def upsert_visa(
    passport_code: str,
    destination_code: str,
    requirement: str,
    duration: str | None = None,
    documents: list[str] | None = None,
    notes: str | None = None,
    official_url: str | None = None,
    source: str = "passport_index",
):
    docs_json = json.dumps(documents) if documents else None
    conn = get_db()
    with conn:
        conn.execute(
            """INSERT INTO visa_requirements
                 (passport_code, destination_code, requirement, duration,
                  documents, notes, official_url, source, last_updated)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(passport_code, destination_code) DO UPDATE SET
                 requirement=excluded.requirement,
                 duration=COALESCE(excluded.duration, duration),
                 documents=COALESCE(excluded.documents, documents),
                 notes=COALESCE(excluded.notes, notes),
                 official_url=COALESCE(excluded.official_url, official_url),
                 source=excluded.source,
                 last_updated=datetime('now')""",
            (passport_code, destination_code, requirement, duration,
             docs_json, notes, official_url, source),
        )
    conn.close()


def get_visa(passport_code: str, destination_code: str) -> dict | None:
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM visa_requirements WHERE passport_code=? AND destination_code=?",
        (passport_code, destination_code),
    ).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    if d.get("documents"):
        try:
            d["documents"] = json.loads(d["documents"])
        except (ValueError, TypeError):
            d["documents"] = []
    return d


def is_visa_stale(passport_code: str, destination_code: str) -> bool:
    conn = get_db()
    row = conn.execute(
        "SELECT last_updated FROM visa_requirements WHERE passport_code=? AND destination_code=?",
        (passport_code, destination_code),
    ).fetchone()
    conn.close()
    if not row or not row["last_updated"]:
        return True
    try:
        updated = datetime.fromisoformat(row["last_updated"])
        return datetime.utcnow() - updated > timedelta(days=CACHE_TTL_DAYS)
    except ValueError:
        return True


def count_visa_records() -> int:
    conn = get_db()
    n = conn.execute("SELECT COUNT(*) FROM visa_requirements").fetchone()[0]
    conn.close()
    return n


def get_all_visa_pairs() -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        "SELECT passport_code, destination_code FROM visa_requirements"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_visa_free_destinations(passport_code: str) -> dict[str, list[dict]]:
    """Return dict grouped by requirement type for this passport."""
    conn = get_db()
    rows = conn.execute(
        """SELECT v.destination_code, v.requirement, v.duration,
                  c.name, c.slug, c.flag
           FROM visa_requirements v
           JOIN countries c ON c.code = v.destination_code
           WHERE v.passport_code = ?
           ORDER BY c.name""",
        (passport_code,),
    ).fetchall()
    conn.close()

    groups: dict[str, list[dict]] = {
        "visa_free": [],
        "visa_on_arrival": [],
        "e_visa": [],
        "visa_required": [],
        "no_admission": [],
    }
    for r in rows:
        d = dict(r)
        req = d["requirement"]
        if req in groups:
            groups[req].append(d)
    return groups


# ── Passport Rankings ─────────────────────────────────────────────────────────

def compute_and_save_rankings():
    """Compute passport strength from visa_requirements and upsert into rankings."""
    conn = get_db()
    with conn:
        conn.execute("DELETE FROM passport_rankings")
        conn.execute("""
            INSERT INTO passport_rankings (country_code, rank, visa_free_score,
                                           visa_on_arrival_score, total_score, last_updated)
            SELECT
                passport_code AS country_code,
                ROW_NUMBER() OVER (ORDER BY
                    SUM(CASE WHEN requirement = 'visa_free' THEN 1 ELSE 0 END) +
                    SUM(CASE WHEN requirement = 'visa_on_arrival' THEN 1 ELSE 0 END) DESC
                ) AS rank,
                SUM(CASE WHEN requirement = 'visa_free' THEN 1 ELSE 0 END) AS visa_free_score,
                SUM(CASE WHEN requirement = 'visa_on_arrival' THEN 1 ELSE 0 END) AS visa_on_arrival_score,
                SUM(CASE WHEN requirement IN ('visa_free','visa_on_arrival') THEN 1 ELSE 0 END) AS total_score,
                datetime('now')
            FROM visa_requirements
            GROUP BY passport_code
            ORDER BY total_score DESC
        """)
    conn.close()


def get_passport_rankings(limit: int = 100) -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        """SELECT r.rank, r.country_code, r.visa_free_score, r.visa_on_arrival_score,
                  r.total_score, c.name, c.nationality, c.slug, c.flag
           FROM passport_rankings r
           JOIN countries c ON c.code = r.country_code
           ORDER BY r.rank ASC
           LIMIT ?""",
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_passport_rank(code: str) -> dict | None:
    conn = get_db()
    row = conn.execute(
        """SELECT r.rank, r.visa_free_score, r.visa_on_arrival_score, r.total_score
           FROM passport_rankings r WHERE r.country_code = ?""",
        (code,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


# ── Wiki scrape cache ─────────────────────────────────────────────────────────

def is_wiki_scraped(passport_code: str) -> bool:
    conn = get_db()
    row = conn.execute(
        """SELECT scraped_at FROM wiki_scraped WHERE passport_code=?""",
        (passport_code,),
    ).fetchone()
    conn.close()
    if not row:
        return False
    try:
        scraped = datetime.fromisoformat(row["scraped_at"])
        return datetime.utcnow() - scraped <= timedelta(days=CACHE_TTL_DAYS)
    except ValueError:
        return False


def mark_wiki_scraped(passport_code: str):
    conn = get_db()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO wiki_scraped (passport_code, scraped_at) "
            "VALUES (?, datetime('now'))",
            (passport_code,),
        )
    conn.close()
