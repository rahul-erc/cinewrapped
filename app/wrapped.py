"""Annual Cinema Wrapped analytics engine & exclusive Dec 10–Dec 31 release-gate logic.

Release Schedule Rule (repeats automatically every year):
- Active Season Window: December 10 through December 31 (month == 12 and 10 <= day <= 31).
  - On Dec 10, Wrapped automatically activates and appears in the navbar & homepage.
  - Current year & past completed years are unlocked and downloadable as 7 archival 35mm cards.
- Off-Season (Jan 1 – Dec 9):
  - Completely hidden (`is_visible = False`, `is_season_active = False`, `is_unlocked = False`).
  - Automatically re-activates on December 10 of that year.
"""

from __future__ import annotations

import json
import re
from calendar import month_name
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Any, Callable

from .config import SUPPORTED_CURRENCIES

WRAPPED_UNLOCK_MONTH = 12
WRAPPED_UNLOCK_DAY = 10  # Activates strictly on Dec 10
WRAPPED_END_DAY = 31  # Remains live through Dec 31, then hides on Jan 1
WRAPPED_TEASER_MONTH = 12
WRAPPED_TEASER_START_DAY = 10

PLATFORM_LABELS: dict[str, dict[str, str]] = {
    "bookmyshow": {"id": "bookmyshow", "label": "BOOKMYSHOW", "color": "#e52e3d"},
    "district": {"id": "district", "label": "DISTRICT", "color": "#f97316"},
    "cinepolis": {"id": "cinepolis", "label": "CINÉPOLIS", "color": "#e5b23a"},
    "cinema_direct": {"id": "cinema_direct", "label": "CINEMA DIRECT", "color": "#e5b23a"},
    "manual": {"id": "manual", "label": "CINEWRAPPED", "color": "#f97316"},
    "ott": {"id": "ott", "label": "HOME / OTT", "color": "#64748b"},
}

KNOWN_CHAINS = (
    ("AMB Cinemas", "AMB Cinemas"),
    ("ALLU Cinemas", "ALLU Cinemas"),
    ("AAA Cinemas", "AAA Cinemas"),
    ("AAA", "AAA Cinemas"),
    ("ABR Cinemas", "ABR Cinemas"),
    ("Aparna Cinemas", "Aparna Cinemas"),
    ("Capital Cinemas", "Capital Cinemas"),
    ("Cinépolis", "Cinépolis"),
    ("Cinepolis", "Cinépolis"),
    ("PVR INOX", "PVR INOX"),
    ("PVR ICON", "PVR ICON"),
    ("PVR", "PVR"),
    ("INOX", "INOX"),
    ("Prasads", "Prasads"),
    ("Sathyam", "SPI Sathyam"),
    ("AGS", "AGS Cinemas"),
    ("Rohini", "Rohini Silver Screens"),
    ("Vettri", "Vettri Theatres"),
    ("Mayajaal", "Mayajaal"),
    ("Asian", "Asian Cinemas"),
    ("Mythri", "Mythri Cinemas"),
    ("MovieMax", "MovieMax"),
    ("Gopalan", "Gopalan Cinemas"),
    ("G3 Theatres", "G3 Theatres"),
    ("Miraj", "Miraj Cinemas"),
    ("Carnival", "Carnival Cinemas"),
    ("AMC", "AMC Theatres"),
    ("Regal", "Regal"),
    ("IMAX", "IMAX"),
)


def is_wrapped_season_active(today: date | None = None) -> bool:
    """Return True strictly between December 10 and December 31 (inclusive) each year."""
    ref = today or date.today()
    return ref.month == WRAPPED_UNLOCK_MONTH and WRAPPED_UNLOCK_DAY <= ref.day <= WRAPPED_END_DAY


