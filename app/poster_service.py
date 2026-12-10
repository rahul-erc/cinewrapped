"""Real official film poster fetcher/cache + ultra-fast live dynamic movie suggestion service.

Fetches ONLY genuine official theatrical posters from:
  1. TMDB v3 API (when TMDB_API_KEY is configured once on the server)
  2. Wikipedia Official Film API (pilicense=any + REST summary — full global & Indian cinema)
  3. Apple iTunes Movies Search API (official 600px theatrical posters)
"""

from __future__ import annotations

import html
import io
import json
import re
import socket
import textwrap
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .config import COUNTRY_CATALOG, LANGUAGE_CATALOG, REAL_POSTERS_DIR
from .database import db_session

try:
    from PIL import Image

    HAS_PIL = True
except Exception:
    HAS_PIL = False

HEADERS = {"User-Agent": "CineWrapped/7.0 (https://cinewrapped.local; movie-tracker)"}

ALLOWED_POSTER_HOSTS = {
    "upload.wikimedia.org",
    "thumb.wikimedia.org",
    "image.tmdb.org",
    "is1-ssl.mzstatic.com",
    "is2-ssl.mzstatic.com",
    "is3-ssl.mzstatic.com",
    "is4-ssl.mzstatic.com",
    "is5-ssl.mzstatic.com",
}

_NON_FILM_WORDS = (
    "soundtrack",
    "album",
    "discography",
    "filmography",
    "character",
    "controvers",
    "actor",
    "actress",
    "filmmaker",
    "director",
    "producer",
    "singer",
    "composer",
    "television series",
    "tv series",
    "video game",
    "novel by",
    "graphic novel",
    "list of ",
)

# Force IPv4 cleanly when containers lack IPv6 routing
_ORIG_GETADDRINFO = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    try:
        return _ORIG_GETADDRINFO(host, port, socket.AF_INET, type, proto, flags)
    except OSError:
        return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo


def _http_json(url: str, timeout: int = 6) -> dict[str, Any] | None:
    req = urllib.request.Request(url, headers={**HEADERS, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def is_allowed_poster_url(url: str) -> bool:
    """Validate that a poster URL uses HTTPS and belongs to an allowlisted official poster CDN."""
    parsed = urllib.parse.urlparse(url or "")
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in ALLOWED_POSTER_HOSTS


def proxy_allowed_poster_bytes(url: str) -> bytes | None:
    """Safely download poster image bytes only from allowlisted official film poster CDNs."""
    if not is_allowed_poster_url(url):
        return None
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read()
            if len(raw) < 1000:
                return None
            return raw
    except Exception:
        return None


def _download_image_bytes(url: str, timeout: int = 9) -> bytes | None:
    if not url or url.lower().endswith(".svg"):
        return None
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read()
            if len(raw) < 1500 or ("image" not in ctype and not raw[:3] == b"\xff\xd8\xff" and not raw[:4] == b"\x89PNG"):
                return None
            if HAS_PIL:
                im = Image.open(io.BytesIO(raw)).convert("RGB")
                w, h = im.size
                if w < 90 or h < 110 or (w / max(h, 1)) > 1.75:
                    return None
                im.thumbnail((520, 780), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=88, optimize=True)
                return buf.getvalue()
            return raw
    except Exception:
        return None


def _wiki_summary_poster(slug: str) -> tuple[str | None, str | None, str | None]:
    if not slug:
        return None, None, None
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(slug.replace(' ', '_'), safe='')}"
    data = _http_json(url, timeout=6)
    if not data or data.get("type") == "disambiguation":
        return None, None, None
    desc = (data.get("description") or "").lower()
    extract = (data.get("extract") or "").lower()
    if any(bad in desc for bad in _NON_FILM_WORDS):
        return None, None, None
    if not any(k in desc or k in extract[:220] for k in ("film", "movie", "cinema")):
        return None, None, None
    thumb = (data.get("thumbnail") or {}).get("source") or (data.get("originalimage") or {}).get("source")
    if thumb and not thumb.lower().endswith(".svg"):
        return data.get("title"), thumb, data.get("extract") or ""
    return data.get("title"), None, data.get("extract") or ""


def _wiki_search_poster(title: str, year: int | None = None, language_name: str = "") -> str | None:
    clean = title.strip()
    candidates: list[str] = []
    if year:
        candidates.append(f"{clean} ({year} film)")
        if language_name and language_name != "English":
            candidates.append(f"{clean} ({year} {language_name} film)")
    candidates.extend([f"{clean} (film)", clean])

    for cand in candidates:
        _, thumb, _ = _wiki_summary_poster(cand)
        if thumb:
            return thumb

    q = f"{clean} {year or ''} {language_name if language_name != 'English' else ''} film".strip()
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {
            "action": "query",
            "generator": "search",
            "gsrsearch": q,
            "gsrlimit": 5,
            "prop": "pageimages|description",
            "piprop": "thumbnail",
            "pilicense": "any",
            "pithumbsize": 500,
            "format": "json",
        }
    )
    data = _http_json(url, timeout=6)
    pages = sorted(((data or {}).get("query") or {}).get("pages", {}).values(), key=lambda x: x.get("index", 99))
    for p in pages:
        desc = (p.get("description") or "").lower()
        if any(bad in desc for bad in _NON_FILM_WORDS):
            continue
        if "film" not in desc and "movie" not in desc:
            continue
        thumb = (p.get("thumbnail") or {}).get("source")
        if thumb and not thumb.lower().endswith(".svg"):
            return thumb
    return None


