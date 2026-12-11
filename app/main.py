"""CineWrapped FastAPI backend — Real Official Posters, Live Auto-Sync, BookMyShow & District Ticket Sync, Profile Avatars & Password Change."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .auth import (
    create_access_token,
    get_optional_user,
    hash_password,
    require_user,
    verify_password,
)
from .config import (
    AUTH_COOKIE_NAME,
    AVATARS_DIR,
    COOKIE_SECURE,
    COUNTRY_CATALOG,
    DATA_DIR,
    FRONTEND_DIR,
    INDUSTRY_CATALOG,
    IS_VERCEL,
    JWT_TTL_SECONDS,
    LANGUAGE_CATALOG,
    POPULAR_THEATRES,
    REAL_POSTERS_DIR,
    SESSION_IDLE_TIMEOUT_SECONDS,
    SUPPORTED_CURRENCIES,
    is_gmail_oauth_configured,
)
from .database import db_session, get_storage_backend_name, init_db
from .gmail_oauth import (
    build_google_auth_url,
    disconnect_gmail_for_user,
    exchange_code_for_tokens,
    fetch_gmail_profile_email,
    save_gmail_connection,
    sync_all_connected_gmail_users,
    sync_gmail_tickets_for_user,
    verify_oauth_state,
)
from .import_service import export_user_diary_csv, import_csv_records
from .poster_service import (
    enrich_wiki_film_details,
    proxy_allowed_poster_bytes,
    render_clean_unavailable_svg,
    resolve_and_cache_real_poster,
    suggest_external_movies,
)
from .release_sync import (
    compute_release_status,
    get_sync_status,
    refresh_all_release_statuses,
    start_auto_release_sync_daemon,
    sync_releases_for_years,
)
from .seed_data import seed_database
from .storage import (
    delete_user_avatar,
    get_media_storage_mode,
    is_s3_configured,
    load_user_avatar,
    save_user_avatar,
)
from .ticket_sync import (
    SAMPLE_BOOKING_RECEIPTS,
    delete_ticket_sync_event,
    extract_eml_payload,
    get_user_portal_state,
    ingest_ticket_booking,
    lookup_user_by_sync_token,
    rotate_portal_sync_token,
    update_user_portal_connection,
)
from .tmdb_service import is_tmdb_configured, search_or_discover_tmdb
from .wrapped import (
    build_user_wrapped,
    compute_wrapped_availability,
    infer_screen_format,
)

try:
    from PIL import Image, ImageOps

    HAS_PIL = True
except Exception:
    HAS_PIL = False

_INIT_LOCK = threading.Lock()
_APP_INITIALIZED = False


def _ensure_initialized() -> None:
    """Run one-time schema + seed + status refresh safely on startup or first serverless cold-start request."""
    global _APP_INITIALIZED
    if _APP_INITIALIZED:
        return
    with _INIT_LOCK:
        if _APP_INITIALIZED:
            return
        try:
            REAL_POSTERS_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        try:
            AVATARS_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        init_db()
        seed_database()
        refresh_all_release_statuses()
        disable_sync = (
            os.environ.get("CINEWRAPPED_DISABLE_AUTO_SYNC", "")
            or os.environ.get("CINELEDGER_DISABLE_AUTO_SYNC", "")
        ).lower()
        if not IS_VERCEL and disable_sync not in ("1", "true", "yes"):
            start_auto_release_sync_daemon()
        _APP_INITIALIZED = True


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _ensure_initialized()
    yield


app = FastAPI(
    title="CineWrapped API",
    description="CineWrapped Movie Tracker — Annual 7-Card Cinema Wrapped, Rewatch Counter, Live Auto-Synced Releases (2020–2027+), BookMyShow, District & Cinépolis Ticket Sync, Real Official Posters, Responsive UI",
    version="10.5.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def disable_stale_app_shell_cache(request: Request, call_next):
    """Ensure cold-start DB init runs, smart CDN/browser caching applies, poster CORS works, and 30-min idle sessions refresh."""
    _ensure_initialized()
    response = await call_next(request)
    p = request.url.path
    if p == "/" or p.startswith("/js/") or p.startswith("/css/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    elif p.startswith("/posters/") or p.startswith("/api/posters/") or p.startswith("/api/poster-proxy") or p.startswith("/api/avatars/"):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
        if p.startswith("/posters/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "public, max-age=604800"

    # Server-side 30-minute sliding inactivity cookie lifecycle
    if p != "/api/auth/logout":
        if getattr(request.state, "session_expired", False):
            response.delete_cookie(AUTH_COOKIE_NAME, path="/")
            response.headers["X-Session-Expired"] = "idle"
        elif request.cookies.get(AUTH_COOKIE_NAME):
            tok_payload = getattr(request.state, "token_payload", None)
            if tok_payload and (int(time.time()) - int(tok_payload.get("iat", 0))) >= 60:
                try:
                    refreshed = create_access_token(
                        int(tok_payload["sub"]),
                        str(tok_payload.get("username", "")),
                        ttl_seconds=SESSION_IDLE_TIMEOUT_SECONDS,
                    )
                    _set_auth_cookie(response, refreshed)
                except Exception:
                    pass
    return response


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=6, max_length=128)
    preferred_currency: str = Field(default="INR")

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not re.match(r"^[a-z0-9_.-]{3,32}$", cleaned):
            raise ValueError("Username must be 3-32 characters using letters, numbers, _, ., or -.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return cleaned

    @field_validator("preferred_currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        code = v.strip().upper()
        return code if code in SUPPORTED_CURRENCIES else "INR"


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=1, max_length=128)


class PreferencesRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    preferred_currency: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class MovieCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    original_title: str = ""
    release_date: str = ""
    release_year: int | None = None
    release_status: str = "released"
    language: str = "te"
    country: str = "IN"
    industry: str = ""
    certificate: str = "UA"
    runtime: int | None = Field(default=None, ge=1, le=999)
    director: str = ""
    cast_members: str = ""
    genres: list[str] = Field(default_factory=list)
    overview: str = ""
    poster_url: str = ""
    wiki_slug: str = ""


class ExternalResolveRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    release_date: str = ""
    release_year: int | None = None
    language: str = "en"
    country: str = "US"
    director: str = ""
    genres: list[str] = Field(default_factory=list)
    runtime: int | None = None
    overview: str = ""
    poster_url: str = ""
    raw_poster_url: str = ""
    wiki_slug: str = ""
    source: str = "external"


class MovieLogRequest(BaseModel):
    watched: bool = False
    liked: bool = False
    rating: float | None = Field(default=None, ge=0.5, le=5.0)
    money_spent: float | None = Field(default=None, ge=0.0, le=1_000_000.0)
    currency: str | None = None
    ticket_count: int = Field(default=1, ge=1, le=50)
    theatre_location: str = Field(default="", max_length=160)
    screen_format: str = Field(default="", max_length=40)
    booking_platform: str = Field(default="", max_length=32)
    watched_date: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=2000)
    remove_from_watchlist: bool = False

    @field_validator("rating")
    @classmethod
    def snap_half_star(cls, v: float | None) -> float | None:
        if v is None:
            return None
        snapped = round(v * 2) / 2.0
        if snapped < 0.5 or snapped > 5.0:
            raise ValueError("Rating must be between 0.5 and 5.0 stars.")
        return snapped


class MovieRewatchRequest(BaseModel):
    watched_date: str = Field(default="", max_length=20)
    money_spent: float | None = Field(default=None, ge=0.0, le=1_000_000.0)
    currency: str | None = None
    ticket_count: int = Field(default=1, ge=1, le=50)
    theatre_location: str = Field(default="", max_length=160)
    screen_format: str = Field(default="2D", max_length=40)
    booking_platform: str = Field(default="manual", max_length=32)
    notes: str = Field(default="", max_length=1000)


class ListCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    is_ranked: bool = False
    movie_id: int | None = None


class ListUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    is_ranked: bool | None = None


class ListItemAddRequest(BaseModel):
    movie_id: int


class ListReorderRequest(BaseModel):
    movie_ids: list[int]


class CSVTextImportRequest(BaseModel):
    csv_text: str = Field(min_length=3)
    target: str = Field(default="watchlist")


# ---------------------------------------------------------------------------
# Serialization & Hydration Helpers
# ---------------------------------------------------------------------------


def _serialize_movie(row: Any) -> dict[str, Any]:
    d = dict(row)
    try:
        genres = json.loads(d.get("genres") or "[]")
        if not isinstance(genres, list):
            genres = []
    except Exception:
        genres = []
    lang = d.get("language") or "en"
    country = d.get("country") or "IN"
    mid = d["id"]
    cached_poster = (REAL_POSTERS_DIR / f"movie_{mid}.jpg").is_file()
    poster_url = f"/posters/movie_{mid}.jpg?v=5" if cached_poster else f"/api/posters/{mid}.jpg?v=5"
    return {
        "id": mid,
        "tmdb_id": d.get("tmdb_id"),
        "imdb_id": d.get("imdb_id") or "",
        "title": d["title"],
        "original_title": d.get("original_title") or d["title"],
        "release_date": d.get("release_date") or "",
        "release_year": d.get("release_year"),
        "release_status": compute_release_status(d.get("release_date")),
        "language": lang,
        "language_name": d.get("language_name") or LANGUAGE_CATALOG.get(lang, lang.upper()),
        "country": country,
        "country_name": d.get("country_name") or COUNTRY_CATALOG.get(country, country),
        "industry": d.get("industry") or ("Bollywood" if country == "IN" else "World"),
        "certificate": d.get("certificate") or "UA",
        "runtime": d.get("runtime"),
        "director": d.get("director") or "",
        "cast_members": d.get("cast_members") or "",
        "genres": genres,
        "overview": d.get("overview") or "",
        "poster_url": poster_url,
        "fallback_poster_url": f"/api/posters/{mid}.jpg?v=5",
        "vote_average": round(float(d.get("vote_average") or 0.0), 1),
        "popularity": round(float(d.get("popularity") or 0.0), 1),
        "source": d.get("source") or "seed",
        "is_featured": bool(d.get("is_featured")),
    }


def _poster_url_for_row(row: Any) -> str:
    mid = int(row["movie_id"]) if "movie_id" in row.keys() and row["movie_id"] is not None else int(row["id"])
    cached_poster = (REAL_POSTERS_DIR / f"movie_{mid}.jpg").is_file()
    return f"/posters/movie_{mid}.jpg?v=5" if cached_poster else f"/api/posters/{mid}.jpg?v=5"


def _normalize_platform(val: str | None) -> str:
    allowed = {"manual", "bookmyshow", "district", "cinema_direct", "ott"}
    v = (val or "manual").strip().lower()
    return v if v in allowed else "manual"


def _fetch_movie_visits(conn, user_id: int, movie_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, user_id, movie_id, watched_date, money_spent, currency,
               ticket_count, theatre_location, screen_format, booking_platform,
               is_rewatch, notes, created_at
        FROM movie_visits
        WHERE user_id = ? AND movie_id = ?
        ORDER BY COALESCE(NULLIF(watched_date, ''), SUBSTR(created_at, 1, 10)) ASC, id ASC
        """,
        (user_id, movie_id),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows, start=1):
        out.append(
            {
                "id": int(r["id"]),
                "movie_id": int(r["movie_id"]),
                "visit_number": idx,
                "watched_date": r["watched_date"] or "",
                "money_spent": round(float(r["money_spent"]), 2) if r["money_spent"] is not None else None,
                "currency": (r["currency"] or "INR").upper(),
                "ticket_count": max(1, int(r["ticket_count"] or 1)),
                "theatre_location": r["theatre_location"] or "",
                "screen_format": r["screen_format"] or "2D",
                "booking_platform": r["booking_platform"] or "manual",
                "is_rewatch": idx > 1 or bool(r["is_rewatch"]),
                "notes": r["notes"] or "",
                "created_at": r["created_at"],
            }
        )
    return out


