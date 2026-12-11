"""Automatic Future-Proof Release Sync Engine for CineWrapped.

Keeps CineWrapped continuously up to date with:
  1. Dynamic date-driven release_status (NEVER hardcoded years):
     - release_date > today                -> 'upcoming'
     - today - 150d <= release_date <= today -> 'new_release'
     - release_date < today - 150d         -> 'released'
  2. Live Wikipedia Annual Film Lists parser across Telugu, Hindi, Tamil,
     Malayalam, Kannada, and American/World cinema for any year(s) — e.g. the
     entire current decade (2020..today.year+1) AND automatic ongoing sync for
     [today.year, today.year + 1] every 6 hours so future movies appear
     automatically as they are announced and transition to New Releases the day
     they hit theatres.
  3. Optional server-side TMDB live sync whenever TMDB_API_KEY is set in .env.
  4. Fast 40-title batch Wikipedia pageimages + intro extract enrichment so
     real official theatrical posters and synopses populate with minimal HTTP calls.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any

from .config import COUNTRY_CATALOG, LANGUAGE_CATALOG, REAL_POSTERS_DIR
from .database import db_session
from .poster_service import _http_json, resolve_and_cache_real_poster
from .tmdb_service import is_tmdb_configured, sync_startup_tmdb_releases

SYNC_INTERVAL_SECONDS = 6 * 3600  # Automatically re-sync every 6 hours

_SYNC_LOCK = threading.Lock()
_SCHEDULER_STARTED = False

_SYNC_RUNTIME_STATE: dict[str, Any] = {
    "status": "idle",
    "last_synced_at": "",
    "years_synced": [],
    "added": 0,
    "updated": 0,
    "posters_cached": 0,
    "auto_sync_interval_hours": 6,
    "tmdb_enabled": False,
}

MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# Annual Wikipedia film list templates (automatically roll forward every year!)
ANNUAL_LIST_SOURCES: list[dict[str, str]] = [
    {"template": "List_of_Telugu_films_of_{year}", "lang": "te", "country": "IN", "industry": "Tollywood", "fmt": "indian"},
    {"template": "List_of_Hindi_films_of_{year}", "lang": "hi", "country": "IN", "industry": "Bollywood", "fmt": "indian"},
    {"template": "List_of_Tamil_films_of_{year}", "lang": "ta", "country": "IN", "industry": "Kollywood", "fmt": "indian"},
    {"template": "List_of_Malayalam_films_of_{year}", "lang": "ml", "country": "IN", "industry": "Mollywood", "fmt": "indian"},
    {"template": "List_of_Kannada_films_of_{year}", "lang": "kn", "country": "IN", "industry": "Sandalwood", "fmt": "indian"},
    {"template": "List_of_American_films_of_{year}", "lang": "en", "country": "US", "industry": "World", "fmt": "american"},
]


def compute_release_status(release_date: str | None, today: date | None = None) -> str:
    """Dynamically classify a movie relative to today's calendar date (never hardcoded years)."""
    ref = today or date.today()
    raw = (release_date or "").strip()
    if len(raw) >= 10:
        try:
            rd = date.fromisoformat(raw[:10])
            if rd > ref:
                return "upcoming"
            if rd >= ref - timedelta(days=150):
                return "new_release"
            return "released"
        except ValueError:
            pass
    if len(raw) >= 4 and raw[:4].isdigit():
        yr = int(raw[:4])
        if yr > ref.year:
            return "upcoming"
        if yr == ref.year:
            return "new_release"
    return "released"


