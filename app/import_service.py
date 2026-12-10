"""Letterboxd & IMDb CSV importer and CineWrapped Diary CSV exporter."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from .config import COUNTRY_CATALOG, LANGUAGE_CATALOG
from .database import db_session


def _parse_rating(raw_val: str | None, source_hint: str = "") -> float | None:
    if not raw_val:
        return None
    try:
        val = float(raw_val.strip())
    except ValueError:
        return None
    if val <= 0:
        return None
    # IMDb exports 1..10 scale; normalize to 0.5..5.0 scale
    if source_hint == "imdb" or val > 5.0:
        val = round((val / 2.0) * 2) / 2.0
    else:
        val = round(val * 2) / 2.0
    return max(0.5, min(5.0, val))


def _find_or_create_movie(
    conn,
    title: str,
    year: int | None,
    imdb_id: str = "",
    language: str = "en",
    country: str = "US",
    director: str = "",
    genres: list[str] | None = None,
    runtime: int | None = None,
    release_date: str = "",
) -> tuple[int, bool]:
    """Match an existing movie by IMDb ID or title+year, or create a new catalog entry."""
    if imdb_id:
        row = conn.execute("SELECT id FROM movies WHERE imdb_id = ?", (imdb_id,)).fetchone()
        if row:
            return int(row["id"]), False

    if year:
        row = conn.execute(
            "SELECT id FROM movies WHERE LOWER(title) = LOWER(?) AND release_year = ?",
            (title, year),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id FROM movies WHERE LOWER(title) = LOWER(?)",
            (title,),
        ).fetchone()
    if row:
        return int(row["id"]), False

    lang = (language or "en").lower()[:2]
    lang_name = LANGUAGE_CATALOG.get(lang, lang.upper())
    ctry = (country or "US").upper()[:2]
    ctry_name = COUNTRY_CATALOG.get(ctry, ctry)
    rdate = release_date or (f"{year}-01-01" if year else "")

    cur = conn.execute(
        """
        INSERT INTO movies (
            imdb_id, title, original_title, release_date, release_year,
            language, language_name, country, country_name, runtime, director,
            genres, overview, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'import')
        """,
        (
            imdb_id,
            title,
            title,
            rdate,
            year,
            lang,
            lang_name,
            ctry,
            ctry_name,
            runtime,
            director,
            json.dumps(genres or []),
        ),
    )
    return int(cur.lastrowid), True


def import_csv_records(
    user_id: int,
    csv_text: str,
    target: str = "auto",
    default_currency: str = "INR",
) -> dict[str, Any]:
    """Import a Letterboxd, IMDb, or CineLedger CSV file into the user's library.

    Supported headers:
    - Letterboxd watched/diary/ratings/watchlist: Name, Year, Rating, Watched Date, Tags, Date
    - IMDb ratings/watchlist: Title, Year, Your Rating, Const, Directors, Genres, Runtime (mins), Release Date
    - CineLedger export: Title, Year, Watched, Liked, Rating, Money Spent, Currency, Theatre Location, Watched Date, Notes
    """
    cleaned = csv_text.lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("CSV content is empty.")

    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        raise ValueError("Could not detect CSV header columns.")

    norm_headers = {h.strip().lower(): h for h in reader.fieldnames if h}
    is_imdb = "const" in norm_headers or "your rating" in norm_headers
    source_hint = "imdb" if is_imdb else "letterboxd"

    movies_created = 0
    movies_matched = 0
    logs_saved = 0
    watchlist_added = 0
    skipped = 0

    def get_col(row: dict[str, str], *aliases: str) -> str:
        for alias in aliases:
            orig = norm_headers.get(alias.lower())
            if orig and row.get(orig) is not None:
                val = str(row.get(orig, "")).strip()
                if val:
                    return val
        return ""

    with db_session() as conn:
        for row in reader:
            title = get_col(row, "title", "name", "movie", "film")
            if not title:
                skipped += 1
                continue

            year_str = get_col(row, "year", "release year")
            year = int(year_str[:4]) if len(year_str) >= 4 and year_str[:4].isdigit() else None
            imdb_id = get_col(row, "const", "imdb_id", "imdb id")
            director = get_col(row, "directors", "director")
            genres_raw = get_col(row, "genres", "genre")
            genres = [g.strip() for g in genres_raw.split(",") if g.strip()] if genres_raw else []
            runtime_str = get_col(row, "runtime (mins)", "runtime")
            runtime = int(runtime_str) if runtime_str.isdigit() else None
            release_date = get_col(row, "release date", "release_date")
            language = get_col(row, "language", "lang") or "en"
            country = get_col(row, "country") or "US"

            movie_id, created = _find_or_create_movie(
                conn,
                title=title,
                year=year,
                imdb_id=imdb_id,
                language=language,
                country=country,
                director=director,
                genres=genres,
                runtime=runtime,
                release_date=release_date,
            )
            if created:
                movies_created += 1
            else:
                movies_matched += 1

            rating_raw = get_col(row, "rating", "your rating")
            rating = _parse_rating(rating_raw, source_hint)
            watched_date = get_col(row, "watched date", "date rated", "watched_date", "date")
            theatre = get_col(row, "theatre location", "theatre", "theater")
            notes = get_col(row, "notes", "review")
            money_str = get_col(row, "money spent", "amount spent", "spent", "money_spent")
            money_spent: float | None = None
            if money_str:
                try:
                    money_spent = max(0.0, float(money_str.replace(",", "")))
                except ValueError:
                    money_spent = None
            currency = (get_col(row, "currency") or default_currency).upper()
            liked_raw = get_col(row, "liked", "like").lower()
            liked = 1 if liked_raw in ("1", "true", "yes", "y", "♥") else 0
            watched_raw = get_col(row, "watched").lower()

            resolved_target = target
            if target == "auto":
                if rating is not None or watched_raw in ("1", "true", "yes") or theatre or money_spent is not None:
                    resolved_target = "watched"
                elif "watched date" in norm_headers:
                    resolved_target = "watched"
                else:
                    resolved_target = "watchlist"

            if resolved_target == "watchlist":
                cur = conn.execute(
                    "INSERT OR IGNORE INTO watchlist (user_id, movie_id) VALUES (?, ?)",
                    (user_id, movie_id),
                )
                if cur.rowcount > 0:
                    watchlist_added += 1
            else:
                watched_flag = 0 if watched_raw in ("0", "false", "no") else 1
                conn.execute(
                    """
                    INSERT INTO user_movie_logs (
                        user_id, movie_id, watched, liked, rating, money_spent,
                        currency, theatre_location, watched_date, notes, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, movie_id) DO UPDATE SET
                        watched = MAX(user_movie_logs.watched, excluded.watched),
                        liked = MAX(user_movie_logs.liked, excluded.liked),
                        rating = COALESCE(excluded.rating, user_movie_logs.rating),
                        money_spent = COALESCE(excluded.money_spent, user_movie_logs.money_spent),
                        currency = CASE WHEN excluded.money_spent IS NOT NULL THEN excluded.currency ELSE user_movie_logs.currency END,
                        theatre_location = CASE WHEN excluded.theatre_location != '' THEN excluded.theatre_location ELSE user_movie_logs.theatre_location END,
                        watched_date = CASE WHEN excluded.watched_date != '' THEN excluded.watched_date ELSE user_movie_logs.watched_date END,
                        notes = CASE WHEN excluded.notes != '' THEN excluded.notes ELSE user_movie_logs.notes END,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (
                        user_id,
                        movie_id,
                        watched_flag,
                        liked,
                        rating,
                        money_spent,
                        currency,
                        theatre,
                        watched_date[:10] if watched_date else "",
                        notes,
                    ),
                )
                if watched_flag == 1:
                    vdate = watched_date[:10] if watched_date else ""
                    dup_visit = conn.execute(
                        """
                        SELECT id FROM movie_visits
                        WHERE user_id = ? AND movie_id = ? AND watched_date = ?
                        LIMIT 1
                        """,
                        (user_id, movie_id, vdate),
                    ).fetchone()
                    if not dup_visit:
                        prior_cnt = conn.execute(
                            "SELECT COUNT(*) FROM movie_visits WHERE user_id = ? AND movie_id = ?",
                            (user_id, movie_id),
                        ).fetchone()[0]
                        conn.execute(
                            """
                            INSERT INTO movie_visits (
                                user_id, movie_id, watched_date, money_spent, currency,
                                ticket_count, theatre_location, screen_format, booking_platform,
                                is_rewatch, notes
                            ) VALUES (?, ?, ?, ?, ?, 1, ?, '2D', 'manual', ?, ?)
                            """,
                            (
                                user_id,
                                movie_id,
                                vdate,
                                money_spent,
                                currency,
                                theatre,
                                1 if prior_cnt > 0 else 0,
                                notes,
                            ),
                        )
                logs_saved += 1

    return {
        "detected_format": source_hint,
        "movies_created": movies_created,
        "movies_matched": movies_matched,
        "logs_saved": logs_saved,
        "watchlist_added": watchlist_added,
        "skipped": skipped,
    }


