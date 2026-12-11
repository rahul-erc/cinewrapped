"""Mobile & Tablet Responsive Functional + Geometric Overlap E2E Test Suite (Playwright).

Verifies CineLedger across 4 real responsive viewports:
  - Mobile Small  (375x812 — iPhone SE / Mini)
  - Mobile Std    (390x844 — iPhone 14 / Pixel)
  - Tablet Port.  (768x1024 — iPad Portrait)
  - Tablet Land.  (1024x768 — iPad Landscape)

Checks on EVERY viewport & screen:
  1. Zero horizontal document overflow (scrollWidth <= innerWidth + 1)
  2. Zero bounding-box overlap among topbar items, nav items, and modal close vs title
  3. Full interactive journeys: New Releases vs Upcoming date accuracy, Search & Actor
     filter popup results, Movie Detail modal, Demo login + Profile modal, Watchlist,
     Diary & Spend, Custom Lists & List Detail
  4. Zero broken images and zero console/page errors
"""

from __future__ import annotations

import os
import unittest
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("CINELEDGER_TEST_URL", "http://127.0.0.1:8000")
SCREENSHOT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/82a0b2c4-497c-48f4-8f87-04b962c2c41f/scratch"
)

VIEWPORTS = [
    ("mobile_se", 375, 812, True),
    ("mobile_std", 390, 844, True),
    ("tablet_portrait", 768, 1024, True),
    ("tablet_landscape", 1024, 768, False),
]