class _WikiTableParser(HTMLParser):
    """Stdlib HTML parser for Wikipedia film release tables preserving rowspan & clean cast separators."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[dict[str, Any]]]] = []
        self._table_depth = 0
        self._cur_table: list[list[dict[str, Any]]] | None = None
        self._cur_row: list[dict[str, Any]] | None = None
        self._cur_cell: dict[str, Any] | None = None
        self._in_sup = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = dict(attrs)
        if tag == "table":
            cls = ad.get("class") or ""
            if "wikitable" in cls and self._table_depth == 0:
                self._table_depth = 1
                self._cur_table = []
                self.tables.append(self._cur_table)
            elif self._table_depth > 0:
                self._table_depth += 1
        elif self._table_depth == 1:
            if tag == "tr":
                self._cur_row = []
                if self._cur_table is not None:
                    self._cur_table.append(self._cur_row)
            elif tag in ("th", "td") and self._cur_row is not None:
                rs_raw = str(ad.get("rowspan") or "1").strip()
                cs_raw = str(ad.get("colspan") or "1").strip()
                rowspan = int(rs_raw) if rs_raw.isdigit() and int(rs_raw) > 0 else 1
                colspan = int(cs_raw) if cs_raw.isdigit() and int(cs_raw) > 0 else 1
                self._cur_cell = {
                    "tag": tag,
                    "rowspan": rowspan,
                    "colspan": colspan,
                    "parts": [],
                    "links": [],
                }
                self._cur_row.append(self._cur_cell)
            elif tag == "sup" and self._cur_cell is not None:
                self._in_sup += 1
            elif tag == "br" and self._cur_cell is not None:
                self._cur_cell["parts"].append(", ")
            elif tag == "li" and self._cur_cell is not None:
                if self._cur_cell["parts"]:
                    self._cur_cell["parts"].append(", ")
            elif tag == "a" and self._cur_cell is not None and self._in_sup == 0:
                href = ad.get("href") or ""
                if href.startswith("/wiki/") and ":" not in href[6:] and "redlink=1" not in href:
                    slug = urllib.parse.unquote(href[6:].split("#", 1)[0])
                    if slug:
                        self._cur_cell["links"].append(slug)

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._table_depth > 0:
            self._table_depth -= 1
            if self._table_depth == 0:
                self._cur_table = None
        elif self._table_depth == 1:
            if tag == "sup" and self._in_sup > 0:
                self._in_sup -= 1
            elif tag in ("th", "td"):
                self._cur_cell = None
            elif tag == "tr":
                self._cur_row = None

    def handle_data(self, data: str) -> None:
        if self._table_depth == 1 and self._cur_cell is not None and self._in_sup == 0:
            self._cur_cell["parts"].append(data)


def _clean_text(parts: list[str]) -> str:
    txt = "".join(parts)
    txt = re.sub(r"\[[^\]]+\]", "", txt)
    txt = re.sub(r"\s*,\s*,+", ", ", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" ,;†‡*")
    return txt


def _expand_table_grid(rows: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
    """Resolve HTML rowspans/colspans into an aligned 2D grid of cell dictionaries."""
    grid: list[list[dict[str, Any]]] = []
    active_spans: dict[int, tuple[int, dict[str, Any]]] = {}

    for row in rows:
        out_row: list[dict[str, Any]] = []
        col = 0
        cell_iter = iter(row)

        def fill_active() -> None:
            nonlocal col
            while col in active_spans:
                rem, cell = active_spans[col]
                out_row.append(cell)
                if rem <= 1:
                    del active_spans[col]
                else:
                    active_spans[col] = (rem - 1, cell)
                col += 1

        fill_active()
        for cell in cell_iter:
            fill_active()
            rs = cell["rowspan"]
            cs = cell["colspan"]
            for _ in range(cs):
                out_row.append(cell)
                if rs > 1:
                    active_spans[col] = (rs - 1, cell)
                col += 1
        fill_active()
        if out_row:
            grid.append(out_row)
    return grid


def _parse_american_cast_crew(raw: str) -> tuple[str, str]:
    """Parse Wikipedia's 'Director (director/screenplay); Cast1, Cast2, Cast3' format."""
    text = raw.strip()
    if not text:
        return "", ""
    director = ""
    cast = ""
    parts = [p.strip() for p in text.split(";") if p.strip()]
    dir_matches = re.findall(r"([A-Z][A-Za-z.\-'\s,]+?)\s*\([^)]*director[^)]*\)", text, flags=re.IGNORECASE)
    if dir_matches:
        director = dir_matches[0].strip(" ,;")[:90]
    if len(parts) >= 2:
        # Last semicolon-separated segment is normally the cast list
        candidate = parts[-1]
        if "(" not in candidate or "voice" in candidate.lower():
            cast = re.sub(r"\([^)]*\)", "", candidate)
            names = [n.strip(" ,;") for n in cast.split(",") if 2 <= len(n.strip()) <= 40]
            cast = ", ".join(names[:5])
    return director, cast


