# CineWrapped — Movie Tracker & Annual 35mm Cinema Wrapped

Pure OLED black (`#000000`) full-stack movie tracker built with **FastAPI**, **SQLite**, and **Vanilla HTML/CSS/ES6 JavaScript** featuring 3 curated accents (**Crimson Red**, **Ember Orange**, **Cinema Gold**).

## Key Features
- **Annual 7-Card 35mm Cinema Wrapped (`#wrapped`):** Story Deck + All 7 Cards Gallery + Canvas 2D **HD (`1080×1920`) & 4K (`2160×3840`) PNG** exporter covering Movies Watched, Box-Office Spend, Cinema Home, Top 5 Movies, Language Spectrum, Dynamic Personality, and Complete Ticket-Stub Summary. Strict December gate: teaser opens **after Dec 4 (`Dec 5–9`)**, official review **triggers on Dec 10**, with past years always unlocked and an Early Access Preview mode before Dec 10.
- **Rewatch Counter & Per-Screening Tracking (`movie_visits`):** Log repeat theatrical/home screenings with individual ticket price, currency, ticket count, date, theatre venue, screen format (`IMAX 3D`, `Dolby Atmos`, `2D`, etc.), booking platform (`BMS`, `District`, `Manual`, `Cinema Direct`, `OTT`), and notes.
- **Dynamic Catalog & Real Official Posters:** ~2,976 pre-loaded films (2,092+ Indian + Hollywood/World) with **666 cached real official JPEG posters**, automatic base64 batch hydration fallback, and automatic release syncing (`2020–2027+`).
- **Expanding Top-Bar Search & Filter Popup:** Greys out background, live dynamic autocomplete, Actor filter & Sort by Actor (A–Z / Z–A), with results displayed inside the popup.
- **Dynamic ±5 Year Dropdown:** Instant year filtering across `currentYear + 5` to `currentYear - 5` + older logged years + `All Time` on both Main Dashboard and Diary & Spend (strictly isolated by visit year).
- **BookMyShow & District Ticket Sync:** Per-user connection toggles, instant receipt paste / `.eml` email uploader with Booking ID deduplication, personal auto-sync webhook, and 1-click Google Apps Script for Gmail auto-forwarding.
- **Watchlist + Integrated Custom Lists + Letterboxd CSV:** Add/create lists directly inside the movie review form, import/export Letterboxd & IMDb CSV files.
- **30-Minute Inactivity Auto-Logout:** Server sliding cookie (`1800s`) + client watchdog (`POST /api/auth/ping`, cross-tab sync) with animated dead-emoji (`💀`) **`Logged out of cinema!`** modal and safe proxy-preserving manual logout with top confirmation banner.
- **Responsive Design:** Verified `0px` horizontal overflow and `0` overlaps across `375×812`, `390×844`, `768×1024`, `1024×768`, and desktop.

## Folder Structure
```text
cinewrapped/
├── app/
│   ├── __init__.py
│   ├── auth.py               # scrypt password hashing, HMAC-SHA256 JWT & expired-token detection
│   ├── catalog_expansion.py  # Extended Indian & world cinema catalog seeds
│   ├── config.py             # Env vars, Vercel read-only /tmp fallback, catalogs
│   ├── database.py           # SQLite schema (incl. movie_visits) & idempotent migrations
│   ├── import_service.py     # Letterboxd / IMDb CSV importer & diary CSV exporter
│   ├── main.py               # FastAPI app, REST APIs, middleware, cron & static mounts
│   ├── poster_service.py     # Real official poster resolver, allowlisted proxy & SVG fallback
│   ├── release_sync.py       # Dynamic release status & automatic annual sync daemon
│   ├── seed_data.py          # Initial catalog + demo account (@cinephile)
│   ├── ticket_sync.py        # BookMyShow & District parser, webhook & Apps Script generator
│   ├── tmdb_service.py       # Optional one-time server-side TMDB v3 integration
│   └── wrapped.py            # Annual Cinema Wrapped analytics & Dec 4/10 release gate
├── frontend/
│   ├── index.html            # Single-page app shell
│   ├── css/styles.css        # OLED black theme, responsive grid & 7 archival 35mm card styles
│   ├── js/
│   │   ├── api.js            # Fetch client & idle-session callback hook
│   │   ├── app.js            # SPA router, dashboard, diary, logout & inactivity watchdog
│   │   ├── components.js     # Movie modal, rewatch drawer, lists picker, portals & auth UI
│   │   ├── posterLoader.js   # Automatic base64 JSON poster hydration fallback
│   │   ├── state.js          # Shared client state & dynamic ±5 year dropdown helper
│   │   └── wrapped.js        # 7-card Story Deck, Gallery, countdown & HD/4K PNG exporter
│   └── assets/
├── data/
│   ├── cineledger.db         # Pre-seeded SQLite database (~2,976 films + demo @cinephile)
│   ├── real_posters/         # 666 cached real official theatrical JPEG posters
│   └── avatars/.gitkeep      # Runtime folder for user-uploaded profile pictures
├── tests/
│   ├── test_unit.py          # 18 unit tests
│   ├── test_functional.py    # 11 API functional tests
│   ├── test_browser_e2e.py   # 4 desktop Playwright E2E tests
│   └── test_responsive_e2e.py# 4 mobile & tablet Playwright layout/overlap audits
├── vercel.json               # Native Vercel FastAPI config + daily release-sync cron
├── vercel.proxy.example.json # Optional Vercel frontend -> Render/Railway backend proxy
├── pyproject.toml            # Python 3.12 declaration & Vercel entrypoint (app.main:app)
├── requirements.txt          # Python runtime dependencies
├── Dockerfile                # Container image with persistent-disk DB seeding
├── render.yaml               # 1-click Render Blueprint with 2 GB persistent disk
├── .env.example              # Environment variable template
├── .gitignore
├── .vercelignore
└── DEPLOY_TO_VERCEL.md       # Exact step-by-step Vercel & production deployment guide
```

## Quick Local Run
```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
Open `http://localhost:8000` in your browser.
- **Demo Account:** `demo@cinewrapped.app` (or username `cinephile`) · Password: `cinema123`

## Deployment
See **[DEPLOY_TO_VERCEL.md](./DEPLOY_TO_VERCEL.md)** for exact step-by-step instructions to push to GitHub and deploy on **Vercel** (plus the recommended persistent-database setup for real users).