def compute_wrapped_availability(year: int, today: date | None = None) -> dict[str, Any]:
    """Return strict Dec 10–Dec 31 annual availability status for a given Cinema Wrapped year."""
    ref = today or date.today()
    season_active = is_wrapped_season_active(ref)
    unlock_date = date(year, WRAPPED_UNLOCK_MONTH, WRAPPED_UNLOCK_DAY)
    window_end = date(year, WRAPPED_UNLOCK_MONTH, WRAPPED_END_DAY)
    cur_unlock = date(ref.year, WRAPPED_UNLOCK_MONTH, WRAPPED_UNLOCK_DAY)
    cur_end = date(ref.year, WRAPPED_UNLOCK_MONTH, WRAPPED_END_DAY)

    # Off-season (Jan 1 – Dec 9): Wrapped is completely hidden & locked until Dec 10.
    if not season_active:
        target_unlock = unlock_date if year > ref.year else cur_unlock
        days_left = max(1, (target_unlock - ref).days)
        return {
            "year": year,
            "today": ref.isoformat(),
            "status": "future" if year > ref.year else "hidden",
            "is_season_active": False,
            "is_visible": False,
            "is_unlocked": False,
            "is_teaser_active": False,
            "auto_triggered": False,
            "window_start": cur_unlock.isoformat(),
            "window_end": cur_end.isoformat(),
            "teaser_start_date": unlock_date.isoformat(),
            "unlock_date": unlock_date.isoformat(),
            "days_until_unlock": days_left,
            "days_remaining": 0,
            "message": (
                f"Cinema Wrapped opens exclusively from December 10 to December 31 every year. "
                f"Returns in {days_left} {'day' if days_left == 1 else 'days'} on Dec 10, {target_unlock.year}."
            ),
        }

    # Active Season (Dec 10 – Dec 31): Wrapped is LIVE & visible in the UI!
    days_remaining = max(0, (cur_end - ref).days)

    if year > ref.year:
        return {
            "year": year,
            "today": ref.isoformat(),
            "status": "future",
            "is_season_active": True,
            "is_visible": True,
            "is_unlocked": False,
            "is_teaser_active": False,
            "auto_triggered": False,
            "window_start": unlock_date.isoformat(),
            "window_end": window_end.isoformat(),
            "teaser_start_date": unlock_date.isoformat(),
            "unlock_date": unlock_date.isoformat(),
            "days_until_unlock": max(0, (unlock_date - ref).days),
            "days_remaining": days_remaining,
            "message": f"{year} Cinema Wrapped arrives on December 10, {year}.",
        }

    if year < ref.year:
        return {
            "year": year,
            "today": ref.isoformat(),
            "status": "unlocked",
            "is_season_active": True,
            "is_visible": True,
            "is_unlocked": True,
            "is_teaser_active": False,
            "auto_triggered": True,
            "window_start": cur_unlock.isoformat(),
            "window_end": cur_end.isoformat(),
            "teaser_start_date": unlock_date.isoformat(),
            "unlock_date": unlock_date.isoformat(),
            "days_until_unlock": 0,
            "days_remaining": days_remaining,
            "message": f"Official {year} Cinema Wrapped Archive — Unlocked during Dec 10–31.",
        }

    # Current year during Dec 10 – Dec 31
    return {
        "year": year,
        "today": ref.isoformat(),
        "status": "unlocked",
        "is_season_active": True,
        "is_visible": True,
        "is_unlocked": True,
        "is_teaser_active": True,
        "auto_triggered": True,
        "window_start": unlock_date.isoformat(),
        "window_end": window_end.isoformat(),
        "teaser_start_date": unlock_date.isoformat(),
        "unlock_date": unlock_date.isoformat(),
        "days_until_unlock": 0,
        "days_remaining": days_remaining,
        "message": f"Your {year} Cinema Wrapped is LIVE! Available exclusively Dec 10 – Dec 31, {year}.",
    }


