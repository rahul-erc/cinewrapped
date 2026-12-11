# CineWrapped — Complete Step-by-Step Deployment Guide (Local → GitHub → Vercel)

> [!IMPORTANT]
> **PERMANENT CLOUD STORAGE BUILT RIGHT IN (v10.1+)**
> CineWrapped automatically chooses the right database & media backend:
> - **Local (`DATABASE_URL` unset):** Uses bundled SQLite (`data/cineledger.db`, 2,976 films). Zero setup.
> - **Vercel Production (`DATABASE_URL` / `POSTGRES_URL` set — RECOMMENDED, \$0/mo forever):** Uses **PostgreSQL** (works 1-click with **Vercel → Storage → Neon Postgres**, which runs on **AWS**, OR **AWS RDS PostgreSQL** / **Supabase**). On first boot, CineWrapped **automatically imports all 2,976 films** (preserving exact poster IDs) into PostgreSQL via fast `COPY`!
> - **Permanent Profile Avatars:** Uploaded avatars are saved permanently in PostgreSQL (`users.avatar_data`) automatically AND optionally mirrored to your **AWS S3 bucket** via built-in zero-dependency AWS SigV4 (`S3_BUCKET`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`).
> - *(Without `DATABASE_URL` on Vercel, CineWrapped falls back to ephemeral `/tmp` SQLite — great for quick demos, resets on cold start.)*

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

## Step 5 — Enable 1-Click Automated BookMyShow / District Gmail Sync (Zero Scripts for Users!)

Instead of asking users to copy-paste Google Apps Script or set up manual triggers, CineWrapped has **built-in Google Gmail OAuth 2.0**. You configure it **once** in Google Cloud (free), and every user just clicks **`Connect Gmail Automatically`** inside CineWrapped!

1. Go to [console.cloud.google.com](https://console.cloud.google.com) → create a project named **`CineWrapped`** (free).
2. In **APIs & Services → Library**, search **`Gmail API`** and click **Enable**.
3. In **APIs & Services → OAuth consent screen**:
   - Choose **External** → App name: **`CineWrapped`** → enter your support/developer email → **Save and Continue**.
   - Under **Scopes**, add `https://www.googleapis.com/auth/gmail.readonly` and `https://www.googleapis.com/auth/userinfo.email`.
   - Under **Test users**, add your Gmail address (and any friends/family Gmail addresses — up to 100 free instantly with zero Google review wait!).
4. In **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized redirect URI: `https://<your-vercel-domain>/api/integrations/gmail/callback`
   - Click **Create** and copy the **Client ID** and **Client Secret**.
5. In **Vercel Dashboard → Settings → Environment Variables** (Production + Preview), add:
   - `GOOGLE_CLIENT_ID` = `<your client id>`
   - `GOOGLE_CLIENT_SECRET` = `<your client secret>`
   - Click **Redeploy**.
6. **End-user experience (1 click!):** Sign into CineWrapped → **Profile → Connect BMS / District** → click **`Connect Gmail Automatically`** → click **Allow** on Google's read-only prompt → done forever! New BookMyShow & District tickets now sync automatically whenever users open CineWrapped AND daily via Vercel Cron (plus an instant **`Sync Gmail Now`** button).

---

## Step 6 — Permanent Cloud Storage on Vercel (Free Forever on AWS!)

### Option A (RECOMMENDED — \$0/month forever, 3 clicks, runs on AWS): Vercel → Neon Postgres
> **Why Neon Postgres instead of raw AWS RDS?** Neon runs natively on **AWS** (`us-east-1` / `ap-southeast-1`), plugs directly into Vercel with 1 click, gives **0.5 GB free forever** (CineWrapped's entire 2,976-movie database is only ~3 MB!), and **avoids AWS RDS's ~\$3.65/month Public IPv4 fee** (which AWS began charging even on Free Tier in 2024).

1. Open your project in the **Vercel Dashboard**.
2. Click the **Storage** tab → **Create Database** → select **Neon (Serverless Postgres)** → **Continue**.
3. Pick an **AWS Region** close to your users (e.g., **AWS Singapore `ap-southeast-1`** for India, or **AWS US East `us-east-1`**), keep the **Free** plan, name it `cinewrapped-db`, and click **Create & Connect**.
4. Vercel automatically injects `DATABASE_URL` and `POSTGRES_URL` into your project!
5. Go to **Deployments → `•••` on latest deployment → Redeploy**.
6. Wait ~60 seconds, then open `https://<your-project>.vercel.app/api/meta`:
   - Confirm `"storage_backend": "postgres"` and `"total_catalog_movies": 2976`!
   - All 2,976 films, new user signups, movie logs, rewatches, ticket spend, custom lists, profile pictures (`users.avatar_data`), and Dec 10 **Cinema Wrapped** are now **100% permanent**!

---

### Option B (Optional Add-On): Connect Your AWS S3 Bucket for Profile Pictures
CineWrapped already stores uploaded profile avatars permanently inside PostgreSQL, **and** includes a zero-dependency pure-Python **AWS Signature V4** S3 client if you want media stored in your own AWS S3 bucket:

1. In **AWS Console → S3 → Create bucket**:
   - Bucket name: e.g. `cinewrapped-media-<your-unique-id>`
   - Region: e.g. `ap-south-1` (Mumbai) or `us-east-1`
   - Keep **Block all public access = ON** (CineWrapped serves avatars via authenticated backend SigV4 — private bucket stays secure!).
2. In **AWS Console → IAM → Users → Create user** (`cinewrapped-s3-uploader`):
   - Attach an **inline policy** granting access ONLY to that bucket:
     ```json
     {
       "Version": "2012-10-17",
       "Statement": [
         {
           "Effect": "Allow",
           "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
           "Resource": "arn:aws:s3:::cinewrapped-media-<your-unique-id>/*"
         }
       ]
     }
     ```
   - Create an **Access Key** (**Application running outside AWS**).
3. Add these 4 variables in **Vercel → Settings → Environment Variables** (Production + Preview) and **Redeploy**:
   - `S3_BUCKET` = `cinewrapped-media-<your-unique-id>`
   - `AWS_REGION` = `ap-south-1` *(match your bucket region)*
   - `AWS_ACCESS_KEY_ID` = `<your access key>`
   - `AWS_SECRET_ACCESS_KEY` = `<your secret key>`
4. Verify `https://<your-project>.vercel.app/api/meta` now shows `"media_storage": "aws_s3"` and `"s3_configured": true`!

---

### Option C (Advanced): Bring Your Own AWS RDS PostgreSQL or Persistent Render Disk
- **AWS RDS PostgreSQL:** Set `DATABASE_URL=postgresql://<user>:<password>@<rds-endpoint>:5432/<dbname>?sslmode=require` in Vercel Environment Variables and redeploy. *(Note: AWS bills ~\$3.65/mo for RDS Public IPv4 addresses even within the 12-month Free Tier.)*
- **Render Persistent Disk:** `render.yaml`, `Dockerfile`, and `vercel.proxy.example.json` are also included if you ever prefer SQLite on a mounted Render disk behind your Vercel domain.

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
| `/api/meta` still shows `"storage_backend": "sqlite"` | `DATABASE_URL` / `POSTGRES_URL` not connected or deployment not redeployed yet | Connect **Vercel → Storage → Neon Postgres** (or set `DATABASE_URL`) and trigger **Redeploy**. |
| Cron deploy error on Vercel Free (Hobby) plan | Cron schedule set more frequently than once per day | Keep `"schedule": "0 3 * * *"` (daily) in `vercel.json`. |
| Signups/logs disappeared on pure Vercel | Running without `DATABASE_URL` (`/tmp` SQLite resets on cold start) | Complete **Step 6A** (free Neon Postgres on AWS) so all data persists permanently. |
| Demo password change needed before public launch | Demo account `demo@cinewrapped.app` uses `cinema123` | Log in as `cinephile` → **Profile → Change Password**, or remove the demo quick-login button before marketing publicly. |