def _sync_log_from_visits(
    conn,
    user_id: int,
    movie_id: int,
    fallback_currency: str = "INR",
) -> list[dict[str, Any]]:
    """Re-number is_rewatch flags chronologically and sync user_movie_logs rollup."""
    rows = conn.execute(
        """
        SELECT id, watched_date, money_spent, currency, ticket_count,
               theatre_location, screen_format, booking_platform, notes, created_at
        FROM movie_visits
        WHERE user_id = ? AND movie_id = ?
        ORDER BY COALESCE(NULLIF(watched_date, ''), SUBSTR(created_at, 1, 10)) ASC, id ASC
        """,
        (user_id, movie_id),
    ).fetchall()

    for idx, r in enumerate(rows):
        expected_flag = 0 if idx == 0 else 1
        conn.execute("UPDATE movie_visits SET is_rewatch = ? WHERE id = ?", (expected_flag, r["id"]))

    existing_log = conn.execute(
        "SELECT * FROM user_movie_logs WHERE user_id = ? AND movie_id = ?",
        (user_id, movie_id),
    ).fetchone()

    if rows:
        total_spent_vals = [float(r["money_spent"]) for r in rows if r["money_spent"] is not None]
        agg_spent = round(sum(total_spent_vals), 2) if total_spent_vals else None
        latest = rows[-1]
        latest_date = (latest["watched_date"] or "").strip() or (latest["created_at"] or "")[:10]
        latest_theatre = ""
        for r in reversed(rows):
            if (r["theatre_location"] or "").strip():
                latest_theatre = r["theatre_location"].strip()
                break
        latest_curr = (latest["currency"] or fallback_currency or "INR").upper()

        if existing_log:
            conn.execute(
                """
                UPDATE user_movie_logs
                SET watched = 1,
                    money_spent = ?,
                    currency = ?,
                    theatre_location = ?,
                    watched_date = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = ? AND movie_id = ?
                """,
                (agg_spent, latest_curr, latest_theatre, latest_date, user_id, movie_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO user_movie_logs (
                    user_id, movie_id, watched, liked, rating, money_spent,
                    currency, theatre_location, watched_date, notes, updated_at
                ) VALUES (?, ?, 1, 0, NULL, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    user_id,
                    movie_id,
                    agg_spent,
                    latest_curr,
                    latest_theatre,
                    latest_date,
                    (latest["notes"] or "")[:2000],
                ),
            )
    elif existing_log:
        if existing_log["rating"] is None and not existing_log["liked"] and not (existing_log["notes"] or "").strip():
            conn.execute("DELETE FROM user_movie_logs WHERE user_id = ? AND movie_id = ?", (user_id, movie_id))
        else:
            conn.execute(
                """
                UPDATE user_movie_logs
                SET watched = 0, money_spent = NULL, theatre_location = '', watched_date = '', updated_at = CURRENT_TIMESTAMP
                WHERE user_id = ? AND movie_id = ?
                """,
                (user_id, movie_id),
            )

    return _fetch_movie_visits(conn, user_id, movie_id)


def _hydrate_movies_for_user(
    conn,
    movies: list[dict[str, Any]],
    user_id: int | None,
    *,
    include_visits: bool = False,
) -> list[dict[str, Any]]:
    if not movies:
        return movies
    if not user_id:
        for m in movies:
            m["user_state"] = None
        return movies

    movie_ids = [m["id"] for m in movies]
    placeholders = ",".join("?" for _ in movie_ids)

    logs_map: dict[int, dict[str, Any]] = {}
    for r in conn.execute(
        f"""
        SELECT movie_id, watched, liked, rating, money_spent, currency,
               theatre_location, watched_date, notes, updated_at
        FROM user_movie_logs
        WHERE user_id = ? AND movie_id IN ({placeholders})
        """,
        [user_id, *movie_ids],
    ).fetchall():
        logs_map[int(r["movie_id"])] = {
            "watched": bool(r["watched"]),
            "liked": bool(r["liked"]),
            "rating": r["rating"],
            "money_spent": r["money_spent"],
            "currency": r["currency"],
            "theatre_location": r["theatre_location"] or "",
            "watched_date": r["watched_date"] or "",
            "notes": r["notes"] or "",
            "updated_at": r["updated_at"],
        }

    visits_agg: dict[int, dict[str, Any]] = {}
    for r in conn.execute(
        f"""
        SELECT movie_id,
               COUNT(*) AS visit_count,
               SUM(CASE WHEN is_rewatch = 1 THEN 1 ELSE 0 END) AS rewatch_sum,
               SUM(COALESCE(ticket_count, 1)) AS tickets_sum,
               SUM(COALESCE(money_spent, 0)) AS spent_sum,
               COUNT(money_spent) AS spent_non_null
        FROM movie_visits
        WHERE user_id = ? AND movie_id IN ({placeholders})
        GROUP BY movie_id
        """,
        [user_id, *movie_ids],
    ).fetchall():
        vc = int(r["visit_count"] or 0)
        rw = max(int(r["rewatch_sum"] or 0), max(0, vc - 1))
        visits_agg[int(r["movie_id"])] = {
            "watch_count": vc,
            "rewatch_count": rw,
            "total_tickets": int(r["tickets_sum"] or vc),
            "total_spent": round(float(r["spent_sum"] or 0.0), 2) if int(r["spent_non_null"] or 0) > 0 else None,
        }

    wl_set = {
        int(r["movie_id"])
        for r in conn.execute(
            f"SELECT movie_id FROM watchlist WHERE user_id = ? AND movie_id IN ({placeholders})",
            [user_id, *movie_ids],
        ).fetchall()
    }

    lists_map: dict[int, list[int]] = {}
    for r in conn.execute(
        f"""
        SELECT li.movie_id, li.list_id
        FROM list_items li
        JOIN lists l ON l.id = li.list_id
        WHERE l.user_id = ? AND li.movie_id IN ({placeholders})
        """,
        [user_id, *movie_ids],
    ).fetchall():
        lists_map.setdefault(int(r["movie_id"]), []).append(int(r["list_id"]))

    for m in movies:
        mid = m["id"]
        log = logs_map.get(mid)
        va = visits_agg.get(mid)
        watched_flag = (va is not None and va["watch_count"] > 0) or (log["watched"] if log else False)
        watch_count = va["watch_count"] if va else (1 if watched_flag else 0)
        rewatch_count = va["rewatch_count"] if va else 0
        total_tickets = va["total_tickets"] if va else (1 if watched_flag else 0)
        agg_spent = va["total_spent"] if (va and va["total_spent"] is not None) else (log["money_spent"] if log else None)
        ustate: dict[str, Any] = {
            "watched": watched_flag,
            "liked": log["liked"] if log else False,
            "rating": log["rating"] if log else None,
            "money_spent": agg_spent,
            "currency": log["currency"] if log else None,
            "theatre_location": log["theatre_location"] if log else "",
            "watched_date": log["watched_date"] if log else "",
            "notes": log["notes"] if log else "",
            "watch_count": watch_count,
            "rewatch_count": rewatch_count,
            "total_tickets": total_tickets,
            "total_spent": agg_spent,
            "in_watchlist": mid in wl_set,
            "list_ids": lists_map.get(mid, []),
        }
        if include_visits:
            ustate["visits"] = _fetch_movie_visits(conn, user_id, mid)
        m["user_state"] = ustate
    return movies


def _extract_year_str(primary_date: str | None, fallback_ts: str | None) -> str:
    raw = (primary_date or "").strip() or (fallback_ts or "").strip()
    return raw[:4] if len(raw) >= 4 else ""


def _build_dynamic_year_window(conn, user_id: int, current_year: int) -> list[int]:
    """Always expose past 5 years + current year + next 5 years, plus any older logged years."""
    year_set = set(range(current_year - 5, current_year + 6))
    for sql in (
        "SELECT DISTINCT SUBSTR(COALESCE(NULLIF(watched_date, ''), created_at), 1, 4) AS yr FROM movie_visits WHERE user_id = ?",
        "SELECT DISTINCT SUBSTR(COALESCE(NULLIF(watched_date, ''), updated_at), 1, 4) AS yr FROM user_movie_logs WHERE user_id = ?",
    ):
        for r in conn.execute(sql, (user_id,)).fetchall():
            y = str(r["yr"] or "").strip()
            if len(y) == 4 and y.isdigit():
                yi = int(y)
                if 1990 <= yi <= current_year + 10:
                    year_set.add(yi)
    return sorted(year_set, reverse=True)


def _compute_user_stats(
    conn,
    user_id: int,
    preferred_currency: str = "INR",
    year: int | None = None,
) -> dict[str, Any]:
    current_year = date.today().year
    year_str = str(year) if year is not None else None

    # Fetch user's indexed visits, logs, counts, and connected portals in just 4 tiny indexed queries
    # (cuts 12 correlated SQL round-trips down to 4 for cloud PostgreSQL latency).
    all_visits = conn.execute(
        """
        SELECT movie_id, watched_date, created_at, money_spent, currency,
               ticket_count, theatre_location, is_rewatch
        FROM movie_visits
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchall()
    all_logs = conn.execute(
        """
        SELECT movie_id, watched, liked, rating, money_spent, currency, watched_date, updated_at
        FROM user_movie_logs
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchall()
    counts_row = conn.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM watchlist WHERE user_id = ?) AS watchlist_count,
            (SELECT COUNT(*) FROM lists WHERE user_id = ?) AS lists_count
        """,
        (user_id, user_id),
    ).fetchone()
    connected_rows = conn.execute(
        "SELECT portal FROM ticket_portal_connections WHERE user_id = ? AND connected = 1 ORDER BY portal ASC",
        (user_id,),
    ).fetchall()

    year_set = set(range(current_year - 5, current_year + 6))
    movies_with_any_visit: set[int] = set()
    filtered_visits: list[Any] = []

    for v in all_visits:
        mid = int(v["movie_id"])
        movies_with_any_visit.add(mid)
        vy = _extract_year_str(v["watched_date"], v["created_at"])
        if len(vy) == 4 and vy.isdigit():
            yi = int(vy)
            if 1990 <= yi <= current_year + 10:
                year_set.add(yi)
        if year_str is None or vy == year_str:
            filtered_visits.append(v)

    for l in all_logs:
        ly = _extract_year_str(l["watched_date"], l["updated_at"])
        if len(ly) == 4 and ly.isdigit():
            yi = int(ly)
            if 1990 <= yi <= current_year + 10:
                year_set.add(yi)

    available_years = sorted(year_set, reverse=True)

    visits_count = len(filtered_visits)
    unique_visit_movies = {int(v["movie_id"]) for v in filtered_visits}
    rewatch_sum = sum(1 for v in filtered_visits if int(v["is_rewatch"] or 0) == 1)
    rewatch_count = max(rewatch_sum, max(0, visits_count - len(unique_visit_movies)))
    tickets_count = sum(int(v["ticket_count"] or 1) for v in filtered_visits)

    orphan_watched = 0
    liked_count = 0
    rating_sum = 0.0
    rated_count = 0
    spend_by_currency: dict[str, dict[str, Any]] = {}

    for v in filtered_visits:
        ms = v["money_spent"]
        if ms is not None and float(ms) > 0:
            c = (v["currency"] or preferred_currency).upper()
            cur_b = spend_by_currency.setdefault(c, {"total": 0.0, "entries": 0})
            cur_b["total"] = round(cur_b["total"] + float(ms), 2)
            cur_b["entries"] += 1

    for l in all_logs:
        mid = int(l["movie_id"])
        is_orphan = mid not in movies_with_any_visit
        ly = _extract_year_str(l["watched_date"], l["updated_at"])
        in_scope = (year_str is None) or (mid in unique_visit_movies) or (is_orphan and ly == year_str)

        if is_orphan and (year_str is None or ly == year_str):
            if int(l["watched"] or 0) == 1:
                orphan_watched += 1
            ms = l["money_spent"]
            if ms is not None and float(ms) > 0:
                c = (l["currency"] or preferred_currency).upper()
                cur_b = spend_by_currency.setdefault(c, {"total": 0.0, "entries": 0})
                cur_b["total"] = round(cur_b["total"] + float(ms), 2)
                cur_b["entries"] += 1

        if in_scope:
            if int(l["liked"] or 0) == 1:
                liked_count += 1
            if l["rating"] is not None:
                rating_sum += float(l["rating"])
                rated_count += 1

    watched_count = len(unique_visit_movies) + orphan_watched
    visits_count += orphan_watched
    tickets_count += orphan_watched
    avg_rating = round(rating_sum / rated_count, 2) if rated_count > 0 else None

    primary_spend = spend_by_currency.get(preferred_currency, {}).get("total", 0.0)
    if primary_spend == 0.0 and spend_by_currency:
        first_curr = next(iter(spend_by_currency))
        primary_spend = spend_by_currency[first_curr]["total"]
        display_currency = first_curr
    else:
        display_currency = preferred_currency

    theatre_agg: dict[str, list[float]] = {}
    for v in filtered_visits:
        tl = (v["theatre_location"] or "").strip()
        if tl:
            bucket = theatre_agg.setdefault(tl, [0.0, 0.0])
            bucket[0] += 1.0
            bucket[1] += float(v["money_spent"] or 0.0)
    top_theatre = ""
    top_theatre_visits = 0
    if theatre_agg:
        top_theatre, (t_vis, _t_sp) = max(theatre_agg.items(), key=lambda kv: (kv[1][0], kv[1][1]))
        top_theatre_visits = int(t_vis)

    return {
        "selected_year": year,
        "current_year": current_year,
        "available_years": available_years,
        "watched_count": int(watched_count),
        "visits_count": int(visits_count),
        "rewatch_count": int(rewatch_count),
        "tickets_count": int(tickets_count),
        "liked_count": int(liked_count),
        "watchlist_count": int(counts_row["watchlist_count"] or 0),
        "lists_count": int(counts_row["lists_count"] or 0),
        "rated_count": int(rated_count),
        "avg_rating": avg_rating,
        "total_spent": primary_spend,
        "display_currency": display_currency,
        "spend_by_currency": spend_by_currency,
        "top_theatre": top_theatre,
        "top_theatre_visits": top_theatre_visits,
        "connected_portals": [r["portal"] for r in connected_rows],
        "wrapped_status": compute_wrapped_availability(current_year),
    }


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=SESSION_IDLE_TIMEOUT_SECONDS,
        path="/",
    )


def _persist_external_item(conn, item: dict[str, Any]) -> int:
    clean_title = (item.get("title") or "").strip()
    ryear = item.get("release_year")
    rdate = (item.get("release_date") or "").strip()
    if not ryear and len(rdate) >= 4 and rdate[:4].isdigit():
        ryear = int(rdate[:4])

    if ryear:
        existing = conn.execute(
            "SELECT id FROM movies WHERE LOWER(title) = LOWER(?) AND release_year = ?",
            (clean_title, ryear),
        ).fetchone()
    else:
        existing = conn.execute(
            "SELECT id FROM movies WHERE LOWER(title) = LOWER(?)",
            (clean_title,),
        ).fetchone()
    if existing:
        return int(existing["id"])

    wiki_slug = (item.get("wiki_slug") or "").strip()
    raw_poster = (item.get("raw_poster_url") or item.get("poster_url") or "").strip()
    if raw_poster.startswith("/api/poster-proxy"):
        raw_poster = ""
    overview = (item.get("overview") or "").strip()
    director = (item.get("director") or "").strip()
    cast_members = (item.get("cast_members") or "").strip()
    lang = (item.get("language") or "en").lower()[:2]
    ctry = (item.get("country") or "US").upper()[:2]

    if wiki_slug and (not raw_poster or len(overview) < 60 or not director or not cast_members):
        enriched = enrich_wiki_film_details(wiki_slug)
        if enriched.get("poster_url") and not raw_poster:
            raw_poster = enriched["poster_url"]
        if enriched.get("overview") and len(enriched["overview"]) > len(overview):
            overview = enriched["overview"]
        if enriched.get("director") and not director:
            director = enriched["director"]
        if enriched.get("cast_members") and not cast_members:
            cast_members = enriched["cast_members"]
        if enriched.get("language"):
            lang = enriched["language"]
        if enriched.get("country"):
            ctry = enriched["country"]

    ind_map = {"te": "Tollywood", "hi": "Bollywood", "ta": "Kollywood", "ml": "Mollywood", "kn": "Sandalwood"}
    industry = ind_map.get(lang, "Regional Indian" if ctry == "IN" else "World")
    cur = conn.execute(
        """
        INSERT INTO movies (
            title, original_title, release_date, release_year, release_status,
            language, language_name, country, country_name, industry, certificate,
            runtime, director, cast_members, genres, overview, poster_url, wiki_slug, source
        ) VALUES (?, ?, ?, ?, 'released', ?, ?, ?, ?, ?, 'UA', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            clean_title,
            clean_title,
            rdate or (f"{ryear}-01-01" if ryear else ""),
            ryear,
            lang,
            LANGUAGE_CATALOG.get(lang, lang.upper()),
            ctry,
            COUNTRY_CATALOG.get(ctry, ctry),
            industry,
            item.get("runtime"),
            director,
            cast_members,
            json.dumps(item.get("genres") or ["Drama"]),
            overview,
            raw_poster,
            wiki_slug,
            item.get("source") or "external",
        ),
    )
    return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# Metadata, Real Official Poster Cache, Poster Proxy & User Avatars