def infer_screen_format(text: str) -> str:
    upper = (text or "").upper()
    if "IMAX 3D" in upper:
        return "IMAX 3D"
    if "IMAX 2D" in upper:
        return "IMAX 2D"
    if "IMAX" in upper:
        return "IMAX"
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
    if "HOME" in upper or "OTT" in upper:
        return "OTT"
    return "2D"


def parse_venue_parts(venue: str) -> dict[str, str]:
    clean = re.sub(r"\s*\(Screen[^)]*\)\s*", "", (venue or "").strip(), flags=re.IGNORECASE).strip()
    if not clean:
        return {"name": "", "chain": "", "city": ""}

    city = ""
    name = clean
    if "—" in clean:
        parts = [p.strip() for p in clean.split("—") if p.strip()]
        if len(parts) >= 2:
            name = " — ".join(parts[:-1])
            city = parts[-1]
    elif " - " in clean:
        parts = [p.strip() for p in clean.split(" - ") if p.strip()]
        if len(parts) >= 2 and len(parts[-1]) <= 32:
            name = " - ".join(parts[:-1])
            city = parts[-1]
    elif "," in clean:
        parts = [p.strip() for p in clean.split(",") if p.strip()]
        if len(parts) >= 2 and len(parts[-1]) <= 32:
            city = parts[-1]
            name = ", ".join(parts[:-1])

    chain = ""
    low = clean.lower()
    for needle, label in KNOWN_CHAINS:
        if needle.lower() in low:
            chain = label
            break
    if not chain:
        chain = name.split(":")[0].split(",")[0].strip()[:28]

    return {"name": name, "chain": chain, "city": city}


def compute_longest_streak(iso_dates: list[str]) -> int:
    parsed: set[date] = set()
    for d in iso_dates:
        s = (d or "").strip()[:10]
        if len(s) == 10:
            try:
                parsed.add(datetime.strptime(s, "%Y-%m-%d").date())
            except ValueError:
                continue
    if not parsed:
        return 0
    ordered = sorted(parsed)
    best = 1
    cur = 1
    for i in range(1, len(ordered)):
        if (ordered[i] - ordered[i - 1]).days == 1:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 1
    return best