def parse_wikipedia_annual_films(
    page_title: str,
    year: int,
    lang: str,
    country: str,
    industry: str,
    fmt: str = "indian",
    max_films: int = 120,
) -> list[dict[str, Any]]:
    """Fetch and parse an annual Wikipedia film list page into structured movie records."""
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {
            "action": "parse",
            "page": page_title,
            "prop": "text",
            "redirects": 1,
            "format": "json",
        }
    )
    data = _http_json(url, timeout=12)
    html_body = ((data or {}).get("parse") or {}).get("text", {}).get("*", "")
    if not html_body:
        return []

    parser = _WikiTableParser()
    parser.feed(html_body)

    # First check if table 0 is a Box Office / Highest-Grossing leaderboard to boost blockbusters
    top_gross_rank: dict[str, int] = {}
    parsed_films: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    for table in parser.tables:
        if len(table) < 2:
            continue
        headers = [_clean_text(c["parts"]).lower() for c in table[0]]
        if not headers:
            continue

        # Detect Top Grossing table for popularity boost
        if any("gross" in h or "rank" in h for h in headers) and any("title" in h or "film" in h for h in headers):
            title_idx = next((i for i, h in enumerate(headers) if "title" in h or "film" in h), 1)
            for rank_i, row in enumerate(table[1:16], start=1):
                if len(row) > title_idx:
                    t = _clean_text(row[title_idx]["parts"]).lower()
                    if t:
                        top_gross_rank[t] = rank_i
            continue

        # Detect Release Schedule table (must have Opening/Release + Title)
        has_opening = any(h.startswith("opening") or "release" in h or h == "date" for h in headers)
        has_title = any("title" in h or h == "film" for h in headers)
        if not (has_opening and has_title):
            continue

        grid = _expand_table_grid(table[1:])
        cur_month: int | None = None
        cur_day: int | None = None

        for row in grid:
            if len(row) < 4:
                continue
            # Identify month/day/title/director/cast columns robustly
            # Wikipedia often formats vertical months as J<br>A<br>N -> "J, A, N"
            c0 = _clean_text(row[0]["parts"])
            c1 = _clean_text(row[1]["parts"])
            c0_alpha = re.sub(r"[^a-z]", "", c0.lower())
            c1_digits = re.sub(r"[^0-9]", "", c1)

            m_num = MONTH_MAP.get(c0_alpha)
            if m_num:
                cur_month = m_num
                if c1_digits and 1 <= int(c1_digits) <= 31:
                    cur_day = int(c1_digits)
                else:
                    cur_day = None
                title_col = 2
            elif c0.isdigit() and 1 <= int(c0) <= 31:
                cur_day = int(c0)
                title_col = 1
            else:
                # Try parsing inline month + day in col 0 (e.g. "14 February")
                dm = re.search(r"([A-Za-z]+)\s+(\d{1,2})|(\d{1,2})\s+([A-Za-z]+)", c0)
                if dm:
                    m_txt = (dm.group(1) or dm.group(4) or "").lower()
                    d_txt = dm.group(2) or dm.group(3) or ""
                    if m_txt in MONTH_MAP and d_txt.isdigit():
                        cur_month = MONTH_MAP[m_txt]
                        cur_day = int(d_txt)
                title_col = 2 if (c1_digits and 1 <= int(c1_digits) <= 31 and not row[1]["links"]) else 1

            if len(row) <= title_col:
                continue

            title_cell = row[title_col]
            title = _clean_text(title_cell["parts"])
            if not title or len(title) < 2 or len(title) > 140:
                continue
            if title.lower() in ("title", "tba", "untitled", "tbd", "opening", "ref", "notes"):
                continue
            # Reject stray day numbers (1..31) that have no wiki article link
            if title.isdigit() and not title_cell["links"]:
                continue

            wiki_slug = title_cell["links"][0] if title_cell["links"] else ""
            # Prioritize films with a real Wikipedia article (keeps catalog high-quality & poster-rich)
            if not wiki_slug and year <= date.today().year:
                continue

            key = title.lower()
            if key in seen_titles:
                continue
            seen_titles.add(key)

            director = ""
            cast_members = ""
            if fmt == "american":
                crew_col = title_col + 2 if len(row) > title_col + 2 else title_col + 1
                if len(row) > crew_col:
                    director, cast_members = _parse_american_cast_crew(_clean_text(row[crew_col]["parts"]))
            else:
                if len(row) > title_col + 1:
                    director = _clean_text(row[title_col + 1]["parts"])[:90]
                if len(row) > title_col + 2:
                    raw_cast = _clean_text(row[title_col + 2]["parts"])
                    names = [n.strip(" ,;") for n in raw_cast.split(",") if 2 <= len(n.strip()) <= 42]
                    cast_members = ", ".join(names[:6])

            if cur_month and cur_day:
                try:
                    rdate = date(year, cur_month, cur_day).isoformat()
                except ValueError:
                    rdate = f"{year}-{cur_month:02d}-01"
            elif cur_month:
                rdate = f"{year}-{cur_month:02d}-01"
            else:
                rdate = f"{year}-06-01"

            rank = top_gross_rank.get(key)
            base_pop = 96.0 - (rank * 0.8) if rank else (86.0 if year >= date.today().year else 76.0)
            if cast_members:
                base_pop += 1.5
            if wiki_slug:
                base_pop += 1.0

            parsed_films.append(
                {
                    "title": title,
                    "release_date": rdate,
                    "release_year": year,
                    "release_status": compute_release_status(rdate),
                    "language": lang,
                    "language_name": LANGUAGE_CATALOG.get(lang, lang.upper()),
                    "country": country,
                    "country_name": COUNTRY_CATALOG.get(country, country),
                    "industry": industry,
                    "director": director,
                    "cast_members": cast_members,
                    "wiki_slug": wiki_slug,
                    "popularity": round(min(base_pop, 98.5), 1),
                    "is_top_gross": bool(rank),
                }
            )

    # Sort so top grossing & newest/soonest releases keep priority when capping per list
    parsed_films.sort(key=lambda x: (-int(x["is_top_gross"]), -x["popularity"], x["release_date"]))
    return parsed_films[:max_films]