# ---------------------------------------------------------------------------


_META_CATALOG_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_HOME_FEED_CACHE: dict[str, Any] = {"ts": 0.0, "today": "", "new_rows": None, "upcoming_rows": None}
_META_CACHE_TTL = 300.0
_HOME_CACHE_TTL = 120.0


def _invalidate_catalog_caches() -> None:
    _META_CATALOG_CACHE["ts"] = 0.0
    _META_CATALOG_CACHE["data"] = None
    _HOME_FEED_CACHE["ts"] = 0.0
    _HOME_FEED_CACHE["new_rows"] = None
    _HOME_FEED_CACHE["upcoming_rows"] = None


def _get_cached_catalog_meta(conn: Any) -> dict[str, Any]:
    now_mono = time.monotonic()
    cached = _META_CATALOG_CACHE.get("data")
    if cached is not None and (now_mono - float(_META_CATALOG_CACHE.get("ts") or 0.0)) < _META_CACHE_TTL:
        return cached

    counts = conn.execute(
        """
        SELECT COUNT(*) AS total_movies,
               SUM(CASE WHEN country = 'IN' THEN 1 ELSE 0 END) AS indian_movies
        FROM movies
        """
    ).fetchone()
    cast_rows = conn.execute("SELECT cast_members FROM movies WHERE TRIM(COALESCE(cast_members, '')) != ''").fetchall()
    actor_counts: dict[str, int] = {}
    for cr in cast_rows:
        for raw_name in (cr["cast_members"] or "").split(","):
            name = raw_name.strip()
            if len(name) >= 2:
                actor_counts[name] = actor_counts.get(name, 0) + 1
    top_actors = [name for name, _ in sorted(actor_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:180]]
    data = {
        "total_movies": int(counts["total_movies"] or 0),
        "indian_movies": int(counts["indian_movies"] or 0),
        "actors": top_actors,
    }
    _META_CATALOG_CACHE["data"] = data
    _META_CATALOG_CACHE["ts"] = now_mono
    return data


@app.get("/api/meta")
def get_meta(response: Response, user: dict[str, Any] | None = Depends(get_optional_user)):
    now_mono = time.monotonic()
    cached = _META_CATALOG_CACHE.get("data")
    cache_fresh = cached is not None and (now_mono - float(_META_CATALOG_CACHE.get("ts") or 0.0)) < _META_CACHE_TTL

    user_theatres: list[str] = []
    if cache_fresh and not user:
        cat = cached
    else:
        with db_session() as conn:
            cat = _get_cached_catalog_meta(conn)
            if user:
                rows = conn.execute(
                    """
                    SELECT theatre_location
                    FROM (
                        SELECT theatre_location, updated_at AS ts
                        FROM user_movie_logs
                        WHERE user_id = ? AND TRIM(theatre_location) != ''
                        UNION ALL
                        SELECT theatre_location, created_at AS ts
                        FROM movie_visits
                        WHERE user_id = ? AND TRIM(theatre_location) != ''
                    ) t
                    GROUP BY theatre_location
                    ORDER BY MAX(ts) DESC
                    LIMIT 40
                    """,
                    (user["id"], user["id"]),
                ).fetchall()
                user_theatres = [r["theatre_location"] for r in rows]

    if response is not None and not user:
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"

    combined_theatres = list(dict.fromkeys([*user_theatres, *POPULAR_THEATRES]))
    return {
        "languages": [{"code": k, "name": v} for k, v in LANGUAGE_CATALOG.items()],
        "countries": [{"code": k, "name": v} for k, v in COUNTRY_CATALOG.items()],
        "industries": INDUSTRY_CATALOG,
        "currencies": list(SUPPORTED_CURRENCIES.values()),
        "theatres": combined_theatres,
        "actors": cat["actors"],
        "tmdb_configured": is_tmdb_configured(),
        "storage_backend": get_storage_backend_name(),
        "media_storage": get_media_storage_mode(),
        "s3_configured": is_s3_configured(),
        "gmail_oauth_configured": is_gmail_oauth_configured(),
        "total_catalog_movies": int(cat["total_movies"]),
        "indian_movies_count": int(cat["indian_movies"]),
    }


@app.api_route("/api/posters/{movie_id}.jpg", methods=["GET", "HEAD"])
def get_real_poster(movie_id: int):
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, tmdb_id, title, release_year, language_name, wiki_slug, poster_url FROM movies WHERE id = ?",
            (movie_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Movie not found")

    raw_bytes = resolve_and_cache_real_poster(
        movie_id=row["id"],
        title=row["title"],
        year=row["release_year"],
        language_name=row["language_name"],
        wiki_slug=row["wiki_slug"] or "",
        existing_url=row["poster_url"] or "",
        tmdb_id=row["tmdb_id"],
    )
    if raw_bytes:
        return Response(
            content=raw_bytes,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "public, max-age=86400",
                "Content-Length": str(len(raw_bytes)),
            },
        )
    svg = render_clean_unavailable_svg(row["title"], row["release_year"], row["language_name"])
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})


@app.api_route("/api/poster-proxy", methods=["GET", "HEAD"])
def proxy_suggestion_poster(url: str = Query(min_length=10, max_length=600)):
    """Proxy allowlisted official movie poster thumbnails for live autocomplete dropdown."""
    raw = proxy_allowed_poster_bytes(url)
    if not raw:
        raise HTTPException(status_code=404, detail="Poster image unavailable")
    media = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
    return Response(
        content=raw,
        media_type=media,
        headers={
            "Cache-Control": "public, max-age=86400",
            "Content-Length": str(len(raw)),
        },
    )


@app.api_route("/api/avatars/{user_id}.jpg", methods=["GET", "HEAD"])
def get_user_avatar(user_id: int):
    with db_session() as conn:
        raw = load_user_avatar(conn, user_id)
    if not raw:
        raise HTTPException(status_code=404, detail="No avatar uploaded")
    return Response(
        content=raw,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-cache",
            "Content-Length": str(len(raw)),
        },
    )


class PosterBatchRequest(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=60)


def _poster_bytes_for_id(movie_id: int) -> bytes | None:
    cache_path = REAL_POSTERS_DIR / f"movie_{movie_id}.jpg"
    if cache_path.is_file() and cache_path.stat().st_size > 1000:
        return cache_path.read_bytes()
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, tmdb_id, title, release_year, language_name, wiki_slug, poster_url FROM movies WHERE id = ?",
            (movie_id,),
        ).fetchone()
    if not row:
        return None
    return resolve_and_cache_real_poster(
        movie_id=row["id"],
        title=row["title"],
        year=row["release_year"],
        language_name=row["language_name"],
        wiki_slug=row["wiki_slug"] or "",
        existing_url=row["poster_url"] or "",
        tmdb_id=row["tmdb_id"],
    )


def _encode_data_uri(raw: bytes, max_width: int | None = None) -> str:
    payload = raw
    mime = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
    if HAS_PIL and max_width and len(raw) > 28_000:
        try:
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            if im.width > max_width:
                ratio = max_width / float(im.width)
                im = im.resize((max_width, max(1, int(im.height * ratio))), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=80, optimize=True)
            payload = buf.getvalue()
            mime = "image/jpeg"
        except Exception:
            pass
    return f"data:{mime};base64,{base64.b64encode(payload).decode('ascii')}"


def _poster_data_uri_for_id(movie_id: int, max_width: int = 260) -> str | None:
    raw = _poster_bytes_for_id(movie_id)
    if raw:
        return _encode_data_uri(raw, max_width=max_width)
    with db_session() as conn:
        row = conn.execute(
            "SELECT title, release_year, language_name FROM movies WHERE id = ?",
            (movie_id,),
        ).fetchone()
    if not row:
        return None
    svg = render_clean_unavailable_svg(row["title"], row["release_year"], row["language_name"])
    return f"data:image/svg+xml;base64,{base64.b64encode(svg.encode('utf-8')).decode('ascii')}"


@app.post("/api/posters-batch")
def get_posters_batch(payload: PosterBatchRequest):
    """Return compact base64 JPEG data URIs for a batch of movie IDs over standard JSON fetch."""
    posters: dict[str, str] = {}
    for mid in list(dict.fromkeys(payload.ids))[:60]:
        uri = _poster_data_uri_for_id(int(mid), max_width=260)
        if uri:
            posters[str(mid)] = uri
    return {"posters": posters}


@app.get("/api/poster-data/{movie_id}")
def get_single_poster_data(movie_id: int):
    uri = _poster_data_uri_for_id(movie_id, max_width=420)
    if not uri:
        raise HTTPException(status_code=404, detail="Poster unavailable")
    return {"data_uri": uri}


@app.get("/api/poster-proxy-data")
def get_proxy_poster_data(url: str = Query(min_length=10, max_length=600)):
    raw = proxy_allowed_poster_bytes(url)
    if not raw:
        raise HTTPException(status_code=404, detail="Poster unavailable")
    return {"data_uri": _encode_data_uri(raw, max_width=140)}


@app.get("/api/avatars-data/{user_id}")
def get_avatar_data(user_id: int):
    with db_session() as conn:
        raw = load_user_avatar(conn, user_id)
    if not raw:
        raise HTTPException(status_code=404, detail="No avatar uploaded")
    return {"data_uri": _encode_data_uri(raw, max_width=256)}


