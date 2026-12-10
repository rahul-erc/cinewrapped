"""One-time server-side TMDB v3 integration.

Configure TMDB_API_KEY once in .env (or host environment). When set, CineLedger
automatically enriches new releases, upcoming films, search suggestions, and
official theatrical posters with zero end-user configuration.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import COUNTRY_CATALOG, LANGUAGE_CATALOG, get_tmdb_api_key
from .database import db_session

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMG_POSTER = "https://image.tmdb.org/t/p/w500"
TMDB_IMG_BACKDROP = "https://image.tmdb.org/t/p/w1280"

TMDB_GENRE_MAP: dict[int, str] = {
    28: "Action",
    12: "Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    14: "Fantasy",
    36: "History",
    27: "Horror",
    10402: "Musical",
    9648: "Mystery",
    10749: "Romance",
    878: "Sci-Fi",
    10770: "TV Movie",
    53: "Thriller",
    10752: "War",
    37: "Western",
}

LANG_TO_INDUSTRY = {
    "te": "Tollywood",
    "hi": "Bollywood",
    "ta": "Kollywood",
    "ml": "Mollywood",
    "kn": "Sandalwood",
    "mr": "Regional Indian",
    "bn": "Regional Indian",
    "pa": "Regional Indian",
    "gu": "Regional Indian",
    "or": "Regional Indian",
}


class TMDBError(RuntimeError):
    """Raised when TMDB API requests fail or API key is not configured."""


def is_tmdb_configured() -> bool:
    return bool(get_tmdb_api_key())


def _tmdb_get(endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
    api_key = get_tmdb_api_key()
    if not api_key:
        raise TMDBError("TMDB_API_KEY is not configured in server environment.")
    query_params = {k: v for k, v in params.items() if v not in (None, "")}
    query_params["api_key"] = api_key
    url = f"{TMDB_BASE_URL}{endpoint}?{urllib.parse.urlencode(query_params)}"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "CineWrapped/7.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        raise TMDBError(f"TMDB HTTP {exc.code}: {body[:180]}") from exc
    except Exception as exc:
        raise TMDBError(f"TMDB request failed: {exc}") from exc


def get_tmdb_poster_url_by_id(tmdb_id: int) -> str | None:
    """Return official TMDB w500 poster URL for a specific TMDB movie ID."""
    if not is_tmdb_configured():
        return None
    try:
        raw = _tmdb_get(f"/movie/{tmdb_id}", {})
        path = raw.get("poster_path") or ""
        return f"{TMDB_IMG_POSTER}{path}" if path else None
    except Exception:
        return None


def normalize_tmdb_movie(raw: dict[str, Any], default_country: str = "", release_status: str = "released") -> dict[str, Any]:
    """Convert a TMDB movie payload into CineLedger's normalized movie shape."""
    release_date = (raw.get("release_date") or "").strip()
    release_year = int(release_date[:4]) if len(release_date) >= 4 and release_date[:4].isdigit() else None

    lang = (raw.get("original_language") or "en").lower()
    lang_name = LANGUAGE_CATALOG.get(lang, lang.upper())

    origin_countries = raw.get("origin_country") or []
    prod_countries = raw.get("production_countries") or []
    country = ""
    if origin_countries:
        country = str(origin_countries[0]).upper()
    elif prod_countries:
        country = str(prod_countries[0].get("iso_3166_1", "")).upper()
    elif default_country:
        country = default_country.upper()
    elif lang in LANG_TO_INDUSTRY:
        country = "IN"
    elif lang == "ko":
        country = "KR"
    elif lang == "ja":
        country = "JP"
    elif lang == "fr":
        country = "FR"
    else:
        country = "US"
    country_name = COUNTRY_CATALOG.get(country, country)
    industry = LANG_TO_INDUSTRY.get(lang, "Bollywood" if country == "IN" else "World")

    genres: list[str] = []
    if isinstance(raw.get("genres"), list) and raw["genres"]:
        genres = [g.get("name", "") for g in raw["genres"] if isinstance(g, dict) and g.get("name")]
    elif isinstance(raw.get("genre_ids"), list):
        genres = [TMDB_GENRE_MAP[gid] for gid in raw["genre_ids"] if gid in TMDB_GENRE_MAP]

    director = ""
    cast_names: list[str] = []
    credits = raw.get("credits") or {}
    for crew in credits.get("crew", []):
        if crew.get("job") == "Director":
            director = crew.get("name", "")
            break
    for actor in (credits.get("cast") or [])[:5]:
        if actor.get("name"):
            cast_names.append(actor["name"])

    poster_path = raw.get("poster_path") or ""
    backdrop_path = raw.get("backdrop_path") or ""

    return {
        "tmdb_id": int(raw["id"]),
        "imdb_id": raw.get("imdb_id") or "",
        "title": raw.get("title") or raw.get("original_title") or "Untitled",
        "original_title": raw.get("original_title") or raw.get("title") or "",
        "release_date": release_date,
        "release_year": release_year,
        "release_status": release_status,
        "language": lang,
        "language_name": lang_name,
        "country": country,
        "country_name": country_name,
        "industry": industry,
        "certificate": "UA",
        "runtime": raw.get("runtime"),
        "director": director,
        "cast_members": ", ".join(cast_names),
        "genres": genres,
        "overview": raw.get("overview") or "",
        "poster_url": f"{TMDB_IMG_POSTER}{poster_path}" if poster_path else "",
        "backdrop_url": f"{TMDB_IMG_BACKDROP}{backdrop_path}" if backdrop_path else "",
        "vote_average": round(float(raw.get("vote_average") or 0.0), 1),
        "popularity": round(float(raw.get("popularity") or 0.0), 2),
        "source": "tmdb",
    }