def pick_cinema_personality(
    *,
    year: int,
    unique_movies: int,
    cinema_visits: int,
    rewatch_count: int,
    language_count: int,
    top_lang_pct: int,
    avg_rating: float | None,
    rated_count: int,
    top_format: str,
    top_cinema_visits: int,
    total_spend: float,
) -> dict[str, str]:
    """Dynamically determine the user's Cinema Wrapped personality archetype."""
    if cinema_visits == 0:
        return {
            "badge": "SEAT RESERVED",
            "title": "THE OPENING NIGHT DREAMER",
            "tagline": "The projector is warming up for your first reel.",
            "description": f"Log your {year} screenings, theatre visits, and rewatches to unlock your custom cinema personality.",
        }

    rewatch_ratio = rewatch_count / max(1, cinema_visits)
    if rewatch_count >= 3 or (rewatch_count >= 2 and rewatch_ratio >= 0.22):
        return {
            "badge": "SECOND-SCREEN LOYALIST",
            "title": "THE REWATCH CHAMPION",
            "tagline": "Once is never enough for a masterpiece.",
            "description": (
                f"While others move on to the next release, you returned to the theatre "
                f"for the stories that gripped you — logging {rewatch_count} repeat "
                f"theatrical {'viewing' if rewatch_count == 1 else 'viewings'} in {year}."
            ),
        }

    if language_count >= 4 and top_lang_pct < 55:
        return {
            "badge": "BORDERLESS EXPLORER",
            "title": "THE POLYGLOT CINEPHILE",
            "tagline": "Great cinema needs no single tongue.",
            "description": (
                f"You travelled across {language_count} cinema languages in {year}, "
                f"embracing pan-Indian blockbusters and world cinema across {cinema_visits} screenings."
            ),
        }

    if top_format and any(k in top_format.upper() for k in ("IMAX", "DOLBY", "4DX", "PCX")):
        return {
            "badge": "PREMIUM FORMAT DEVOTEE",
            "title": "THE BIG-SCREEN PURIST",
            "tagline": "If the bass isn't shaking row J, it doesn't count.",
            "description": (
                f"With {top_format} leading your {year} outings across {cinema_visits} visits, "
                f"you treat every theatrical release like a full-scale sensory event."
            ),
        }

    if avg_rating is not None and rated_count >= 3 and avg_rating >= 4.4:
        return {
            "badge": "FIVE-STAR BELIEVER",
            "title": "THE PURE CINEMA ROMANTIC",
            "tagline": "You find magic every time the curtains part.",
            "description": (
                f"Averaging {avg_rating:.1f}★ across {rated_count} rated films in {year}, "
                f"you walked out of theatres inspired, thrilled, and cheering through the credits."
            ),
        }

    if avg_rating is not None and rated_count >= 4 and avg_rating <= 3.3:
        return {
            "badge": "JURY ROOM PURIST",
            "title": "THE DISCERNING CRITIC",
            "tagline": "High standards, honest stars, zero hype bias.",
            "description": (
                f"With a sharp {avg_rating:.1f}★ average across {rated_count} reviews in {year}, "
                f"a 5-star rating from you is a genuine badge of honour."
            ),
        }

    if cinema_visits >= 18 or total_spend >= 12000:
        return {
            "badge": "HALL OF FAME REGULAR",
            "title": "THE BOX-OFFICE TITAN",
            "tagline": "Single-handedly keeping the projector warm.",
            "description": (
                f"{unique_movies} films and {cinema_visits} cinema visits in {year} — "
                f"your stub collection deserves its own festival retrospective."
            ),
        }

    if top_cinema_visits >= 3 and (top_cinema_visits / max(1, cinema_visits)) >= 0.55:
        return {
            "badge": "RESERVED SEAT ROYALTY",
            "title": "THE HOME-TURF REGULAR",
            "tagline": "The usher already knows your favourite aisle.",
            "description": (
                f"Returning {top_cinema_visits} times to your #1 theatre out of {cinema_visits} "
                f"outings in {year}, loyalty is part of your moviegoing ritual."
            ),
        }

    return {
        "badge": "OFFICIAL ARCHIVE MEMBER",
        "title": "THE CINEMA DEVOTEE",
        "tagline": "Every ticket stub tells a story worth keeping.",
        "description": (
            f"You logged {unique_movies} {'film' if unique_movies == 1 else 'films'} across "
            f"{cinema_visits} {'screening' if cinema_visits == 1 else 'screenings'} in {year} — "
            f"curating a personal year-in-cinema archive to revisit forever."
        ),
    }


def _currency_symbol(code: str) -> str:
    return SUPPORTED_CURRENCIES.get((code or "INR").upper(), {}).get("symbol", "₹")