def _itunes_poster(title: str, year: int | None = None) -> str | None:
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": title, "media": "movie", "entity": "movie", "limit": 5}
    )
    data = _http_json(url, timeout=5)
    for item in (data or {}).get("results", []):
        track = (item.get("trackName") or "").lower()
        rdate = item.get("releaseDate") or ""
        if title.lower()[:6] not in track and track[:6] not in title.lower():
            continue
        if year and rdate[:4].isdigit() and abs(int(rdate[:4]) - year) > 2:
            continue
        art = item.get("artworkUrl100") or ""
        if art:
            return art.replace("100x100bb", "600x600bb")
    return None


def get_cached_poster_path(movie_id: int) -> Path:
    try:
        REAL_POSTERS_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return REAL_POSTERS_DIR / f"movie_{movie_id}.jpg"


def resolve_and_cache_real_poster(
    movie_id: int,
    title: str,
    year: int | None = None,
    language_name: str = "",
    wiki_slug: str = "",
    existing_url: str = "",
    tmdb_id: int | None = None,
) -> bytes | None:
    """Fetch and locally cache the real official theatrical poster for a movie."""
    cache_path = get_cached_poster_path(movie_id)
    if cache_path.is_file() and cache_path.stat().st_size > 1500:
        return cache_path.read_bytes()

    poster_candidates: list[str] = []

    if existing_url and existing_url.startswith(("http://", "https://")):
        poster_candidates.append(existing_url)

    if tmdb_id and not poster_candidates:
        from .tmdb_service import get_tmdb_poster_url_by_id, is_tmdb_configured

        if is_tmdb_configured():
            tmdb_url = get_tmdb_poster_url_by_id(tmdb_id)
            if tmdb_url:
                poster_candidates.append(tmdb_url)

    if not poster_candidates:
        if wiki_slug:
            _, wurl, _ = _wiki_summary_poster(wiki_slug)
            if wurl:
                poster_candidates.append(wurl)
        if not poster_candidates:
            wurl = _wiki_search_poster(title, year, language_name)
            if wurl:
                poster_candidates.append(wurl)

    if not poster_candidates:
        iurl = _itunes_poster(title, year)
        if iurl:
            poster_candidates.append(iurl)

    for url in poster_candidates:
        raw = _download_image_bytes(url)
        if raw:
            try:
                cache_path.write_bytes(raw)
            except OSError:
                pass
            with db_session() as conn:
                conn.execute("UPDATE movies SET poster_url = ? WHERE id = ?", (url, movie_id))
            return raw

    return None


