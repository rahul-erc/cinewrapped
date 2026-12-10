# CineWrapped — Complete Step-by-Step Deployment Guide (Local → GitHub → Vercel)

> [!WARNING]
> **CRITICAL DATABASE NOTE BEFORE YOU DEPLOY ON VERCEL**
> Vercel runs FastAPI inside **stateless serverless functions** with a read-only filesystem (only `/tmp` is writable, and `/tmp` resets on every cold start / redeploy).
> - **Our code is already Vercel-safe:** `app/config.py` automatically detects `VERCEL=1`, copies `data/cineledger.db` (2.3 MB, 2,976 films) into `/tmp/cinewrapped.db`, stores uploaded avatars in `/tmp/cinewrapped_avatars`, enables HTTPS `Secure` cookies, and pauses the background sync thread (replaced by Vercel's daily cron in `vercel.json`).
> - **What that means:**
>   - **Option 1 (100% Vercel — fastest, free, live in ~5 min):** Great for **live demos, UI sharing, and testing**. However, **new signups, logged movies, rewatches, and BMS/District connections will reset** whenever Vercel recycles the function container!
>   - **Option 2 (Vercel Frontend + Persistent-Disk Backend on Render — RECOMMENDED for real users):** Your site stays on your fast **Vercel URL / custom domain**, while SQLite + avatars live on a **permanent disk** (`render.yaml` & `Dockerfile` already included) so user logs, rewatches, spend, and Dec 10 Cinema Wrapped **never vanish**.

---

## Step 1 — Unzip & Test on Your Computer First

1. **Download and extract** `cinewrapped-final.zip`. You will get a clean `cinewrapped/` folder (~26 MB unzipped).
2. **Make sure prerequisites are installed:**
   - **Python 3.12**: run `python3 --version` (on Windows: `python --version`). Download from [python.org](https://www.python.org/downloads/) if missing.
   - **Git**: run `git --version`. Download from [git-scm.com](https://git-scm.com/downloads) if missing.
   - **Node.js 18+ / 22** *(only needed if deploying via Vercel CLI)*: `node --version`.
3. **Open a terminal inside the extracted `cinewrapped/` folder:**
   ```bash
   cd path/to/cinewrapped
   ```
4. **Create a virtual environment & install dependencies:**
   - **macOS / Linux:**
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     pip install -r requirements.txt
     ```
   - **Windows (PowerShell):**
     ```powershell
     python -m venv .venv
     .venv\Scripts\Activate.ps1
     pip install -r requirements.txt
     ```
5. **Create your `.env` file & generate a strong `JWT_SECRET`:**
   ```bash
   cp .env.example .env   # Windows: copy .env.example .env
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
   Copy that generated random string and save it (you will paste it into `.env` AND into Vercel Environment Variables!).
   *(Do NOT commit `.env` — `.gitignore` already ignores it.)*
6. **Start locally & verify:**
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
   Visit `http://127.0.0.1:8000`:
   - Confirm movie posters load cleanly.
   - Click **Sign In → Demo (`@cinephile` / `cinema123`)**.
   - Test **Year dropdown**, **Rewatch button**, **Wrapped (`#wrapped`)**, and **Sign Out** (confirm top `Logged out of cinema!` banner shows cleanly).
   - Press `Ctrl + C` to stop the local server when satisfied.

---

## Step 2 — Push the Project to GitHub

1. Go to [github.com/new](https://github.com/new).
2. Name the repository **`cinewrapped`**, choose **Private** (recommended) or **Public**, leave **"Add a README"** **UNCHECKED**, and click **Create repository**.
3. Run these commands inside your `cinewrapped/` folder (replace `<YOUR_GITHUB_USERNAME>`):
   ```bash
   git init
   git branch -M main
   git add .
   git status
   ```
   > **Quick check on `git status`:** Verify `.env`, `.venv/`, and `data/.jwt_secret` are **NOT** listed, while `data/cineledger.db` (2.3 MB) and `data/real_posters/` (22 MB total — all tiny JPEGs well under GitHub's 100 MB per-file limit) **ARE** listed.
4. Commit and push:
   ```bash
   git commit -m "Initial CineWrapped v10 release"
   git remote add origin https://github.com/<YOUR_GITHUB_USERNAME>/cinewrapped.git
   git push -u origin main
   ```

---

## Step 3 — Deploy Option 1: Direct on Vercel (Fastest — Live in ~2 Minutes)

### Method A: Vercel Web Dashboard (Easiest, Auto-Deploys on Every `git push`)
1. Go to [vercel.com](https://vercel.com) and sign in with **GitHub**.
2. Click **Add New… → Project**.
3. Find **`cinewrapped`** in the list and click **Import**.
4. **Verify Build Settings:**
   - **Framework Preset:** `FastAPI` (auto-detected via `vercel.json` + `pyproject.toml`).
   - **Root Directory:** `./` (leave default).
   - **Build Command / Output Directory:** leave default (empty — Vercel's Python FastAPI preset builds `app.main:app` automatically and promotes `/css`, `/js`, `/assets`, and `/posters` static mounts to the CDN).
5. **Expand "Environment Variables"** and add these keys (select **Production**, **Preview**, and **Development**):

   | Key | Value | Required? |
   |---|---|---|
   | `JWT_SECRET` | Paste the 48-byte random string generated in Step 1 | **Yes** |
   | `SESSION_IDLE_TIMEOUT_SECONDS` | `1800` *(30 minutes)* | Recommended |
   | `COOKIE_SECURE` | `1` *(HTTPS cookie protection)* | Recommended |
   | `CRON_SECRET` | Another random string (`secrets.token_urlsafe(32)`) protecting the daily release-sync cron | Recommended |
   | `TMDB_API_KEY` | Your free TMDB v3 API key from [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api) | Optional |

6. Click **Deploy** and wait ~60–120 seconds.
7. Once it shows **Congratulations!**, click **Visit** to open your live `https://cinewrapped-xxxx.vercel.app` URL!

### Method B: Vercel CLI (No GitHub Required)
```bash
npm i -g vercel
vercel login
vercel                          # Creates project & preview deployment
vercel env add JWT_SECRET production
vercel env add CRON_SECRET production
vercel env add SESSION_IDLE_TIMEOUT_SECONDS production   # enter 1800
vercel env add COOKIE_SECURE production                  # enter 1
vercel --prod                   # Deploys to production URL!
```

---

## Step 4 — Verify Your Live Vercel Deployment

Run through this 2-minute checklist on `https://<your-project>.vercel.app`:

1. **Homepage & Real Posters:** Carousel loads current **New Releases** (`<= today`) and **Upcoming Films** (`> today`) with official posters (no broken images).
2. **API Health:** Visit `https://<your-project>.vercel.app/api/meta` → returns JSON with `"total_catalog_movies": 2976`.
3. **Interactive API Docs:** Visit `https://<your-project>.vercel.app/docs` → shows **CineWrapped API `10.0.0`**.
4. **Search Popup:** Click **Search (`/`)** in navbar → type a film or actor (e.g. `Prabhas`) → live suggestions & in-popup results render.
5. **Auth + Logout:** Sign in with Demo (`@cinephile` / `cinema123`) → open Profile menu → **Sign Out** → page stays alive and immediately shows **`Logged out of cinema!`** banner at the top with **`Click here to relogin`**.
6. **Rewatch Counter:** Open any film → click **`↻ Rewatch`** → add ticket price & venue → verify counter increments (`2×` / `3×`) and individual screening appears in **Diary & Spend**.
7. **Cinema Wrapped (`#wrapped`):**
   - Between **Dec 5–9**, confirm the **Dec 10 Countdown Gate** displays and click **Preview 2026 Wrapped (Early Access)** to check all 7 cards + **Download HD / 4K PNG**.
   - On/after **Dec 10**, confirm **2026 Cinema Wrapped** auto-unlocks with zero preview banner.
   - Switch dropdown to **2025** → confirms past archive unlocks directly.
8. **Update Daily Cron:** In Vercel Dashboard → **Project → Settings → Cron Jobs**, confirm `/api/cron/sync-releases` is scheduled daily at `0 3 * * *` (03:00 UTC — works on Vercel's free Hobby plan).
9. **Mobile Check:** Open your live `.vercel.app` URL on your phone — verify clean 5-tab mobile bar and zero horizontal scroll.

---

## Step 5 — Update BookMyShow / District Gmail Auto-Sync (After Deploying!)

Once live on HTTPS:
1. Sign into your account on `https://<your-domain>`.
2. Open **Profile Dropdown → `Connect BMS / District`**.
3. Toggle **BookMyShow**, **District**, or **Both** to **Connected** and save.
4. Click **Copy Google Apps Script** — it automatically embeds your new **live HTTPS webhook URL** (`https://<your-domain>/api/integrations/tickets/webhook/<your-secret-token>`).
5. Go to [script.google.com](https://script.google.com) → **New Project** → paste the script → **Save**.
6. In the left sidebar click **Triggers (clock icon) → Add Trigger**:
   - Function: `syncCinemaTickets`
   - Event source: `Time-driven` → `Minutes timer` → `Every 15 minutes` (or `Hour timer`).
   - Click **Save** and grant Gmail read permission to *your own* script.
   *(Every future BMS or District booking email will now auto-log film, venue, price, ticket count, format & rewatches straight into CineWrapped!)*

---

## Step 6 — Deploy Option 2: Make User Data 100% Permanent (RECOMMENDED for Real Users)

Because Vercel serverless resets `/tmp` SQLite on cold starts, once you want **friends or real users** to keep their logs/rewatches forever:

### 6A. Host the Persistent FastAPI + SQLite Backend on Render (Uses Included `Dockerfile` + `render.yaml`)
1. Go to [dashboard.render.com](https://dashboard.render.com) → **New + → Blueprint**.
2. Connect the **exact same `cinewrapped` GitHub repo**.
3. Render automatically reads `render.yaml` (`Dockerfile`, **2 GB persistent disk** mounted at `/var/data`, `DB_PATH=/var/data/cinewrapped.db`, `AVATARS_DIR=/var/data/avatars`, auto-generated `JWT_SECRET`, `COOKIE_SECURE=1`).
4. *(Optional)* Add `TMDB_API_KEY` if you have one.
5. Click **Apply** and wait ~2 minutes. Note your live backend URL, e.g.:
   `https://cinewrapped-api.onrender.com`
   *(The `start.sh` in `Dockerfile` automatically copies the pre-seeded 2,976-movie `cineledger.db` to `/var/data/cinewrapped.db` on first boot, then preserves every future change forever across redeploys!)*

### 6B. Point Vercel Frontend Proxy to Your Render Backend (Same-Origin Cookies!)
1. In your repo, copy `vercel.proxy.example.json` over `vercel.json`:
   ```bash
   cp vercel.proxy.example.json vercel.json
   ```
2. Replace `https://YOUR-BACKEND-URL.onrender.com` with your real Render URL (`https://cinewrapped-api.onrender.com`).
3. Commit and push:
   ```bash
   git add vercel.json
   git commit -m "Proxy Vercel frontend to persistent Render backend"
   git push
   ```
4. Vercel redeploys in ~15 seconds! Now:
   - Your **frontend loads instantaneously** from Vercel's global CDN.
   - `/api/*` and `/posters/*` proxy transparently under the **same domain** (zero CORS issues, `HttpOnly; SameSite=Lax; Secure` cookies work seamlessly!).
   - Every user account, rewatch, ticket spend, avatar, custom list, BMS/District token, and Dec 10 **Cinema Wrapped** persists permanently on disk.

> *(Alternative if you ever want 100% Vercel with zero Render server: migrate `app/database.py` from local `sqlite3` to **Turso libSQL** or **Neon / Supabase Postgres** + **Vercel Blob** for avatars.)*

---

## Step 7 — Connect a Custom Domain (Optional)

1. In Vercel Dashboard → **Project → Settings → Domains**.
2. Type your domain (e.g. `cinewrapped.in` or `app.yourdomain.com`) and click **Add**.
3. Add the `A` record (`76.76.21.21`) or `CNAME` record (`cname.vercel-dns.com`) shown by Vercel inside your domain registrar (GoDaddy, Namecheap, Cloudflare, etc.).
4. Vercel provisions a free automatic HTTPS SSL certificate within a few minutes.
5. Re-copy your Google Apps Script webhook URL if you switch domains.

---

## Troubleshooting Quick Reference

| Issue | Likely Cause | Exact Fix |
|---|---|---|
| `401` right after login on live site | `JWT_SECRET` not set (each serverless instance generated a different random secret) | Add a fixed `JWT_SECRET` in Vercel **Settings → Environment Variables** and **Redeploy**. |
| Cron deploy error on Vercel Free (Hobby) plan | Cron schedule set more frequently than once per day | Keep `"schedule": "0 3 * * *"` (daily) in `vercel.json`. |
| Signups/logs disappeared on pure Vercel | Expected `/tmp` serverless reset after idle/redeploy | Switch to **Step 6 (Vercel + Render persistent disk)** or migrate DB to Postgres/Turso. |
| Large first load / 2s delay after idle | Normal serverless cold start on free tier | Subsequent requests are `<100ms`; posters are promoted to CDN. |
| Demo password change needed before public launch | Demo account `demo@cinewrapped.app` uses `cinema123` | Log in as `cinephile` → **Profile → Change Password**, or remove the demo quick-login button before marketing publicly. |
