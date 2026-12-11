"""Dual SQLite & PostgreSQL database layer, migrations, and auto-seed for CineWrapped.

- Local / zero-config mode: uses bundled SQLite (`DB_PATH`, default `data/cineledger.db`).
- Production cloud mode: set `DATABASE_URL` (or Vercel's auto-injected `POSTGRES_URL`) to
  a PostgreSQL database (Neon Postgres on AWS, AWS RDS PostgreSQL, or Supabase). On first
  boot against an empty Postgres DB, all 2,976 bundled catalog films + demo data are
  automatically imported via fast PostgreSQL COPY preserving exact movie IDs so all cached
  CDN posters (`/posters/movie_{id}.jpg`) match 1:1.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit

from .config import BUNDLED_SEED_DB_PATH, DB_PATH, get_database_url, is_postgres_configured

try:
    import psycopg

    HAS_PSYCOPG = True
except Exception:
    psycopg = None  # type: ignore[assignment]
    HAS_PSYCOPG = False


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    preferred_currency TEXT NOT NULL DEFAULT 'INR',
    avatar_url TEXT NOT NULL DEFAULT '',
    avatar_data TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS movies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tmdb_id INTEGER UNIQUE,
    imdb_id TEXT,
    title TEXT NOT NULL,
    original_title TEXT,
    release_date TEXT,
    release_year INTEGER,
    release_status TEXT NOT NULL DEFAULT 'released',
    language TEXT NOT NULL DEFAULT 'en',
    language_name TEXT NOT NULL DEFAULT 'English',
    country TEXT NOT NULL DEFAULT 'IN',
    country_name TEXT NOT NULL DEFAULT 'India',
    industry TEXT NOT NULL DEFAULT 'Bollywood',
    certificate TEXT NOT NULL DEFAULT 'UA',
    runtime INTEGER,
    director TEXT DEFAULT '',
    cast_members TEXT DEFAULT '',
    genres TEXT NOT NULL DEFAULT '[]',
    overview TEXT DEFAULT '',
    poster_url TEXT DEFAULT '',
    backdrop_url TEXT DEFAULT '',
    wiki_slug TEXT DEFAULT '',
    vote_average REAL DEFAULT 0.0,
    popularity REAL DEFAULT 0.0,
    source TEXT NOT NULL DEFAULT 'seed',
    is_featured INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_movie_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    watched INTEGER NOT NULL DEFAULT 0,
    liked INTEGER NOT NULL DEFAULT 0,
    rating REAL CHECK (rating IS NULL OR (rating >= 0.5 AND rating <= 5.0)),
    money_spent REAL CHECK (money_spent IS NULL OR money_spent >= 0),
    currency TEXT NOT NULL DEFAULT 'INR',
    theatre_location TEXT DEFAULT '',
    watched_date TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, movie_id)
);

CREATE TABLE IF NOT EXISTS watchlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, movie_id)
);

CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_ranked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS list_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 1,
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(list_id, movie_id)
);

CREATE TABLE IF NOT EXISTS ticket_portal_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district', 'cinepolis')),
    connected INTEGER NOT NULL DEFAULT 0,
    account_email TEXT NOT NULL DEFAULT '',
    default_city TEXT NOT NULL DEFAULT '',
    auto_mark_watched INTEGER NOT NULL DEFAULT 1,
    auto_remove_watchlist INTEGER NOT NULL DEFAULT 1,
    sync_token TEXT NOT NULL UNIQUE,
    connected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_synced_at TEXT NOT NULL DEFAULT '',
    UNIQUE(user_id, portal)
);

CREATE TABLE IF NOT EXISTS ticket_sync_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district', 'cinepolis')),
    booking_id TEXT NOT NULL DEFAULT '',
    movie_id INTEGER REFERENCES movies(id) ON DELETE SET NULL,
    movie_title TEXT NOT NULL,
    theatre_location TEXT NOT NULL DEFAULT '',
    show_date TEXT NOT NULL DEFAULT '',
    show_time TEXT NOT NULL DEFAULT '',
    seats TEXT NOT NULL DEFAULT '',
    ticket_count INTEGER NOT NULL DEFAULT 1,
    money_spent REAL NOT NULL DEFAULT 0.0,
    currency TEXT NOT NULL DEFAULT 'INR',
    source_channel TEXT NOT NULL DEFAULT 'receipt_paste',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS movie_visits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    watched_date TEXT NOT NULL DEFAULT '',
    money_spent REAL CHECK (money_spent IS NULL OR money_spent >= 0),
    currency TEXT NOT NULL DEFAULT 'INR',
    ticket_count INTEGER NOT NULL DEFAULT 1 CHECK (ticket_count >= 1 AND ticket_count <= 50),
    theatre_location TEXT NOT NULL DEFAULT '',
    screen_format TEXT NOT NULL DEFAULT '2D',
    booking_platform TEXT NOT NULL DEFAULT 'manual',
    is_rewatch INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_synced_at TEXT DEFAULT '',
    years_synced TEXT DEFAULT '[]',
    added_count INTEGER DEFAULT 0,
    updated_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS gmail_oauth_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    gmail_email TEXT NOT NULL DEFAULT '',
    access_token TEXT NOT NULL DEFAULT '',
    refresh_token TEXT NOT NULL DEFAULT '',
    token_expires_at INTEGER NOT NULL DEFAULT 0,
    scope TEXT NOT NULL DEFAULT '',
    connected INTEGER NOT NULL DEFAULT 1,
    last_synced_at TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_movies_title ON movies(title COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_movies_lang ON movies(language);
CREATE INDEX IF NOT EXISTS idx_movies_country ON movies(country);
CREATE INDEX IF NOT EXISTS idx_movies_year ON movies(release_year);
CREATE INDEX IF NOT EXISTS idx_movies_date ON movies(release_date);
CREATE INDEX IF NOT EXISTS idx_logs_user ON user_movie_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_visits_user_date ON movie_visits(user_id, watched_date);
CREATE INDEX IF NOT EXISTS idx_visits_user_movie ON movie_visits(user_id, movie_id);
CREATE INDEX IF NOT EXISTS idx_watchlist_user ON watchlist(user_id);
CREATE INDEX IF NOT EXISTS idx_lists_user ON lists(user_id);
CREATE INDEX IF NOT EXISTS idx_list_items_list ON list_items(list_id, position);
CREATE INDEX IF NOT EXISTS idx_ticket_conn_user ON ticket_portal_connections(user_id);
CREATE INDEX IF NOT EXISTS idx_ticket_conn_token ON ticket_portal_connections(sync_token);
CREATE INDEX IF NOT EXISTS idx_ticket_events_user ON ticket_sync_events(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_gmail_oauth_user ON gmail_oauth_connections(user_id);
"""