def upsert_tmdb_movie(movie: dict[str, Any]) -> int:
    """Insert or update a TMDB movie inside SQLite and return its local movie id."""
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM movies WHERE tmdb_id = ?", (movie["tmdb_id"],)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE movies
                SET title = ?, original_title = ?,
                    release_date = CASE WHEN ? != '' THEN ? ELSE release_date END,
                    release_year = COALESCE(?, release_year),
                    release_status = CASE WHEN ? IN ('new_release', 'upcoming') THEN ? ELSE release_status END,
                    language = ?, language_name = ?, country = ?, country_name = ?,
                    industry = CASE WHEN COALESCE(industry, '') = '' THEN ? ELSE industry END,
                    runtime = COALESCE(?, runtime),
                    director = CASE WHEN ? != '' THEN ? ELSE director END,
                    cast_members = CASE WHEN ? != '' THEN ? ELSE cast_members END,
                    imdb_id = CASE WHEN ? != '' THEN ? ELSE imdb_id END,
                    genres = CASE WHEN ? != '[]' THEN ? ELSE genres END,
                    overview = CASE WHEN ? != '' THEN ? ELSE overview END,
                    poster_url = CASE WHEN ? != '' THEN ? ELSE poster_url END,
                    backdrop_url = CASE WHEN ? != '' THEN ? ELSE backdrop_url END,
                    vote_average = CASE WHEN ? > 0 THEN ? ELSE vote_average END,
                    popularity = MAX(popularity, ?)
                WHERE id = ?
                """,
                (
                    movie["title"],
                    movie["original_title"],
                    movie["release_date"],
                    movie["release_date"],
                    movie["release_year"],
                    movie.get("release_status", "released"),
                    movie.get("release_status", "released"),
                    movie["language"],
                    movie["language_name"],
                    movie["country"],
                    movie["country_name"],
                    movie["industry"],
                    movie.get("runtime"),
                    movie.get("director", ""),
                    movie.get("director", ""),
                    movie.get("cast_members", ""),
                    movie.get("cast_members", ""),
                    movie.get("imdb_id", ""),
                    movie.get("imdb_id", ""),
                    json.dumps(movie.get("genres", [])),
                    json.dumps(movie.get("genres", [])),
                    movie.get("overview", ""),
                    movie.get("overview", ""),
                    movie.get("poster_url", ""),
                    movie.get("poster_url", ""),
                    movie.get("backdrop_url", ""),
                    movie.get("backdrop_url", ""),
                    movie.get("vote_average", 0.0),
                    movie.get("vote_average", 0.0),
                    movie.get("popularity", 0.0),
                    existing["id"],
                ),
            )
            return int(existing["id"])

        cur = conn.execute(
            """
            INSERT INTO movies (
                tmdb_id, imdb_id, title, original_title, release_date, release_year, release_status,
                language, language_name, country, country_name, industry, certificate,
                runtime, director, cast_members, genres, overview, poster_url,
                backdrop_url, vote_average, popularity, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'tmdb')
            """,
            (
                movie["tmdb_id"],
                movie.get("imdb_id", ""),
                movie["title"],
                movie["original_title"],
                movie["release_date"],
                movie["release_year"],
                movie.get("release_status", "released"),
                movie["language"],
                movie["language_name"],
                movie["country"],
                movie["country_name"],
                movie["industry"],
                movie.get("certificate", "UA"),
                movie.get("runtime"),
                movie.get("director", ""),
                movie.get("cast_members", ""),
                json.dumps(movie.get("genres", [])),
                movie.get("overview", ""),
                movie.get("poster_url", ""),
                movie.get("backdrop_url", ""),
                movie.get("vote_average", 0.0),
                movie.get("popularity", 0.0),
            ),
        )
        return int(cur.lastrowid)


def search_or_discover_tmdb(
    q: str = "",
    language: str = "",
    country: str = "",
    year: int | None = None,
    date_from: str = "",
    date_to: str = "",
    page: int = 1,
) -> dict[str, Any]:
    """Query TMDB Search or Discover automatically using the server's TMDB_API_KEY."""
    if q.strip():
        data = _tmdb_get(
            "/search/movie",
            {
                "query": q.strip(),
                "primary_release_year": year or "",
                "include_adult": "false",
                "page": max(1, page),
            },
        )
    else:
        data = _tmdb_get(
            "/discover/movie",
            {
                "with_original_language": language.lower() if language else "",
                "with_origin_country": country.upper() if country else "",
                "primary_release_year": year or "",
                "primary_release_date.gte": date_from,
                "primary_release_date.lte": date_to,
                "sort_by": "popularity.desc",
                "include_adult": "false",
                "page": max(1, page),
            },
        )

    results = []
    for raw in data.get("results", []):
        norm = normalize_tmdb_movie(raw, default_country=country)
        if language and norm["language"] != language.lower():
            continue
        if country and norm["country"] != country.upper():
            continue
        if date_from and norm["release_date"] and norm["release_date"] < date_from:
            continue
        if date_to and norm["release_date"] and norm["release_date"] > date_to:
            continue
        local_id = upsert_tmdb_movie(norm)
        norm["id"] = local_id
        results.append(norm)

    return {
        "results": results,
        "page": data.get("page", 1),
        "total_pages": min(int(data.get("total_pages", 1)), 500),
        "total_results": int(data.get("total_results", len(results))),
    }


def sync_startup_tmdb_releases() -> dict[str, int]:
    """If server TMDB_API_KEY is configured, automatically pull latest IN now-playing & upcoming films."""
    if not is_tmdb_configured():
        return {"synced": 0}
    synced = 0
    for endpoint, status_tag in [("/movie/now_playing", "new_release"), ("/movie/upcoming", "upcoming")]:
        try:
            data = _tmdb_get(endpoint, {"region": "IN", "page": 1})
            for raw in data.get("results", []):
                norm = normalize_tmdb_movie(raw, default_country="IN", release_status=status_tag)
                upsert_tmdb_movie(norm)
                synced += 1
        except Exception:
            continue
    return {"synced": synced}
