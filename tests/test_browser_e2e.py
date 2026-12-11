"""End-to-End Browser UI Functional Tests (Playwright / Headless Chromium) for CineLedger v5."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("CINELEDGER_TEST_URL", "http://127.0.0.1:8000")
SCREENSHOT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/82a0b2c4-497c-48f4-8f87-04b962c2c41f/scratch"
)


class CineLedgerBrowserE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.pw.stop()

    def test_01_full_user_journey_v5_ui(self) -> None:
        errors: list[str] = []
        page = self.browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))
        page.on("console", lambda msg: errors.append(f"CONSOLE {msg.type}: {msg.text}") if msg.type == "error" else None)

        # 1. Opening Screen: CineWrapped brand, Pure OLED Black, Crimson Red default, ONLY 3 accents
        page.goto(BASE_URL, wait_until="networkidle")
        page.wait_for_selector(".carousel-card")

        self.assertIn("CineWrapped", page.title())
        self.assertEqual((page.text_content("#nav-brand") or "").strip(), "CineWrapped")

        body_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
        self.assertEqual(body_bg, "rgb(0, 0, 0)", "Background must remain pure OLED black (#000000)")
        self.assertEqual(page.evaluate("document.documentElement.dataset.accent"), "crimson")
        self.assertEqual(page.locator('[data-set-accent="neon"]').count(), 0, "Neon green accent must be removed")
        self.assertEqual(page.locator('[data-set-accent="cyan"]').count(), 0, "Blue/Cyan accent must be removed")
        self.assertEqual(page.locator(".accent-dot").count(), 3, "Must show exactly Crimson, Ember Orange, Cinema Gold")
        self.assertEqual(page.locator("#nav-import").count(), 0)
        self.assertGreaterEqual(page.locator(".carousel-card").count(), 10)
        self.assertEqual(page.locator(".rank-corner-pill").first.text_content(), "#1")

        # Footer must say "CineWrapped" + strictly "Movie Tracker"
        footer_text = page.text_content(".footer-brand") or ""
        self.assertIn("CineWrapped", footer_text)
        self.assertIn("Movie Tracker", footer_text)
        self.assertNotIn("CineLedger", footer_text)
        self.assertNotIn("Indian & World", footer_text)

        # Verify unified big circular "Cinema Loading" loader renders cleanly when routes load
        held_routes = []
        page.route("**/api/movies*", lambda route: held_routes.append(route))
        page.click('.industry-chip[data-industry="Tollywood"]')
        page.wait_for_selector(".cinema-loader", timeout=4000)
        loader_box = page.locator(".cinema-loader").first.bounding_box()
        self.assertIsNotNone(loader_box)
        self.assertGreaterEqual(loader_box["width"], 120)
        self.assertGreaterEqual(loader_box["height"], 120)
        loader_txt = (page.text_content(".cinema-loader") or "").lower()
        self.assertIn("cinema", loader_txt)
        self.assertIn("loading", loader_txt)
        page.screenshot(path=str(SCREENSHOT_DIR / "v7_cinema_loader.png"))
        page.unroute("**/api/movies*")
        for r in held_routes:
            try:
                r.continue_()
            except Exception:
                pass
        page.wait_for_selector(".movie-card", timeout=6000)
        page.click('.industry-chip[data-industry=""]')
        page.wait_for_selector(".movie-card", timeout=6000)

        page.screenshot(path=str(SCREENSHOT_DIR / "v5_01_home_crimson_black.png"))

        # Verify all visible home & carousel posters loaded cleanly (naturalWidth > 0)
        broken_imgs = page.evaluate(
            """() => Array.from(document.querySelectorAll('img'))
                .filter(img => img.complete && img.naturalWidth === 0)
                .map(img => img.src)"""
        )
        self.assertEqual(broken_imgs, [], f"Broken poster images detected on home: {broken_imgs}")

        # 2. Top-Bar Search Popup: Actor Filter, Sort by Actor, AND Results STAY INSIDE the Popup!
        page.click("#open-search-btn")
        page.wait_for_selector("#search-overlay:not([hidden])")
        self.assertTrue(page.is_visible("#of-actor"))

        # Filter by Actor = "Prabhas" and Sort By = "actor_asc" -> submit -> results stay inside popup!
        page.fill("#of-actor", "Prabhas")
        page.select_option("#of-sort", "actor_asc")
        page.click("#of-apply-btn")
        page.wait_for_selector("#overlay-results-panel:not([hidden]) .overlay-movie-grid .movie-card", timeout=8000)
        page.wait_for_timeout(450)

        # Popup MUST STILL BE OPEN (not sent back to home page!)
        self.assertTrue(page.is_visible("#search-overlay"), "Search results must stay inside the popup overlay")
        self.assertGreaterEqual(page.locator("#overlay-results-body .movie-card").count(), 5)
        self.assertIn("Sorted by Actor", page.text_content("#overlay-results-summary") or "")
        page.screenshot(path=str(SCREENSHOT_DIR / "v5_02_popup_actor_results.png"))

        # Clicking a movie inside the popup opens Movie Detail ABOVE the popup; Esc returns to popup!
        page.locator("#overlay-results-body .movie-card").first.click()
        page.wait_for_selector("#movie-modal-backdrop:not([hidden]) .release-details-grid", timeout=6000)
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        self.assertTrue(page.is_hidden("#movie-modal-backdrop"))
        self.assertTrue(page.is_visible("#search-overlay"), "Closing movie modal should keep search popup open")

        # Reset popup filters & test live dynamic pop-down suggestions
        page.click("#of-reset-btn")
        page.fill("#overlay-search-input", "Vikram Vedha")
        page.wait_for_selector("#overlay-suggest-panel:not([hidden]) .suggest-item", timeout=8000)
        page.wait_for_timeout(350)
        page.screenshot(path=str(SCREENSHOT_DIR / "v5_03_popup_live_suggestions.png"))

        # Close search overlay with Escape
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        self.assertTrue(page.is_hidden("#search-overlay"))

        # 3. Accent Switcher (Crimson Red, Ember Orange, Cinema Gold) on Pure OLED Black
        for acc in ("ember", "gold", "crimson"):
            page.click(f'[data-set-accent="{acc}"]')
            self.assertEqual(page.evaluate("document.documentElement.dataset.accent"), acc)
            self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(0, 0, 0)")
            if acc == "gold":
                page.screenshot(path=str(SCREENSHOT_DIR / "v5_04_home_gold_accent.png"))

        # 4. Sign-In with credentials (Demo quick-test button removed!) + Year-Wise Wrap Dashboard + Portals + Profile
        page.click("#header-login-btn")
        page.wait_for_selector("#login-form")
        self.assertEqual(page.locator("#demo-login-btn").count(), 0, "Demo quick-login button must be removed from login modal")
        page.fill("#login-identifier", "cinephile")
        page.fill("#login-password", "cinema123")
        page.click("#login-form button[type='submit']")
        page.wait_for_selector("#wrapped-dashboard .ledger-strip")

        # Main Dashboard year-wise dropdown: covers dynamic past 5 + current + next 5 years + All Time
        self.assertIn("Your 2026 Cinema Wrap", page.text_content(".wrapped-dash-heading") or "")
        year_vals = page.evaluate(
            "() => Array.from(document.querySelectorAll('#dashboard-year-select option')).map(o => o.value)"
        )
        for req_y in ("2031", "2027", "2026", "2025", "2021", ""):
            self.assertIn(req_y, year_vals, f"Dashboard dropdown missing year option {req_y!r}")

        page.hover("#wrapped-dashboard .ledger-stat >> nth=1")
        page.wait_for_timeout(150)
        page.screenshot(path=str(SCREENSHOT_DIR / "v10_dashboard_year_dropdown.png"))

        page.select_option("#dashboard-year-select", "2025")
        page.wait_for_function("() => document.querySelector('.wrapped-dash-heading')?.textContent.includes('2025')")
        self.assertIn("2025 Theatre Spend", page.text_content("#wrapped-dashboard") or "")
        page.select_option("#dashboard-year-select", "2026")
        page.wait_for_function("() => document.querySelector('.wrapped-dash-heading')?.textContent.includes('2026')")

        # Open a movie while signed in & verify "Add to Lists" + "Rewatch" button are INSIDE #movie-log-form
        page.locator(".movie-grid .movie-card").first.click()
        page.wait_for_selector("#movie-log-form #review-lists-section", timeout=6000)
        self.assertTrue(page.is_visible("#quick-rewatch-pill-btn"))
        self.assertTrue(page.is_visible("#movie-log-form #inline-list-name"))
        self.assertTrue(page.is_visible("#movie-log-form #inline-create-list-btn"))
        page.locator("#review-lists-section").scroll_into_view_if_needed()
        page.wait_for_timeout(150)
        page.screenshot(path=str(SCREENSHOT_DIR / "v8_review_add_to_lists.png"))
        page.click("#movie-modal-close")
        page.wait_for_timeout(150)

        # Open Connect BMS / District / Cinépolis from Profile Dropdown
        page.click("#user-menu-trigger")
        page.wait_for_selector("#menu-ticket-portals")
        page.click("#menu-ticket-portals")
        page.wait_for_selector('[data-portal-card="bookmyshow"]', timeout=6000)
        page.wait_for_selector('[data-portal-card="district"]', timeout=6000)
        page.wait_for_selector('[data-portal-card="cinepolis"]', timeout=6000)
        page.screenshot(path=str(SCREENSHOT_DIR / "v7_ticket_portals_desktop.png"))
        page.click("#form-modal-close")
        page.wait_for_timeout(150)

        page.click("#user-menu-trigger")
        page.wait_for_selector("#user-menu-dropdown:not([hidden])")
        page.click("#menu-profile")
        page.wait_for_selector("#change-password-form")

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_avatar = Path(tf.name)
            Image.new("RGB", (180, 180), color=(229, 46, 61)).save(tmp_avatar, format="PNG")
        try:
            page.set_input_files("#profile-avatar-file", str(tmp_avatar))
            page.wait_for_selector("#profile-remove-avatar-btn", timeout=6000)
            page.click("#profile-remove-avatar-btn")
            page.wait_for_timeout(250)
        finally:
            tmp_avatar.unlink(missing_ok=True)
        page.keyboard.press("Escape")

        # 5. Watchlist (+ Letterboxd CSV), Diary & Spend (Dynamic Year Dropdown + 1-click Remove), Custom Lists
        page.click("#nav-watchlist")
        page.wait_for_selector("#wl-import-csv-btn")
        page.click("#nav-diary")
        page.wait_for_selector("#diary-year-select")
        page.select_option("#diary-year-select", "2026")
        page.wait_for_function("() => document.querySelector('.diary-summary-strip')?.textContent.includes('2026 Box-Office Spend')")
        page.wait_for_selector(".diary-table .diary-remove-btn")
        self.assertGreater(page.locator(".diary-table .diary-remove-btn").count(), 0)
        page.screenshot(path=str(SCREENSHOT_DIR / "v10_diary_rewatches.png"))

        # End-to-end accidental-log removal test: log an unwatched movie, verify 'Remove Movie Log' in modal,
        # then remove it in 1 click from Diary & Spend and verify it vanishes cleanly!
        accidental_id = page.evaluate(
            """async () => {
                const r = await fetch('/api/movies?limit=30');
                const d = await r.json();
                const target = d.results.find(m => !m.user_state?.watched);
                if (!target) return null;
                await fetch(`/api/movies/${target.id}/log`, {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({watched: true, money_spent: 310, currency: 'INR', theatre_location: 'Test Accidental Theatre', watched_date: '2026-06-15'})
                });
                return target.id;
            }"""
        )
        self.assertIsNotNone(accidental_id, "Expected an unwatched movie to test accidental log removal")
        page.select_option("#diary-year-select", "")
        page.wait_for_selector(f'.diary-table [data-remove-diary-movie="{accidental_id}"]', timeout=6000)
        # Open its modal first and verify prominent crimson Remove Movie Log button is visible
        page.click(f'.diary-table tr[data-open-movie="{accidental_id}"]')
        page.wait_for_selector("#delete-log-btn", timeout=6000)
        self.assertIn("Remove Movie Log", page.text_content("#delete-log-btn") or "")
        page.click("#movie-modal-close")
        page.wait_for_timeout(150)
        # Now remove it in 1 click directly from the Diary row!
        page.click(f'.diary-table [data-remove-diary-movie="{accidental_id}"]')
        page.wait_for_function(
            f"() => !document.querySelector('.diary-table [data-remove-diary-movie=\"{accidental_id}\"]')"
        )

        page.click("#nav-lists")
        page.wait_for_selector(".lists-grid")

        page.close()
        self.assertEqual(errors, [], f"Browser console/page errors: {errors}")

    def test_02_blocked_direct_img_sandbox_auto_json_poster_hydration(self) -> None:
        """Simulate a preview proxy that blocks direct <img> URLs while allowing JSON fetch;
        verify posterLoader.js automatically hydrates EVERY visible poster via data:image/jpeg;base64!"""
        page = self.browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/posters/**", lambda route: route.abort())
        page.route("**/api/posters/**", lambda route: route.abort())

        page.goto(BASE_URL, wait_until="networkidle")
        page.wait_for_selector(".carousel-card img")
        page.wait_for_timeout(1500)

        stats = page.evaluate(
            """() => {
                const imgs = Array.from(document.querySelectorAll('.carousel-poster img, .poster-wrap img'));
                const loadedDataUris = imgs.filter(i => i.src.startsWith('data:image/') && i.naturalWidth > 0).length;
                return { total: imgs.length, loadedDataUris };
            }"""
        )
        self.assertGreater(stats["total"], 20)
        self.assertEqual(
            stats["loadedDataUris"],
            stats["total"],
            f"Expected 100% JSON data-URI poster hydration when direct <img> is blocked, got {stats}",
        )
        page.close()

    def test_03_inactivity_auto_logout_and_manual_logout_reload(self) -> None:
        """Verify both manual Sign Out (safe query-preserving unauthenticated reload + top banner)
        and 30-minute inactivity auto-logout (dead emoji modal + 'Logged out of cinema!' + relogin CTA)."""
        errors: list[str] = []
        page = self.browser.new_page(viewport={"width": 1280, "height": 820})
        page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))
        page.on("console", lambda msg: errors.append(f"CONSOLE {msg.type}: {msg.text}") if msg.type == "error" else None)

        # Open with a simulated preview proxy query token to verify logout NEVER strips query/path or kills the page!
        page.goto(f"{BASE_URL}/?preview_token=keepme123", wait_until="networkidle")
        page.wait_for_selector("#header-login-btn")

        # 1. Sign in with credentials & navigate to Diary
        page.click("#header-login-btn")
        page.wait_for_selector("#login-form")
        self.assertEqual(page.locator("#demo-login-btn").count(), 0)
        page.fill("#login-identifier", "cinephile")
        page.fill("#login-password", "cinema123")
        page.click("#login-form button[type='submit']")
        page.wait_for_selector("#wrapped-dashboard")
        page.click("#nav-diary")
        page.wait_for_selector("#diary-year-select")

        # 2. Manual Sign Out from Profile Dropdown -> cleanly resets to unauthenticated main page with TOP banner
        page.click("#user-menu-trigger")
        page.wait_for_selector("#menu-logout")
        page.click("#menu-logout")
        page.wait_for_selector("#logout-info-banner", timeout=8000)
        page.wait_for_selector("#header-login-btn", timeout=8000)
        page.wait_for_selector(".carousel-card img", timeout=8000)
        self.assertIn("preview_token=keepme123", page.url, "Logout must preserve proxy query parameters!")
        self.assertTrue(page.url.endswith("#movies"), f"Expected #movies hash after logout, got {page.url}")
        self.assertEqual(page.locator("#wrapped-dashboard").count(), 0, "Dashboard must not render while logged out")
        banner_box = page.locator("#logout-info-banner").bounding_box()
        self.assertIsNotNone(banner_box)
        self.assertLess(banner_box["y"], 220, "Logout info banner must appear immediately above the fold at top of page")
        self.assertIn("Logged out of cinema!", page.text_content("#logout-info-banner") or "")
        self.assertIn("Click here to relogin", page.text_content("#banner-relogin-btn") or "")
        me_manual = page.evaluate("async () => (await fetch('/api/auth/me')).json()")
        self.assertIsNone(me_manual["user"], "Server cookie must be cleared on manual logout")
        page.screenshot(path=str(SCREENSHOT_DIR / "v10_manual_logout_top_banner.png"))

        # Clicking "Click here to relogin" opens Sign In modal -> re-authenticate
        page.click("#banner-relogin-btn")
        page.wait_for_selector("#login-form")
        page.fill("#login-identifier", "cinephile")
        page.fill("#login-password", "cinema123")
        page.click("#login-form button[type='submit']")
        page.wait_for_selector("#wrapped-dashboard")
        self.assertEqual(page.locator("#logout-info-banner").count(), 0)

        # 3. Navigate to Watchlist, simulate >30 min inactivity -> auto-logout + unauthenticated main page + dead emoji modal!
        page.click("#nav-watchlist")
        page.wait_for_selector("#wl-import-csv-btn")
        page.evaluate(
            """() => {
                localStorage.setItem('cinewrapped_last_activity', String(Date.now() - (31 * 60 * 1000)));
                window.__cwCheckIdleNow();
            }"""
        )
        page.wait_for_selector("#session-ended-modal", timeout=8000)
        page.wait_for_selector("#logout-info-banner", timeout=8000)
        self.assertIn("preview_token=keepme123", page.url, "Idle auto-logout must preserve proxy query parameters!")
        modal_text = page.text_content("#session-ended-modal") or ""
        self.assertIn("Logged out of cinema!", modal_text)
        self.assertIn("💀", modal_text)
        self.assertIn("Click here to relogin", modal_text)
        self.assertTrue(page.is_visible("#header-login-btn"), "Background main page must be unauthenticated")
        me_check = page.evaluate("async () => (await fetch('/api/auth/me')).json()")
        self.assertIsNone(me_check["user"], "Server cookie must be cleared on idle auto-logout")
        page.screenshot(path=str(SCREENSHOT_DIR / "v9_idle_logout_dead_emoji_modal.png"))

        # Clicking "Click here to relogin" inside dead-emoji modal opens Sign In modal cleanly
        page.click("#session-relogin-btn")
        page.wait_for_selector("#login-form")

        page.close()
        self.assertEqual(errors, [], f"Console/page errors during logout E2E: {errors}")

    def test_04_rewatch_counter_and_7_card_cinema_wrapped_v10(self) -> None:
        """Verify logging & removing a movie rewatch (with price & venue) AND the full 7-card
        35mm Cinema Wrapped experience (December countdown gate -> Early Access preview -> all 7 slides -> gallery)."""
        errors: list[str] = []
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))
        page.on("console", lambda msg: errors.append(f"CONSOLE {msg.type}: {msg.text}") if msg.type == "error" else None)

        page.goto(BASE_URL, wait_until="networkidle")
        page.click("#header-login-btn")
        page.wait_for_selector("#login-form")
        page.fill("#login-identifier", "cinephile")
        page.fill("#login-password", "cinema123")
        page.click("#login-form button[type='submit']")
        page.wait_for_selector("#wrapped-dashboard")

        # 1. Log a rewatch on first carousel film, verify counter increments, then delete the test visit
        page.locator("[data-carousel-movie]").first.click()
        page.wait_for_selector("#quick-rewatch-pill-btn", timeout=6000)
        before_visits = page.locator("#visits-history-list .visit-row").count()
        page.click("#quick-rewatch-pill-btn")
        page.wait_for_selector("#rewatch-drawer:not([hidden])")
        page.fill("#rw-money-spent", "540")
        # Verify Smart Theatre Autocomplete: typing "bangalore" matches Bengaluru venues, "vijayawada" matches Vijayawada venues, and manual custom entry works!
        page.click("#rw-theatre-location")
        page.fill("#rw-theatre-location", "bangalore")
        page.wait_for_selector("#rewatch-drawer .theatre-ac-menu:not([hidden]) .theatre-ac-item", timeout=4000)
        self.assertIn("Bengaluru", page.text_content("#rewatch-drawer .theatre-ac-menu") or "")
        page.fill("#rw-theatre-location", "vijayawada capital")
        page.wait_for_selector("#rewatch-drawer .theatre-ac-menu:not([hidden]) .theatre-ac-item", timeout=4000)
        self.assertIn("Capital Cinemas", page.text_content("#rewatch-drawer .theatre-ac-menu") or "")
        page.fill("#rw-theatre-location", "My Custom Indie Cinema — Vizag")
        self.assertIn("Use custom theatre", page.text_content("#rewatch-drawer .theatre-ac-menu") or "")
        page.fill("#rw-theatre-location", "PVR ICON: Next Galleria, HITEC City (Madhapur) — Hyderabad")
        page.keyboard.press("Escape")
        page.fill("#rw-tickets", "2")
        page.select_option("#rw-format", "IMAX 2D")
        page.fill("#rw-notes", "E2E rewatch verification")
        page.screenshot(path=str(SCREENSHOT_DIR / "v10_rewatch_drawer.png"))
        page.click("#save-rewatch-btn")
        page.wait_for_function(
            f"() => document.querySelectorAll('#visits-history-list .visit-row').length === {before_visits + 1}",
            timeout=6000,
        )
        # Clean up newly added E2E test visit so demo account remains pristine
        test_del = page.locator("#visits-history-list .visit-row", has_text="E2E rewatch verification").locator("[data-delete-visit]")
        self.assertEqual(test_del.count(), 1)
        test_del.click()
        page.wait_for_function(
            f"() => document.querySelectorAll('#visits-history-list .visit-row').length === {before_visits}",
            timeout=6000,
        )
        page.click("#movie-modal-close")

        # 2. Navigate to #wrapped (LIVE during Dec 10–Dec 31!)
        page.wait_for_selector("#nav-wrapped:not([hidden])", timeout=6000)
        page.click("#nav-wrapped")
        page.wait_for_selector("#wrapped-year-select", timeout=8000)

        # 3. Verify all 7 35mm archival templates in Story Deck
        page.wait_for_selector('[data-cw-card="movie-count"]', timeout=8000)
        page.locator('[data-cw-card="movie-count"]').scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        page.screenshot(path=str(SCREENSHOT_DIR / "v10_wrapped_card1_count.png"))

        expected_cards = ["movie-count", "spending", "cinema", "top-5", "languages", "personality", "complete"]
        for i, cid in enumerate(expected_cards):
            if i > 0:
                page.click(f'.cw-slide-chip[data-cw-slide="{i}"]')
            page.wait_for_selector(f'[data-cw-card="{cid}"]', timeout=6000)
            if cid == "top-5":
                page.locator('[data-cw-card="top-5"]').scroll_into_view_if_needed()
                page.wait_for_timeout(250)
                page.screenshot(path=str(SCREENSHOT_DIR / "v10_wrapped_card4_top5.png"))
            elif cid == "complete":
                page.locator('[data-cw-card="complete"]').scroll_into_view_if_needed()
                page.wait_for_timeout(300)
                text = page.text_content('[data-cw-card="complete"]') or ""
                self.assertIn("FIRST 2026 MOVIE", text)
                self.assertIn("LAST 2026 MOVIE", text)
                self.assertIn("TOP RATED FILM", text)
                self.assertIn("MOST WATCHED", text)
                self.assertIn("BOOKING PLATFORMS", text)
                page.screenshot(path=str(SCREENSHOT_DIR / "v10_wrapped_card7_complete.png"))

        # 4. Switch to All 7 Cards Gallery Grid
        page.click('.cw-mode-btn[data-cw-mode="gallery"]')
        page.wait_for_selector("#cw-gallery-grid", timeout=6000)
        self.assertEqual(page.locator("#cw-gallery-grid .cw-card").count(), 7)
        page.screenshot(path=str(SCREENSHOT_DIR / "v10_wrapped_gallery.png"))

        # 5. Switch to past year 2025 -> unlocked automatically without preview ribbon!
        page.select_option("#wrapped-year-select", "2025")
        page.wait_for_selector("#cw-gallery-grid .cw-card", timeout=6000)
        self.assertEqual(page.locator("#cw-preview-ribbon").count(), 0)

        page.close()
        self.assertEqual(errors, [], f"Console/page errors during Wrapped E2E: {errors}")


if __name__ == "__main__":
    unittest.main()