def _batch_fetch_wiki_posters_and_overviews(slugs: list[str]) -> dict[str, dict[str, str]]:
    """Query up to 40 Wikipedia slugs per HTTP call for official theatrical poster thumbnails + intro text."""
    results: dict[str, dict[str, str]] = {}
    unique = [s for s in dict.fromkeys(slugs) if s]
    for i in range(0, len(unique), 40):
        chunk = unique[i : i + 40]
        url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {
                "action": "query",
                "titles": "|".join(chunk),
                "prop": "pageimages|extracts",
                "piprop": "thumbnail",
                "pilicense": "any",
                "pithumbsize": 420,
                "exintro": 1,
                "explaintext": 1,
                "exsentences": 3,
                "redirects": 1,
                "format": "json",
            }
        )
        data = _http_json(url, timeout=12)
        query = (data or {}).get("query") or {}

        # Map normalized/redirected titles back to our requested slugs
        norm_map: dict[str, str] = {}
        for item in query.get("normalized", []):
            norm_map[item["to"]] = item["from"]
        redir_map: dict[str, str] = {}
        for item in query.get("redirects", []):
            redir_map[item["to"]] = item["from"]

        for page in (query.get("pages") or {}).values():
            if "missing" in page:
                continue
            ptitle = page.get("title") or ""
            thumb = (page.get("thumbnail") or {}).get("source") or ""
            if thumb.lower().endswith(".svg"):
                thumb = ""
            extract = (page.get("extract") or "").strip()
            if len(extract) > 480:
                snip = extract[:480]
                dot = snip.rfind(". ")
                extract = snip[: dot + 1] if dot >= 180 else snip.rsplit(" ", 1)[0] + "…"

            meta = {"poster_url": thumb, "overview": extract}
            # Register under page title, space->underscore, and any original alias
            keys = {ptitle, ptitle.replace(" ", "_")}
            if ptitle in redir_map:
                src = redir_map[ptitle]
                keys.add(src)
                keys.add(src.replace(" ", "_"))
                if src in norm_map:
                    keys.add(norm_map[src])
            if ptitle in norm_map:
                keys.add(norm_map[ptitle])
            for k in keys:
                results[k] = meta
    return results