def enrich_wiki_film_details(wiki_slug: str) -> dict[str, Any]:
    """Pull crisp overview & real poster URL from Wikipedia REST summary for a live-discovered film."""
    if not wiki_slug:
        return {}
    _, thumb, extract = _wiki_summary_poster(wiki_slug)
    info: dict[str, Any] = {}
    if thumb:
        info["poster_url"] = thumb
    if extract:
        cleaned = extract.strip()
        if len(cleaned) > 520:
            snippet = cleaned[:520]
            last_dot = snippet.rfind(". ")
            if last_dot >= 220:
                cleaned = snippet[: last_dot + 1]
            else:
                cleaned = snippet.rsplit(" ", 1)[0].rstrip(",;:") + "…"
        info["overview"] = cleaned
        # Extract director & lead cast from standard Wikipedia film opening sentence
        dir_match = re.search(
            r"directed by ([A-Z][A-Za-z.\-'\s]{1,42}?)(?:,| and |\.| from | written| produced)",
            cleaned,
        )
        if dir_match:
            info["director"] = dir_match.group(1).strip(" ,.")
        cast_match = re.search(
            r"(?:stars|starring)\s+([^.]{4,160}?)(?:\.| alongside | in | as )",
            cleaned,
            flags=re.IGNORECASE,
        )
        if cast_match:
            raw_cast = re.sub(r"\band\b", ",", cast_match.group(1))
            names = [n.strip(" ,;") for n in raw_cast.split(",") if 2 <= len(n.strip()) <= 36]
            if names:
                info["cast_members"] = ", ".join(names[:5])
        low = extract.lower()
        for code, lname in LANGUAGE_CATALOG.items():
            if f"{lname.lower()}-language" in low or f" {lname.lower()} " in low[:180]:
                info["language"] = code
                if code in ("te", "hi", "ta", "ml", "kn", "mr", "bn", "pa", "gu", "or"):
                    info["country"] = "IN"
                elif code == "ko":
                    info["country"] = "KR"
                elif code == "ja":
                    info["country"] = "JP"
                break
        if "indian" in low[:160]:
            info["country"] = "IN"
    return info