# ---------------------------------------------------------------------------
# Auth, Change Password & Profile Picture Routes
# ---------------------------------------------------------------------------


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, response: Response):
    with db_session() as conn:
        existing_email = conn.execute(
            "SELECT id FROM users WHERE LOWER(email) = LOWER(?)", (payload.email,)
        ).fetchone()
        if existing_email:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        existing_user = conn.execute(
            "SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (payload.username,)
        ).fetchone()
        if existing_user:
            raise HTTPException(status_code=409, detail="This username is already taken.")

        cur = conn.execute(
            """
            INSERT INTO users (name, username, email, password_hash, preferred_currency)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                payload.name.strip(),
                payload.username,
                payload.email,
                hash_password(payload.password),
                payload.preferred_currency,
            ),
        )
        user_id = int(cur.lastrowid)
        user_row = conn.execute(
            "SELECT id, name, username, email, preferred_currency, avatar_url, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        stats = _compute_user_stats(conn, user_id, payload.preferred_currency)

    user = dict(user_row)
    token = create_access_token(user["id"], user["username"], ttl_seconds=SESSION_IDLE_TIMEOUT_SECONDS)
    _set_auth_cookie(response, token)
    return {
        "user": user,
        "stats": stats,
        "token": token,
        "session_idle_timeout_seconds": SESSION_IDLE_TIMEOUT_SECONDS,
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest, response: Response):
    ident = payload.identifier.strip().lower()
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT id, name, username, email, password_hash, preferred_currency, avatar_url, created_at
            FROM users
            WHERE LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?)
            """,
            (ident, ident),
        ).fetchone()
        if not row or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email/username or password.")
        user = {k: row[k] for k in ("id", "name", "username", "email", "preferred_currency", "avatar_url", "created_at")}
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])

    token = create_access_token(user["id"], user["username"], ttl_seconds=SESSION_IDLE_TIMEOUT_SECONDS)
    _set_auth_cookie(response, token)
    return {
        "user": user,
        "stats": stats,
        "token": token,
        "session_idle_timeout_seconds": SESSION_IDLE_TIMEOUT_SECONDS,
    }


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return {"ok": True, "message": "Logged out of cinema!"}


@app.post("/api/auth/ping")
def ping_session(response: Response, user: dict[str, Any] = Depends(require_user)):
    """Refresh sliding 30-minute inactivity cookie while user is actively interacting."""
    refreshed = create_access_token(user["id"], user["username"], ttl_seconds=SESSION_IDLE_TIMEOUT_SECONDS)
    _set_auth_cookie(response, refreshed)
    return {"ok": True, "session_idle_timeout_seconds": SESSION_IDLE_TIMEOUT_SECONDS}


@app.get("/api/auth/me")
def get_me(
    request: Request,
    response: Response,
    year: int | None = None,
    user: dict[str, Any] | None = Depends(get_optional_user),
):
    if not user:
        expired = bool(getattr(request.state, "session_expired", False))
        if expired:
            response.delete_cookie(AUTH_COOKIE_NAME, path="/")
        return {
            "user": None,
            "stats": None,
            "session_expired": expired,
            "session_idle_timeout_seconds": SESSION_IDLE_TIMEOUT_SECONDS,
        }
    with db_session() as conn:
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"], year=year)
    return {
        "user": user,
        "stats": stats,
        "session_expired": False,
        "session_idle_timeout_seconds": SESSION_IDLE_TIMEOUT_SECONDS,
    }


@app.get("/api/stats/summary")
def get_stats_summary(year: int | None = None, user: dict[str, Any] = Depends(require_user)):
    """Return year-wise (or all-time when year is omitted) watched count, theatre spend, avg rating & top theatre."""
    with db_session() as conn:
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"], year=year)
    return {"stats": stats}


@app.patch("/api/auth/preferences")
def update_preferences(payload: PreferencesRequest, user: dict[str, Any] = Depends(require_user)):
    new_name = payload.name.strip() if payload.name else user["name"]
    new_curr = user["preferred_currency"]
    if payload.preferred_currency:
        code = payload.preferred_currency.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise HTTPException(status_code=400, detail="Unsupported currency code.")
        new_curr = code
    with db_session() as conn:
        conn.execute(
            "UPDATE users SET name = ?, preferred_currency = ? WHERE id = ?",
            (new_name, new_curr, user["id"]),
        )
        updated = conn.execute(
            "SELECT id, name, username, email, preferred_currency, avatar_url, created_at FROM users WHERE id = ?",
            (user["id"],),
        ).fetchone()
        stats = _compute_user_stats(conn, user["id"], new_curr)
    return {"user": dict(updated), "stats": stats}


@app.post("/api/auth/change-password")
def change_password(payload: ChangePasswordRequest, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
        if not row or not verify_password(payload.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(payload.new_password), user["id"]),
        )
    return {"ok": True, "message": "Password updated successfully."}


@app.post("/api/auth/avatar")
async def upload_avatar(file: UploadFile = File(...), user: dict[str, Any] = Depends(require_user)):
    raw = await file.read()
    if not raw or len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Please upload an image under 5 MB.")

    if HAS_PIL:
        try:
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            im = ImageOps.fit(im, (256, 256), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=86, optimize=True)
            avatar_bytes = buf.getvalue()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid image file.") from exc
    else:
        avatar_bytes = raw

    avatar_url = f"/api/avatars/{user['id']}.jpg?t={int(time.time())}"
    with db_session() as conn:
        storage_used = save_user_avatar(conn, int(user["id"]), avatar_bytes, avatar_url)
        updated = conn.execute(
            "SELECT id, name, username, email, preferred_currency, avatar_url, created_at FROM users WHERE id = ?",
            (user["id"],),
        ).fetchone()
    return {"user": dict(updated), "media_storage": storage_used}