def export_user_diary_csv(user_id: int) -> str:
    """Export all user movie logs (including spend & theatre) as a clean CSV string."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Title",
            "Year",
            "Language",
            "Country",
            "Watched",
            "Liked",
            "Rating",
            "Money Spent",
            "Currency",
            "Theatre Location",
            "Watched Date",
            "Notes",
        ]
    )
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT m.title, m.release_year, m.language_name, m.country_name,
                   l.watched, l.liked, l.rating, l.money_spent, l.currency,
                   l.theatre_location, l.watched_date, l.notes
            FROM user_movie_logs l
            JOIN movies m ON m.id = l.movie_id
            WHERE l.user_id = ?
            ORDER BY COALESCE(NULLIF(l.watched_date, ''), l.updated_at) DESC
            """,
            (user_id,),
        ).fetchall()
    for r in rows:
        writer.writerow(
            [
                r["title"],
                r["release_year"] or "",
                r["language_name"],
                r["country_name"],
                "Yes" if r["watched"] else "No",
                "Yes" if r["liked"] else "No",
                r["rating"] if r["rating"] is not None else "",
                r["money_spent"] if r["money_spent"] is not None else "",
                r["currency"],
                r["theatre_location"] or "",
                r["watched_date"] or "",
                r["notes"] or "",
            ]
        )
    return output.getvalue()
