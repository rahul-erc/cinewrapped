"""End-to-End Functional API Test Suite for CineLedger v4.

Covers:
- Opening carousel feed (New Releases & Upcoming Films)
- Dynamic live search suggestions (catalog + live Wikipedia/iTunes APIs + proxied real poster thumbnails)
- Auto-discovery of external movies into grid via /api/movies?q=...
- Multi-criteria filtering (language, country, date range, cast) & real JPEG posters
- Auth lifecycle: Register, Duplicate 409, Login, Logout, Change Password, Profile Picture upload/fetch/remove, Currency
- Watchlist, Letterboxd CSV import, Movie Logging (watched/liked/5-star/spend/theatre), Diary & CSV export
- Unlimited Custom Lists (create, add, reorder, edit, delete)
"""

from __future__ import annotations

import http.cookiejar
import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image
import uvicorn

_tmp_dir = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(_tmp_dir.name) / "functional_cineledger_v4.db")
os.environ["CINELEDGER_DISABLE_AUTO_SYNC"] = "1"

from app import database as app_database  # noqa: E402
from app import main as app_main  # noqa: E402
from app.main import app  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _make_sample_png_bytes() -> bytes:
    img = Image.new("RGB", (128, 128), color=(36, 229, 62))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class HTTPClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, method: str, path: str, *, params: dict | None = None, json_body: dict | None = None):
        url = f"{self.base_url}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = None
        headers = {"Accept": "application/json"}
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=15) as resp:
                raw = resp.read()
                ct = resp.headers.get("Content-Type", "")
                if "application/json" in ct:
                    return resp.status, json.loads(raw.decode("utf-8"))
                if ct.startswith("image/"):
                    return resp.status, raw
                return resp.status, raw.decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="ignore")
            ct = err.headers.get("Content-Type", "")
            return err.code, json.loads(raw) if "application/json" in ct else raw

    def upload_file(self, path: str, field_name: str, filename: str, content: bytes, mime: str = "image/png"):
        boundary = "----CineLedgerTestBoundary7MA4YWxkTrZu0gW"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with self.opener.open(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8", errors="ignore"))


class CineLedgerFunctionalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_db_path = app_database.DB_PATH
        cls._orig_avatars_dir = app_main.AVATARS_DIR
        cls._tmp = tempfile.TemporaryDirectory()
        app_database.DB_PATH = Path(cls._tmp.name) / "functional_cineledger_v4.db"
        app_main.AVATARS_DIR = Path(cls._tmp.name) / "avatars"

        cls.port = _free_port()
        cls.config = uvicorn.Config(app, host="127.0.0.1", port=cls.port, log_level="warning")
        cls.server = uvicorn.Server(cls.config)
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()

        cls.client = HTTPClient(f"http://127.0.0.1:{cls.port}")
        for _ in range(50):
            try:
                status, _ = cls.client.request("GET", "/api/meta")
                if status == 200:
                    break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=5)
        app_database.DB_PATH = cls._orig_db_path
        app_main.AVATARS_DIR = cls._orig_avatars_dir
        cls._tmp.cleanup()

    def test_01_carousel_new_releases_and_upcoming_feeds(self) -> None:
        from datetime import date

        today_str = date.today().isoformat()
        status, home = self.client.request("GET", "/api/home")
        self.assertEqual(status, 200)
        self.assertEqual(home["today"], today_str)
        self.assertGreaterEqual(len(home["new_releases"]), 10)
        self.assertGreaterEqual(len(home["upcoming"]), 1)
        for m in home["new_releases"]:
            self.assertLessEqual(m["release_date"], today_str)
        for m in home["upcoming"]:
            self.assertGreater(m["release_date"], today_str)

        s_status, sync_info = self.client.request("GET", "/api/sync/status")
        self.assertEqual(s_status, 200)
        self.assertEqual(sync_info["today"], today_str)
        self.assertEqual(sync_info["auto_sync_interval_hours"], 6)

        m_status, meta = self.client.request("GET", "/api/meta")
        self.assertEqual(m_status, 200)
        self.assertGreaterEqual(meta["indian_movies_count"], 260)
        self.assertGreaterEqual(meta["total_catalog_movies"], 330)
        self.assertGreaterEqual(len(meta["actors"]), 50)
        self.assertIn("Prabhas", meta["actors"])

    def test_02_dynamic_search_suggestions_live_posters_and_auto_discovery(self) -> None:
        # 1) Catalog suggestion
        status, res = self.client.request("GET", "/api/movies/suggest", params={"q": "Kalki"})
        self.assertEqual(status, 200)
        titles = [s["title"] for s in res["suggestions"]]
        self.assertTrue(any("Kalki" in t for t in titles))

        # 2) Live external Indian film suggestion WITH real poster proxy thumbnail (non-seeded title)
        status2, res2 = self.client.request("GET", "/api/movies/suggest", params={"q": "Kantara"})
        self.assertEqual(status2, 200)
        self.assertGreaterEqual(len(res2["suggestions"]), 1)

        status3, res3 = self.client.request("GET", "/api/movies/suggest", params={"q": "Billa 2007"})
        self.assertEqual(status3, 200)
        self.assertGreaterEqual(len(res3["suggestions"]), 1)
        ext_item = res3["suggestions"][0]
        if ext_item.get("poster_url", "").startswith("/api/poster-proxy"):
            p_status, p_bytes = self.client.request("GET", ext_item["poster_url"])
            self.assertEqual(p_status, 200)
            self.assertGreater(len(p_bytes), 1500)

        # 3) Resolving external suggestion saves into SQLite cleanly
        r_status, resolved = self.client.request(
            "POST",
            "/api/movies/resolve-external",
            json_body={
                "title": ext_item["title"],
                "release_date": ext_item.get("release_date", ""),
                "release_year": ext_item.get("release_year"),
                "language": ext_item.get("language", "ta"),
                "country": ext_item.get("country", "IN"),
                "overview": ext_item.get("overview", ""),
                "poster_url": ext_item.get("poster_url", ""),
                "raw_poster_url": ext_item.get("raw_poster_url", ""),
                "wiki_slug": ext_item.get("wiki_slug", ""),
                "source": ext_item.get("source", "external"),
            },
        )
        self.assertEqual(r_status, 200)
        self.assertIsNotNone(resolved["movie"]["id"])

        # 4) Auto-discovery in main grid search for film not in initial seed catalog
        g_status, grid = self.client.request("GET", "/api/movies", params={"q": "Bholaa"})
        self.assertEqual(g_status, 200)
        self.assertGreaterEqual(grid["total"], 1)

    def test_03_multi_criteria_actor_filter_sort_and_posters_batch(self) -> None:
        status, res = self.client.request(
            "GET",
            "/api/movies",
            params={"language": "te", "country": "IN", "date_from": "2022-01-01", "date_to": "2025-12-31"},
        )
        self.assertEqual(status, 200)
        titles = [m["title"] for m in res["results"]]
        self.assertIn("RRR", titles)
        self.assertIn("Pushpa 2: The Rule", titles)

        # Actor filter + Actor A-Z and Z-A sorting
        a_status, prabhas = self.client.request(
            "GET", "/api/movies", params={"actor": "Prabhas", "sort": "actor_asc"}
        )
        self.assertEqual(a_status, 200)
        self.assertGreaterEqual(prabhas["total"], 6)
        self.assertTrue(all("prabhas" in (m["cast_members"] or "").lower() for m in prabhas["results"]))

        s_status, sorted_actors = self.client.request(
            "GET", "/api/movies", params={"industry": "Tollywood", "sort": "actor_asc", "limit": 20}
        )
        self.assertEqual(s_status, 200)
        casts = [m["cast_members"].lower() for m in sorted_actors["results"] if m["cast_members"]]
        self.assertEqual(casts, sorted(casts))

        # Verify real official poster served via StaticFiles /posters or /api/posters + JSON batch endpoint
        rrr = next(m for m in res["results"] if m["title"] == "RRR")
        poster_resp = urllib.request.urlopen(f"{self.client.base_url}{rrr['poster_url']}", timeout=12)
        self.assertEqual(poster_resp.status, 200)
        self.assertEqual(poster_resp.headers.get("Content-Type"), "image/jpeg")
        self.assertGreater(len(poster_resp.read()), 5000)

        b_status, batch = self.client.request("POST", "/api/posters-batch", json_body={"ids": [rrr["id"]]})
        self.assertEqual(b_status, 200)
        self.assertTrue(batch["posters"][str(rrr["id"])].startswith("data:image/jpeg;base64,"))

    def test_04_user_auth_change_password_avatar_and_preferences(self) -> None:
        status, reg = self.client.request(
            "POST",
            "/api/auth/register",
            json_body={
                "name": "Ananya Rao",
                "username": "ananyafilms",
                "email": "ananya@example.com",
                "password": "MyPassword#2026",
                "preferred_currency": "INR",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(reg["user"]["username"], "ananyafilms")
        self.assertEqual(reg["user"]["avatar_url"], "")

        # Duplicate email blocked
        dup_status, _ = self.client.request(
            "POST",
            "/api/auth/register",
            json_body={
                "name": "Dup",
                "username": "ananyadup",
                "email": "ananya@example.com",
                "password": "MyPassword#2026",
            },
        )
        self.assertEqual(dup_status, 409)

        # Profile picture upload -> served as JPEG -> delete reverts to empty (initials)
        av_status, av_res = self.client.upload_file(
            "/api/auth/avatar", "file", "avatar.png", _make_sample_png_bytes(), "image/png"
        )
        self.assertEqual(av_status, 200)
        avatar_url = av_res["user"]["avatar_url"]
        self.assertTrue(avatar_url.startswith("/api/avatars/"))
        img_status, img_bytes = self.client.request("GET", avatar_url)
        self.assertEqual(img_status, 200)
        self.assertGreater(len(img_bytes), 500)

        del_av_status, del_av_res = self.client.request("DELETE", "/api/auth/avatar")
        self.assertEqual(del_av_status, 200)
        self.assertEqual(del_av_res["user"]["avatar_url"], "")

        # Change Password: wrong current password fails 400, valid succeeds 200
        bad_cp, _ = self.client.request(
            "POST",
            "/api/auth/change-password",
            json_body={"current_password": "wrong_current", "new_password": "NewPassword#99"},
        )
        self.assertEqual(bad_cp, 400)

        ok_cp, _ = self.client.request(
            "POST",
            "/api/auth/change-password",
            json_body={"current_password": "MyPassword#2026", "new_password": "NewPassword#99"},
        )
        self.assertEqual(ok_cp, 200)

        # Logout clears session
        self.client.request("POST", "/api/auth/logout")
        _, me = self.client.request("GET", "/api/auth/me")
        self.assertIsNone(me["user"])

        # Old password rejected, new password logs in cleanly
        old_status, _ = self.client.request(
            "POST",
            "/api/auth/login",
            json_body={"identifier": "ananyafilms", "password": "MyPassword#2026"},
        )
        self.assertEqual(old_status, 401)

        ok_status, logged = self.client.request(
            "POST",
            "/api/auth/login",
            json_body={"identifier": "ananyafilms", "password": "NewPassword#99"},
        )
        self.assertEqual(ok_status, 200)
        self.assertEqual(logged["user"]["email"], "ananya@example.com")

        # Update preferred currency
        p_status, pref = self.client.request(
            "PATCH",
            "/api/auth/preferences",
            json_body={"preferred_currency": "USD"},
        )
        self.assertEqual(p_status, 200)
        self.assertEqual(pref["user"]["preferred_currency"], "USD")
        self.client.request("PATCH", "/api/auth/preferences", json_body={"preferred_currency": "INR"})

    def test_05_watchlist_letterboxd_csv_import_logging_diary_and_export(self) -> None:
        csv_text = "Date,Name,Year\n2025-02-01,RRR,2022\n2025-02-02,Coolie,2025\n"
        imp_status, imp = self.client.request(
            "POST",
            "/api/import/csv-text",
            json_body={"csv_text": csv_text, "target": "watchlist"},
        )
        self.assertEqual(imp_status, 200)
        self.assertEqual(imp["summary"]["watchlist_added"], 2)

        _, wl = self.client.request("GET", "/api/watchlist")
        self.assertEqual(wl["total"], 2)
        rrr_id = next(m["id"] for m in wl["results"] if m["title"] == "RRR")

        log_status, log = self.client.request(
            "PUT",
            f"/api/movies/{rrr_id}/log",
            json_body={
                "watched": True,
                "liked": True,
                "rating": 5.0,
                "money_spent": 620,
                "currency": "INR",
                "theatre_location": "AMB Cinemas — Hyderabad",
                "watched_date": "2025-03-01",
                "notes": "Dolby Atmos screening",
                "remove_from_watchlist": True,
            },
        )
        self.assertEqual(log_status, 200)
        st = log["movie"]["user_state"]
        self.assertTrue(st["watched"])
        self.assertTrue(st["liked"])
        self.assertEqual(st["rating"], 5.0)
        self.assertEqual(st["money_spent"], 620.0)
        self.assertEqual(st["theatre_location"], "AMB Cinemas — Hyderabad")
        self.assertFalse(st["in_watchlist"])

        _, diary = self.client.request("GET", "/api/diary")
        self.assertEqual(diary["total"], 1)
        self.assertEqual(diary["filtered_spend"]["INR"], 620.0)
        csv_status, csv_body = self.client.request("GET", "/api/diary/export.csv")
        self.assertEqual(csv_status, 200)
        self.assertIn("AMB Cinemas — Hyderabad", csv_body)

    def test_06_unlimited_custom_lists_lifecycle(self) -> None:
        _, movies_resp = self.client.request("GET", "/api/movies", params={"limit": 4})
        m1, m2, m3 = [m["id"] for m in movies_resp["results"][:3]]

        s1, l1 = self.client.request(
            "POST",
            "/api/lists",
            json_body={"name": "Top Telugu Picks", "description": "Ranked", "is_ranked": True, "movie_id": m1},
        )
        self.assertEqual(s1, 201)
        lid = l1["list"]["id"]

        s2, _ = self.client.request(
            "POST",
            "/api/lists",
            json_body={"name": "Weekend Rewatches", "description": "Unranked", "is_ranked": False},
        )
        self.assertEqual(s2, 201)

        self.client.request("POST", f"/api/lists/{lid}/items", json_body={"movie_id": m2})
        self.client.request("POST", f"/api/lists/{lid}/items", json_body={"movie_id": m3})
        self.client.request("PUT", f"/api/lists/{lid}/reorder", json_body={"movie_ids": [m3, m2, m1]})

        _, detail = self.client.request("GET", f"/api/lists/{lid}")
        self.assertEqual([m["id"] for m in detail["list"]["movies"]], [m3, m2, m1])

        _, lists = self.client.request("GET", "/api/lists")
        self.assertEqual(len(lists["lists"]), 2)
        up_status, up = self.client.request("PATCH", f"/api/lists/{lid}", json_body={"name": "All-Time Telugu Picks"})
        self.assertEqual(up_status, 200)
        self.assertEqual(up["list"]["name"], "All-Time Telugu Picks")

        del_status, _ = self.client.request("DELETE", f"/api/lists/{lid}")
        self.assertEqual(del_status, 200)

    def test_07_bookmyshow_and_district_ticket_sync_portals(self) -> None:
        # 1. Inspect initial disconnected portal state
        s0, p0 = self.client.request("GET", "/api/integrations/portals")
        self.assertEqual(s0, 200)
        self.assertEqual(p0["connected_portals"], [])
        self.assertIn("bookmyshow", p0["portals"])
        self.assertIn("district", p0["portals"])
        bms_token = p0["portals"]["bookmyshow"]["sync_token"]
        dist_token = p0["portals"]["district"]["sync_token"]

        # 2. Webhook must reject (403) while portal is disconnected
        s_blocked, _ = self.client.request(
            "POST",
            f"/api/integrations/tickets/webhook/{bms_token}",
            json_body={"text": "Movie: RRR\nVenue: AMB Cinemas\nTotal Paid: Rs. 500"},
        )
        self.assertEqual(s_blocked, 403)

        # 3. Connect both BookMyShow and District for this user
        for pid, city in (("bookmyshow", "Hyderabad"), ("district", "Mumbai")):
            sc, pc = self.client.request(
                "PUT",
                f"/api/integrations/portals/{pid}",
                json_body={
                    "connected": True,
                    "account_email": "ananya@example.com",
                    "default_city": city,
                    "auto_mark_watched": True,
                    "auto_remove_watchlist": True,
                },
            )
            self.assertEqual(sc, 200)
            self.assertTrue(pc["portals"][pid]["connected"])

        _, me = self.client.request("GET", "/api/auth/me")
        self.assertEqual(sorted(me["stats"]["connected_portals"]), ["bookmyshow", "district"])

        # 4. Live webhook auto-sync from BookMyShow -> logs movie, venue & ₹ spend straight into Diary
        bms_receipt = (
            "BookMyShow Booking Confirmed!\n"
            "Booking ID: BMS-LIVE-7788\n"
            "Movie: Kalki 2898 AD (Telugu) (IMAX 3D)\n"
            "Venue: AMB Cinemas: Gachibowli, Hyderabad\n"
            "Date: 07 Dec 2026\n"
            "Show Time: 07:30 PM\n"
            "Seats: J10, J11 (2 Tickets)\n"
            "Total Amount Paid: Rs. 980.00\n"
        )
        sw, rw = self.client.request(
            "POST",
            f"/api/integrations/tickets/webhook/{bms_token}",
            json_body={"subject": "BookMyShow Confirmed", "sender": "tickets@bookmyshow.com", "text": bms_receipt},
        )
        self.assertEqual(sw, 200)
        self.assertTrue(rw["ok"])
        self.assertFalse(rw["duplicate"])
        self.assertEqual(rw["event"]["portal"], "bookmyshow")
        self.assertEqual(rw["event"]["money_spent"], 980.0)
        self.assertIn("AMB Cinemas", rw["event"]["theatre_location"])

        # Duplicate webhook for same Booking ID must be deduplicated cleanly
        sw_dup, rw_dup = self.client.request(
            "POST",
            f"/api/integrations/tickets/webhook/{bms_token}",
            json_body={"text": bms_receipt},
        )
        self.assertEqual(sw_dup, 200)
        self.assertTrue(rw_dup["duplicate"])

        # 5. District instant receipt import via /parse-import
        dist_receipt = (
            "District by Zomato — Ticket Confirmed\n"
            "Order ID: DIST-334455\n"
            "Film: Stree 2 (Hindi)\n"
            "Cinema: PVR ICON: Phoenix Palladium, Mumbai\n"
            "Show Date: 06 Dec 2026 | 09:00 PM\n"
            "Amount Paid: ₹720.00\n"
        )
        sp, rp = self.client.request(
            "POST",
            "/api/integrations/tickets/parse-import",
            json_body={"raw_text": dist_receipt, "portal": "auto"},
        )
        self.assertEqual(sp, 200)
        self.assertFalse(rp["duplicate"])
        self.assertEqual(rp["event"]["portal"], "district")
        self.assertEqual(rp["event"]["money_spent"], 720.0)

        # Verify Diary reflects both synced theatre visits & spend
        _, diary = self.client.request("GET", "/api/diary")
        titles = {e["title"] for e in diary["entries"]}
        self.assertIn("Kalki 2898 AD", titles)
        self.assertIn("Stree 2", titles)

        # 6. Rotate District token -> old token must immediately fail with 404
        sr, rr = self.client.request("POST", "/api/integrations/portals/district/rotate-token")
        self.assertEqual(sr, 200)
        self.assertNotEqual(rr["portals"]["district"]["sync_token"], dist_token)
        self.assertIn("gmail_oauth", rr)
        self.assertIn("callback_url", rr["gmail_oauth"])
        s_old, _ = self.client.request(
            "POST",
            f"/api/integrations/tickets/webhook/{dist_token}",
            json_body={"text": dist_receipt},
        )
        self.assertEqual(s_old, 404)

        # 7. Built-in 1-click Gmail OAuth status exposed in /api/meta & connect endpoint checks server config cleanly
        sm, rm = self.client.request("GET", "/api/meta")
        self.assertEqual(sm, 200)
        self.assertIn("gmail_oauth_configured", rm)
        sc, rc = self.client.request("GET", "/api/integrations/gmail/connect")
        if rm["gmail_oauth_configured"]:
            self.assertEqual(sc, 200)
            self.assertIn("accounts.google.com", rc["auth_url"])
        else:
            self.assertEqual(sc, 400)
            self.assertIn("GOOGLE_CLIENT_ID", rc["detail"])

        # 8. Cinépolis India portal import + 1-click undo/delete event restores spend cleanly
        self.assertIn("cinepolis", rr["portals"])
        cp_receipt = (
            "Cinépolis E-Ticket Confirmed\n"
            "Confirmation Number: CIN-TEST-5544\n"
            "Movie: Amaran (Tamil)\n"
            "Cinema: Cinépolis Lulu Mall, Kochi (Audi 2)\n"
            "Show Date: 08 Dec 2026 | 08:15 PM\n"
            "Grand Total: ₹550.00\n"
        )
        scp, rcp = self.client.request(
            "POST",
            "/api/integrations/tickets/parse-import",
            json_body={"raw_text": cp_receipt, "portal": "auto", "sender": "noreply@cinepolisindia.com"},
        )
        self.assertEqual(scp, 200)
        self.assertEqual(rcp["event"]["portal"], "cinepolis")
        self.assertEqual(rcp["event"]["money_spent"], 550.0)
        cp_eid = rcp["event"]["id"]
        sdel, rdel = self.client.request("DELETE", f"/api/integrations/tickets/events/{cp_eid}")
        self.assertEqual(sdel, 200)
        self.assertTrue(rdel["ok"])
        remaining_eids = [e["id"] for e in rdel["portal_state"]["events"]]
        self.assertNotIn(cp_eid, remaining_eids)

        # Automated Gmail sync must NOT re-import a ticket the user explicitly removed
        from app.ticket_sync import ingest_ticket_booking
        uid = int(self.client.request("GET", "/api/auth/me")[1]["user"]["id"])
        re_gmail = ingest_ticket_booking(
            user_id=uid,
            raw_text=cp_receipt,
            portal_hint="auto",
            sender="noreply@cinepolisindia.com",
            source_channel="gmail_oauth",
            strict_email_mode=True,
        )
        self.assertTrue(re_gmail["duplicate"])
        self.assertTrue(re_gmail.get("dismissed"))

        # Manual re-import works, and deleting via DELETE /api/movies/{movie_id}/log clears Diary + Recently Synced Tickets
        scp2, rcp2 = self.client.request(
            "POST",
            "/api/integrations/tickets/parse-import",
            json_body={"raw_text": cp_receipt, "portal": "auto", "sender": "noreply@cinepolisindia.com"},
        )
        self.assertEqual(scp2, 200)
        self.assertFalse(rcp2["duplicate"])
        cp_mid = int(rcp2["movie_id"])
        sdm, rdm = self.client.request("DELETE", f"/api/movies/{cp_mid}/log")
        self.assertEqual(sdm, 200)
        self.assertTrue(rdm["ok"])
        sp_after, rp_after = self.client.request("GET", "/api/integrations/portals")
        self.assertEqual(sp_after, 200)
        self.assertNotIn(rcp2["event"]["id"], [e["id"] for e in rp_after["events"]])

        # 9. Privacy Policy & Terms pages ready for Google Cloud OAuth Consent Screen
        spriv, priv_html = self.client.request("GET", "/privacy")
        self.assertEqual(spriv, 200)
        self.assertIn("CineWrapped Privacy Policy", priv_html if isinstance(priv_html, str) else priv_html.decode("utf-8", errors="ignore"))

    def test_08_year_wise_stats_and_diary_spend_filter(self) -> None:
        # User already has 2025 (RRR ₹620) and 2026 (Kalki ₹980 + Stree 2 ₹720 = ₹1700) visits logged in prior tests
        s2026, r2026 = self.client.request("GET", "/api/stats/summary", params={"year": 2026})
        self.assertEqual(s2026, 200)
        st26 = r2026["stats"]
        self.assertEqual(st26["selected_year"], 2026)
        self.assertIn(2026, st26["available_years"])
        self.assertIn(2025, st26["available_years"])
        self.assertEqual(st26["total_spent"], 1700.0)
        self.assertEqual(st26["watched_count"], 2)

        s2025, r2025 = self.client.request("GET", "/api/stats/summary", params={"year": 2025})
        self.assertEqual(s2025, 200)
        st25 = r2025["stats"]
        self.assertEqual(st25["selected_year"], 2025)
        self.assertEqual(st25["total_spent"], 620.0)
        self.assertEqual(st25["watched_count"], 1)

        s_all, r_all = self.client.request("GET", "/api/stats/summary")
        self.assertEqual(s_all, 200)
        self.assertIsNone(r_all["stats"]["selected_year"])
        self.assertEqual(r_all["stats"]["total_spent"], 2320.0)

        # Diary filtered by 2024 must NOT leak Kalki (2024 release watched in 2026) into 2024 spend!
        sd24, d24 = self.client.request("GET", "/api/diary", params={"year": 2024})
        self.assertEqual(sd24, 200)
        self.assertEqual(d24["total"], 0)
        self.assertEqual(d24["filtered_spend"], {})

        sd26, d26 = self.client.request("GET", "/api/diary", params={"year": 2026})
        self.assertEqual(sd26, 200)
        self.assertEqual(d26["total"], 2)
        self.assertEqual(d26["filtered_spend"]["INR"], 1700.0)
        self.assertEqual(d26["stats"]["total_spent"], 1700.0)

    def test_09_inactivity_session_expiry_ping_and_logout_message(self) -> None:
        from app.auth import create_access_token
        from app.config import AUTH_COOKIE_NAME

        # Authenticated session exposes 1800s (30 min) timeout and /ping refreshes cleanly
        sm, me = self.client.request("GET", "/api/auth/me")
        self.assertEqual(sm, 200)
        self.assertEqual(me["session_idle_timeout_seconds"], 1800)
        self.assertFalse(me["session_expired"])

        sp, pr = self.client.request("POST", "/api/auth/ping")
        self.assertEqual(sp, 200)
        self.assertTrue(pr["ok"])

        # Expired sliding token returns session_expired=True on /me and 401 with message + header on protected endpoint
        expired_tok = create_access_token(me["user"]["id"], me["user"]["username"], ttl_seconds=-5)
        req_me = urllib.request.Request(
            f"{self.client.base_url}/api/auth/me",
            headers={"Cookie": f"{AUTH_COOKIE_NAME}={expired_tok}"},
            method="GET",
        )
        with urllib.request.urlopen(req_me, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("X-Session-Expired"), "idle")
            d_exp_me = json.loads(resp.read().decode("utf-8"))
        self.assertIsNone(d_exp_me["user"])
        self.assertTrue(d_exp_me["session_expired"])

        req_stats = urllib.request.Request(
            f"{self.client.base_url}/api/stats/summary",
            headers={"Cookie": f"{AUTH_COOKIE_NAME}={expired_tok}"},
            method="GET",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req_stats, timeout=10)
        self.assertEqual(ctx.exception.code, 401)
        self.assertEqual(ctx.exception.headers.get("X-Session-Expired"), "idle")
        d_exp_api = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertIn("Logged out of cinema!", d_exp_api["detail"])

        # Manual logout returns clear confirmation text
        sl, lr = self.client.request("POST", "/api/auth/logout")
        self.assertEqual(sl, 200)
        self.assertEqual(lr["message"], "Logged out of cinema!")

    def test_10_rewatch_counter_per_visit_price_venue_and_cross_year_spend(self) -> None:
        # Fresh registered user for clean deterministic rewatch & Wrapped verification
        sr, _ = self.client.request(
            "POST",
            "/api/auth/register",
            json_body={
                "name": "Wrapped Tester",
                "username": "wrapped_tester",
                "email": "wrapped_tester@cinewrapped.app",
                "password": "password123",
                "preferred_currency": "INR",
            },
        )
        self.assertEqual(sr, 201)

        _, ml = self.client.request("GET", "/api/movies", params={"per_page": 5})
        movies = ml["results"]
        self.assertGreaterEqual(len(movies), 3)
        m1, m2, m3 = movies[0]["id"], movies[1]["id"], movies[2]["id"]

        # Log initial watch of m1 in 2025 (₹400)
        s1, r1 = self.client.request(
            "PUT",
            f"/api/movies/{m1}/log",
            json_body={
                "watched": True,
                "liked": True,
                "rating": 5.0,
                "money_spent": 400,
                "currency": "INR",
                "ticket_count": 1,
                "theatre_location": "Sathyam Cinemas — Chennai",
                "screen_format": "2D",
                "booking_platform": "bookmyshow",
                "watched_date": "2025-11-10",
                "notes": "First watch",
            },
        )
        self.assertEqual(s1, 200)
        self.assertEqual(r1["movie"]["user_state"]["watch_count"], 1)
        self.assertEqual(r1["movie"]["user_state"]["rewatch_count"], 0)

        # Add 2 rewatches of m1 in 2026 at different venues & prices!
        srw1, rw1 = self.client.request(
            "POST",
            f"/api/movies/{m1}/rewatch",
            json_body={
                "watched_date": "2026-02-14",
                "money_spent": 650,
                "currency": "INR",
                "ticket_count": 2,
                "theatre_location": "AMB Cinemas — Hyderabad",
                "screen_format": "IMAX 2D",
                "booking_platform": "district",
                "notes": "Valentine rewatch",
            },
        )
        self.assertEqual(srw1, 201)
        self.assertEqual(rw1["watch_count"], 2)
        self.assertEqual(rw1["rewatch_count"], 1)

        srw2, rw2 = self.client.request(
            "POST",
            f"/api/movies/{m1}/rewatch",
            json_body={
                "watched_date": "2026-02-15",
                "money_spent": 500,
                "currency": "INR",
                "ticket_count": 1,
                "theatre_location": "AMB Cinemas — Hyderabad",
                "screen_format": "Dolby Atmos",
                "booking_platform": "bookmyshow",
                "notes": "Next-day solo rewatch",
            },
        )
        self.assertEqual(srw2, 201)
        self.assertEqual(rw2["watch_count"], 3)
        self.assertEqual(rw2["rewatch_count"], 2)
        self.assertEqual(rw2["movie"]["user_state"]["money_spent"], 1550.0)

        # Edit visit #3 price from 500 -> 550
        vid3 = rw2["visit"]["id"]
        sup, rup = self.client.request(
            "PUT",
            f"/api/movies/{m1}/visits/{vid3}",
            json_body={
                "watched_date": "2026-02-15",
                "money_spent": 550,
                "currency": "INR",
                "ticket_count": 1,
                "theatre_location": "AMB Cinemas — Hyderabad",
                "screen_format": "Dolby Atmos",
                "booking_platform": "bookmyshow",
                "notes": "Updated snack combo",
            },
        )
        self.assertEqual(sup, 200)
        self.assertEqual(rup["movie"]["user_state"]["money_spent"], 1600.0)

        # Log m2 (Jan 2026, first film of 2026) and m3 (Dec 2026, last film of 2026)
        self.client.request(
            "PUT",
            f"/api/movies/{m2}/log",
            json_body={
                "watched": True,
                "liked": False,
                "rating": 3.5,
                "money_spent": 300,
                "currency": "INR",
                "ticket_count": 1,
                "theatre_location": "AMB Cinemas — Hyderabad",
                "screen_format": "2D",
                "booking_platform": "cinema_direct",
                "watched_date": "2026-01-05",
            },
        )
        self.client.request(
            "PUT",
            f"/api/movies/{m3}/log",
            json_body={
                "watched": True,
                "liked": True,
                "rating": 4.5,
                "money_spent": 450,
                "currency": "INR",
                "ticket_count": 2,
                "theatre_location": "PVR ICON — Mumbai",
                "screen_format": "Laser 2D",
                "booking_platform": "manual",
                "watched_date": "2026-12-05",
            },
        )

        # Cross-year strict separation: 2025 only has ₹400, 2026 has ₹650+550+300+450 = ₹1950!
        _, st25 = self.client.request("GET", "/api/stats/summary", params={"year": 2025})
        self.assertEqual(st25["stats"]["total_spent"], 400.0)
        self.assertEqual(st25["stats"]["visits_count"], 1)

        _, st26 = self.client.request("GET", "/api/stats/summary", params={"year": 2026})
        self.assertEqual(st26["stats"]["total_spent"], 1950.0)
        self.assertEqual(st26["stats"]["watched_count"], 3)
        self.assertEqual(st26["stats"]["visits_count"], 4)
        self.assertEqual(st26["stats"]["rewatch_count"], 2)
        # Dynamic ±5 year window around current year
        cur_yr = st26["stats"]["current_year"]
        for expected_y in (cur_yr - 5, cur_yr, cur_yr + 5):
            self.assertIn(expected_y, st26["stats"]["available_years"])

        # Diary for 2026 shows all 4 individual screenings (including both rewatches of m1)
        _, d26 = self.client.request("GET", "/api/diary", params={"year": 2026})
        self.assertEqual(d26["total"], 4)
        self.assertEqual(d26["filtered_spend"]["INR"], 1950.0)

        # Delete extra screening & confirm decrement, then re-add for test_11
        sd, rd = self.client.request("DELETE", f"/api/movies/{m1}/visits/{vid3}")
        self.assertEqual(sd, 200)
        self.assertEqual(rd["watch_count"], 2)
        self.assertEqual(rd["rewatch_count"], 1)
        self.client.request(
            "POST",
            f"/api/movies/{m1}/rewatch",
            json_body={
                "watched_date": "2026-02-15",
                "money_spent": 550,
                "currency": "INR",
                "ticket_count": 1,
                "theatre_location": "AMB Cinemas — Hyderabad",
                "screen_format": "Dolby Atmos",
                "booking_platform": "bookmyshow",
            },
        )

    def test_11_annual_cinema_wrapped_gate_preview_and_dynamic_metrics(self) -> None:
        from datetime import date as real_date
        from unittest.mock import patch
        import app.main as main_mod

        today = real_date.today()
        cur_yr = today.year

        # Verify /api/meta exposes full curated theatre directory for Bengaluru, Hyderabad, Chennai, Vijayawada
        sm, meta_data = self.client.request("GET", "/api/meta")
        self.assertEqual(sm, 200)
        theatres_joined = "\n".join(meta_data["theatres"]).lower()
        for city in ("bengaluru", "hyderabad", "chennai", "vijayawada"):
            self.assertIn(city, theatres_joined)
        self.assertGreaterEqual(len(meta_data["theatres"]), 180)

        # Active season (Dec 10–31): test directly with Dec 15 date so test is deterministic year-round
        class _Dec15Date(real_date):
            @classmethod
            def today(cls):
                return real_date(cur_yr, 12, 15)

        with patch.object(main_mod, "date", _Dec15Date):
            ss, status_data = self.client.request("GET", "/api/wrapped/status")
            self.assertEqual(ss, 200)
            self.assertEqual(status_data["current_year"], cur_yr)
            self.assertTrue(status_data["is_season_active"])
            self.assertTrue(status_data["is_visible"])
            self.assertGreaterEqual(len(status_data["years"]), 11)

            sc, cur_resp = self.client.request("GET", f"/api/wrapped/{cur_yr}")
            self.assertEqual(sc, 200)
            self.assertTrue(cur_resp["availability"]["is_unlocked"])
            self.assertTrue(cur_resp["availability"]["is_visible"])
            w = cur_resp["wrapped"]
            self.assertIsNotNone(w)
            self.assertEqual(w["unique_movies"], 3)
            self.assertEqual(w["cinema_visits"], 4)
            self.assertEqual(w["tickets_booked"], 6)
            self.assertEqual(w["rewatch_count"], 2)
            self.assertEqual(w["total_spend"], 1950.0)
            self.assertEqual(w["first_movie"]["watched_date"], "2026-01-05")
            self.assertEqual(w["last_movie"]["watched_date"], "2026-12-05")
            self.assertEqual(w["most_watched"]["watch_count"], 2)
            self.assertEqual(w["top_rated"]["rating"], 5.0)
            self.assertEqual(w["top_cinema"]["name"], "AMB Cinemas")
            self.assertEqual(w["top_cinema"]["visits"], 3)
            self.assertEqual(w["longest_streak_days"], 2)
            self.assertGreaterEqual(len(w["top_languages"]), 1)
            self.assertGreaterEqual(len(w["booking_platforms"]), 3)
            self.assertTrue(w["personality"]["title"])

            # Past year (2025) is unlocked during Dec 10–31
            spast, past_resp = self.client.request("GET", f"/api/wrapped/{cur_yr - 1}")
            self.assertEqual(spast, 200)
            self.assertTrue(past_resp["availability"]["is_unlocked"])
            self.assertEqual(past_resp["wrapped"]["total_spend"], 400.0)

            # Future year remains locked even during Dec 10–31
            sfut, fut_resp = self.client.request("GET", f"/api/wrapped/{cur_yr + 1}")
            self.assertEqual(sfut, 200)
            self.assertEqual(fut_resp["availability"]["status"], "future")
            self.assertIsNone(fut_resp["wrapped"])

        # Off-season (Jan 1 and June 15): strictly HIDDEN & locked with NO bypass even if ?preview=true!
        for off_dt in (real_date(cur_yr + 1, 1, 1), real_date(cur_yr, 6, 15), real_date(cur_yr, 12, 9)):
            class _OffDate(real_date):
                @classmethod
                def today(cls, _d=off_dt):
                    return _d

            with patch.object(main_mod, "date", _OffDate):
                s_off_st, off_st = self.client.request("GET", "/api/wrapped/status")
                self.assertEqual(s_off_st, 200)
                self.assertFalse(off_st["is_season_active"])
                self.assertFalse(off_st["is_visible"])

                s_off, off_resp = self.client.request("GET", f"/api/wrapped/{cur_yr}", params={"preview": "true"})
                self.assertEqual(s_off, 200)
                self.assertFalse(off_resp["availability"]["is_visible"])
                self.assertFalse(off_resp["availability"]["is_unlocked"])
                self.assertIsNone(off_resp["wrapped"])


if __name__ == "__main__":
    unittest.main()