_PG_UTC_NOW = "to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')"

POSTGRES_SCHEMA_STATEMENTS: tuple[str, ...] = (
    f"""
    CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL,
        username TEXT NOT NULL,
        email TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        preferred_currency TEXT NOT NULL DEFAULT 'INR',
        avatar_url TEXT NOT NULL DEFAULT '',
        avatar_data TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW}
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS movies (
        id SERIAL PRIMARY KEY,
        tmdb_id INTEGER UNIQUE,
        imdb_id TEXT,
        title TEXT NOT NULL,
        original_title TEXT,
        release_date TEXT,
        release_year INTEGER,
        release_status TEXT NOT NULL DEFAULT 'released',
        language TEXT NOT NULL DEFAULT 'en',
        language_name TEXT NOT NULL DEFAULT 'English',
        country TEXT NOT NULL DEFAULT 'IN',
        country_name TEXT NOT NULL DEFAULT 'India',
        industry TEXT NOT NULL DEFAULT 'Bollywood',
        certificate TEXT NOT NULL DEFAULT 'UA',
        runtime INTEGER,
        director TEXT DEFAULT '',
        cast_members TEXT DEFAULT '',
        genres TEXT NOT NULL DEFAULT '[]',
        overview TEXT DEFAULT '',
        poster_url TEXT DEFAULT '',
        backdrop_url TEXT DEFAULT '',
        wiki_slug TEXT DEFAULT '',
        vote_average DOUBLE PRECISION DEFAULT 0.0,
        popularity DOUBLE PRECISION DEFAULT 0.0,
        source TEXT NOT NULL DEFAULT 'seed',
        is_featured INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW}
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS user_movie_logs (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
        watched INTEGER NOT NULL DEFAULT 0,
        liked INTEGER NOT NULL DEFAULT 0,
        rating DOUBLE PRECISION CHECK (rating IS NULL OR (rating >= 0.5 AND rating <= 5.0)),
        money_spent DOUBLE PRECISION CHECK (money_spent IS NULL OR money_spent >= 0),
        currency TEXT NOT NULL DEFAULT 'INR',
        theatre_location TEXT DEFAULT '',
        watched_date TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        updated_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW},
        UNIQUE(user_id, movie_id)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS watchlist (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
        added_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW},
        UNIQUE(user_id, movie_id)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS lists (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        is_ranked INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW},
        updated_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW}
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS list_items (
        id SERIAL PRIMARY KEY,
        list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
        movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
        position INTEGER NOT NULL DEFAULT 1,
        added_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW},
        UNIQUE(list_id, movie_id)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS ticket_portal_connections (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district', 'cinepolis')),
        connected INTEGER NOT NULL DEFAULT 0,
        account_email TEXT NOT NULL DEFAULT '',
        default_city TEXT NOT NULL DEFAULT '',
        auto_mark_watched INTEGER NOT NULL DEFAULT 1,
        auto_remove_watchlist INTEGER NOT NULL DEFAULT 1,
        sync_token TEXT NOT NULL UNIQUE,
        connected_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW},
        last_synced_at TEXT NOT NULL DEFAULT '',
        UNIQUE(user_id, portal)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS ticket_sync_events (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district', 'cinepolis')),
        booking_id TEXT NOT NULL DEFAULT '',
        movie_id INTEGER REFERENCES movies(id) ON DELETE SET NULL,
        movie_title TEXT NOT NULL,
        theatre_location TEXT NOT NULL DEFAULT '',
        show_date TEXT NOT NULL DEFAULT '',
        show_time TEXT NOT NULL DEFAULT '',
        seats TEXT NOT NULL DEFAULT '',
        ticket_count INTEGER NOT NULL DEFAULT 1,
        money_spent DOUBLE PRECISION NOT NULL DEFAULT 0.0,
        currency TEXT NOT NULL DEFAULT 'INR',
        source_channel TEXT NOT NULL DEFAULT 'receipt_paste',
        created_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW}
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS movie_visits (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
        watched_date TEXT NOT NULL DEFAULT '',
        money_spent DOUBLE PRECISION CHECK (money_spent IS NULL OR money_spent >= 0),
        currency TEXT NOT NULL DEFAULT 'INR',
        ticket_count INTEGER NOT NULL DEFAULT 1 CHECK (ticket_count >= 1 AND ticket_count <= 50),
        theatre_location TEXT NOT NULL DEFAULT '',
        screen_format TEXT NOT NULL DEFAULT '2D',
        booking_platform TEXT NOT NULL DEFAULT 'manual',
        is_rewatch INTEGER NOT NULL DEFAULT 0,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW}
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sync_state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        last_synced_at TEXT DEFAULT '',
        years_synced TEXT DEFAULT '[]',
        added_count INTEGER DEFAULT 0,
        updated_count INTEGER DEFAULT 0
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS gmail_oauth_connections (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
        gmail_email TEXT NOT NULL DEFAULT '',
        access_token TEXT NOT NULL DEFAULT '',
        refresh_token TEXT NOT NULL DEFAULT '',
        token_expires_at INTEGER NOT NULL DEFAULT 0,
        scope TEXT NOT NULL DEFAULT '',
        connected INTEGER NOT NULL DEFAULT 1,
        last_synced_at TEXT NOT NULL DEFAULT '',
        last_error TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW},
        updated_at TEXT NOT NULL DEFAULT {_PG_UTC_NOW}
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_lower ON users (LOWER(username))",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (LOWER(email))",
    "CREATE INDEX IF NOT EXISTS idx_movies_title_lower ON movies (LOWER(title))",
    "CREATE INDEX IF NOT EXISTS idx_movies_lang ON movies(language)",
    "CREATE INDEX IF NOT EXISTS idx_movies_country ON movies(country)",
    "CREATE INDEX IF NOT EXISTS idx_movies_year ON movies(release_year)",
    "CREATE INDEX IF NOT EXISTS idx_movies_date ON movies(release_date)",
    "CREATE INDEX IF NOT EXISTS idx_movies_industry ON movies(industry)",
    "CREATE INDEX IF NOT EXISTS idx_movies_status ON movies(release_status)",
    "CREATE INDEX IF NOT EXISTS idx_logs_user ON user_movie_logs(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_visits_user_date ON movie_visits(user_id, watched_date)",
    "CREATE INDEX IF NOT EXISTS idx_visits_user_movie ON movie_visits(user_id, movie_id)",
    "CREATE INDEX IF NOT EXISTS idx_watchlist_user ON watchlist(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_lists_user ON lists(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_list_items_list ON list_items(list_id, position)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_conn_user ON ticket_portal_connections(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_conn_token ON ticket_portal_connections(sync_token)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_events_user ON ticket_sync_events(user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_gmail_oauth_user ON gmail_oauth_connections(user_id)",
)

_TABLES_WITH_ID_PK: frozenset[str] = frozenset(
    {
        "users",
        "movies",
        "user_movie_logs",
        "watchlist",
        "lists",
        "list_items",
        "ticket_portal_connections",
        "ticket_sync_events",
        "movie_visits",
        "sync_state",
        "gmail_oauth_connections",
    }
)

_SEED_COPY_TABLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "movies",
        (
            "id",
            "tmdb_id",
            "imdb_id",
            "title",
            "original_title",
            "release_date",
            "release_year",
            "release_status",
            "language",
            "language_name",
            "country",
            "country_name",
            "industry",
            "certificate",
            "runtime",
            "director",
            "cast_members",
            "genres",
            "overview",
            "poster_url",
            "backdrop_url",
            "wiki_slug",
            "vote_average",
            "popularity",
            "source",
            "is_featured",
            "created_at",
        ),
    ),
    (
        "users",
        (
            "id",
            "name",
            "username",
            "email",
            "password_hash",
            "preferred_currency",
            "avatar_url",
            "avatar_data",
            "created_at",
        ),
    ),
    (
        "user_movie_logs",
        (
            "id",
            "user_id",
            "movie_id",
            "watched",
            "liked",
            "rating",
            "money_spent",
            "currency",
            "theatre_location",
            "watched_date",
            "notes",
            "updated_at",
        ),
    ),
    (
        "movie_visits",
        (
            "id",
            "user_id",
            "movie_id",
            "watched_date",
            "money_spent",
            "currency",
            "ticket_count",
            "theatre_location",
            "screen_format",
            "booking_platform",
            "is_rewatch",
            "notes",
            "created_at",
        ),
    ),
    ("watchlist", ("id", "user_id", "movie_id", "added_at")),
    ("lists", ("id", "user_id", "name", "description", "is_ranked", "created_at", "updated_at")),
    ("list_items", ("id", "list_id", "movie_id", "position", "added_at")),
    ("sync_state", ("id", "last_synced_at", "years_synced", "added_count", "updated_count")),
)


class DualRow(dict):
    """Dict-like row supporting both column-name (`row['id']`) and positional (`row[0]`) access."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def _dual_row_factory(cursor: Any):
    if cursor.description is None:
        return lambda values: DualRow()
    cols = [col.name for col in cursor.description]

    def make_row(values: Any) -> DualRow:
        return DualRow(zip(cols, values))

    return make_row


_SQL_LITERAL_RE = re.compile(r"'(?:''|[^'])*'")
_INSERT_OR_IGNORE_RE = re.compile(r"(?i)\bINSERT\s+OR\s+IGNORE\s+INTO\b")
_INSERT_INTO_TABLE_RE = re.compile(r"(?i)^\s*INSERT\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)")
_COLLATE_CASE_RE = re.compile(r"(?is)(CASE\s+WHEN\b.*?\bEND)\s+COLLATE\s+NOCASE\b")
_COLLATE_COL_RE = re.compile(
    r"(?i)\b([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)\s+COLLATE\s+NOCASE\b"
)
_COLLATE_STRAY_RE = re.compile(r"(?i)\s+COLLATE\s+NOCASE\b")
_LIKE_RE = re.compile(r"(?i)\bLIKE\b")
_CURRENT_TS_RE = re.compile(r"(?i)\bCURRENT_TIMESTAMP\b")
_MAX_CALL_RE = re.compile(r"(?i)\bMAX\s*\(")


def _rewrite_two_arg_max(sql: str) -> str:
    """Convert SQLite scalar `MAX(a, b)` calls to PostgreSQL `GREATEST(a, b)` while leaving aggregate `MAX(x)` intact."""
    out: list[str] = []
    pos = 0
    n = len(sql)
    while pos < n:
        match = _MAX_CALL_RE.search(sql, pos)
        if not match:
            out.append(sql[pos:])
            break
        start, open_end = match.start(), match.end()
        out.append(sql[pos:start])
        # Scan balanced parentheses to count top-level commas inside MAX(...)
        depth = 1
        i = open_end
        top_commas = 0
        while i < n and depth > 0:
            ch = sql[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 1:
                top_commas += 1
            i += 1
        if top_commas >= 1:
            out.append("GREATEST(")
        else:
            out.append(sql[start:open_end])
        pos = open_end
    return "".join(out)


def translate_sqlite_to_postgres(sql: str, *, has_params: bool = False) -> tuple[str, bool]:
    """Translate CineWrapped SQLite SQL to PostgreSQL SQL safely without altering string literals.

    Returns `(translated_sql, expects_returning_id)`.
    """
    literals: list[str] = []

    def _stash_literal(m: re.Match[str]) -> str:
        idx = len(literals)
        lit = m.group(0)
        if has_params:
            lit = lit.replace("%", "%%")
        literals.append(lit)
        return f"__CWLIT_{idx}__"

    masked = _SQL_LITERAL_RE.sub(_stash_literal, sql).strip()
    trailing_semi = ";" if masked.endswith(";") else ""
    body = masked[:-1].rstrip() if trailing_semi else masked

    if has_params:
        body = body.replace("%", "%%")
    body = body.replace("?", "%s")

    insert_ignore = False
    if _INSERT_OR_IGNORE_RE.search(body):
        insert_ignore = True
        body = _INSERT_OR_IGNORE_RE.sub("INSERT INTO", body, count=1)

    body = _COLLATE_CASE_RE.sub(r'LOWER(\1) COLLATE "C"', body)
    body = _COLLATE_COL_RE.sub(r'LOWER(\1) COLLATE "C"', body)
    body = _COLLATE_STRAY_RE.sub("", body)
    body = _LIKE_RE.sub("ILIKE", body)
    body = _rewrite_two_arg_max(body)
    body = _CURRENT_TS_RE.sub(_PG_UTC_NOW, body)

    if insert_ignore and not re.search(r"(?i)\bON\s+CONFLICT\b", body):
        body = f"{body} ON CONFLICT DO NOTHING"

    expects_returning_id = False
    m_ins = _INSERT_INTO_TABLE_RE.match(body)
    if m_ins and m_ins.group(1).lower() in _TABLES_WITH_ID_PK and not re.search(r"(?i)\bRETURNING\b", body):
        body = f"{body} RETURNING id"
        expects_returning_id = True

    def _restore_literal(m: re.Match[str]) -> str:
        return literals[int(m.group(1))]

    restored = re.sub(r"__CWLIT_(\d+)__", _restore_literal, body) + trailing_semi
    return restored, expects_returning_id


class _PGCursorWrapper:
    """SQLite-compatible cursor facade over a psycopg 3 cursor."""

    def __init__(self, raw_cursor: Any, *, expects_returning_id: bool = False) -> None:
        self._cur = raw_cursor
        self.lastrowid: int | None = None
        self._cached_row: Any = None
        self._has_cached = False
        if expects_returning_id:
            row = self._cur.fetchone()
            self._cached_row = row
            self._has_cached = True
            if row is not None:
                self.lastrowid = int(row["id"])

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def fetchone(self) -> Any:
        if self._has_cached:
            self._has_cached = False
            return self._cached_row
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        if self._has_cached:
            self._has_cached = False
            return [self._cached_row] if self._cached_row is not None else []
        return self._cur.fetchall()

    def close(self) -> None:
        self._cur.close()


_PG_POOL_LOCK = threading.Lock()
_PG_POOLS: dict[str, list[tuple[Any, float]]] = {}
_PG_POOL_MAX_SIZE = 6
_PG_POOL_MAX_IDLE_SECONDS = 210.0  # Below Neon's 5-min scale-to-zero idle close


def _open_fresh_pg_raw(url: str) -> Any:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    kwargs: dict[str, Any] = {
        "row_factory": _dual_row_factory,
        "connect_timeout": 10,
    }
    if "sslmode=" not in (parsed.query or "").lower() and host not in ("localhost", "127.0.0.1", "::1", ""):
        kwargs["sslmode"] = "require"
    return psycopg.connect(url, **kwargs)


def _acquire_pg_raw(url: str) -> tuple[Any, bool]:
    """Pop a warm live PostgreSQL connection from the container pool, or open a fresh one."""
    now = time.monotonic()
    with _PG_POOL_LOCK:
        pool = _PG_POOLS.get(url)
        while pool:
            raw_conn, returned_at = pool.pop()
            if (now - returned_at) > _PG_POOL_MAX_IDLE_SECONDS or raw_conn.closed or raw_conn.broken:
                try:
                    raw_conn.close()
                except Exception:
                    pass
                continue
            return raw_conn, True
    return _open_fresh_pg_raw(url), False


def _release_pg_raw(url: str, raw_conn: Any, *, discard: bool = False) -> None:
    if discard or raw_conn is None or raw_conn.closed or raw_conn.broken:
        try:
            if raw_conn is not None and not raw_conn.closed:
                raw_conn.close()
        except Exception:
            pass
        return
    now = time.monotonic()
    with _PG_POOL_LOCK:
        pool = _PG_POOLS.setdefault(url, [])
        if len(pool) < _PG_POOL_MAX_SIZE:
            pool.append((raw_conn, now))
            return
    try:
        raw_conn.close()
    except Exception:
        pass


def close_pg_pool() -> None:
    """Close all pooled PostgreSQL connections cleanly (useful in tests/shutdown)."""
    with _PG_POOL_LOCK:
        for pool in _PG_POOLS.values():
            for raw_conn, _ in pool:
                try:
                    raw_conn.close()
                except Exception:
                    pass
        _PG_POOLS.clear()


class _PGConnectionWrapper:
    """SQLite-compatible pooled connection facade over psycopg 3 connection."""

    is_postgres: bool = True

    def __init__(self, raw_conn: Any, *, url: str = "", from_pool: bool = False) -> None:
        self._conn = raw_conn
        self._url = url
        self._from_pool = from_pool
        self._used_in_tx = False
        self._broken = False

    def execute(self, sql: str, params: Any = None) -> _PGCursorWrapper:
        has_params = params is not None and (not isinstance(params, (list, tuple, dict)) or len(params) > 0)
        pg_sql, expects_returning_id = translate_sqlite_to_postgres(sql, has_params=has_params)
        try:
            cur = self._conn.cursor()
            if has_params:
                cur.execute(pg_sql, tuple(params) if not isinstance(params, dict) else params)
            else:
                cur.execute(pg_sql)
            self._used_in_tx = True
            return _PGCursorWrapper(cur, expects_returning_id=expects_returning_id)
        except Exception as exc:
            # If a warm pooled socket was closed remotely by Neon scale-to-zero before our first query,
            # transparently open a fresh connection and retry once.
            is_conn_err = HAS_PSYCOPG and isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError))
            if is_conn_err and self._from_pool and not self._used_in_tx and self._url:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = _open_fresh_pg_raw(self._url)
                self._from_pool = False
                cur = self._conn.cursor()
                if has_params:
                    cur.execute(pg_sql, tuple(params) if not isinstance(params, dict) else params)
                else:
                    cur.execute(pg_sql)
                self._used_in_tx = True
                return _PGCursorWrapper(cur, expects_returning_id=expects_returning_id)
            if is_conn_err:
                self._broken = True
            raise

    def raw_cursor(self) -> Any:
        self._used_in_tx = True
        return self._conn.cursor()

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        if not self._conn.closed and not self._conn.broken:
            self._conn.rollback()

    def close(self) -> None:
        if self._url:
            _release_pg_raw(self._url, self._conn, discard=self._broken)
        else:
            self._conn.close()


