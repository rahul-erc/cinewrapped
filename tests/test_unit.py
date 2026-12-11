"""High-level Unit Test Suite for CineLedger core modules.

Tests isolated units (auth crypto, JWT signing/expiry, SQLite schema/constraints,
CSV importer/exporter, TMDB normalizer, and Pydantic validation) without network calls.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

from app import auth, database, import_service, tmdb_service
from app.main import MovieLogRequest, RegisterRequest


class AuthUnitTests(unittest.TestCase):
    def test_scrypt_password_hash_and_verify(self) -> None:
        h1 = auth.hash_password("CinemaPass#2026")
        h2 = auth.hash_password("CinemaPass#2026")
        # Unique random salts produce different hashes for same password
        self.assertNotEqual(h1, h2)
        self.assertTrue(h1.startswith("scrypt$"))
        self.assertTrue(auth.verify_password("CinemaPass#2026", h1))
        self.assertTrue(auth.verify_password("CinemaPass#2026", h2))
        self.assertFalse(auth.verify_password("WrongPass", h1))
        self.assertFalse(auth.verify_password("CinemaPass#2026", "invalid-hash-format"))

    def test_jwt_create_decode_tamper_and_expiry(self) -> None:
        token = auth.create_access_token(user_id=42, username="filmcritic")
        payload = auth.decode_access_token(token)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["sub"], "42")
        self.assertEqual(payload["username"], "filmcritic")

        # Tampered payload must fail signature verification
        header, body, sig = token.split(".")
        fake_body = base64.urlsafe_b64encode(
            json.dumps({"sub": "1", "username": "admin", "exp": int(time.time()) + 3600}).encode()
        ).rstrip(b"=").decode()
        self.assertIsNone(auth.decode_access_token(f"{header}.{fake_body}.{sig}"))

        # Malformed token rejected
        self.assertIsNone(auth.decode_access_token("not.a.valid.jwt.token"))

        # Expired token rejected
        with mock.patch.object(auth, "JWT_TTL_SECONDS", -10):
            expired_token = auth.create_access_token(user_id=42, username="filmcritic")
        self.assertIsNone(auth.decode_access_token(expired_token))


class DatabaseConstraintUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "unit.db"
        database.init_db(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_schema_tables_and_foreign_key_cascade(self) -> None:
        with database.db_session(self.db_path) as conn:
            tables = {
                r["name"]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            for expected in ("users", "movies", "user_movie_logs", "watchlist", "lists", "list_items"):
                self.assertIn(expected, tables)

            u_id = conn.execute(
                "INSERT INTO users (name, username, email, password_hash) VALUES ('A','a','a@b.com','h')"
            ).lastrowid
            m_id = conn.execute(
                "INSERT INTO movies (title, language, country) VALUES ('Test Film', 'te', 'IN')"
            ).lastrowid
            conn.execute("INSERT INTO watchlist (user_id, movie_id) VALUES (?, ?)", (u_id, m_id))
            l_id = conn.execute("INSERT INTO lists (user_id, name) VALUES (?, 'Favs')", (u_id,)).lastrowid
            conn.execute("INSERT INTO list_items (list_id, movie_id, position) VALUES (?, ?, 1)", (l_id, m_id))

            # Deleting user must cascade delete watchlist, lists, and list_items
            conn.execute("DELETE FROM users WHERE id = ?", (u_id,))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM lists").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM list_items").fetchone()[0], 0)

    def test_rating_and_spend_check_constraints(self) -> None:
        with database.db_session(self.db_path) as conn:
            u_id = conn.execute(
                "INSERT INTO users (name, username, email, password_hash) VALUES ('B','b','b@b.com','h')"
            ).lastrowid
            m_id = conn.execute(
                "INSERT INTO movies (title, language, country) VALUES ('Test Film 2', 'hi', 'IN')"
            ).lastrowid
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO user_movie_logs (user_id, movie_id, rating) VALUES (?, ?, 6.0)",
                    (u_id, m_id),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO user_movie_logs (user_id, movie_id, money_spent) VALUES (?, ?, -50)",
                    (u_id, m_id),
                )


class ValidationAndNormalizerUnitTests(unittest.TestCase):
    def test_register_validation_rules(self) -> None:
        valid = RegisterRequest(name="Ravi", username="Ravi_99", email="Ravi@Example.com", password="password123")
        self.assertEqual(valid.username, "ravi_99")
        self.assertEqual(valid.email, "ravi@example.com")

        with self.assertRaises(ValidationError):
            RegisterRequest(name="Ravi", username="bad user!", email="r@e.com", password="password123")
        with self.assertRaises(ValidationError):
            RegisterRequest(name="Ravi", username="ravi99", email="not-an-email", password="password123")
        with self.assertRaises(ValidationError):
            RegisterRequest(name="Ravi", username="ravi99", email="r@e.com", password="123")

    def test_movie_log_half_star_snapping_and_bounds(self) -> None:
        m = MovieLogRequest(watched=True, liked=True, rating=4.4, money_spent=350, theatre_location="PVR IMAX")
        self.assertEqual(m.rating, 4.5)
        with self.assertRaises(ValidationError):
            MovieLogRequest(rating=5.5)
        with self.assertRaises(ValidationError):
            MovieLogRequest(money_spent=-10)

    def test_tmdb_movie_normalizer(self) -> None:
        sample = {
            "id": 999001,
            "title": "Sample Telugu Film",
            "original_title": "శాంపిల్",
            "release_date": "2025-05-15",
            "original_language": "te",
            "genre_ids": [28, 18],
            "poster_path": "/abc123.jpg",
            "vote_average": 8.432,
            "credits": {
                "crew": [{"job": "Director", "name": "S. S. Rajamouli"}],
                "cast": [{"name": "Prabhas"}, {"name": "Nani"}],
            },
        }
        norm = tmdb_service.normalize_tmdb_movie(sample, release_status="new_release")
        self.assertEqual(norm["country"], "IN")
        self.assertEqual(norm["industry"], "Tollywood")
        self.assertEqual(norm["language_name"], "Telugu")
        self.assertEqual(norm["release_year"], 2025)
        self.assertEqual(norm["director"], "S. S. Rajamouli")
        self.assertIn("Prabhas", norm["cast_members"])
        self.assertEqual(norm["poster_url"], "https://image.tmdb.org/t/p/w500/abc123.jpg")


class CSVImportExportUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "csv_unit.db"
        database.init_db(self.db_path)
        self._patch = mock.patch.object(import_service, "db_session", lambda: database.db_session(self.db_path))
        self._patch.start()
        with database.db_session(self.db_path) as conn:
            self.user_id = conn.execute(
                "INSERT INTO users (name, username, email, password_hash) VALUES ('U','u','u@u.com','h')"
            ).lastrowid

    def tearDown(self) -> None:
        self._patch.stop()
        self._tmp.cleanup()

    def test_imdb_10_scale_rating_normalization_and_roundtrip_export(self) -> None:
        imdb_csv = (
            "Const,Your Rating,Date Rated,Title,Year,Genres,Directors\n"
            "tt8178634,9,2024-05-10,RRR,2022,\"Action, Drama\",S. S. Rajamouli\n"
        )
        summary = import_service.import_csv_records(self.user_id, imdb_csv, target="watched")
        self.assertEqual(summary["detected_format"], "imdb")
        self.assertEqual(summary["logs_saved"], 1)

        exported = import_service.export_user_diary_csv(self.user_id)
        self.assertIn("RRR", exported)
        self.assertIn("4.5", exported)  # 9/10 normalized cleanly to 4.5/5.0

    def test_letterboxd_watchlist_csv_and_empty_error(self) -> None:
        lb_csv = "Date,Name,Year\n2025-01-02,Manjummel Boys,2024\n2025-01-03,Aavesham,2024\n"
        summary = import_service.import_csv_records(self.user_id, lb_csv, target="watchlist")
        self.assertEqual(summary["detected_format"], "letterboxd")
        self.assertEqual(summary["watchlist_added"], 2)

        with self.assertRaises(ValueError):
            import_service.import_csv_records(self.user_id, "   ")


from app import poster_service
from app.main import ChangePasswordRequest


class CineLedgerV4UnitTests(unittest.TestCase):
    def test_change_password_validation(self) -> None:
        req = ChangePasswordRequest(current_password="oldpass", new_password="newpassword123")
        self.assertEqual(req.new_password, "newpassword123")
        with self.assertRaises(ValidationError):
            ChangePasswordRequest(current_password="oldpass", new_password="short")

    def test_poster_proxy_allowlist_and_non_film_filter(self) -> None:
        self.assertTrue(poster_service.is_allowed_poster_url("https://upload.wikimedia.org/wikipedia/en/a/ab/Test.jpg"))
        self.assertTrue(poster_service.is_allowed_poster_url("https://image.tmdb.org/t/p/w500/xyz.jpg"))
        self.assertTrue(poster_service.is_allowed_poster_url("https://is1-ssl.mzstatic.com/image/thumb/a.jpg"))
        # SSRF / arbitrary host must be rejected
        self.assertFalse(poster_service.is_allowed_poster_url("http://127.0.0.1:8000/secret"))
        self.assertFalse(poster_service.is_allowed_poster_url("https://evil.example.com/poster.jpg"))
        self.assertFalse(poster_service.is_allowed_poster_url("file:///etc/passwd"))

    def test_users_table_includes_avatar_url_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "v4_schema.db"
            database.init_db(db_path)
            with database.db_session(db_path) as conn:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
                self.assertIn("avatar_url", cols)

    def test_dynamic_release_status_classification(self) -> None:
        from datetime import date
        from app.release_sync import compute_release_status

        ref = date(2026, 12, 7)
        self.assertEqual(compute_release_status("2026-12-18", ref), "upcoming")
        self.assertEqual(compute_release_status("2027-01-01", ref), "upcoming")
        self.assertEqual(compute_release_status("2026-12-07", ref), "new_release")
        self.assertEqual(compute_release_status("2026-11-05", ref), "new_release")
        self.assertEqual(compute_release_status("2025-10-02", ref), "released")
        self.assertEqual(compute_release_status("2026-01-09", ref), "released")

    def test_parse_bookmyshow_and_district_receipts(self) -> None:
        from app.ticket_sync import SAMPLE_BOOKING_RECEIPTS, parse_ticket_confirmation

        bms = parse_ticket_confirmation(
            SAMPLE_BOOKING_RECEIPTS["bookmyshow"]["text"],
            subject=SAMPLE_BOOKING_RECEIPTS["bookmyshow"]["subject"],
            sender=SAMPLE_BOOKING_RECEIPTS["bookmyshow"]["sender"],
        )
        self.assertEqual(bms["portal"], "bookmyshow")
        self.assertEqual(bms["movie_title"], "Ramayana")
        self.assertEqual(bms["booking_id"], "BMSW849201")
        self.assertEqual(bms["show_date"], "2026-12-07")
        self.assertEqual(bms["money_spent"], 1180.40)
        self.assertIn("AMB Cinemas", bms["theatre_location"])

        dist = parse_ticket_confirmation(
            SAMPLE_BOOKING_RECEIPTS["district"]["text"],
            subject=SAMPLE_BOOKING_RECEIPTS["district"]["subject"],
            sender=SAMPLE_BOOKING_RECEIPTS["district"]["sender"],
        )
        self.assertEqual(dist["portal"], "district")
        self.assertEqual(dist["movie_title"], "Kalki 2898 AD")
        self.assertEqual(dist["booking_id"], "DIST-9045218")
        self.assertEqual(dist["show_date"], "2026-12-05")
        self.assertEqual(dist["money_spent"], 960.0)
        self.assertIn("Phoenix Palladium", dist["theatre_location"])

    def test_ticket_parse_eml_and_invalid_rejected(self) -> None:
        from app.ticket_sync import extract_eml_payload, parse_ticket_confirmation

        eml_bytes = (
            b"From: orders@district.in\r\n"
            b"Subject: Booking Confirmed on District by Zomato - RRR\r\n"
            b"Content-Type: text/html; charset=utf-8\r\n\r\n"
            b"<html><body><div>Order ID: DIST-551122</div>"
            b"<div>Movie: RRR (Telugu) (IMAX 2D)</div>"
            b"<div>Cinema: Prasads Multiplex PCX, Hyderabad</div>"
            b"<div>Date: 06 Dec 2026</div>"
            b"<div>Total Paid: \xe2\x82\xb9680</div></body></html>"
        )
        extracted = extract_eml_payload(eml_bytes)
        parsed = parse_ticket_confirmation(
            extracted["text"], subject=extracted["subject"], sender=extracted["sender"]
        )
        self.assertEqual(parsed["portal"], "district")
        self.assertEqual(parsed["movie_title"], "RRR")
        self.assertEqual(parsed["booking_id"], "DIST-551122")
        self.assertEqual(parsed["money_spent"], 680.0)

        with self.assertRaises(ValueError):
            parse_ticket_confirmation("hello random text without movie details")

    def test_expired_token_detection_and_sliding_ttl(self) -> None:
        from app import auth, config

        self.assertEqual(config.SESSION_IDLE_TIMEOUT_SECONDS, 1800)
        expired_tok = auth.create_access_token(42, "cinebuff", ttl_seconds=-10)
        self.assertIsNone(auth.decode_access_token(expired_tok))
        self.assertTrue(auth.is_valid_but_expired_token(expired_tok))

        # Tampered token must NOT register as validly expired
        tampered = expired_tok[:-4] + "XXXX"
        self.assertFalse(auth.is_valid_but_expired_token(tampered))

        fresh_tok = auth.create_access_token(42, "cinebuff", ttl_seconds=1800)
        self.assertIsNotNone(auth.decode_access_token(fresh_tok))
        self.assertFalse(auth.is_valid_but_expired_token(fresh_tok))

    def test_wrapped_december_release_gate(self) -> None:
        from datetime import date
        from app.config import POPULAR_THEATRES
        from app.wrapped import compute_wrapped_availability, is_wrapped_season_active

        # Jan 1, Jul 15, Dec 5, Dec 9 -> strictly HIDDEN & locked (outside Dec 10 – Dec 31)
        for off_day in (date(2026, 1, 1), date(2026, 7, 15), date(2026, 12, 5), date(2026, 12, 9)):
            self.assertFalse(is_wrapped_season_active(off_day))
            st = compute_wrapped_availability(2026, today=off_day)
            self.assertEqual(st["status"], "hidden")
            self.assertFalse(st["is_season_active"])
            self.assertFalse(st["is_visible"])
            self.assertFalse(st["is_unlocked"])

        d9 = compute_wrapped_availability(2026, today=date(2026, 12, 9))
        self.assertEqual(d9["days_until_unlock"], 1)

        # Dec 10 through Dec 31 -> LIVE, VISIBLE & UNLOCKED!
        for live_day in (date(2026, 12, 10), date(2026, 12, 20), date(2026, 12, 31)):
            self.assertTrue(is_wrapped_season_active(live_day))
            st = compute_wrapped_availability(2026, today=live_day)
            self.assertEqual(st["status"], "unlocked")
            self.assertTrue(st["is_season_active"])
            self.assertTrue(st["is_visible"])
            self.assertTrue(st["is_unlocked"])
            self.assertTrue(st["auto_triggered"])
            self.assertEqual(st["days_until_unlock"], 0)

        # Past year unlocked during Dec 10–31, auto-hidden again on Jan 1!
        past_in_season = compute_wrapped_availability(2025, today=date(2026, 12, 15))
        self.assertEqual(past_in_season["status"], "unlocked")
        self.assertTrue(past_in_season["is_unlocked"])
        self.assertTrue(past_in_season["is_visible"])

        jan1_next = compute_wrapped_availability(2026, today=date(2027, 1, 1))
        self.assertEqual(jan1_next["status"], "hidden")
        self.assertFalse(jan1_next["is_season_active"])
        self.assertFalse(jan1_next["is_visible"])
        self.assertFalse(jan1_next["is_unlocked"])

        future = compute_wrapped_availability(2027, today=date(2026, 12, 15))
        self.assertEqual(future["status"], "future")
        self.assertFalse(future["is_unlocked"])

        # Curated Indian theatre directory coverage (Bengaluru, Hyderabad, Chennai, Vijayawada)
        self.assertGreaterEqual(len(POPULAR_THEATRES), 180)
        joined = "\n".join(POPULAR_THEATRES).lower()
        for city_check in ("bengaluru", "hyderabad", "chennai", "vijayawada"):
            city_count = sum(1 for t in POPULAR_THEATRES if city_check in t.lower())
            self.assertGreaterEqual(city_count, 25, f"Expected >= 25 theatres for {city_check}, got {city_count}")
        self.assertIn("capital cinemas, trendset mall", joined)
        self.assertIn("amb cinemas", joined)
        self.assertIn("sathyam cinemas", joined)
        self.assertIn("orion mall", joined)

    def test_wrapped_venue_parser_streak_and_personality(self) -> None:
        from app.wrapped import (
            compute_longest_streak,
            infer_screen_format,
            parse_venue_parts,
            pick_cinema_personality,
        )

        vp = parse_venue_parts("AMB Cinemas: Gachibowli, Hyderabad (Screen 1 - Laser)")
        self.assertEqual(vp["chain"], "AMB Cinemas")
        self.assertEqual(vp["city"], "Hyderabad")

        vp2 = parse_venue_parts("Cinépolis BSR Mall — Chennai")
        self.assertEqual(vp2["chain"], "Cinépolis")
        self.assertEqual(vp2["city"], "Chennai")

        self.assertEqual(infer_screen_format("Ramayana IMAX 3D Laser"), "IMAX 3D")
        self.assertEqual(infer_screen_format("Prasads PCX Dolby"), "Dolby Atmos")
        self.assertEqual(infer_screen_format("Standard Screen 2"), "2D")

        streak = compute_longest_streak(
            ["2026-08-22", "2026-08-23", "2026-08-24", "2026-08-24", "2026-09-01", "2026-09-02"]
        )
        self.assertEqual(streak, 3)

        persona = pick_cinema_personality(
            year=2026,
            unique_movies=8,
            cinema_visits=12,
            rewatch_count=4,
            language_count=3,
            top_lang_pct=50,
            avg_rating=4.5,
            rated_count=8,
            top_format="2D",
            top_cinema_visits=5,
            total_spend=4500.0,
        )
        self.assertEqual(persona["title"], "THE REWATCH CHAMPION")
        self.assertIn("4 repeat", persona["description"])

    def test_sqlite_to_postgres_translator_and_dual_row(self) -> None:
        from app.database import DualRow, translate_sqlite_to_postgres

        # 1. DualRow supports both column name and positional int indexing + dict conversion
        row = DualRow([("count", 42), ("title", "RRR")])
        self.assertEqual(row[0], 42)
        self.assertEqual(row["title"], "RRR")
        self.assertEqual(dict(row)["count"], 42)

        # 2. Placeholders, literal '?' preservation, literal '%' escaping when params present
        sql, ret = translate_sqlite_to_postgres(
            "UPDATE movies SET notes = 'why?', poster_url = CASE WHEN poster_url LIKE '/assets/%' THEN '' ELSE poster_url END, popularity = MAX(popularity, ?) WHERE id = ?",
            has_params=True,
        )
        self.assertFalse(ret)
        self.assertIn("'why?'", sql)
        self.assertIn("ILIKE '/assets/%%'", sql)
        self.assertIn("GREATEST(popularity, %s)", sql)
        self.assertIn("WHERE id = %s", sql)

        # 3. Single-arg aggregate MAX(position) stays MAX, 2-arg MAX becomes GREATEST
        agg_sql, _ = translate_sqlite_to_postgres("SELECT COALESCE(MAX(position), 0) FROM list_items WHERE list_id = ?", has_params=True)
        self.assertIn("MAX(position)", agg_sql)
        self.assertNotIn("GREATEST", agg_sql)

        upsert_sql, upsert_ret = translate_sqlite_to_postgres(
            "INSERT INTO user_movie_logs (user_id, movie_id, watched) VALUES (?, ?, ?) ON CONFLICT(user_id, movie_id) DO UPDATE SET watched = MAX(user_movie_logs.watched, excluded.watched), updated_at = CURRENT_TIMESTAMP",
            has_params=True,
        )
        self.assertTrue(upsert_ret)
        self.assertIn("GREATEST(user_movie_logs.watched, excluded.watched)", upsert_sql)
        self.assertIn("to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC'", upsert_sql)
        self.assertTrue(upsert_sql.endswith("RETURNING id"))

        # 4. INSERT OR IGNORE -> ON CONFLICT DO NOTHING + RETURNING id
        ign_sql, ign_ret = translate_sqlite_to_postgres(
            "INSERT OR IGNORE INTO watchlist (user_id, movie_id) VALUES (?, ?)",
            has_params=True,
        )
        self.assertTrue(ign_ret)
        self.assertNotIn("OR IGNORE", ign_sql)
        self.assertIn("ON CONFLICT DO NOTHING RETURNING id", ign_sql)

        # 5. COLLATE NOCASE in CASE WHEN and alias.col ORDER BY
        order_sql, _ = translate_sqlite_to_postgres(
            "SELECT * FROM movies ORDER BY CASE WHEN TRIM(COALESCE(cast_members, '')) = '' THEN 'zzzz' ELSE cast_members END COLLATE NOCASE ASC, m.title COLLATE NOCASE DESC",
            has_params=False,
        )
        self.assertNotIn("COLLATE NOCASE", order_sql)
        self.assertIn(
            'LOWER(CASE WHEN TRIM(COALESCE(cast_members, \'\')) = \'\' THEN \'zzzz\' ELSE cast_members END) COLLATE "C" ASC',
            order_sql,
        )
        self.assertIn('LOWER(m.title) COLLATE "C" DESC', order_sql)

    def test_aws_s3_sigv4_and_db_avatar_storage_fallback(self) -> None:
        from datetime import datetime, timezone
        from pathlib import Path
        import tempfile

        from app.database import db_session, init_db
        from app.storage import build_s3_sigv4_request, delete_user_avatar, load_user_avatar, save_user_avatar

        # 1. Verify AWS Signature Version 4 request signing (virtual-hosted & custom endpoint path-style)
        dt = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)
        url, headers = build_s3_sigv4_request(
            "PUT",
            "cinewrapped/avatars/user_7.jpg",
            b"\xff\xd8\xff\xe0test-jpeg",
            content_type="image/jpeg",
            config={
                "bucket": "cinewrapped-media",
                "region": "ap-south-1",
                "access_key": "AKIAEXAMPLE123456",
                "secret_key": "super-secret-key-example",
                "session_token": "",
                "endpoint_url": "",
                "prefix": "cinewrapped/",
            },
            now_utc=dt,
        )
        self.assertEqual(url, "https://cinewrapped-media.s3.ap-south-1.amazonaws.com/cinewrapped/avatars/user_7.jpg")
        self.assertTrue(headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE123456/20261210/ap-south-1/s3/aws4_request, "))
        self.assertIn("SignedHeaders=host;x-amz-content-sha256;x-amz-date", headers["Authorization"])
        self.assertEqual(headers["x-amz-date"], "20261210T120000Z")
        self.assertEqual(headers["Content-Type"], "image/jpeg")

        # Path-style custom endpoint (e.g., Cloudflare R2 / MinIO)
        url2, headers2 = build_s3_sigv4_request(
            "GET",
            "avatars/user_7.jpg",
            config={
                "bucket": "my.dotted.bucket",
                "region": "auto",
                "access_key": "AKIAEXAMPLE123456",
                "secret_key": "super-secret-key-example",
                "session_token": "",
                "endpoint_url": "https://r2.example.com",
                "prefix": "",
            },
            now_utc=dt,
        )
        self.assertEqual(url2, "https://r2.example.com/my.dotted.bucket/avatars/user_7.jpg")
        self.assertEqual(headers2["Host"], "r2.example.com")

        # 2. Verify DB users.avatar_data persistence survives missing local disk file (cold-start simulation)
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "avatar_test.db"
            init_db(db_file)
            payload = b"\xff\xd8\xff\xe0FAKEJPEGDATA1234567890"
            with db_session(db_file) as conn:
                cur = conn.execute(
                    "INSERT INTO users (name, username, email, password_hash) VALUES (?, ?, ?, ?)",
                    ("Test User", "avatartest", "avatar@test.dev", "hash"),
                )
                uid = int(cur.lastrowid)
                save_user_avatar(conn, uid, payload, f"/api/avatars/{uid}.jpg?t=1")

            # Delete local cache file to simulate fresh serverless container cold start
            from app.config import AVATARS_DIR
            local_cache = AVATARS_DIR / f"user_{uid}.jpg"
            if local_cache.is_file():
                local_cache.unlink()

            with db_session(db_file) as conn:
                loaded = load_user_avatar(conn, uid)
                self.assertEqual(loaded, payload)
                delete_user_avatar(conn, uid)
                self.assertIsNone(load_user_avatar(conn, uid))
            if local_cache.is_file():
                local_cache.unlink()

    def test_gmail_oauth_encryption_state_mime_and_sync(self) -> None:
        import base64
        import os

        from app.gmail_oauth import (
            build_google_auth_url,
            create_oauth_state,
            decrypt_secret,
            encrypt_secret,
            extract_gmail_message_parts,
            verify_oauth_state,
        )

        # 1. Authenticated encryption round-trip & tamper rejection
        tok = "1//0gEXAMPLE_REFRESH_TOKEN_SECRET_VALUE"
        ct = encrypt_secret(tok, secret="unit-test-secret")
        self.assertTrue(ct.startswith("enc:v1:"))
        self.assertNotIn(tok, ct)
        self.assertEqual(decrypt_secret(ct, secret="unit-test-secret"), tok)
        # Tampering ciphertext or wrong secret must fail safely
        self.assertEqual(decrypt_secret(ct[:-2] + "XX", secret="unit-test-secret"), "")
        self.assertEqual(decrypt_secret(ct, secret="different-secret"), "")

        # 2. Signed OAuth state token round-trip & expiry/tamper check
        st = create_oauth_state(42, "https://cinewrapped.vercel.app/api/integrations/gmail/callback")
        decoded = verify_oauth_state(st)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded["uid"], 42)
        self.assertIsNone(verify_oauth_state(st + "tampered"))
        expired_st = create_oauth_state(42, "https://example.com/cb", ttl_seconds=-5)
        self.assertIsNone(verify_oauth_state(expired_st))

        # 3. Google OAuth authorization URL generation
        old_id = os.environ.get("GOOGLE_CLIENT_ID")
        old_sec = os.environ.get("GOOGLE_CLIENT_SECRET")
        try:
            os.environ["GOOGLE_CLIENT_ID"] = "test-client-id.apps.googleusercontent.com"
            os.environ["GOOGLE_CLIENT_SECRET"] = "test-client-secret"
            auth_url = build_google_auth_url(7, "https://cinewrapped.vercel.app")
            self.assertIn("accounts.google.com/o/oauth2/v2/auth", auth_url)
            self.assertIn("gmail.readonly", auth_url)
            self.assertIn("access_type=offline", auth_url)
            self.assertIn("cinewrapped.vercel.app%2Fapi%2Fintegrations%2Fgmail%2Fcallback", auth_url)
        finally:
            if old_id is None:
                os.environ.pop("GOOGLE_CLIENT_ID", None)
            else:
                os.environ["GOOGLE_CLIENT_ID"] = old_id
            if old_sec is None:
                os.environ.pop("GOOGLE_CLIENT_SECRET", None)
            else:
                os.environ["GOOGLE_CLIENT_SECRET"] = old_sec

        # 4. Gmail multipart MIME payload extraction (plain text + HTML fallback)
        bms_html = "<div>Booking Confirmed<br/>Movie: Kalki 2898 AD<br/>Total Paid: &#8377;650</div>"
        b64_html = base64.urlsafe_b64encode(bms_html.encode("utf-8")).decode("ascii").rstrip("=")
        parsed_parts = extract_gmail_message_parts(
            {
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "BookMyShow Booking Confirmed"},
                        {"name": "From", "value": "tickets@bookmyshow.com"},
                    ],
                    "parts": [
                        {"mimeType": "text/html", "body": {"data": b64_html}},
                    ],
                }
            }
        )
        self.assertEqual(parsed_parts["subject"], "BookMyShow Booking Confirmed")
        self.assertIn("Kalki 2898 AD", parsed_parts["text"])
        self.assertIn("₹650", parsed_parts["text"])

    def test_strict_gmail_ticketing_filter_and_cinepolis_support(self) -> None:
        from app.ticket_sync import is_verified_ticketing_email, parse_ticket_confirmation

        # 1. Promotional BMS newsletter MUST be rejected (prevents importing unwatched movies!)
        ok_promo, _ = is_verified_ticketing_email(
            "BookMyShow <offers@bookmyshow.com>",
            "Now Showing — Pushpa 2! Flat 20% off tickets!",
            "Book now on BookMyShow and get cashback on your movie tickets. Screen your favorite film!",
        )
        self.assertFalse(ok_promo)

        # 2. Cancelled / Refund email MUST be rejected
        ok_cancel, _ = is_verified_ticketing_email(
            "tickets@bookmyshow.com",
            "Booking Cancelled — Refund Initiated for Ramayana",
            "Your Booking ID BMS991122 has been cancelled. Refund of Rs. 680 processed.",
        )
        self.assertFalse(ok_cancel)

        # 3. Zomato food delivery email MUST be rejected
        ok_food, _ = is_verified_ticketing_email(
            "Zomato <noreply@zomato.com>",
            "Order Confirmed — Biryani House",
            "Order ID ZOM12345. Your food order is confirmed! Delivery partner assigned. Total Paid Rs. 420.",
        )
        self.assertFalse(ok_food)

        # 4. Random third-party bank email mentioning BookMyShow MUST be rejected
        ok_bank, _ = is_verified_ticketing_email(
            "HDFC Bank <alerts@hdfcbank.net>",
            "Get 1+1 BookMyShow Movie Tickets Confirmed with your card!",
            "Booking ID Offer: Enjoy Rs. 500 off BookMyShow tickets.",
        )
        self.assertFalse(ok_bank)

        # 5. Real Cinépolis India (cinepolisindia.com) e-ticket MUST PASS & parse accurately
        ok_cp, cp_portal = is_verified_ticketing_email(
            "Cinépolis India <noreply@cinepolisindia.com>",
            "Cinépolis E-Ticket Confirmed — Kalki 2898 AD",
            "Confirmation Number\nCIN8823410\nMovie\nKalki 2898 AD (Telugu)\nCinema: Cinépolis Lulu Mall, Kochi (Audi 3)\nShow Date: 09 Dec 2026\nShow Time: 07:15 PM\nSeats: G4, G5\nGrand Total\n₹740.00",
        )
        self.assertTrue(ok_cp)
        self.assertEqual(cp_portal, "cinepolis")
        parsed_cp = parse_ticket_confirmation(
            "Confirmation Number\nCIN8823410\nMovie\nKalki 2898 AD (Telugu)\nCinema: Cinépolis Lulu Mall, Kochi (Audi 3)\nShow Date: 09 Dec 2026\nShow Time: 07:15 PM\nSeats: G4, G5\nGrand Total\n₹740.00",
            subject="Cinépolis E-Ticket Confirmed — Kalki 2898 AD",
            sender="Cinépolis India <noreply@cinepolisindia.com>",
            strict_email_mode=True,
        )
        self.assertEqual(parsed_cp["portal"], "cinepolis")
        self.assertEqual(parsed_cp["movie_title"], "Kalki 2898 AD")
        self.assertEqual(parsed_cp["booking_id"], "CIN8823410")
        self.assertEqual(parsed_cp["money_spent"], 740.0)
        self.assertIn("Cinépolis", parsed_cp["theatre_location"])

        # 6. Real multiline HTML BookMyShow receipt (title above language/format line) MUST PASS
        bms_html = (
            "<div><h2>Your tickets are confirmed!</h2>"
            "<table><tr><td>Ramayana</td></tr><tr><td>(UA 13+) Hindi, IMAX 2D</td></tr>"
            "<tr><td>AMB Cinemas: Gachibowli, Hyderabad (Screen 1)</td></tr>"
            "<tr><td>10 Dec 2026 | 08:00 PM</td></tr>"
            "<tr><td>BOOKING ID</td><td>W7K9821</td></tr>"
            "<tr><td>Seats: J10, J11 (2 Tickets)</td></tr>"
            "<tr><td>AMOUNT PAID</td><td>Rs. 1,120.00</td></tr></table></div>"
        )
        parsed_bms = parse_ticket_confirmation(
            bms_html,
            subject="Your BookMyShow Tickets!",
            sender="BookMyShow <tickets@bookmyshow.com>",
            strict_email_mode=True,
        )
        self.assertEqual(parsed_bms["portal"], "bookmyshow")
        self.assertEqual(parsed_bms["movie_title"], "Ramayana")
        self.assertEqual(parsed_bms["booking_id"], "W7K9821")
        self.assertEqual(parsed_bms["money_spent"], 1120.0)


if __name__ == "__main__":
    unittest.main()