@app.delete("/api/auth/avatar")
def delete_avatar(user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        delete_user_avatar(conn, int(user["id"]))
        updated = conn.execute(
            "SELECT id, name, username, email, preferred_currency, avatar_url, created_at FROM users WHERE id = ?",
            (user["id"],),
        ).fetchone()
    return {"user": dict(updated)}


# ---------------------------------------------------------------------------
# Opening Screen Carousel Feed (Dynamic Today-Accurate New Releases & Upcoming)
# + Automatic Future Release Sync API
# ---------------------------------------------------------------------------


def _get_cached_home_base_rows(conn: Any, today: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    today_str = today.isoformat()
    now_mono = time.monotonic()
    if (
        _HOME_FEED_CACHE.get("today") == today_str
        and _HOME_FEED_CACHE.get("new_rows") is not None
        and (now_mono - float(_HOME_FEED_CACHE.get("ts") or 0.0)) < _HOME_CACHE_TTL
    ):
        return _HOME_FEED_CACHE["new_rows"], _HOME_FEED_CACHE["upcoming_rows"]

    recent_cutoff = (today - timedelta(days=150)).isoformat()
    new_candidates = conn.execute(
        """
        SELECT * FROM movies
        WHERE release_date != ''
          AND release_date <= ?
          AND release_date >= ?
          AND TRIM(COALESCE(poster_url, '')) != ''
        ORDER BY
          CASE WHEN release_date >= ? THEN 0 ELSE 1 END,
          popularity DESC,
          release_date DESC
        LIMIT 45
        """,
        (today_str, recent_cutoff, (today - timedelta(days=75)).isoformat()),
    ).fetchall()

    def _prefer_cached_posters(rows: list[Any], limit: int = 20) -> list[Any]:
        with_jpg = [r for r in rows if (REAL_POSTERS_DIR / f"movie_{r['id']}.jpg").is_file()]
        without_jpg = [r for r in rows if not (REAL_POSTERS_DIR / f"movie_{r['id']}.jpg").is_file()]
        return (with_jpg + without_jpg)[:limit]

    new_rows = _prefer_cached_posters(new_candidates, 20)
    if len(new_rows) < 10:
        new_rows = _prefer_cached_posters(
            conn.execute(
                """
                SELECT * FROM movies
                WHERE release_date != '' AND release_date <= ?
                ORDER BY release_date DESC, popularity DESC
                LIMIT 40
                """,
                (today_str,),
            ).fetchall(),
            20,
        )

    upcoming_candidates = conn.execute(
        """
        SELECT * FROM movies
        WHERE release_date != ''
          AND release_date > ?
        ORDER BY
          CASE WHEN TRIM(COALESCE(poster_url, '')) != '' THEN 0 ELSE 1 END,
          release_date ASC,
          popularity DESC
        LIMIT 45
        """,
        (today_str,),
    ).fetchall()
    upcoming_rows = _prefer_cached_posters(upcoming_candidates, 20)

    ser_new = [_serialize_movie(r) for r in new_rows]
    ser_up = [_serialize_movie(r) for r in upcoming_rows]
    _HOME_FEED_CACHE["today"] = today_str
    _HOME_FEED_CACHE["new_rows"] = ser_new
    _HOME_FEED_CACHE["upcoming_rows"] = ser_up
    _HOME_FEED_CACHE["ts"] = now_mono
    return ser_new, ser_up


@app.get("/api/home")
def get_home_feed(
    response: Response,
    year: int | None = None,
    include_stats: bool = True,
    user: dict[str, Any] | None = Depends(get_optional_user),
):
    uid = user["id"] if user else None
    today = date.today()
    today_str = today.isoformat()

    now_mono = time.monotonic()
    cache_warm = (
        _HOME_FEED_CACHE.get("today") == today_str
        and _HOME_FEED_CACHE.get("new_rows") is not None
        and (now_mono - float(_HOME_FEED_CACHE.get("ts") or 0.0)) < _HOME_CACHE_TTL
    )

    if cache_warm and uid is None:
        new_releases = [dict(m) for m in _HOME_FEED_CACHE["new_rows"]]
        upcoming = [dict(m) for m in _HOME_FEED_CACHE["upcoming_rows"]]
        stats = None
    else:
        with db_session() as conn:
            raw_new, raw_up = _get_cached_home_base_rows(conn, today)
            new_releases = [dict(m) for m in raw_new]
            upcoming = [dict(m) for m in raw_up]
            if uid is not None:
                _hydrate_movies_for_user(conn, new_releases + upcoming, uid)
            stats = (
                _compute_user_stats(conn, uid, user["preferred_currency"], year=year)
                if (user and include_stats)
                else None
            )

    if uid is None:
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"

    return {
        "today": today_str,
        "new_releases": new_releases,
        "upcoming": upcoming,
        "stats": stats,
        "sync_status": get_sync_status(),
        "wrapped_status": compute_wrapped_availability(today.year),
    }


class ReleaseSyncRequest(BaseModel):
    years: list[int] | None = None
    max_per_list: int = Field(default=65, ge=10, le=150)


@app.get("/api/sync/status")
def sync_status_endpoint():
    """Return status of automatic future-release syncing and current decade coverage."""
    return get_sync_status()


@app.post("/api/sync/releases")
def trigger_release_sync(payload: ReleaseSyncRequest | None = None):
    """Trigger a live refresh of current & upcoming releases (and optional decade years)."""
    now_yr = date.today().year
    years = payload.years if (payload and payload.years) else [now_yr, now_yr + 1]
    safe_years = [y for y in years if 2000 <= y <= now_yr + 3][:10]
    res = sync_releases_for_years(
        safe_years or [now_yr, now_yr + 1],
        max_per_list=payload.max_per_list if payload else 65,
        cache_priority_posters=True,
    )
    _invalidate_catalog_caches()
    return {"sync": res, "status": get_sync_status()}


# ---------------------------------------------------------------------------
# Dynamic Search Suggestions + Catalog Filtering + External Movie Resolution
# ---------------------------------------------------------------------------


@app.get("/api/movies/suggest")
def suggest_movies(
    q: str = Query(default="", min_length=1, max_length=120),
    actor: str = "",
    language: str = "",
    country: str = "",
    year: int | None = None,
    include_live: bool = True,
):
    """Dynamic live autocomplete returning real film names + real posters from catalog & live APIs."""
    term = q.strip()
    if not term:
        return {"suggestions": []}

    like = f"%{term}%"
    prefix = f"{term}%"
    clauses = ["(title LIKE ? OR original_title LIKE ? OR cast_members LIKE ? OR director LIKE ?)"]
    params: list[Any] = [like, like, like, like]
    if actor.strip():
        clauses.append("cast_members LIKE ?")
        params.append(f"%{actor.strip()}%")
    if language.strip():
        clauses.append("LOWER(language) = ?")
        params.append(language.strip().lower())
    if country.strip():
        clauses.append("UPPER(country) = ?")
        params.append(country.strip().upper())
    if year is not None:
        clauses.append("release_year = ?")
        params.append(year)

    suggestions: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM movies
            WHERE {' AND '.join(clauses)}
            ORDER BY
                CASE WHEN title LIKE ? THEN 0 ELSE 1 END,
                popularity DESC
            LIMIT 8
            """,
            [*params, prefix],
        ).fetchall()

    for r in rows:
        m = _serialize_movie(r)
        key = f"{m['title'].lower()}-{m.get('release_year')}"
        seen_keys.add(key)
        suggestions.append(
            {
                "id": m["id"],
                "external": False,
                "title": m["title"],
                "release_date": m["release_date"],
                "release_year": m["release_year"],
                "language": m["language"],
                "language_name": m["language_name"],
                "country": m["country"],
                "country_name": m["country_name"],
                "director": m["director"],
                "cast_members": m["cast_members"],
                "poster_url": m["poster_url"],
                "source": "catalog",
            }
        )

    if include_live and len(term) >= 2 and len(suggestions) < 10 and not actor.strip():
        ext_hits = suggest_external_movies(term, limit=10 - len(suggestions))
        for ext in ext_hits:
            if language.strip() and ext.get("language", "").lower() != language.strip().lower():
                continue
            if country.strip() and ext.get("country", "").upper() != country.strip().upper():
                continue
            if year is not None and ext.get("release_year") and ext["release_year"] != year:
                continue
            key = f"{ext['title'].lower()}-{ext.get('release_year')}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            suggestions.append(ext)

    return {"suggestions": suggestions[:10]}


@app.post("/api/movies/resolve-external")
def resolve_external_movie(payload: ExternalResolveRequest, user: dict[str, Any] | None = Depends(get_optional_user)):
    with db_session() as conn:
        movie_id = _persist_external_item(conn, payload.model_dump())
        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
    # Immediately cache real official poster to StaticFiles /posters directory if not yet cached
    if row and not (REAL_POSTERS_DIR / f"movie_{movie_id}.jpg").is_file():
        resolve_and_cache_real_poster(
            movie_id=row["id"],
            title=row["title"],
            year=row["release_year"],
            language_name=row["language_name"],
            wiki_slug=row["wiki_slug"] or "",
            existing_url=row["poster_url"] or "",
            tmdb_id=row["tmdb_id"],
        )
    with db_session() as conn:
        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
        movie = _hydrate_movies_for_user(conn, [_serialize_movie(row)], user["id"] if user else None)[0]
    return {"movie": movie}


@app.get("/api/movies")
def list_movies(
    q: str = "",
    actor: str = "",
    language: str = "",
    country: str = "",
    industry: str = "",
    year: int | None = None,
    date_from: str = "",
    date_to: str = "",
    sort: str = "popularity",
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=30, ge=1, le=150),
    user: dict[str, Any] | None = Depends(get_optional_user),
):
    clauses: list[str] = ["1=1"]
    params: list[Any] = []

    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(title LIKE ? OR original_title LIKE ? OR director LIKE ? OR cast_members LIKE ? OR genres LIKE ? OR language_name LIKE ?)"
        )
        params.extend([like, like, like, like, like, like])
    if actor.strip():
        clauses.append("cast_members LIKE ?")
        params.append(f"%{actor.strip()}%")
    if language.strip():
        clauses.append("LOWER(language) = ?")
        params.append(language.strip().lower())
    if country.strip():
        clauses.append("UPPER(country) = ?")
        params.append(country.strip().upper())
    if industry.strip():
        ind = industry.strip()
        if ind.lower() == "indian":
            clauses.append("UPPER(country) = 'IN'")
        else:
            clauses.append("LOWER(industry) = ?")
            params.append(ind.lower())
    if year is not None:
        clauses.append("release_year = ?")
        params.append(year)
    if date_from.strip():
        clauses.append("release_date >= ?")
        params.append(date_from.strip())
    if date_to.strip():
        clauses.append("release_date <= ?")
        params.append(date_to.strip())

    order_map = {
        "popularity": "popularity DESC, release_date DESC",
        "release_desc": "release_date DESC, popularity DESC",
        "release_asc": "CASE WHEN release_date = '' THEN '9999' ELSE release_date END ASC, title ASC",
        "rating_desc": "vote_average DESC, popularity DESC",
        "actor_asc": "CASE WHEN TRIM(COALESCE(cast_members, '')) = '' THEN 'zzzz' ELSE cast_members END COLLATE NOCASE ASC, popularity DESC",
        "actor_desc": "CASE WHEN TRIM(COALESCE(cast_members, '')) = '' THEN '' ELSE cast_members END COLLATE NOCASE DESC, popularity DESC",
        "title_asc": "title COLLATE NOCASE ASC",
    }
    order_sql = order_map.get(sort, order_map["popularity"])
    where_sql = " AND ".join(clauses)
    offset = (page - 1) * limit

    search_trigger = (q.strip() or actor.strip())
    with db_session() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM movies WHERE {where_sql}", params).fetchone()[0]
        # Auto-discover from live external APIs whenever a text/actor search has few local matches
        if total < 6 and search_trigger and page == 1:
            if is_tmdb_configured():
                try:
                    search_or_discover_tmdb(
                        q=search_trigger, language=language, country=country, year=year,
                        date_from=date_from, date_to=date_to, page=1,
                    )
                except Exception:
                    pass
            else:
                ext_hits = suggest_external_movies(search_trigger, limit=8)
                for item in ext_hits:
                    if item.get("external"):
                        try:
                            _persist_external_item(conn, item)
                        except Exception:
                            continue
            total = conn.execute(f"SELECT COUNT(*) FROM movies WHERE {where_sql}", params).fetchone()[0]

        rows = conn.execute(
            f"SELECT * FROM movies WHERE {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        movies = _hydrate_movies_for_user(conn, [_serialize_movie(r) for r in rows], user["id"] if user else None)

    return {
        "results": movies,
        "total": int(total),
        "page": page,
        "total_pages": max(1, (int(total) + limit - 1) // limit),
    }


@app.post("/api/movies", status_code=status.HTTP_201_CREATED)
def create_custom_movie(payload: MovieCreateRequest, user: dict[str, Any] = Depends(require_user)):
    rdate = payload.release_date.strip()
    ryear = payload.release_year
    if not ryear and len(rdate) >= 4 and rdate[:4].isdigit():
        ryear = int(rdate[:4])
    if not rdate and ryear:
        rdate = f"{ryear}-01-01"

    lang = payload.language.strip().lower()[:2] or "te"
    lang_name = LANGUAGE_CATALOG.get(lang, lang.upper())
    ctry = payload.country.strip().upper()[:2] or "IN"
    ctry_name = COUNTRY_CATALOG.get(ctry, ctry)
    ind_map = {"te": "Tollywood", "hi": "Bollywood", "ta": "Kollywood", "ml": "Mollywood", "kn": "Sandalwood"}
    industry = payload.industry.strip() or ind_map.get(lang, "Regional Indian" if ctry == "IN" else "World")

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO movies (
                title, original_title, release_date, release_year, release_status,
                language, language_name, country, country_name, industry, certificate,
                runtime, director, cast_members, genres, overview, poster_url, wiki_slug, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'custom')
            """,
            (
                payload.title.strip(),
                (payload.original_title or payload.title).strip(),
                rdate,
                ryear,
                payload.release_status,
                lang,
                lang_name,
                ctry,
                ctry_name,
                industry,
                payload.certificate.strip() or "UA",
                payload.runtime,
                payload.director.strip(),
                payload.cast_members.strip(),
                json.dumps([g.strip() for g in payload.genres if g.strip()]),
                payload.overview.strip(),
                payload.poster_url.strip(),
                payload.wiki_slug.strip(),
            ),
        )
        movie_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
        movie = _hydrate_movies_for_user(conn, [_serialize_movie(row)], user["id"])[0]
    return {"movie": movie}


@app.get("/api/movies/{movie_id}")
def get_movie_detail(movie_id: int, user: dict[str, Any] | None = Depends(get_optional_user)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Movie not found.")
        movie = _hydrate_movies_for_user(
            conn,
            [_serialize_movie(row)],
            user["id"] if user else None,
            include_visits=True,
        )[0]
    return {"movie": movie}


@app.put("/api/movies/{movie_id}/log")
def save_movie_log(movie_id: int, payload: MovieLogRequest, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        exists = conn.execute("SELECT id FROM movies WHERE id = ?", (movie_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Movie not found.")

        currency = (payload.currency or user["preferred_currency"] or "INR").upper()
        if currency not in SUPPORTED_CURRENCIES:
            currency = user["preferred_currency"] or "INR"

        watched_date = payload.watched_date.strip()
        if payload.watched and not watched_date:
            watched_date = date.today().isoformat()
        theatre = payload.theatre_location.strip()
        notes = payload.notes.strip()
        screen_fmt = payload.screen_format.strip() or infer_screen_format(f"{theatre} {notes}")
        platform = _normalize_platform(payload.booking_platform or ("ott" if "ott" in theatre.lower() or "home" in theatre.lower() else "manual"))
        ticket_count = max(1, int(payload.ticket_count or 1))

        existing_visits = conn.execute(
            """
            SELECT id FROM movie_visits
            WHERE user_id = ? AND movie_id = ?
            ORDER BY COALESCE(NULLIF(watched_date, ''), SUBSTR(created_at, 1, 10)) ASC, id ASC
            """,
            (user["id"], movie_id),
        ).fetchall()

        conn.execute(
            """
            INSERT INTO user_movie_logs (
                user_id, movie_id, watched, liked, rating, money_spent, currency,
                theatre_location, watched_date, notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, movie_id) DO UPDATE SET
                watched = excluded.watched,
                liked = excluded.liked,
                rating = excluded.rating,
                money_spent = excluded.money_spent,
                currency = excluded.currency,
                theatre_location = excluded.theatre_location,
                watched_date = excluded.watched_date,
                notes = excluded.notes,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                user["id"],
                movie_id,
                1 if (payload.watched or len(existing_visits) > 1) else 0,
                1 if payload.liked else 0,
                payload.rating,
                payload.money_spent,
                currency,
                theatre,
                watched_date,
                notes,
            ),
        )

        has_visit_data = payload.watched or (payload.money_spent is not None and payload.money_spent > 0) or bool(theatre)
        if len(existing_visits) == 0 and has_visit_data:
            conn.execute(
                """
                INSERT INTO movie_visits (
                    user_id, movie_id, watched_date, money_spent, currency,
                    ticket_count, theatre_location, screen_format, booking_platform,
                    is_rewatch, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    user["id"],
                    movie_id,
                    watched_date or date.today().isoformat(),
                    payload.money_spent,
                    currency,
                    ticket_count,
                    theatre,
                    screen_fmt,
                    platform,
                    notes[:1000],
                ),
            )
        elif len(existing_visits) == 1:
            if has_visit_data:
                conn.execute(
                    """
                    UPDATE movie_visits
                    SET watched_date = ?, money_spent = ?, currency = ?, ticket_count = ?,
                        theatre_location = ?,
                        screen_format = CASE WHEN ? != '' THEN ? ELSE screen_format END,
                        booking_platform = CASE WHEN ? != '' THEN ? ELSE booking_platform END,
                        notes = ?
                    WHERE id = ?
                    """,
                    (
                        watched_date or date.today().isoformat(),
                        payload.money_spent,
                        currency,
                        ticket_count,
                        theatre,
                        payload.screen_format.strip(),
                        screen_fmt,
                        payload.booking_platform.strip(),
                        platform,
                        notes[:1000],
                        existing_visits[0]["id"],
                    ),
                )
            else:
                conn.execute("DELETE FROM movie_visits WHERE id = ?", (existing_visits[0]["id"],))
        elif len(existing_visits) >= 2:
            # Preserve individual rewatch visits & keep rollup summary consistent
            _sync_log_from_visits(conn, user["id"], movie_id, currency)

        if payload.remove_from_watchlist and (payload.watched or len(existing_visits) > 0):
            conn.execute(
                "DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?",
                (user["id"], movie_id),
            )

        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
        movie = _hydrate_movies_for_user(conn, [_serialize_movie(row)], user["id"], include_visits=True)[0]
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])

    return {"movie": movie, "stats": stats}


@app.delete("/api/movies/{movie_id}/log")
def delete_movie_log(movie_id: int, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        conn.execute(
            "DELETE FROM movie_visits WHERE user_id = ? AND movie_id = ?",
            (user["id"], movie_id),
        )
        conn.execute(
            "DELETE FROM user_movie_logs WHERE user_id = ? AND movie_id = ?",
            (user["id"], movie_id),
        )
        conn.execute(
            """
            UPDATE ticket_sync_events
            SET source_channel = 'dismissed'
            WHERE user_id = ? AND movie_id = ? AND source_channel != 'dismissed'
            """,
            (user["id"], movie_id),
        )
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {"ok": True, "stats": stats}


@app.get("/api/movies/{movie_id}/visits")
def get_movie_visits(movie_id: int, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        exists = conn.execute("SELECT id FROM movies WHERE id = ?", (movie_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Movie not found.")
        visits = _fetch_movie_visits(conn, user["id"], movie_id)
    return {
        "visits": visits,
        "watch_count": len(visits),
        "rewatch_count": max(0, len(visits) - 1),
    }


@app.post("/api/movies/{movie_id}/rewatch", status_code=status.HTTP_201_CREATED)
def add_movie_rewatch(
    movie_id: int,
    payload: MovieRewatchRequest,
    user: dict[str, Any] = Depends(require_user),
):
    """Log an additional theatrical/home screening (rewatch) with its own price, venue, date & format."""
    with db_session() as conn:
        exists = conn.execute("SELECT id, title FROM movies WHERE id = ?", (movie_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Movie not found.")

        currency = (payload.currency or user["preferred_currency"] or "INR").upper()
        if currency not in SUPPORTED_CURRENCIES:
            currency = user["preferred_currency"] or "INR"

        watched_date = payload.watched_date.strip() or date.today().isoformat()
        theatre = payload.theatre_location.strip()
        notes = payload.notes.strip()
        screen_fmt = payload.screen_format.strip() or infer_screen_format(f"{theatre} {notes}")
        platform = _normalize_platform(payload.booking_platform)
        ticket_count = max(1, int(payload.ticket_count or 1))

        prior_count = conn.execute(
            "SELECT COUNT(*) FROM movie_visits WHERE user_id = ? AND movie_id = ?",
            (user["id"], movie_id),
        ).fetchone()[0]

        cur = conn.execute(
            """
            INSERT INTO movie_visits (
                user_id, movie_id, watched_date, money_spent, currency,
                ticket_count, theatre_location, screen_format, booking_platform,
                is_rewatch, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                movie_id,
                watched_date,
                payload.money_spent,
                currency,
                ticket_count,
                theatre,
                screen_fmt,
                platform,
                1 if prior_count > 0 else 0,
                notes,
            ),
        )
        new_visit_id = int(cur.lastrowid)
        visits = _sync_log_from_visits(conn, user["id"], movie_id, currency)
        conn.execute(
            "DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?",
            (user["id"], movie_id),
        )
        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
        movie = _hydrate_movies_for_user(conn, [_serialize_movie(row)], user["id"], include_visits=True)[0]
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])

    created_visit = next((v for v in visits if v["id"] == new_visit_id), visits[-1] if visits else None)
    return {
        "visit": created_visit,
        "visits": visits,
        "watch_count": len(visits),
        "rewatch_count": max(0, len(visits) - 1),
        "movie": movie,
        "stats": stats,
    }


@app.put("/api/movies/{movie_id}/visits/{visit_id}")
def update_movie_visit(
    movie_id: int,
    visit_id: int,
    payload: MovieRewatchRequest,
    user: dict[str, Any] = Depends(require_user),
):
    with db_session() as conn:
        existing = conn.execute(
            "SELECT id FROM movie_visits WHERE id = ? AND user_id = ? AND movie_id = ?",
            (visit_id, user["id"], movie_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Screening visit not found.")

        currency = (payload.currency or user["preferred_currency"] or "INR").upper()
        if currency not in SUPPORTED_CURRENCIES:
            currency = user["preferred_currency"] or "INR"
        watched_date = payload.watched_date.strip() or date.today().isoformat()
        theatre = payload.theatre_location.strip()
        notes = payload.notes.strip()
        screen_fmt = payload.screen_format.strip() or infer_screen_format(f"{theatre} {notes}")
        platform = _normalize_platform(payload.booking_platform)
        ticket_count = max(1, int(payload.ticket_count or 1))

        conn.execute(
            """
            UPDATE movie_visits
            SET watched_date = ?, money_spent = ?, currency = ?, ticket_count = ?,
                theatre_location = ?, screen_format = ?, booking_platform = ?, notes = ?
            WHERE id = ? AND user_id = ? AND movie_id = ?
            """,
            (
                watched_date,
                payload.money_spent,
                currency,
                ticket_count,
                theatre,
                screen_fmt,
                platform,
                notes,
                visit_id,
                user["id"],
                movie_id,
            ),
        )
        visits = _sync_log_from_visits(conn, user["id"], movie_id, currency)
        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
        movie = _hydrate_movies_for_user(conn, [_serialize_movie(row)], user["id"], include_visits=True)[0]
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])

    return {"visits": visits, "movie": movie, "stats": stats}


@app.delete("/api/movies/{movie_id}/visits/{visit_id}")
def delete_movie_visit(
    movie_id: int,
    visit_id: int,
    user: dict[str, Any] = Depends(require_user),
):
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM movie_visits WHERE id = ? AND user_id = ? AND movie_id = ?",
            (visit_id, user["id"], movie_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Screening visit not found.")
        visits = _sync_log_from_visits(conn, user["id"], movie_id, user["preferred_currency"])
        row = conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
        movie = _hydrate_movies_for_user(conn, [_serialize_movie(row)], user["id"], include_visits=True)[0]
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])

    return {
        "ok": True,
        "visits": visits,
        "watch_count": len(visits),
        "rewatch_count": max(0, len(visits) - 1),
        "movie": movie,
        "stats": stats,
    }


# ---------------------------------------------------------------------------
# Watchlist, Diary & Custom Lists
# ---------------------------------------------------------------------------


@app.get("/api/watchlist")
def get_watchlist(
    q: str = "",
    language: str = "",
    country: str = "",
    year: int | None = None,
    sort: str = "added_desc",
    user: dict[str, Any] = Depends(require_user),
):
    clauses = ["w.user_id = ?"]
    params: list[Any] = [user["id"]]
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(m.title LIKE ? OR m.director LIKE ? OR m.cast_members LIKE ?)")
        params.extend([like, like, like])
    if language.strip():
        clauses.append("LOWER(m.language) = ?")
        params.append(language.strip().lower())
    if country.strip():
        clauses.append("UPPER(m.country) = ?")
        params.append(country.strip().upper())
    if year is not None:
        clauses.append("m.release_year = ?")
        params.append(year)

    order_map = {
        "added_desc": "w.added_at DESC",
        "added_asc": "w.added_at ASC",
        "release_desc": "m.release_date DESC",
        "title_asc": "m.title COLLATE NOCASE ASC",
    }
    order_sql = order_map.get(sort, "w.added_at DESC")

    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT m.*, w.added_at AS watchlist_added_at
            FROM watchlist w
            JOIN movies m ON m.id = w.movie_id
            WHERE {' AND '.join(clauses)}
            ORDER BY {order_sql}
            """,
            params,
        ).fetchall()
        movies = _hydrate_movies_for_user(conn, [_serialize_movie(r) for r in rows], user["id"])
        for m, r in zip(movies, rows):
            m["watchlist_added_at"] = r["watchlist_added_at"]
    return {"results": movies, "total": len(movies)}


@app.post("/api/watchlist/{movie_id}", status_code=status.HTTP_201_CREATED)
def add_to_watchlist(movie_id: int, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        exists = conn.execute("SELECT id FROM movies WHERE id = ?", (movie_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Movie not found.")
        conn.execute(
            "INSERT OR IGNORE INTO watchlist (user_id, movie_id) VALUES (?, ?)",
            (user["id"], movie_id),
        )
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {"in_watchlist": True, "stats": stats}


@app.delete("/api/watchlist/{movie_id}")
def remove_from_watchlist(movie_id: int, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        conn.execute(
            "DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?",
            (user["id"], movie_id),
        )
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {"in_watchlist": False, "stats": stats}


@app.get("/api/diary")
def get_diary(
    year: int | None = None,
    theatre: str = "",
    liked_only: bool = False,
    q: str = "",
    user: dict[str, Any] = Depends(require_user),
):
    v_clauses = ["v.user_id = ?"]
    v_params: list[Any] = [user["id"]]
    if year is not None:
        v_clauses.append("SUBSTR(COALESCE(NULLIF(v.watched_date, ''), v.created_at), 1, 4) = ?")
        v_params.append(str(year))
    if theatre.strip():
        v_clauses.append("v.theatre_location LIKE ?")
        v_params.append(f"%{theatre.strip()}%")
    if liked_only:
        v_clauses.append("COALESCE(l.liked, 0) = 1")
    if q.strip():
        like = f"%{q.strip()}%"
        v_clauses.append("(m.title LIKE ? OR v.theatre_location LIKE ? OR v.notes LIKE ? OR COALESCE(l.notes, '') LIKE ?)")
        v_params.extend([like, like, like, like])

    o_clauses = [
        "l.user_id = ?",
        "NOT EXISTS (SELECT 1 FROM movie_visits mv WHERE mv.user_id = l.user_id AND mv.movie_id = l.movie_id)",
    ]
    o_params: list[Any] = [user["id"]]
    if year is not None:
        o_clauses.append("SUBSTR(COALESCE(NULLIF(l.watched_date, ''), l.updated_at), 1, 4) = ?")
        o_params.append(str(year))
    if theatre.strip():
        o_clauses.append("l.theatre_location LIKE ?")
        o_params.append(f"%{theatre.strip()}%")
    if liked_only:
        o_clauses.append("l.liked = 1")
    if q.strip():
        like = f"%{q.strip()}%"
        o_clauses.append("(m.title LIKE ? OR l.theatre_location LIKE ? OR l.notes LIKE ?)")
        o_params.extend([like, like, like])

    with db_session() as conn:
        visit_rows = conn.execute(
            f"""
            WITH numbered_visits AS (
                SELECT v.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY v.user_id, v.movie_id
                           ORDER BY COALESCE(NULLIF(v.watched_date, ''), SUBSTR(v.created_at, 1, 10)) ASC, v.id ASC
                       ) AS visit_number,
                       COUNT(*) OVER (PARTITION BY v.user_id, v.movie_id) AS total_movie_watches
                FROM movie_visits v
                WHERE v.user_id = ?
            )
            SELECT m.*, v.id AS visit_id, v.watched_date, v.money_spent, v.currency,
                   v.ticket_count, v.theatre_location, v.screen_format, v.booking_platform,
                   v.is_rewatch, v.notes AS visit_notes, v.created_at AS sort_ts,
                   v.visit_number, v.total_movie_watches,
                   COALESCE(l.liked, 0) AS liked, l.rating, COALESCE(l.notes, '') AS log_notes
            FROM numbered_visits v
            JOIN movies m ON m.id = v.movie_id
            LEFT JOIN user_movie_logs l ON l.user_id = v.user_id AND l.movie_id = v.movie_id
            WHERE {' AND '.join(v_clauses)}
            ORDER BY COALESCE(NULLIF(v.watched_date, ''), SUBSTR(v.created_at, 1, 10)) DESC, v.id DESC
            """,
            [user["id"], *v_params],
        ).fetchall()

        orphan_rows = conn.execute(
            f"""
            SELECT m.*, l.watched, l.liked, l.rating, l.money_spent, l.currency,
                   l.theatre_location, l.watched_date, l.notes, l.updated_at AS log_updated_at
            FROM user_movie_logs l
            JOIN movies m ON m.id = l.movie_id
            WHERE {' AND '.join(o_clauses)}
            ORDER BY COALESCE(NULLIF(l.watched_date, ''), l.updated_at) DESC
            """,
            o_params,
        ).fetchall()

        entries = []
        filtered_spend: dict[str, float] = {}
        theatre_counts: dict[str, dict[str, Any]] = {}
        rewatch_entries = 0
        tickets_total = 0

        for r in visit_rows:
            movie = _serialize_movie(r)
            is_rw = bool(r["is_rewatch"]) or int(r["visit_number"] or 1) > 1
            tcount = max(1, int(r["ticket_count"] or 1))
            if is_rw:
                rewatch_entries += 1
            tickets_total += tcount
            movie["user_state"] = {
                "visit_id": int(r["visit_id"]),
                "visit_number": int(r["visit_number"] or 1),
                "watch_count": int(r["total_movie_watches"] or 1),
                "rewatch_count": max(0, int(r["total_movie_watches"] or 1) - 1),
                "is_rewatch": is_rw,
                "watched": True,
                "liked": bool(r["liked"]),
                "rating": r["rating"],
                "money_spent": r["money_spent"],
                "currency": (r["currency"] or user["preferred_currency"]).upper(),
                "ticket_count": tcount,
                "screen_format": r["screen_format"] or "2D",
                "booking_platform": r["booking_platform"] or "manual",
                "theatre_location": r["theatre_location"] or "",
                "watched_date": r["watched_date"] or "",
                "notes": (r["visit_notes"] or r["log_notes"] or ""),
                "in_watchlist": False,
                "list_ids": [],
            }
            entries.append(movie)
            if r["money_spent"] is not None and r["money_spent"] > 0:
                curr = (r["currency"] or user["preferred_currency"]).upper()
                filtered_spend[curr] = round(filtered_spend.get(curr, 0.0) + float(r["money_spent"]), 2)
            th = (r["theatre_location"] or "").strip()
            if th:
                bucket = theatre_counts.setdefault(
                    th,
                    {"theatre": th, "visits": 0, "tickets": 0, "spent": 0.0, "currency": (r["currency"] or user["preferred_currency"]).upper()},
                )
                bucket["visits"] += 1
                bucket["tickets"] += tcount
                if r["money_spent"]:
                    bucket["spent"] = round(bucket["spent"] + float(r["money_spent"]), 2)

        for r in orphan_rows:
            movie = _serialize_movie(r)
            movie["user_state"] = {
                "visit_id": None,
                "visit_number": 1,
                "watch_count": 1 if r["watched"] else 0,
                "rewatch_count": 0,
                "is_rewatch": False,
                "watched": bool(r["watched"]),
                "liked": bool(r["liked"]),
                "rating": r["rating"],
                "money_spent": r["money_spent"],
                "currency": (r["currency"] or user["preferred_currency"]).upper(),
                "ticket_count": 1 if r["watched"] else 0,
                "screen_format": "2D",
                "booking_platform": "manual",
                "theatre_location": r["theatre_location"] or "",
                "watched_date": r["watched_date"] or "",
                "notes": r["notes"] or "",
                "in_watchlist": False,
                "list_ids": [],
            }
            entries.append(movie)
            if r["money_spent"] is not None and r["money_spent"] > 0:
                curr = (r["currency"] or user["preferred_currency"]).upper()
                filtered_spend[curr] = round(filtered_spend.get(curr, 0.0) + float(r["money_spent"]), 2)
            th = (r["theatre_location"] or "").strip()
            if th:
                bucket = theatre_counts.setdefault(
                    th,
                    {"theatre": th, "visits": 0, "tickets": 0, "spent": 0.0, "currency": (r["currency"] or user["preferred_currency"]).upper()},
                )
                bucket["visits"] += 1
                bucket["tickets"] += 1
                if r["money_spent"]:
                    bucket["spent"] = round(bucket["spent"] + float(r["money_spent"]), 2)

        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"], year=year)

    top_theatres = sorted(theatre_counts.values(), key=lambda x: (-x["visits"], -x["spent"]))[:8]
    return {
        "entries": entries,
        "total": len(entries),
        "rewatch_count": rewatch_entries,
        "tickets_count": tickets_total,
        "selected_year": year,
        "filtered_spend": filtered_spend,
        "top_theatres": top_theatres,
        "stats": stats,
    }


@app.get("/api/diary/export.csv")
def export_diary_csv(user: dict[str, Any] = Depends(require_user)):
    csv_content = export_user_diary_csv(user["id"])
    return StreamingResponse(
        iter([csv_content]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="cinewrapped-{user["username"]}-diary.csv"'},
    )


# ---------------------------------------------------------------------------
# Annual Cinema Wrapped (Exclusively LIVE Dec 10 – Dec 31 · Hidden Jan 1 – Dec 9)
# ---------------------------------------------------------------------------


@app.get("/api/wrapped/status")
def get_wrapped_status(user: dict[str, Any] | None = Depends(get_optional_user)):
    today = date.today()
    cur_yr = today.year
    if user:
        with db_session() as conn:
            years = _build_dynamic_year_window(conn, user["id"], cur_yr)
    else:
        years = sorted(range(cur_yr - 5, cur_yr + 6), reverse=True)
    current_avail = compute_wrapped_availability(cur_yr, today)
    return {
        "today": today.isoformat(),
        "current_year": cur_yr,
        "is_season_active": bool(current_avail.get("is_season_active")),
        "is_visible": bool(current_avail.get("is_visible")),
        "current": current_avail,
        "years": [compute_wrapped_availability(y, today) for y in years],
    }


@app.get("/api/wrapped/{year}")
def get_user_wrapped(
    year: int,
    preview: bool = False,
    user: dict[str, Any] = Depends(require_user),
):
    """Return a user's dynamically calculated 7-card Cinema Wrapped archive.

    Strict annual release window:
    - Exclusively active & visible from December 10 through December 31 every year.
    - Outside Dec 10–Dec 31 (Jan 1 – Dec 9), Wrapped is completely hidden & locked.
    - During Dec 10–Dec 31, current year and past completed years are unlocked; future years stay locked.
    """
    today = date.today()
    if year < 1990 or year > today.year + 10:
        raise HTTPException(status_code=400, detail="Invalid Wrapped year.")

    availability = compute_wrapped_availability(year, today)
    can_return_data = bool(availability["is_unlocked"])

    with db_session() as conn:
        available_years = _build_dynamic_year_window(conn, user["id"], today.year)
        wrapped_data = (
            build_user_wrapped(conn, user, year, poster_url_fn=_poster_url_for_row)
            if can_return_data
            else None
        )

    return {
        "year": year,
        "availability": availability,
        "is_preview": False,
        "available_years": available_years,
        "wrapped": wrapped_data,
    }


def _serialize_list_summary(conn, row: Any) -> dict[str, Any]:
    list_id = int(row["id"])
    item_rows = conn.execute(
        """
        SELECT m.id
        FROM list_items li
        JOIN movies m ON m.id = li.movie_id
        WHERE li.list_id = ?
        ORDER BY li.position ASC, li.added_at ASC
        """,
        (list_id,),
    ).fetchall()
    movie_ids = [int(r["id"]) for r in item_rows]
    posters = [f"/api/posters/{r['id']}.jpg?v=4" for r in item_rows[:4]]
    return {
        "id": list_id,
        "name": row["name"],
        "description": row["description"] or "",
        "is_ranked": bool(row["is_ranked"]),
        "movie_count": len(movie_ids),
        "movie_ids": movie_ids,
        "preview_posters": posters,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@app.get("/api/lists")
def get_user_lists(user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM lists WHERE user_id = ? ORDER BY updated_at DESC, created_at DESC",
            (user["id"],),
        ).fetchall()
        lists = [_serialize_list_summary(conn, r) for r in rows]
    return {"lists": lists}


@app.post("/api/lists", status_code=status.HTTP_201_CREATED)
def create_list(payload: ListCreateRequest, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO lists (user_id, name, description, is_ranked) VALUES (?, ?, ?, ?)",
            (user["id"], payload.name.strip(), payload.description.strip(), 1 if payload.is_ranked else 0),
        )
        list_id = int(cur.lastrowid)
        if payload.movie_id is not None:
            movie_exists = conn.execute("SELECT id FROM movies WHERE id = ?", (payload.movie_id,)).fetchone()
            if movie_exists:
                conn.execute(
                    "INSERT OR IGNORE INTO list_items (list_id, movie_id, position) VALUES (?, ?, 1)",
                    (list_id, payload.movie_id),
                )
        row = conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
        created = _serialize_list_summary(conn, row)
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {"list": created, "stats": stats}


@app.get("/api/lists/{list_id}")
def get_list_detail(list_id: int, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM lists WHERE id = ? AND user_id = ?", (list_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="List not found.")
        summary = _serialize_list_summary(conn, row)
        movie_rows = conn.execute(
            """
            SELECT m.*, li.position, li.added_at AS item_added_at
            FROM list_items li
            JOIN movies m ON m.id = li.movie_id
            WHERE li.list_id = ?
            ORDER BY li.position ASC, li.added_at ASC
            """,
            (list_id,),
        ).fetchall()
        movies = _hydrate_movies_for_user(conn, [_serialize_movie(r) for r in movie_rows], user["id"])
        for m, r in zip(movies, movie_rows):
            m["position"] = int(r["position"])
            m["item_added_at"] = r["item_added_at"]
        summary["movies"] = movies
    return {"list": summary}


@app.patch("/api/lists/{list_id}")
def update_list(list_id: int, payload: ListUpdateRequest, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM lists WHERE id = ? AND user_id = ?", (list_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="List not found.")
        name = payload.name.strip() if payload.name is not None else row["name"]
        desc = payload.description.strip() if payload.description is not None else row["description"]
        ranked = (1 if payload.is_ranked else 0) if payload.is_ranked is not None else row["is_ranked"]
        conn.execute(
            "UPDATE lists SET name = ?, description = ?, is_ranked = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (name, desc, ranked, list_id),
        )
        updated = conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
        summary = _serialize_list_summary(conn, updated)
    return {"list": summary}


@app.delete("/api/lists/{list_id}")
def delete_list(list_id: int, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        cur = conn.execute("DELETE FROM lists WHERE id = ? AND user_id = ?", (list_id, user["id"]))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="List not found.")
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {"ok": True, "stats": stats}


@app.post("/api/lists/{list_id}/items", status_code=status.HTTP_201_CREATED)
def add_movie_to_list(list_id: int, payload: ListItemAddRequest, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        lst = conn.execute("SELECT id FROM lists WHERE id = ? AND user_id = ?", (list_id, user["id"])).fetchone()
        if not lst:
            raise HTTPException(status_code=404, detail="List not found.")
        movie = conn.execute("SELECT id FROM movies WHERE id = ?", (payload.movie_id,)).fetchone()
        if not movie:
            raise HTTPException(status_code=404, detail="Movie not found.")
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), 0) FROM list_items WHERE list_id = ?",
            (list_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT OR IGNORE INTO list_items (list_id, movie_id, position) VALUES (?, ?, ?)",
            (list_id, payload.movie_id, int(max_pos) + 1),
        )
        conn.execute("UPDATE lists SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (list_id,))
        updated = conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
        summary = _serialize_list_summary(conn, updated)
    return {"list": summary}


@app.delete("/api/lists/{list_id}/items/{movie_id}")
def remove_movie_from_list(list_id: int, movie_id: int, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        lst = conn.execute("SELECT id FROM lists WHERE id = ? AND user_id = ?", (list_id, user["id"])).fetchone()
        if not lst:
            raise HTTPException(status_code=404, detail="List not found.")
        conn.execute("DELETE FROM list_items WHERE list_id = ? AND movie_id = ?", (list_id, movie_id))
        conn.execute("UPDATE lists SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (list_id,))
        updated = conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
        summary = _serialize_list_summary(conn, updated)
    return {"list": summary}


@app.put("/api/lists/{list_id}/reorder")
def reorder_list(list_id: int, payload: ListReorderRequest, user: dict[str, Any] = Depends(require_user)):
    with db_session() as conn:
        lst = conn.execute("SELECT id FROM lists WHERE id = ? AND user_id = ?", (list_id, user["id"])).fetchone()
        if not lst:
            raise HTTPException(status_code=404, detail="List not found.")
        for idx, mid in enumerate(payload.movie_ids, start=1):
            conn.execute(
                "UPDATE list_items SET position = ? WHERE list_id = ? AND movie_id = ?",
                (idx, list_id, mid),
            )
        conn.execute("UPDATE lists SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (list_id,))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Letterboxd & IMDb CSV Import
# ---------------------------------------------------------------------------


@app.post("/api/import/csv")
async def import_csv_file(
    file: UploadFile = File(...),
    target: str = Form("watchlist"),
    user: dict[str, Any] = Depends(require_user),
):
    raw_bytes = await file.read()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")
    try:
        summary = import_csv_records(
            user_id=user["id"],
            csv_text=text,
            target=target,
            default_currency=user["preferred_currency"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db_session() as conn:
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {"summary": summary, "stats": stats}


@app.post("/api/import/csv-text")
def import_csv_text(payload: CSVTextImportRequest, user: dict[str, Any] = Depends(require_user)):
    try:
        summary = import_csv_records(
            user_id=user["id"],
            csv_text=payload.csv_text,
            target=payload.target,
            default_currency=user["preferred_currency"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db_session() as conn:
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {"summary": summary, "stats": stats}


@app.get("/api/import/sample.csv")
def download_sample_csv():
    sample = (
        "Name,Year,Rating,Watched Date,Theatre Location,Money Spent,Currency,Liked,Notes\n"
        "Pushpa 2: The Rule,2024,4.5,2024-12-06,AMB Cinemas — Hyderabad,550,INR,Yes,Mass theatre celebration.\n"
        "Vikram,2022,4.5,2024-11-05,Sathyam Cinemas (SPI) — Chennai,380,INR,Yes,Incredible interval block.\n"
        "Aavesham,2024,4.5,2024-04-14,Cinepolis Lulu Mall — Kochi,320,INR,Yes,Fahadh Faasil stole the show.\n"
    )
    return PlainTextResponse(
        content=sample,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="letterboxd-sample-import.csv"'},
    )


# ---------------------------------------------------------------------------
# BookMyShow & District Ticket Portal Sync Integrations
# ---------------------------------------------------------------------------


class PortalConnectionUpdateRequest(BaseModel):
    connected: bool
    account_email: str = Field(default="", max_length=120)
    default_city: str = Field(default="", max_length=80)
    auto_mark_watched: bool = True
    auto_remove_watchlist: bool = True


class TicketParseImportRequest(BaseModel):
    raw_text: str = Field(min_length=8, max_length=60000)
    portal: str = Field(default="auto")
    subject: str = Field(default="", max_length=300)
    sender: str = Field(default="", max_length=200)
    source_channel: str = Field(default="receipt_paste", max_length=40)


class TicketWebhookPayload(BaseModel):
    text: str = Field(default="", max_length=60000)
    html: str = Field(default="", max_length=120000)
    subject: str = Field(default="", max_length=300)
    sender: str = Field(default="", max_length=200)


def _public_base_url(request: Request) -> str:
    """Resolve exact public HTTPS origin behind Vercel / reverse proxies for OAuth callbacks & webhooks."""
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    fwd_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    if fwd_host:
        scheme = fwd_proto or ("https" if IS_VERCEL else request.url.scheme)
        return f"{scheme}://{fwd_host}".rstrip("/")
    return str(request.base_url).rstrip("/")


@app.get("/api/integrations/portals")
def get_ticket_portals(request: Request, user: dict[str, Any] = Depends(require_user)):
    base_url = _public_base_url(request)
    return get_user_portal_state(user["id"], base_url=base_url)


@app.put("/api/integrations/portals/{portal}")
def update_ticket_portal(
    portal: str,
    payload: PortalConnectionUpdateRequest,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
):
    try:
        update_user_portal_connection(
            user_id=user["id"],
            portal=portal,
            connected=payload.connected,
            account_email=payload.account_email,
            default_city=payload.default_city,
            auto_mark_watched=payload.auto_mark_watched,
            auto_remove_watchlist=payload.auto_remove_watchlist,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    base_url = _public_base_url(request)
    state_data = get_user_portal_state(user["id"], base_url=base_url)
    with db_session() as conn:
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    return {**state_data, "stats": stats}


@app.post("/api/integrations/portals/{portal}/rotate-token")
def rotate_ticket_portal_token(
    portal: str,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
):
    try:
        rotate_portal_sync_token(user["id"], portal)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    base_url = _public_base_url(request)
    return get_user_portal_state(user["id"], base_url=base_url)


@app.get("/api/integrations/gmail/connect")
def start_gmail_oauth(request: Request, user: dict[str, Any] = Depends(require_user)):
    """Start 1-click built-in Google Gmail OAuth 2.0 flow so users never need manual Apps Script."""
    if not is_gmail_oauth_configured():
        raise HTTPException(
            status_code=400,
            detail="1-Click Gmail Auto-Sync is not configured yet. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in Vercel Environment Variables.",
        )
    base_url = _public_base_url(request)
    auth_url = build_google_auth_url(int(user["id"]), base_url)
    return {"auth_url": auth_url}


@app.get("/api/integrations/gmail/callback", include_in_schema=False)
def finish_gmail_oauth(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
):
    """Handle Google OAuth redirect, store encrypted refresh token, and run initial ticket scan."""
    from urllib.parse import quote

    if error:
        return RedirectResponse(url=f"/?gmail_sync=error&msg={quote(error)}#movies", status_code=302)
    state_data = verify_oauth_state(state)
    if not state_data or not code:
        return RedirectResponse(
            url=f"/?gmail_sync=error&msg={quote('Invalid or expired Gmail authorization link. Please try again.')}#movies",
            status_code=302,
        )
    user_id = int(state_data["uid"])
    redirect_uri = str(state_data.get("r") or f"{_public_base_url(request)}/api/integrations/gmail/callback")
    try:
        tok = exchange_code_for_tokens(code, redirect_uri)
        access_token = str(tok.get("access_token") or "").strip()
        refresh_token = str(tok.get("refresh_token") or "").strip()
        expires_in = int(tok.get("expires_in") or 3600)
        scope = str(tok.get("scope") or "")
        if not access_token:
            raise RuntimeError("Google did not return an access token.")
        gmail_email = fetch_gmail_profile_email(access_token)
        save_gmail_connection(
            user_id,
            gmail_email=gmail_email,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
            scope=scope,
        )
        sync_res = sync_gmail_tickets_for_user(user_id, max_results=20, auto_only=False)
        imported = int(sync_res.get("imported") or 0)
        return RedirectResponse(
            url=f"/?gmail_sync=connected&imported={imported}&email={quote(gmail_email)}#movies",
            status_code=302,
        )
    except Exception as exc:
        return RedirectResponse(
            url=f"/?gmail_sync=error&msg={quote(str(exc)[:180])}#movies",
            status_code=302,
        )


@app.post("/api/integrations/gmail/sync")
def sync_gmail_tickets(
    request: Request,
    auto: bool = False,
    user: dict[str, Any] = Depends(require_user),
):
    """Sync BookMyShow & District ticket confirmations directly from the user's connected Gmail."""
    res = sync_gmail_tickets_for_user(int(user["id"]), max_results=20, auto_only=auto)
    if res.get("skipped"):
        return res
    base_url = _public_base_url(request)
    portal_state = get_user_portal_state(int(user["id"]), base_url=base_url)
    with db_session() as conn:
        stats = _compute_user_stats(conn, int(user["id"]), user["preferred_currency"])
    return {**res, "stats": stats, "portal_state": portal_state}


@app.delete("/api/integrations/gmail/disconnect")
def disconnect_gmail(request: Request, user: dict[str, Any] = Depends(require_user)):
    """Revoke and disconnect automatic Gmail ticket sync for the current user."""
    disconnect_gmail_for_user(int(user["id"]))
    base_url = _public_base_url(request)
    return {"ok": True, "portal_state": get_user_portal_state(int(user["id"]), base_url=base_url)}


@app.get("/api/integrations/tickets/samples")
def get_sample_ticket_receipts(user: dict[str, Any] = Depends(require_user)):
    return {"samples": SAMPLE_BOOKING_RECEIPTS}


@app.post("/api/integrations/tickets/parse-import")
def parse_and_import_ticket(
    payload: TicketParseImportRequest,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
):
    try:
        result = ingest_ticket_booking(
            user_id=user["id"],
            raw_text=payload.raw_text,
            portal_hint=payload.portal,
            subject=payload.subject,
            sender=payload.sender,
            source_channel=payload.source_channel,
            require_connected=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db_session() as conn:
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    base_url = _public_base_url(request)
    portal_state = get_user_portal_state(user["id"], base_url=base_url)
    return {**result, "stats": stats, "portal_state": portal_state}


@app.post("/api/integrations/tickets/import-eml")
async def import_ticket_eml(
    request: Request,
    file: UploadFile = File(...),
    portal: str = Form("auto"),
    user: dict[str, Any] = Depends(require_user),
):
    raw_bytes = await file.read()
    if not raw_bytes or len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Please upload a valid .eml or .txt booking receipt under 5 MB.")
    extracted = extract_eml_payload(raw_bytes)
    try:
        result = ingest_ticket_booking(
            user_id=user["id"],
            raw_text=extracted["text"],
            portal_hint=portal,
            subject=extracted["subject"],
            sender=extracted["sender"],
            source_channel="eml_upload",
            require_connected=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db_session() as conn:
        stats = _compute_user_stats(conn, user["id"], user["preferred_currency"])
    base_url = _public_base_url(request)
    portal_state = get_user_portal_state(user["id"], base_url=base_url)
    return {**result, "stats": stats, "portal_state": portal_state}


@app.post("/api/integrations/tickets/webhook/{sync_token}")
def inbound_ticket_webhook(sync_token: str, payload: TicketWebhookPayload):
    """Per-user authenticated webhook for Gmail Apps Script / Shortcuts / Zapier auto-sync."""
    conn_row = lookup_user_by_sync_token(sync_token)
    if not conn_row:
        raise HTTPException(status_code=404, detail="Invalid sync webhook token.")
    if not conn_row["connected"]:
        raise HTTPException(
            status_code=403,
            detail=f"{conn_row['portal']} auto-sync is disconnected for this user. Re-enable it in Profile -> Connect BMS / District.",
        )
    raw = payload.text.strip() or payload.html.strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Webhook payload must include 'text' or 'html' booking content.")
    try:
        result = ingest_ticket_booking(
            user_id=int(conn_row["user_id"]),
            raw_text=raw,
            portal_hint=conn_row["portal"],
            subject=payload.subject,
            sender=payload.sender,
            source_channel="webhook_auto",
            require_connected=True,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, **result}


@app.delete("/api/integrations/tickets/events/{event_id}")
def remove_ticket_sync_event(
    event_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
):
    """Remove a synced ticket event and cleanly undo its auto-logged visit/log entry."""
    deleted = delete_ticket_sync_event(int(user["id"]), event_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Synced ticket event not found.")
    base_url = _public_base_url(request)
    portal_state = get_user_portal_state(int(user["id"]), base_url=base_url)
    with db_session() as conn:
        stats = _compute_user_stats(conn, int(user["id"]), user["preferred_currency"])
    return {"ok": True, "stats": stats, "portal_state": portal_state}


@app.get("/api/cron/sync-releases", include_in_schema=False)
def cron_sync_releases(request: Request):
    """Daily cron invoked by Vercel Cron Jobs: syncs upcoming film releases AND connected Gmail tickets."""
    expected = os.environ.get("CRON_SECRET", "").strip()
    if expected:
        auth_header = request.headers.get("authorization", "")
        if auth_header != f"Bearer {expected}":
            raise HTTPException(status_code=401, detail="Unauthorized cron request.")
    now_yr = date.today().year
    res = sync_releases_for_years([now_yr, now_yr + 1], max_per_list=60)
    _invalidate_catalog_caches()
    gmail_res = sync_all_connected_gmail_users()
    return {"ok": True, "sync": res, "gmail_sync": gmail_res}


# ---------------------------------------------------------------------------
# Privacy Policy & Terms (Required for Google Cloud OAuth Consent Screen)
# ---------------------------------------------------------------------------


@app.get("/privacy", include_in_schema=False)
def serve_privacy_policy():
    return HTMLResponse(
        """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Privacy Policy — CineWrapped</title>
<style>body{background:#000;color:#e5e5e5;font-family:system-ui,-apple-system,sans-serif;max-width:740px;margin:48px auto;padding:0 20px;line-height:1.65}h1,h2{color:#fff}a{color:#e50914}code{background:#151515;padding:2px 6px;border-radius:4px}</style>
</head><body><h1>CineWrapped Privacy Policy</h1><p><strong>Effective Date:</strong> December 2026</p>
<h2>1. What Data CineWrapped Collects</h2><p>CineWrapped stores your account details (name, username, email, hashed password, preferred currency, optional profile picture) and the movies, ratings, rewatches, ticket spends, watchlists, and lists you explicitly log.</p>
<h2>2. Optional Gmail Read-Only Ticket Auto-Sync</h2><p>If you choose to connect Gmail, CineWrapped requests strictly read-only access (<code>gmail.readonly</code>) solely to search for confirmed cinema booking receipts from <strong>BookMyShow</strong>, <strong>District by Zomato</strong>, and <strong>Cinépolis India</strong>. We extract only the movie title, theatre name, show date/time, seat count, and total ticket price to add to your private CineWrapped Diary. We never read unrelated personal emails, never send or modify emails, never sell or share Google user data with third parties, and never use Google data to train AI/ML models.</p>
<h2>3. Data Security &amp; Revocation</h2><p>OAuth tokens are encrypted at rest. You can disconnect Gmail anytime from <strong>Profile → Connect BMS / District → Disconnect</strong> or revoke access at <a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.</p>
<p><a href="/">← Back to CineWrapped</a></p></body></html>"""
    )


@app.get("/terms", include_in_schema=False)
def serve_terms():
    return HTMLResponse(
        """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Terms of Service — CineWrapped</title>
<style>body{background:#000;color:#e5e5e5;font-family:system-ui,-apple-system,sans-serif;max-width:740px;margin:48px auto;padding:0 20px;line-height:1.65}h1,h2{color:#fff}a{color:#e50914}</style>
</head><body><h1>CineWrapped Terms of Service</h1><p>CineWrapped is a personal cinema diary, ticket spend tracker, and annual Cinema Wrapped generator. By creating an account, you agree to use the service lawfully and only connect email accounts that you personally own. CineWrapped is an independent tracker and is not affiliated with BookMyShow, District by Zomato, or Cinépolis India.</p><p><a href="/">← Back to CineWrapped</a></p></body></html>"""
    )


# ---------------------------------------------------------------------------
# Static Frontend & Cached Real Posters Serving
# ---------------------------------------------------------------------------

try:
    REAL_POSTERS_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass
if REAL_POSTERS_DIR.is_dir():
    app.mount("/posters", StaticFiles(directory=str(REAL_POSTERS_DIR)), name="posters")

if (FRONTEND_DIR / "css").is_dir():
    app.mount("/css", StaticFiles(directory=str(FRONTEND_DIR / "css")), name="css")
if (FRONTEND_DIR / "js").is_dir():
    app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="js")
if (FRONTEND_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR / "assets")), name="assets")


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))