def get_storage_backend_name(db_path: Path | None = None) -> str:
    """Return 'postgres' when using cloud PostgreSQL, else 'sqlite'."""
    if db_path is not None:
        return "sqlite"
    return "postgres" if is_postgres_configured() else "sqlite"


def _connect_postgres() -> _PGConnectionWrapper:
    if not HAS_PSYCOPG:
        raise RuntimeError(
            "DATABASE_URL is set to PostgreSQL, but 'psycopg' is not installed. "
            "Install it with: pip install 'psycopg[binary]>=3.2.0'"
        )
    url = get_database_url()
    raw_conn, from_pool = _acquire_pg_raw(url)
    return _PGConnectionWrapper(raw_conn, url=url, from_pool=from_pool)


def get_connection(db_path: Path | None = None) -> Any:
    """Return either a pooled PostgreSQL wrapper (when DATABASE_URL is set and db_path is None) or SQLite connection."""
    if db_path is None and is_postgres_configured():
        return _connect_postgres()
    target = db_path or DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[Any]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            if getattr(conn, "is_postgres", False):
                conn._broken = True
        raise
    finally:
        conn.close()


def _detect_format(text: str) -> str:
    upper = (text or "").upper()
    if "IMAX 3D" in upper:
        return "IMAX 3D"
    if "IMAX" in upper:
        return "IMAX 2D" if "2D" in upper else "IMAX"
    if "4DX" in upper:
        return "4DX"
    if "DOLBY" in upper:
        return "Dolby Atmos"
    if "PCX" in upper:
        return "PCX"
    if "LASER" in upper:
        return "Laser 2D"
    if "3D" in upper:
        return "3D"
    if "HOME" in upper or "OTT" in upper or "NETFLIX" in upper or "PRIME" in upper:
        return "OTT"
    return "2D"