def _ensure_sync_state_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sync_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            last_synced_at TEXT DEFAULT '',
            years_synced TEXT DEFAULT '[]',
            added_count INTEGER DEFAULT 0,
            updated_count INTEGER DEFAULT 0
        )
        """
    )


_SYNC_STATUS_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_SYNC_STATUS_TTL_SECONDS = 120.0


def invalidate_sync_status_cache() -> None:
    _SYNC_STATUS_CACHE["ts"] = 0.0
    _SYNC_STATUS_CACHE["data"] = None


def refresh_all_release_statuses(today: date | None = None) -> int:
    """Recompute release_status server-side in a single SQL UPDATE (zero row transfer over WAN)."""
    ref = today or date.today()
    today_str = ref.isoformat()
    recent_cutoff = (ref - timedelta(days=150)).isoformat()
    cur_yr = str(ref.year)
    expected_expr = """
        CASE
            WHEN LENGTH(TRIM(COALESCE(release_date, ''))) >= 10 THEN
                CASE
                    WHEN SUBSTR(TRIM(release_date), 1, 10) > ? THEN 'upcoming'
                    WHEN SUBSTR(TRIM(release_date), 1, 10) >= ? THEN 'new_release'
                    ELSE 'released'
                END
            WHEN LENGTH(TRIM(COALESCE(release_date, ''))) >= 4 THEN
                CASE
                    WHEN SUBSTR(TRIM(release_date), 1, 4) > ? THEN 'upcoming'
                    WHEN SUBSTR(TRIM(release_date), 1, 4) = ? THEN 'new_release'
                    ELSE 'released'
                END
            ELSE 'released'
        END
    """
    params = (today_str, recent_cutoff, cur_yr, cur_yr, today_str, recent_cutoff, cur_yr, cur_yr)
    with db_session() as conn:
        cur = conn.execute(
            f"""
            UPDATE movies
            SET release_status = {expected_expr}
            WHERE release_status IS NULL OR release_status != ({expected_expr})
            """,
            params,
        )
        changed = int(cur.rowcount or 0)
    if changed > 0:
        invalidate_sync_status_cache()
    return changed


def sync_releases_for_years(
    years: list[int] | None = None,
    *,
    max_per_list: int = 80,
    cache_priority_posters: bool = True,
) -> dict[str, Any]:
    """Pull & upsert movies for the given years across Indian & World cinema + cache official posters."""
    today = date.today()
    target_years = years or [today.year, today.year + 1]

    if not _SYNC_LOCK.acquire(blocking=False):
        return {**_SYNC_RUNTIME_STATE, "note": "Sync already running"}

    _SYNC_RUNTIME_STATE["status"] = "syncing"
    added = 0
    updated = 0
    posters_cached = 0
    priority_poster_ids: list[int] = []

    try:
        # 1. Always refresh release_status for existing movies relative to TODAY first
        refresh_all_release_statuses(today)

        # 2. If server-side TMDB key is configured, sync TMDB live releases too
        if is_tmdb_configured():
            try:
                sync_startup_tmdb_releases()
                _SYNC_RUNTIME_STATE["tmdb_enabled"] = True
            except Exception:
                pass

        # 3. Parse live Wikipedia annual film lists across all industries for target_years
        all_candidates: list[dict[str, Any]] = []
        jobs: list[tuple[dict[str, str], int]] = [
            (src, yr) for yr in target_years for src in ANNUAL_LIST_SOURCES
        ]

        with ThreadPoolExecutor(max_workers=4) as pool:
            fut_map = {
                pool.submit(
                    parse_wikipedia_annual_films,
                    src["template"].format(year=yr),
                    yr,
                    src["lang"],
                    src["country"],
                    src["industry"],
                    src["fmt"],
                    max_per_list,
                ): (src["industry"], yr)
                for src, yr in jobs
            }
            for fut in as_completed(fut_map):
                try:
                    all_candidates.extend(fut.result())
                except Exception:
                    continue

        # 4. Batch-fetch official poster URLs + intro overviews (40 slugs per HTTP request!)
        slugs = [c["wiki_slug"] for c in all_candidates if c.get("wiki_slug")]
        wiki_meta = _batch_fetch_wiki_posters_and_overviews(slugs)

        # 5. Upsert into SQLite cleanly (updating release dates/casts on existing records, inserting new ones)
        with db_session() as conn:
            _ensure_sync_state_table(conn)
            for item in all_candidates:
                slug = item.get("wiki_slug") or ""
                meta = wiki_meta.get(slug) or wiki_meta.get(slug.replace("_", " ")) or {}
                poster_url = meta.get("poster_url") or ""
                overview = meta.get("overview") or ""

                # For older years or huge lists, keep films that have either a real poster or top-grossing status
                # Always keep ALL upcoming films (> today) and recent new releases so users can track them!
                if item["release_status"] == "released" and not poster_url and not item["is_top_gross"]:
                    continue

                existing = conn.execute(
                    "SELECT id, source, overview, poster_url, director, cast_members, popularity FROM movies WHERE LOWER(title) = LOWER(?) AND (release_year = ? OR ABS(COALESCE(release_year, ?) - ?) <= 1)",
                    (item["title"], item["release_year"], item["release_year"], item["release_year"]),
                ).fetchone()

                if existing:
                    mid = int(existing["id"])
                    # Keep hand-curated seed overviews/popularity when stronger, but update release_date & status!
                    new_overview = existing["overview"] if len(existing["overview"] or "") >= 60 else (overview or existing["overview"] or "")
                    new_dir = existing["director"] or item["director"]
                    new_cast = existing["cast_members"] if len(existing["cast_members"] or "") >= len(item["cast_members"]) else item["cast_members"]
                    new_poster = existing["poster_url"] or poster_url
                    new_pop = max(float(existing["popularity"] or 0.0), float(item["popularity"]))
                    conn.execute(
                        """
                        UPDATE movies
                        SET release_date = CASE WHEN ? != '' THEN ? ELSE release_date END,
                            release_year = ?,
                            release_status = ?,
                            director = ?,
                            cast_members = ?,
                            overview = ?,
                            poster_url = ?,
                            wiki_slug = CASE WHEN ? != '' THEN ? ELSE wiki_slug END,
                            popularity = ?
                        WHERE id = ?
                        """,
                        (
                            item["release_date"],
                            item["release_date"],
                            item["release_year"],
                            item["release_status"],
                            new_dir,
                            new_cast,
                            new_overview,
                            new_poster,
                            slug,
                            slug,
                            new_pop,
                            mid,
                        ),
                    )
                    updated += 1
                    if item["release_status"] in ("new_release", "upcoming") and poster_url:
                        priority_poster_ids.append(mid)
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO movies (
                            title, original_title, release_date, release_year, release_status,
                            language, language_name, country, country_name, industry, certificate,
                            director, cast_members, genres, overview, poster_url, wiki_slug,
                            popularity, source
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'UA', ?, ?, ?, ?, ?, ?, ?, 'auto_sync')
                        """,
                        (
                            item["title"],
                            item["title"],
                            item["release_date"],
                            item["release_year"],
                            item["release_status"],
                            item["language"],
                            item["language_name"],
                            item["country"],
                            item["country_name"],
                            item["industry"],
                            item["director"],
                            item["cast_members"],
                            json.dumps(["Drama"]),
                            overview,
                            poster_url,
                            slug,
                            item["popularity"],
                        ),
                    )
                    mid = int(cur.lastrowid)
                    added += 1
                    if (item["release_status"] in ("new_release", "upcoming") or item["is_top_gross"]) and poster_url:
                        priority_poster_ids.append(mid)

            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                """
                INSERT INTO sync_state (id, last_synced_at, years_synced, added_count, updated_count)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    last_synced_at = excluded.last_synced_at,
                    years_synced = excluded.years_synced,
                    added_count = excluded.added_count,
                    updated_count = excluded.updated_count
                """,
                (now_iso, json.dumps(target_years), added, updated),
            )

        # 6. Cache real official JPEG posters on disk for priority New Releases & Upcoming Films
        if cache_priority_posters and priority_poster_ids:
            uniq_ids = list(dict.fromkeys(priority_poster_ids))
            with db_session() as conn:
                placeholders = ",".join("?" for _ in uniq_ids)
                prows = conn.execute(
                    f"SELECT id, tmdb_id, title, release_year, language_name, wiki_slug, poster_url FROM movies WHERE id IN ({placeholders})",
                    uniq_ids,
                ).fetchall()
            need = [dict(r) for r in prows if not (REAL_POSTERS_DIR / f"movie_{r['id']}.jpg").is_file() and r["poster_url"]]

            def _cache_one(r: dict[str, Any]) -> bool:
                raw = resolve_and_cache_real_poster(
                    movie_id=r["id"],
                    title=r["title"],
                    year=r["release_year"],
                    language_name=r["language_name"],
                    wiki_slug=r["wiki_slug"] or "",
                    existing_url=r["poster_url"] or "",
                    tmdb_id=r["tmdb_id"],
                )
                return bool(raw)

            with ThreadPoolExecutor(max_workers=4) as pool:
                for ok in pool.map(_cache_one, need[:120]):
                    if ok:
                        posters_cached += 1

        _SYNC_RUNTIME_STATE.update(
            {
                "status": "idle",
                "last_synced_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "years_synced": target_years,
                "added": added,
                "updated": updated,
                "posters_cached": posters_cached,
                "tmdb_enabled": is_tmdb_configured(),
            }
        )
        invalidate_sync_status_cache()
        return dict(_SYNC_RUNTIME_STATE)
    finally:
        _SYNC_RUNTIME_STATE["status"] = "idle"
        _SYNC_LOCK.release()