def render_clean_unavailable_svg(title: str, year: int | None, language_name: str) -> str:
    lines = textwrap.wrap((title or "Untitled").strip(), width=16)[:3]
    text_svg = "".join(
        f'<text x="200" y="{280 + i * 34}" text-anchor="middle" font-family="Georgia, serif" font-size="26" fill="#f5f6f8">{html.escape(l)}</text>'
        for i, l in enumerate(lines)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 600" width="400" height="600">
      <rect width="400" height="600" fill="#101015"/>
      <rect x="18" y="18" width="364" height="564" fill="none" stroke="rgba(255,255,255,0.12)" stroke-width="1"/>
      {text_svg}
      <text x="200" y="420" text-anchor="middle" font-family="monospace" font-size="12" fill="#8b909d">{html.escape(str(year or "TBA"))} · {html.escape(language_name.upper())}</text>
      <text x="200" y="545" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#5e6370">POSTER UNAVAILABLE</text>
    </svg>"""


# ---------------------------------------------------------------------------
# Ultra-Fast Parallel Live API Film Suggestions (with Real Official Posters!)
# ---------------------------------------------------------------------------


def _suggest_from_wikipedia(q: str, limit: int = 8) -> list[dict[str, Any]]:
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {
            "action": "query",
            "generator": "search",
            "gsrsearch": f"{q} film",
            "gsrlimit": 10,
            "prop": "pageimages|description",
            "piprop": "thumbnail",
            "pilicense": "any",
            "pithumbsize": 260,
            "format": "json",
        }
    )
    data = _http_json(url, timeout=4)
    pages = sorted(((data or {}).get("query") or {}).get("pages", {}).values(), key=lambda x: x.get("index", 99))
    out: list[dict[str, Any]] = []
    for p in pages:
        raw_title = (p.get("title") or "").strip()
        desc = (p.get("description") or "").strip()
        low_desc = desc.lower()
        low_title = raw_title.lower()
        if not raw_title or any(bad in low_desc or bad in low_title for bad in _NON_FILM_WORDS):
            continue
        if "film" not in low_desc and "movie" not in low_desc and "(film)" not in low_title and "film)" not in low_title:
            continue
        clean_title = re.sub(r"\s*\([^)]*film[^)]*\)\s*$", "", raw_title, flags=re.IGNORECASE).strip()
        year_match = re.search(r"\b(19\d\d|20[0-2]\d)\b", f"{raw_title} {desc}")
        ryear = int(year_match.group(1)) if year_match else None

        director = ""
        dir_match = re.search(r"(?:directed by|film by)\s+([^,;()]+)", desc, flags=re.IGNORECASE)
        if dir_match:
            director = dir_match.group(1).strip()

        lang = "en"
        country = "US"
        if "indian" in low_desc:
            country = "IN"
            lang = "hi"
        for code, lname in LANGUAGE_CATALOG.items():
            if lname.lower() in low_desc:
                lang = code
                if code in ("te", "hi", "ta", "ml", "kn", "mr", "bn", "pa", "gu", "or"):
                    country = "IN"
                elif code == "ko":
                    country = "KR"
                elif code == "ja":
                    country = "JP"
                elif code == "fr":
                    country = "FR"
                break
        if "south korean" in low_desc or "korean" in low_desc:
            country, lang = "KR", "ko"
        elif "japanese" in low_desc:
            country, lang = "JP", "ja"
        elif "british" in low_desc:
            country, lang = "GB", "en"
        elif "french" in low_desc:
            country, lang = "FR", "fr"

        thumb_raw = (p.get("thumbnail") or {}).get("source") or ""
        proxied_thumb = (
            f"/api/poster-proxy?url={urllib.parse.quote(thumb_raw, safe='')}"
            if thumb_raw and not thumb_raw.lower().endswith(".svg")
            else ""
        )

        out.append(
            {
                "id": None,
                "external": True,
                "wiki_slug": raw_title,
                "title": clean_title,
                "release_date": f"{ryear}-01-01" if ryear else "",
                "release_year": ryear,
                "language": lang,
                "language_name": LANGUAGE_CATALOG.get(lang, "English"),
                "country": country,
                "country_name": COUNTRY_CATALOG.get(country, country),
                "director": director,
                "genres": ["Drama"],
                "poster_url": proxied_thumb,
                "raw_poster_url": thumb_raw,
                "overview": desc,
                "source": "wikipedia",
            }
        )
        if len(out) >= limit:
            break
    return out


def _suggest_from_itunes(q: str, limit: int = 6) -> list[dict[str, Any]]:
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": q, "media": "movie", "entity": "movie", "limit": limit}
    )
    data = _http_json(url, timeout=4)
    out: list[dict[str, Any]] = []
    for item in (data or {}).get("results", []):
        title = (item.get("trackName") or "").strip()
        if not title:
            continue
        rdate = (item.get("releaseDate") or "")[:10]
        ryear = int(rdate[:4]) if len(rdate) >= 4 and rdate[:4].isdigit() else None
        raw_art = (item.get("artworkUrl100") or "").replace("100x100bb", "400x400bb")
        proxied_art = f"/api/poster-proxy?url={urllib.parse.quote(raw_art, safe='')}" if raw_art else ""
        out.append(
            {
                "id": None,
                "external": True,
                "title": title,
                "release_date": rdate,
                "release_year": ryear,
                "language": "en",
                "language_name": "English",
                "country": "US",
                "country_name": "United States",
                "director": item.get("artistName") or "",
                "genres": [item.get("primaryGenreName") or "Drama"],
                "runtime": round(item["trackTimeMillis"] / 60000) if item.get("trackTimeMillis") else None,
                "poster_url": proxied_art,
                "raw_poster_url": raw_art,
                "overview": item.get("longDescription") or item.get("shortDescription") or "",
                "source": "itunes",
            }
        )
    return out


def suggest_external_movies(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Query live external film APIs in parallel so suggestions + real posters return in ~0.3s."""
    q = query.strip()
    if len(q) < 2:
        return []

    from .tmdb_service import is_tmdb_configured, search_or_discover_tmdb

    if is_tmdb_configured():
        try:
            tmdb_resp = search_or_discover_tmdb(q=q, page=1)
            results = []
            for m in tmdb_resp.get("results", [])[:limit]:
                results.append(
                    {
                        "id": m["id"],
                        "external": False,
                        "tmdb_id": m.get("tmdb_id"),
                        "title": m["title"],
                        "release_date": m.get("release_date", ""),
                        "release_year": m.get("release_year"),
                        "language": m.get("language", "en"),
                        "language_name": m.get("language_name", "English"),
                        "country": m.get("country", "US"),
                        "country_name": m.get("country_name", "United States"),
                        "director": m.get("director", ""),
                        "poster_url": f"/api/posters/{m['id']}.jpg?v=4",
                        "overview": m.get("overview", ""),
                        "source": "tmdb",
                    }
                )
            if results:
                return results
        except Exception:
            pass

    # Query Wikipedia Films (best for Indian + World films) and iTunes Movies simultaneously
    wiki_hits: list[dict[str, Any]] = []
    itunes_hits: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_wiki = pool.submit(_suggest_from_wikipedia, q, limit)
        f_itunes = pool.submit(_suggest_from_itunes, q, limit)
        try:
            wiki_hits = f_wiki.result(timeout=4.5)
        except Exception:
            wiki_hits = []
        try:
            itunes_hits = f_itunes.result(timeout=4.5)
        except Exception:
            itunes_hits = []

    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    # Prefer items with real posters first, prioritizing Wikipedia for Indian cinema coverage
    for item in [*wiki_hits, *itunes_hits]:
        key = f"{item['title'].lower()}-{item.get('release_year')}"
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
        if len(merged) >= limit:
            break
    return merged