def _detect_platform(notes: str, theatre: str) -> str:
    low = (notes or "").lower()
    if "bookmyshow" in low:
        return "bookmyshow"
    if "district" in low:
        return "district"
    if "cinepolis" in low or "cinépolis" in low:
        return "cinepolis"
    tlow = (theatre or "").lower()
    if "home" in tlow or "ott" in tlow:
        return "ott"
    return "manual"


def _backfill_movie_visits(conn: Any) -> None:
    """Idempotent backfill: ensure every existing watched/spent user_movie_logs row has an initial movie_visits entry."""
    missing_rows = conn.execute(
        """
        SELECT l.user_id, l.movie_id, l.watched_date, l.money_spent, l.currency,
               l.theatre_location, l.notes, l.updated_at
        FROM user_movie_logs l
        INNER JOIN users u ON u.id = l.user_id
        INNER JOIN movies m ON m.id = l.movie_id
        LEFT JOIN movie_visits v ON v.user_id = l.user_id AND v.movie_id = l.movie_id
        WHERE v.id IS NULL
          AND (l.watched = 1 OR (l.money_spent IS NOT NULL AND l.money_spent > 0) OR TRIM(COALESCE(l.theatre_location, '')) != '')
        """
    ).fetchall()
    for r in missing_rows:
        wdate = (r["watched_date"] or "").strip() or (r["updated_at"] or "")[:10]
        theatre = (r["theatre_location"] or "").strip()
        notes = (r["notes"] or "").strip()
        fmt = _detect_format(f"{theatre} {notes}")
        plat = _detect_platform(notes, theatre)
        conn.execute(
            """
            INSERT INTO movie_visits (
                user_id, movie_id, watched_date, money_spent, currency,
                ticket_count, theatre_location, screen_format, booking_platform,
                is_rewatch, notes
            ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 0, ?)
            """,
            (
                r["user_id"],
                r["movie_id"],
                wdate,
                r["money_spent"],
                r["currency"] or "INR",
                theatre,
                fmt,
                plat,
                notes,
            ),
        )