def get_sync_status() -> dict[str, Any]:
    now_mono = time.monotonic()
    today_str = date.today().isoformat()
    cached = _SYNC_STATUS_CACHE.get("data")
    if (
        cached is not None
        and cached.get("today") == today_str
        and (now_mono - float(_SYNC_STATUS_CACHE.get("ts") or 0.0)) < _SYNC_STATUS_TTL_SECONDS
    ):
        return {**cached, "status": _SYNC_RUNTIME_STATE["status"]}

    with db_session() as conn:
        row = conn.execute("SELECT last_synced_at, years_synced, added_count, updated_count FROM sync_state WHERE id = 1").fetchone()
        counts = conn.execute(
            """
            SELECT COUNT(*) AS total_movies,
                   SUM(CASE WHEN release_date > ? THEN 1 ELSE 0 END) AS upcoming_cnt,
                   SUM(CASE WHEN release_year >= 2020 THEN 1 ELSE 0 END) AS decade_cnt
            FROM movies
            """,
            (today_str,),
        ).fetchone()
    state = dict(_SYNC_RUNTIME_STATE)
    if row and row["last_synced_at"]:
        state["last_synced_at"] = row["last_synced_at"]
        try:
            state["years_synced"] = json.loads(row["years_synced"] or "[]")
        except Exception:
            pass
    state["today"] = today_str
    state["total_movies"] = int(counts["total_movies"] or 0)
    state["decade_movies_count"] = int(counts["decade_cnt"] or 0)
    state["upcoming_movies_count"] = int(counts["upcoming_cnt"] or 0)
    _SYNC_STATUS_CACHE["data"] = dict(state)
    _SYNC_STATUS_CACHE["ts"] = now_mono
    return state


def start_auto_release_sync_daemon() -> None:
    """Start the background automatic future-release scheduler (syncs current + next year every 6 hours)."""
    global _SCHEDULER_STARTED
    if _SCHEDULER_STARTED:
        return
    _SCHEDULER_STARTED = True

    def _loop() -> None:
        # Refresh dynamic statuses immediately on startup, then run live sync for [this_year, next_year]
        try:
            refresh_all_release_statuses()
        except Exception:
            pass
        # Slight initial delay so server binds port 8000 immediately
        time.sleep(3)
        while True:
            try:
                now_yr = date.today().year
                sync_releases_for_years([now_yr, now_yr + 1], max_per_list=75, cache_priority_posters=True)
            except Exception:
                pass
            time.sleep(SYNC_INTERVAL_SECONDS)

    threading.Thread(target=_loop, name="cineledger-auto-release-sync", daemon=True).start()
