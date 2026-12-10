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
        from app.wrapped import compute_wrapped_availability

        # Dec 4 -> locked (teaser opens strictly AFTER Dec 4th)
        d4 = compute_wrapped_availability(2026, today=date(2026, 12, 4))
        self.assertEqual(d4["status"], "locked")
        self.assertFalse(d4["is_teaser_active"])
        self.assertFalse(d4["is_unlocked"])

        # Dec 5 -> countdown teaser active, still NOT officially unlocked
        d5 = compute_wrapped_availability(2026, today=date(2026, 12, 5))
        self.assertEqual(d5["status"], "countdown")
        self.assertTrue(d5["is_teaser_active"])
        self.assertFalse(d5["is_unlocked"])
        self.assertEqual(d5["days_until_unlock"], 5)

        # Dec 8 & Dec 9 -> countdown teaser active
        d8 = compute_wrapped_availability(2026, today=date(2026, 12, 8))
        self.assertEqual(d8["status"], "countdown")
        self.assertEqual(d8["days_until_unlock"], 2)
        d9 = compute_wrapped_availability(2026, today=date(2026, 12, 9))
        self.assertEqual(d9["status"], "countdown")
        self.assertEqual(d9["days_until_unlock"], 1)

        # Dec 10 -> officially triggers & unlocks!
        d10 = compute_wrapped_availability(2026, today=date(2026, 12, 10))
        self.assertEqual(d10["status"], "unlocked")
        self.assertTrue(d10["is_unlocked"])
        self.assertTrue(d10["auto_triggered"])
        self.assertEqual(d10["days_until_unlock"], 0)

        # Past completed years are always unlocked; future years stay locked
        past = compute_wrapped_availability(2025, today=date(2026, 2, 14))
        self.assertEqual(past["status"], "unlocked")
        self.assertTrue(past["is_unlocked"])
        future = compute_wrapped_availability(2027, today=date(2026, 12, 15))
        self.assertEqual(future["status"], "future")
        self.assertFalse(future["is_unlocked"])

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


if __name__ == "__main__":
    unittest.main()