def _upgrade_sqlite_ticket_portal_checks(conn: sqlite3.Connection) -> None:
    """Recreate SQLite ticket tables if they still have the legacy 2-portal CHECK constraint."""
    for tbl, new_ddl, cols in (
        (
            "ticket_portal_connections",
            """
            CREATE TABLE ticket_portal_connections__new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district', 'cinepolis')),
                connected INTEGER NOT NULL DEFAULT 0,
                account_email TEXT NOT NULL DEFAULT '',
                default_city TEXT NOT NULL DEFAULT '',
                auto_mark_watched INTEGER NOT NULL DEFAULT 1,
                auto_remove_watchlist INTEGER NOT NULL DEFAULT 1,
                sync_token TEXT NOT NULL UNIQUE,
                connected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_synced_at TEXT NOT NULL DEFAULT '',
                UNIQUE(user_id, portal)
            )
            """,
            "id, user_id, portal, connected, account_email, default_city, auto_mark_watched, auto_remove_watchlist, sync_token, connected_at, last_synced_at",
        ),
        (
            "ticket_sync_events",
            """
            CREATE TABLE ticket_sync_events__new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district', 'cinepolis')),
                booking_id TEXT NOT NULL DEFAULT '',
                movie_id INTEGER REFERENCES movies(id) ON DELETE SET NULL,
                movie_title TEXT NOT NULL,
                theatre_location TEXT NOT NULL DEFAULT '',
                show_date TEXT NOT NULL DEFAULT '',
                show_time TEXT NOT NULL DEFAULT '',
                seats TEXT NOT NULL DEFAULT '',
                ticket_count INTEGER NOT NULL DEFAULT 1,
                money_spent REAL NOT NULL DEFAULT 0.0,
                currency TEXT NOT NULL DEFAULT 'INR',
                source_channel TEXT NOT NULL DEFAULT 'receipt_paste',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            "id, user_id, portal, booking_id, movie_id, movie_title, theatre_location, show_date, show_time, seats, ticket_count, money_spent, currency, source_channel, created_at",
        ),
    ):
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            (tbl,),
        ).fetchone()
        if row and row["sql"] and "cinepolis" not in row["sql"].lower():
            conn.execute(f"DROP TABLE IF EXISTS {tbl}__new")
            conn.execute(new_ddl)
            conn.execute(f"INSERT INTO {tbl}__new ({cols}) SELECT {cols} FROM {tbl}")
            conn.execute(f"DROP TABLE {tbl}")
            conn.execute(f"ALTER TABLE {tbl}__new RENAME TO {tbl}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ticket_conn_user ON ticket_portal_connections(user_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ticket_conn_token ON ticket_portal_connections(sync_token);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ticket_events_user ON ticket_sync_events(user_id, created_at DESC);")


def _migrate_sqlite_tables(conn: sqlite3.Connection) -> None:
    existing_users = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "avatar_url" not in existing_users:
        conn.execute("ALTER TABLE users ADD COLUMN avatar_url TEXT NOT NULL DEFAULT ''")
    if "avatar_data" not in existing_users:
        conn.execute("ALTER TABLE users ADD COLUMN avatar_data TEXT NOT NULL DEFAULT ''")

    # Migrate demo user's email cleanly on rebrand from CineLedger -> CineWrapped
    old_demo = conn.execute("SELECT id FROM users WHERE email = 'demo@cineledger.app'").fetchone()
    new_demo = conn.execute("SELECT id FROM users WHERE email = 'demo@cinewrapped.app'").fetchone()
    if old_demo and not new_demo:
        conn.execute("UPDATE users SET email = 'demo@cinewrapped.app' WHERE id = ?", (old_demo["id"],))

    existing = {row["name"] for row in conn.execute("PRAGMA table_info(movies)").fetchall()}
    additions = {
        "release_status": "TEXT NOT NULL DEFAULT 'released'",
        "industry": "TEXT NOT NULL DEFAULT ''",
        "certificate": "TEXT NOT NULL DEFAULT 'UA'",
        "cast_members": "TEXT DEFAULT ''",
        "wiki_slug": "TEXT DEFAULT ''",
    }
    for col, col_def in additions.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE movies ADD COLUMN {col} {col_def}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_movies_industry ON movies(industry);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_movies_status ON movies(release_status);")

    _upgrade_sqlite_ticket_portal_checks(conn)
    _backfill_movie_visits(conn)


def _bootstrap_postgres_from_seed_sqlite(pg_conn: _PGConnectionWrapper, seed_path: Path | None = None) -> int:
    """Import bundled 2,976-movie SQLite catalog + demo data into a fresh PostgreSQL DB using fast COPY.

    Preserves exact `movies.id` values so every static `/posters/movie_{id}.jpg` CDN asset matches 1:1.
    Returns the number of movies imported (0 if PostgreSQL already has movies or seed DB is absent).
    """
    src_path = seed_path or BUNDLED_SEED_DB_PATH
    if not src_path.is_file():
        return 0

    # Advisory lock prevents duplicate seeding if multiple Vercel cold starts boot simultaneously.
    pg_conn.execute("SELECT pg_advisory_xact_lock(84729103)")

    movie_count = int(pg_conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0])
    if movie_count > 0:
        return 0

    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    imported_movies = 0
    try:
        src_tables = {
            r["name"] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        has_existing_users = int(pg_conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]) > 0
        valid_movie_ids: set[int] = set()
        valid_user_ids: set[int] = set()
        valid_list_ids: set[int] = set()

        for table, target_cols in _SEED_COPY_TABLES:
            if table not in src_tables:
                continue
            # Never overwrite real user accounts if users already exist in Postgres.
            if has_existing_users and table in (
                "users",
                "user_movie_logs",
                "movie_visits",
                "watchlist",
                "lists",
                "list_items",
            ):
                continue

            src_cols = {r["name"] for r in src.execute(f"PRAGMA table_info({table})").fetchall()}
            select_exprs = [col if col in src_cols else f"'' AS {col}" for col in target_cols]
            rows = src.execute(f"SELECT {', '.join(select_exprs)} FROM {table} ORDER BY id ASC").fetchall()
            if not rows:
                continue

            # Filter out any orphaned child rows cleanly before copying into FK-enforced Postgres.
            filtered_rows = []
            for row in rows:
                if table == "movies":
                    valid_movie_ids.add(int(row["id"]))
                elif table == "users":
                    valid_user_ids.add(int(row["id"]))
                elif table == "lists":
                    if int(row["user_id"]) not in valid_user_ids:
                        continue
                    valid_list_ids.add(int(row["id"]))
                elif table in ("user_movie_logs", "movie_visits", "watchlist"):
                    if int(row["user_id"]) not in valid_user_ids or int(row["movie_id"]) not in valid_movie_ids:
                        continue
                elif table == "list_items":
                    if int(row["list_id"]) not in valid_list_ids or int(row["movie_id"]) not in valid_movie_ids:
                        continue
                filtered_rows.append(row)

            if not filtered_rows:
                continue

            raw_cur = pg_conn.raw_cursor()
            col_list = ", ".join(target_cols)
            with raw_cur.copy(f"COPY {table} ({col_list}) FROM STDIN") as copy:
                for row in filtered_rows:
                    vals = []
                    for col in target_cols:
                        v = row[col]
                        if table == "users" and col == "email" and v == "demo@cineledger.app":
                            v = "demo@cinewrapped.app"
                        vals.append(v)
                    copy.write_row(tuple(vals))
            if table == "movies":
                imported_movies = len(filtered_rows)

        # Advance every PostgreSQL SERIAL sequence past MAX(id) so subsequent INSERTs never collide.
        for table in (
            "users",
            "movies",
            "user_movie_logs",
            "movie_visits",
            "watchlist",
            "lists",
            "list_items",
            "ticket_portal_connections",
            "ticket_sync_events",
        ):
            raw_cur = pg_conn.raw_cursor()
            raw_cur.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {table}), 1), "
                f"(SELECT COUNT(*) > 0 FROM {table}))"
            )
    finally:
        src.close()

    return imported_movies


def _upgrade_postgres_ticket_portal_checks(raw_cur: Any) -> None:
    """Idempotently expand portal CHECK constraints on live Postgres tables to include cinepolis."""
    for tbl in ("ticket_portal_connections", "ticket_sync_events"):
        raw_cur.execute(
            """
            SELECT conname, pg_get_constraintdef(oid) AS def
            FROM pg_constraint
            WHERE conrelid = to_regclass(%s) AND contype = 'c'
            """,
            (f"public.{tbl}",),
        )
        for row in raw_cur.fetchall():
            cdef = (row["def"] or "").lower()
            if "portal" in cdef and "cinepolis" not in cdef:
                cname = row["conname"]
                raw_cur.execute(f'ALTER TABLE {tbl} DROP CONSTRAINT IF EXISTS "{cname}"')
                raw_cur.execute(
                    f"ALTER TABLE {tbl} ADD CONSTRAINT {tbl}_portal_check "
                    f"CHECK (portal IN ('bookmyshow', 'district', 'cinepolis'))"
                )


def _init_postgres(pg_conn: _PGConnectionWrapper) -> None:
    raw_cur = pg_conn.raw_cursor()
    # Fast-path on warm/subsequent Vercel cold starts: avoid 30+ sequential DDL & backfill
    # round-trips when the latest schema & catalog are already initialized in PostgreSQL.
    raw_cur.execute(
        """
        SELECT
            to_regclass('public.gmail_oauth_connections') IS NOT NULL AS has_latest_table,
            to_regclass('public.movies') IS NOT NULL AS has_movies_table,
            EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'users' AND column_name = 'avatar_data'
            ) AS has_avatar_col,
            EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conrelid = to_regclass('public.ticket_portal_connections')
                  AND contype = 'c'
                  AND LOWER(pg_get_constraintdef(oid)) LIKE '%cinepolis%'
            ) AS has_cinepolis_check
        """
    )
    chk = raw_cur.fetchone()
    if (
        chk
        and chk["has_latest_table"]
        and chk["has_movies_table"]
        and chk["has_avatar_col"]
        and chk["has_cinepolis_check"]
    ):
        raw_cur.execute("SELECT EXISTS (SELECT 1 FROM movies) AS has_movies")
        mchk = raw_cur.fetchone()
        if mchk and mchk["has_movies"]:
            return

    for stmt in POSTGRES_SCHEMA_STATEMENTS:
        raw_cur.execute(stmt)
    raw_cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_data TEXT NOT NULL DEFAULT ''")
    _upgrade_postgres_ticket_portal_checks(raw_cur)
    _bootstrap_postgres_from_seed_sqlite(pg_conn)
    _backfill_movie_visits(pg_conn)


def init_db(db_path: Path | None = None) -> None:
    with db_session(db_path) as conn:
        if getattr(conn, "is_postgres", False):
            _init_postgres(conn)
        else:
            conn.executescript(SCHEMA_SQL)
            _migrate_sqlite_tables(conn)