def build_user_wrapped(
    conn,
    user: dict[str, Any],
    year: int,
    *,
    poster_url_fn: Callable[[Any], str],
) -> dict[str, Any]:
    """Compute the full 7-card dynamic Cinema Wrapped archive for a user & year."""
    user_id = int(user["id"])
    preferred_currency = (user.get("preferred_currency") or "INR").upper()
    yr_str = str(year)

    visit_rows = conn.execute(
        """
        SELECT v.id AS visit_id, v.movie_id, v.watched_date, v.money_spent, v.currency,
               v.ticket_count, v.theatre_location, v.screen_format, v.booking_platform,
               v.is_rewatch, v.notes AS visit_notes, v.created_at AS visit_created_at,
               m.title, m.language, m.language_name, m.industry, m.release_year,
               m.release_date, m.genres, m.poster_url, m.director,
               l.rating, l.liked, l.notes AS log_notes
        FROM movie_visits v
        JOIN movies m ON m.id = v.movie_id
        LEFT JOIN user_movie_logs l ON l.user_id = v.user_id AND l.movie_id = v.movie_id
        WHERE v.user_id = ?
          AND SUBSTR(COALESCE(NULLIF(v.watched_date, ''), v.created_at), 1, 4) = ?
        ORDER BY COALESCE(NULLIF(v.watched_date, ''), SUBSTR(v.created_at, 1, 10)) ASC, v.id ASC
        """,
        (user_id, yr_str),
    ).fetchall()

    # Aggregate core metrics
    cinema_visits = len(visit_rows)
    tickets_booked = 0
    explicit_rewatches = 0
    spend_by_currency: dict[str, float] = defaultdict(float)
    tickets_by_currency: dict[str, int] = defaultdict(int)
    paid_visits = 0

    month_visits: Counter[int] = Counter()
    month_spend: defaultdict[int, float] = defaultdict(float)
    lang_visits: Counter[str] = Counter()
    lang_movies: defaultdict[str, set[int]] = defaultdict(set)
    genre_counts: Counter[str] = Counter()
    platform_counts: Counter[str] = Counter()
    cities_counter: Counter[str] = Counter()

    cinema_agg: dict[str, dict[str, Any]] = {}
    movie_agg: dict[int, dict[str, Any]] = {}
    all_dates: list[str] = []
    max_ticket_visit: dict[str, Any] | None = None

    for r in visit_rows:
        mid = int(r["movie_id"])
        wdate = (r["watched_date"] or "").strip() or (r["visit_created_at"] or "")[:10]
        if wdate:
            all_dates.append(wdate[:10])
            if len(wdate) >= 7:
                try:
                    m_num = int(wdate[5:7])
                    if 1 <= m_num <= 12:
                        month_visits[m_num] += 1
                except ValueError:
                    m_num = 0
            else:
                m_num = 0
        else:
            m_num = 0

        tcount = max(1, int(r["ticket_count"] or 1))
        tickets_booked += tcount
        if int(r["is_rewatch"] or 0) == 1:
            explicit_rewatches += 1

        curr = (r["currency"] or preferred_currency).upper()
        amt = float(r["money_spent"]) if r["money_spent"] is not None else 0.0
        if amt > 0:
            spend_by_currency[curr] += amt
            tickets_by_currency[curr] += tcount
            paid_visits += 1
            if m_num:
                month_spend[m_num] += amt
            if max_ticket_visit is None or amt > max_ticket_visit["money_spent"]:
                max_ticket_visit = {
                    "movie_id": mid,
                    "title": r["title"],
                    "money_spent": round(amt, 2),
                    "currency": curr,
                    "currency_symbol": _currency_symbol(curr),
                    "watched_date": wdate[:10],
                    "theatre_location": (r["theatre_location"] or "").strip(),
                    "ticket_count": tcount,
                }

        lang_name = (r["language_name"] or "Other").strip() or "Other"
        lang_visits[lang_name] += 1
        lang_movies[lang_name].add(mid)

        # Platform normalization
        plat_raw = (r["booking_platform"] or "manual").strip().lower()
        if plat_raw not in PLATFORM_LABELS:
            plat_raw = "manual"
        platform_counts[plat_raw] += 1

        # Venue / cinema tracking
        raw_venue = (r["theatre_location"] or "").strip()
        fmt = (r["screen_format"] or "").strip() or infer_screen_format(raw_venue)
        if raw_venue:
            parts = parse_venue_parts(raw_venue)
            key = raw_venue.lower()
            if key not in cinema_agg:
                cinema_agg[key] = {
                    "raw": raw_venue,
                    "name": parts["name"] or raw_venue,
                    "chain": parts["chain"],
                    "city": parts["city"],
                    "visits": 0,
                    "tickets": 0,
                    "spend": 0.0,
                    "formats": Counter(),
                }
            cb = cinema_agg[key]
            cb["visits"] += 1
            cb["tickets"] += tcount
            cb["spend"] = round(cb["spend"] + amt, 2)
            cb["formats"][fmt] += 1
            if parts["city"]:
                cities_counter[parts["city"]] += 1

        # Movie rollup
        if mid not in movie_agg:
            try:
                g_list = json.loads(r["genres"] or "[]")
                if not isinstance(g_list, list):
                    g_list = []
            except (TypeError, ValueError):
                g_list = []
            for g in g_list:
                gs = str(g).strip()
                if gs:
                    genre_counts[gs] += 1
            movie_agg[mid] = {
                "id": mid,
                "title": r["title"],
                "language_name": lang_name,
                "industry": r["industry"] or lang_name,
                "release_year": r["release_year"],
                "director": r["director"] or "",
                "poster_url": poster_url_fn(r),
                "rating": float(r["rating"]) if r["rating"] is not None else None,
                "liked": bool(r["liked"]),
                "watch_count": 0,
                "rewatch_count": 0,
                "tickets": 0,
                "total_spent": 0.0,
                "currency": curr,
                "first_watched_date": wdate[:10],
                "last_watched_date": wdate[:10],
            }
        mb = movie_agg[mid]
        mb["watch_count"] += 1
        if int(r["is_rewatch"] or 0) == 1:
            mb["rewatch_count"] += 1
        mb["tickets"] += tcount
        mb["total_spent"] = round(mb["total_spent"] + amt, 2)
        if wdate[:10] and (not mb["first_watched_date"] or wdate[:10] < mb["first_watched_date"]):
            mb["first_watched_date"] = wdate[:10]
        if wdate[:10] and wdate[:10] > mb["last_watched_date"]:
            mb["last_watched_date"] = wdate[:10]

    unique_movies = len(movie_agg)
    # Use explicit is_rewatch count, at least (cinema_visits - unique_movies) for safety
    rewatch_count = max(explicit_rewatches, max(0, cinema_visits - unique_movies))

    # Fix per-movie rewatch count fallback
    for mb in movie_agg.values():
        mb["rewatch_count"] = max(mb["rewatch_count"], max(0, mb["watch_count"] - 1))

    # Determine primary display currency
    spend_dict = {k: round(v, 2) for k, v in spend_by_currency.items()}
    if preferred_currency in spend_dict and spend_dict[preferred_currency] > 0:
        display_currency = preferred_currency
        total_spend = spend_dict[preferred_currency]
        paid_tickets = max(1, tickets_by_currency[preferred_currency])
    elif spend_dict:
        display_currency = max(spend_dict.items(), key=lambda kv: kv[1])[0]
        total_spend = spend_dict[display_currency]
        paid_tickets = max(1, tickets_by_currency[display_currency])
    else:
        display_currency = preferred_currency
        total_spend = 0.0
        paid_tickets = 0

    avg_ticket_price = round(total_spend / paid_tickets, 2) if (total_spend > 0 and paid_tickets > 0) else 0.0
    avg_visit_spend = round(total_spend / paid_visits, 2) if (total_spend > 0 and paid_visits > 0) else 0.0

    # Peak month by visits (and by spend)
    if month_visits:
        pm_num, pm_cnt = max(month_visits.items(), key=lambda kv: (kv[1], month_spend.get(kv[0], 0.0)))
        peak_month = {
            "month": pm_num,
            "name": month_name[pm_num],
            "visits": int(pm_cnt),
            "spend": round(month_spend.get(pm_num, 0.0), 2),
        }
    else:
        peak_month = {"month": 0, "name": "—", "visits": 0, "spend": 0.0}

    if month_spend:
        sm_num, sm_val = max(month_spend.items(), key=lambda kv: (kv[1], month_visits.get(kv[0], 0)))
        spend_peak_month = {
            "month": sm_num,
            "name": month_name[sm_num],
            "visits": int(month_visits.get(sm_num, 0)),
            "spend": round(sm_val, 2),
        }
    else:
        spend_peak_month = peak_month

    # Top cinemas
    sorted_cinemas = sorted(
        cinema_agg.values(),
        key=lambda c: (-c["visits"], -c["tickets"], -c["spend"], c["name"]),
    )
    top_cinema = None
    all_cinemas = []
    for c in sorted_cinemas[:5]:
        top_fmt = c["formats"].most_common(1)[0][0] if c["formats"] else "2D"
        entry = {
            "raw": c["raw"],
            "name": c["name"],
            "chain": c["chain"],
            "city": c["city"],
            "visits": c["visits"],
            "tickets": c["tickets"],
            "spend": c["spend"],
            "top_format": top_fmt,
        }
        all_cinemas.append(entry)
    if all_cinemas:
        top_cinema = all_cinemas[0]

    # Overall top format across all visits
    overall_formats: Counter[str] = Counter()
    for r in visit_rows:
        f = (r["screen_format"] or "").strip()
        if f:
            overall_formats[f] += 1
    overall_top_format = overall_formats.most_common(1)[0][0] if overall_formats else "2D"

    # Top movies (by watch_count DESC, rating DESC, liked DESC, total_spent DESC)
    movie_list = list(movie_agg.values())
    top_movies = sorted(
        movie_list,
        key=lambda m: (
            -m["watch_count"],
            -(m["rating"] if m["rating"] is not None else -1.0),
            -(1 if m["liked"] else 0),
            -m["total_spent"],
            m["title"].lower(),
        ),
    )
    top_5_movies = top_movies[:5]
    top_6_movies = top_movies[:6]
    most_watched = top_movies[0] if top_movies else None

    # Top rated movies strictly by star rating DESC
    rated_movies = [m for m in movie_list if m["rating"] is not None]
    rated_movies.sort(
        key=lambda m: (
            -(m["rating"] or 0.0),
            -(1 if m["liked"] else 0),
            -m["watch_count"],
            -m["total_spent"],
            m["title"].lower(),
        )
    )
    top_rated = rated_movies[0] if rated_movies else None
    avg_rating = (
        round(sum(m["rating"] for m in rated_movies) / len(rated_movies), 2)
        if rated_movies
        else None
    )

    # First & Last movie of the year (chronological visits!)
    def _serialize_milestone(row) -> dict[str, Any]:
        wd = (row["watched_date"] or "").strip() or (row["visit_created_at"] or "")[:10]
        return {
            "id": int(row["movie_id"]),
            "title": row["title"],
            "language_name": row["language_name"] or "",
            "watched_date": wd[:10],
            "theatre_location": (row["theatre_location"] or "").strip(),
            "poster_url": poster_url_fn(row),
            "money_spent": round(float(row["money_spent"]), 2) if row["money_spent"] is not None else None,
            "currency": (row["currency"] or preferred_currency).upper(),
            "rating": float(row["rating"]) if row["rating"] is not None else None,
        }

    first_movie = _serialize_milestone(visit_rows[0]) if visit_rows else None
    last_movie = _serialize_milestone(visit_rows[-1]) if visit_rows else None

    # Languages spectrum
    total_lang_hits = sum(lang_visits.values()) or 1
    top_languages = [
        {
            "language": lang,
            "visits": int(cnt),
            "movies": len(lang_movies[lang]),
            "percent": max(1, round((cnt / total_lang_hits) * 100)),
        }
        for lang, cnt in lang_visits.most_common(5)
    ]

    # Genre spectrum
    total_genre_hits = sum(genre_counts.values()) or 1
    top_genres = [
        {
            "genre": g,
            "count": int(cnt),
            "percent": max(1, round((cnt / total_genre_hits) * 100)),
        }
        for g, cnt in genre_counts.most_common(5)
    ]

    # Booking platforms stacked distribution
    total_plat = sum(platform_counts.values()) or 1
    booking_platforms = []
    for pid, cnt in platform_counts.most_common():
        meta = PLATFORM_LABELS.get(pid, PLATFORM_LABELS["manual"])
        booking_platforms.append(
            {
                "id": pid,
                "label": meta["label"],
                "color": meta["color"],
                "visits": int(cnt),
                "percent": max(1, round((cnt / total_plat) * 100)),
            }
        )

    # Dynamic personality
    personality = pick_cinema_personality(
        year=year,
        unique_movies=unique_movies,
        cinema_visits=cinema_visits,
        rewatch_count=rewatch_count,
        language_count=len(lang_visits),
        top_lang_pct=top_languages[0]["percent"] if top_languages else 0,
        avg_rating=avg_rating,
        rated_count=len(rated_movies),
        top_format=top_cinema["top_format"] if top_cinema else overall_top_format,
        top_cinema_visits=top_cinema["visits"] if top_cinema else 0,
        total_spend=total_spend,
    )

    longest_streak = compute_longest_streak(all_dates)
    top_cities = [c for c, _ in cities_counter.most_common(3)]
    city_label = " & ".join(top_cities[:2]).upper() if top_cities else ""
    footer_parts = [
        "OFFICIAL ARCHIVE",
        f"{unique_movies} {'FILM' if unique_movies == 1 else 'FILMS'}",
        f"{cinema_visits} {'SCREENING' if cinema_visits == 1 else 'SCREENINGS'}",
        f"{tickets_booked} {'ADMISSION' if tickets_booked == 1 else 'ADMISSIONS'}",
    ]
    if rewatch_count > 0:
        footer_parts.append(f"{rewatch_count} {'REWATCH' if rewatch_count == 1 else 'REWATCHES'}")
    if city_label:
        footer_parts.append(city_label)

    # Monthly trend for all 12 months
    monthly_breakdown = [
        {
            "month": m,
            "short": month_name[m][:3],
            "name": month_name[m],
            "visits": int(month_visits.get(m, 0)),
            "spend": round(month_spend.get(m, 0.0), 2),
        }
        for m in range(1, 13)
    ]

    # Active portal badges in header
    used_platforms = set(platform_counts.keys())
    active_badges = {
        "bms": "bookmyshow" in used_platforms,
        "district": "district" in used_platforms,
        "cinewrapped": True,
    }

    return {
        "year": year,
        "next_year": year + 1,
        "username": user.get("username") or "",
        "user_name": user.get("name") or user.get("username") or "Cinephile",
        "has_data": cinema_visits > 0,
        "unique_movies": unique_movies,
        "cinema_visits": cinema_visits,
        "tickets_booked": tickets_booked,
        "rewatch_count": rewatch_count,
        "total_spend": round(total_spend, 2),
        "display_currency": display_currency,
        "currency_symbol": _currency_symbol(display_currency),
        "spend_by_currency": spend_dict,
        "avg_ticket_price": avg_ticket_price,
        "avg_visit_spend": avg_visit_spend,
        "avg_rating": avg_rating,
        "rated_count": len(rated_movies),
        "peak_month": peak_month,
        "spend_peak_month": spend_peak_month,
        "top_cinema": top_cinema,
        "all_cinemas": all_cinemas,
        "cities": top_cities,
        "top_format": top_cinema["top_format"] if top_cinema else overall_top_format,
        "top_5_movies": top_5_movies,
        "top_6_movies": top_6_movies,
        "most_watched": most_watched,
        "top_rated": top_rated,
        "top_rated_movies": rated_movies[:5],
        "runners_up": top_movies[1:3],
        "first_movie": first_movie,
        "last_movie": last_movie,
        "longest_streak_days": longest_streak,
        "max_ticket_visit": max_ticket_visit,
        "top_languages": top_languages,
        "top_genres": top_genres,
        "booking_platforms": booking_platforms,
        "personality": personality,
        "monthly_breakdown": monthly_breakdown,
        "active_badges": active_badges,
        "footer_summary": " · ".join(footer_parts),
        "hashtag": f"#CinemaWrapped{year}",
    }
