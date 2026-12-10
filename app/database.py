"""SQLite database initialization, migrations, and query helpers for CineWrapped."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import DB_PATH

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
    portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district')),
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
    portal TEXT NOT NULL CHECK (portal IN ('bookmyshow', 'district')),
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
"""


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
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
    tlow = (theatre or "").lower()
    if "home" in tlow or "ott" in tlow:
        return "ott"
    return "manual"


def _migrate_movies_table(conn: sqlite3.Connection) -> None:
    existing_users = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "avatar_url" not in existing_users:
        conn.execute("ALTER TABLE users ADD COLUMN avatar_url TEXT NOT NULL DEFAULT ''")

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

    # Idempotent backfill: ensure every existing watched/spent user_movie_logs row has an initial movie_visits entry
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


def init_db(db_path: Path | None = None) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        _migrate_movies_table(conn)