class CineLedgerResponsiveE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.pw.stop()

    def _assert_layout_clean(self, page, label: str) -> None:
        metrics = page.evaluate(
            """() => {
                const vw = window.innerWidth;
                const docOverflow = document.documentElement.scrollWidth - vw;

                function visibleRect(el) {
                    if (!el) return null;
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') return null;
                    const r = el.getBoundingClientRect();
                    if (r.width <= 0 || r.height <= 0) return null;
                    return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
                }

                function overlaps(a, b) {
                    const tol = 1.5;
                    return !(a.right <= b.left + tol || b.right <= a.left + tol || a.bottom <= b.top + tol || b.bottom <= a.top + tol);
                }

                // Check topbar major sibling items for overlap or right-edge clipping
                const topItems = [
                    ['brand', document.querySelector('#nav-brand')],
                    ['nav', document.querySelector('#primary-nav')],
                    ['search', document.querySelector('#open-search-btn')],
                    ['accents', document.querySelector('.accent-switcher')],
                    ['auth', document.querySelector('#auth-slot')],
                ].map(([name, el]) => [name, visibleRect(el)]).filter(([, r]) => r);

                const topOverlaps = [];
                const topClipped = [];
                for (let i = 0; i < topItems.length; i++) {
                    const [n1, r1] = topItems[i];
                    if (r1.right > vw + 2 || r1.left < -2) {
                        topClipped.push(`${n1}(${Math.round(r1.left)}..${Math.round(r1.right)} > ${vw})`);
                    }
                    for (let j = i + 1; j < topItems.length; j++) {
                        const [n2, r2] = topItems[j];
                        if (overlaps(r1, r2)) {
                            topOverlaps.push(`${n1}<->${n2}`);
                        }
                    }
                }

                // Check open modal close button vs title overlap & horizontal overflow
                let modalIssues = [];
                for (const id of ['movie-modal-backdrop', 'auth-modal-backdrop', 'form-modal-backdrop']) {
                    const bd = document.getElementById(id);
                    if (bd && !bd.hidden) {
                        const sheet = bd.querySelector('.modal-sheet');
                        if (sheet && sheet.scrollWidth > sheet.clientWidth + 3) {
                            modalIssues.push(`${id}:sheet_overflow(${sheet.scrollWidth}>${sheet.clientWidth})`);
                        }
                        const closeRect = visibleRect(bd.querySelector('.modal-close'));
                        const titleRect = visibleRect(bd.querySelector('h2'));
                        if (closeRect && titleRect && overlaps(closeRect, titleRect)) {
                            modalIssues.push(`${id}:close_overlaps_title`);
                        }
                    }
                }

                // Check open search overlay horizontal overflow
                let overlayOverflow = 0;
                const ov = document.getElementById('search-overlay');
                if (ov && !ov.hidden) {
                    const shell = document.getElementById('search-overlay-shell');
                    if (shell) overlayOverflow = shell.scrollWidth - shell.clientWidth;
                }

                return { vw, docOverflow, topOverlaps, topClipped, modalIssues, overlayOverflow };
            }"""
        )
        self.assertLessEqual(
            metrics["docOverflow"],
            2,
            f"[{label}] Horizontal page overflow detected: {metrics}",
        )
        self.assertEqual(metrics["topOverlaps"], [], f"[{label}] Topbar overlap: {metrics}")
        self.assertEqual(metrics["topClipped"], [], f"[{label}] Topbar clipped outside viewport: {metrics}")
        self.assertEqual(metrics["modalIssues"], [], f"[{label}] Modal layout issue: {metrics}")
        self.assertLessEqual(metrics["overlayOverflow"], 3, f"[{label}] Search overlay overflow: {metrics}")

    def _run_viewport_suite(self, name: str, width: int, height: int, uses_mobile_nav: bool) -> None:
        errors: list[str] = []
        page = self.browser.new_page(viewport={"width": width, "height": height}, has_touch=uses_mobile_nav)
        page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))
        page.on("console", lambda msg: errors.append(f"CONSOLE {msg.type}: {msg.text}") if msg.type == "error" else None)

        save_shots = name in ("mobile_std", "tablet_portrait")

        # 1. Home & Dynamic Carousel (verify today-accurate dates & zero overlap)
        page.goto(BASE_URL, wait_until="networkidle")
        page.wait_for_selector(".carousel-card")
        self._assert_layout_clean(page, f"{name}:home_guest")

        # Check live API home dates strictly match today
        today_str = date.today().isoformat()
        home_data = page.evaluate("() => fetch('/api/home').then(r => r.json())")
        self.assertGreaterEqual(len(home_data["new_releases"]), 8)
        self.assertGreaterEqual(len(home_data["upcoming"]), 5)
        for m in home_data["new_releases"]:
            self.assertLessEqual(m["release_date"], today_str, f"Future film leaked into New Releases: {m['title']} ({m['release_date']})")
        for m in home_data["upcoming"]:
            self.assertGreater(m["release_date"], today_str, f"Already-released film leaked into Upcoming: {m['title']} ({m['release_date']})")

        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_01_home.png"))

        # Switch to Upcoming tab
        page.click('[data-carousel-tab="upcoming"]')
        page.wait_for_timeout(200)
        self._assert_layout_clean(page, f"{name}:upcoming_tab")

        # 2. Expanding Search & Filter Popup + In-Popup Actor Results
        page.click("#open-search-btn")
        page.wait_for_selector("#search-overlay:not([hidden])")
        self._assert_layout_clean(page, f"{name}:search_open")

        page.fill("#of-actor", "Prabhas")
        page.select_option("#of-sort", "actor_asc")
        page.click("#of-apply-btn")
        page.wait_for_selector("#overlay-results-panel:not([hidden]) .overlay-movie-grid .movie-card", timeout=8000)
        page.wait_for_timeout(300)
        self._assert_layout_clean(page, f"{name}:search_results")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_02_search_popup.png"))

        # Open Movie Detail Modal directly from Search Popup results
        page.locator("#overlay-results-body .movie-card").first.click()
        page.wait_for_selector("#movie-modal-backdrop:not([hidden]) .release-details-grid", timeout=6000)
        page.wait_for_timeout(200)
        self._assert_layout_clean(page, f"{name}:movie_modal")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_03_movie_modal.png"))

        # Close Movie Detail Modal (Search popup stays open underneath), then close Search Popup
        page.click("#movie-modal-close")
        page.wait_for_timeout(150)
        self.assertTrue(page.is_visible("#search-overlay"))
        page.click("#close-search-overlay")
        page.wait_for_timeout(150)

        # 3. Sign In with credentials (no Demo quick button) + User Pill + Profile Modal
        page.click("#header-login-btn")
        page.wait_for_selector("#login-form")
        self.assertEqual(page.locator("#demo-login-btn").count(), 0, "Demo quick-login button must be removed")
        self._assert_layout_clean(page, f"{name}:auth_modal")
        page.fill("#login-identifier", "cinephile")
        page.fill("#login-password", "cinema123")
        page.click("#login-form button[type='submit']")
        page.wait_for_selector("#wrapped-dashboard .ledger-strip")
        self._assert_layout_clean(page, f"{name}:home_logged_in")
        page.select_option("#dashboard-year-select", "2025")
        page.wait_for_function("() => document.querySelector('.wrapped-dash-heading')?.textContent.includes('2025')")
        self._assert_layout_clean(page, f"{name}:home_year_2025")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_08_dashboard_logged_in.png"))
        page.select_option("#dashboard-year-select", "2026")
        page.wait_for_function("() => document.querySelector('.wrapped-dash-heading')?.textContent.includes('2026')")

        # Logged-in Movie Review modal with integrated Add to Lists & Rewatch button
        page.locator(".movie-grid .movie-card").first.click()
        page.wait_for_selector("#movie-log-form #review-lists-section", timeout=6000)
        page.wait_for_selector("#quick-rewatch-pill-btn", timeout=6000)
        self._assert_layout_clean(page, f"{name}:movie_review_modal")
        page.click("#movie-modal-close")
        page.wait_for_timeout(150)

        page.click("#user-menu-trigger")
        page.wait_for_selector("#user-menu-dropdown:not([hidden])")
        page.click("#menu-ticket-portals")
        page.wait_for_selector('[data-portal-card="bookmyshow"]', timeout=6000)
        page.wait_for_selector('[data-portal-card="district"]', timeout=6000)
        self._assert_layout_clean(page, f"{name}:ticket_portals_modal")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_07_ticket_portals.png"))
        page.click("#form-modal-close")
        page.wait_for_timeout(150)

        page.click("#user-menu-trigger")
        page.wait_for_selector("#user-menu-dropdown:not([hidden])")
        page.click("#menu-profile")
        page.wait_for_selector("#change-password-form")
        self._assert_layout_clean(page, f"{name}:profile_modal")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_04_profile_modal.png"))
        page.click("#form-modal-close")
        page.wait_for_timeout(150)

        # 4. Navigation across Watchlist, Diary & Spend (Dynamic Year Dropdown), Lists & Cinema Wrapped
        nav_prefix = ".mobile-nav-btn" if uses_mobile_nav else ".nav-btn"

        page.click(f'{nav_prefix}[data-nav="watchlist"]')
        page.wait_for_selector("#wl-import-csv-btn")
        self._assert_layout_clean(page, f"{name}:watchlist")

        page.click(f'{nav_prefix}[data-nav="diary"]')
        page.wait_for_selector("#diary-year-select")
        page.wait_for_selector(".diary-table")
        self._assert_layout_clean(page, f"{name}:diary")
        page.select_option("#diary-year-select", "2026")
        page.wait_for_function("() => document.querySelector('.diary-summary-strip')?.textContent.includes('2026 Box-Office Spend')")
        self._assert_layout_clean(page, f"{name}:diary_2026")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_05_diary.png"))
        page.select_option("#diary-year-select", "")
        page.wait_for_selector(".diary-table")

        page.click(f'{nav_prefix}[data-nav="lists"]')
        page.wait_for_selector(".lists-grid")
        self._assert_layout_clean(page, f"{name}:lists")

        page.locator(".list-card").first.click()
        page.wait_for_selector(".list-detail-item")
        self._assert_layout_clean(page, f"{name}:list_detail")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_06_list_detail.png"))

        # 5. Annual Cinema Wrapped Hub (Countdown Gate + Complete 35mm Poster Card)
        page.click(f'{nav_prefix}[data-nav="wrapped"]')
        page.wait_for_selector("#wrapped-year-select", timeout=8000)
        if page.locator("#wrapped-lock-gate").count() > 0:
            self._assert_layout_clean(page, f"{name}:wrapped_countdown")
            page.click("#wrapped-preview-btn")
        page.wait_for_selector('[data-cw-card="movie-count"]', timeout=8000)
        self._assert_layout_clean(page, f"{name}:wrapped_count_card")
        page.click('.cw-slide-chip[data-cw-slide="6"]')
        page.wait_for_selector('[data-cw-card="complete"]', timeout=6000)
        page.wait_for_timeout(200)
        self._assert_layout_clean(page, f"{name}:wrapped_complete_card")
        if save_shots:
            page.locator('[data-cw-card="complete"]').scroll_into_view_if_needed()
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_10_wrapped_complete.png"))

        # 6. Trigger 30-min inactivity auto-logout -> safe reset into unauthenticated main page with dead-emoji modal + top banner
        page.wait_for_load_state("networkidle")
        page.evaluate(
            """() => {
                localStorage.setItem('cinewrapped_last_activity', String(Date.now() - 31 * 60 * 1000));
                if (typeof window.__cwCheckIdleNow === 'function') window.__cwCheckIdleNow();
            }"""
        )
        page.wait_for_selector("#session-ended-modal", timeout=8000)
        page.wait_for_selector("#logout-info-banner", timeout=8000)
        page.wait_for_selector("#header-login-btn", timeout=8000)
        self.assertIn("Logged out of cinema!", page.locator("#session-ended-modal").inner_text())
        self.assertIn("Click here to relogin", page.locator("#session-ended-modal").inner_text())
        self._assert_layout_clean(page, f"{name}:idle_logout_modal")
        if save_shots:
            page.screenshot(path=str(SCREENSHOT_DIR / f"resp_{name}_09_idle_logout_modal.png"))
        page.click("#session-guest-btn")
        page.wait_for_timeout(150)
        self.assertTrue(page.locator("#logout-info-banner").is_visible())
        self._assert_layout_clean(page, f"{name}:logout_banner")

        # Check zero broken images on final check
        broken = page.evaluate(
            """() => Array.from(document.querySelectorAll('img'))
                .filter(i => i.complete && i.naturalWidth === 0)
                .map(i => i.src)"""
        )
        self.assertEqual(broken, [], f"[{name}] Broken images found: {broken}")

        page.close()
        self.assertEqual(errors, [], f"[{name}] Console/page errors: {errors}")

    def test_01_mobile_se_375x812(self) -> None:
        self._run_viewport_suite("mobile_se", 375, 812, True)

    def test_02_mobile_standard_390x844(self) -> None:
        self._run_viewport_suite("mobile_std", 390, 844, True)

    def test_03_tablet_portrait_768x1024(self) -> None:
        self._run_viewport_suite("tablet_portrait", 768, 1024, True)

    def test_04_tablet_landscape_1024x768(self) -> None:
        self._run_viewport_suite("tablet_landscape", 1024, 768, False)


if __name__ == "__main__":
    unittest.main()
