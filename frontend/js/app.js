/**
 * CineWrapped — Main SPA Controller (Pure OLED Black)
 * - Pure #000000 Black Theme with 3 Curated Cinema Accents: Crimson Red (Default), Ember Orange, Cinema Gold
 * - Live Date-Accurate New Releases & Upcoming Films Horizontal Auto-Scrolling Poster Carousel (2020–2027+ Auto-Sync)
 * - Top-Bar Expanding Search & Filter Popup: Results stay RIGHT INSIDE the dimmed popup (with Actor Filter & Sort by Actor!)
 * - Profile Menu & Modal: Profile Picture, Change Password, Currency, Connect BookMyShow & District Ticket Sync, Sign Out
 * - Unified "Cinema Loading" Circular Loader across all pages & modals
 * - Clean 4-Tab Navigation (Movies, Watchlist + Letterboxd CSV Import, Diary & Spend, Lists)
 */

import { api, setSessionExpiredCallback } from "./api.js?v=13";
import {
  ICONS,
  attachTheatreAutocomplete,
  closeAllModals,
  isAnyModalOpen,
  movieCardHTML,
  openAuthModal,
  openCustomMovieModal,
  openLetterboxdImportModal,
  openListFormModal,
  openMovieModal,
  openProfileModal,
  openSessionEndedModal,
  openTicketPortalsModal,
  renderCinemaLoader,
  setAuthSuccessCallback,
  setLogoutCallback,
  setRefreshCallback,
  showToast,
  syncActorDatalist,
  syncTheatreDatalist,
} from "./components.js?v=13";
import { initPosterLoader } from "./posterLoader.js?v=13";
import {
  esc,
  formatMoney,
  formatReleaseDate,
  formatStarsText,
  renderYearSelectOptions,
  state,
  userInitials,
} from "./state.js?v=13";
import { renderWrappedView, stopWrappedTimers } from "./wrapped.js?v=13";

const mainEl = document.getElementById("app-main");
let _carouselInterval = null;

function stopCarouselAutoScroll() {
  if (_carouselInterval) {
    clearInterval(_carouselInterval);
    _carouselInterval = null;
  }
}

/* --------------------------------------------------------------------------
   Accent Theme Switcher (Constant Pure OLED Black — Red, Orange, Gold)
   -------------------------------------------------------------------------- */

function applyAccent(accentName) {
  const valid = ["crimson", "ember", "gold"];
  const chosen = valid.includes(accentName) ? accentName : "crimson";
  document.documentElement.dataset.accent = chosen;
  try {
    localStorage.setItem("cinewrapped_accent", chosen);
  } catch {
    // ignore storage failures
  }
  document.querySelectorAll("[data-set-accent]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.setAccent === chosen);
  });
}

/* --------------------------------------------------------------------------
   30-Minute Inactivity Auto-Logout & Clean Main-Page Unauthenticated Reload
   -------------------------------------------------------------------------- */

const IDLE_ACTIVITY_KEY = "cinewrapped_last_activity";
const LOGOUT_NOTICE_KEY = "cinewrapped_logout_notice";
const LOGOUT_BROADCAST_KEY = "cinewrapped_logout_broadcast";
const KEEPALIVE_PING_INTERVAL_MS = 5 * 60 * 1000; // Refresh sliding cookie at most once per 5 min

let _idleCheckInterval = null;
let _lastActivityWrite = 0;
let _lastServerPing = 0;
let _logoutInFlight = false;

function getIdleTimeoutMs() {
  const override = Number(window.__CW_IDLE_TIMEOUT_MS);
  if (Number.isFinite(override) && override > 0) return override;
  return state.sessionIdleTimeoutMs || 30 * 60 * 1000;
}

function recordUserActivity(force = false) {
  if (!state.user || _logoutInFlight) return;
  const now = Date.now();
  if (!force && now - _lastActivityWrite < 4000) return;
  _lastActivityWrite = now;
  try {
    localStorage.setItem(IDLE_ACTIVITY_KEY, String(now));
  } catch {
    // ignore storage errors
  }
  if (now - _lastServerPing >= KEEPALIVE_PING_INTERVAL_MS) {
    _lastServerPing = now;
    api.pingSession().catch(() => {});
  }
}

function getLastActivityMs() {
  try {
    const raw = Number(localStorage.getItem(IDLE_ACTIVITY_KEY));
    if (Number.isFinite(raw) && raw > 0) return raw;
  } catch {
    // ignore
  }
  return _lastActivityWrite || Date.now();
}

function setRouteHash(hashFragment) {
  const clean = String(hashFragment || "movies").replace(/^#/, "");
  const nextHash = `#${clean}`;
  try {
    const safeUrl = `${window.location.pathname}${window.location.search}${nextHash}`;
    if (window.location.hash !== nextHash) {
      history.replaceState(null, "", safeUrl);
    }
  } catch {
    try {
      window.location.hash = clean;
    } catch {
      // ignore sandboxed hash errors
    }
  }
}

export async function performLogout({ reason = "manual", skipServer = false } = {}) {
  if (_logoutInFlight) return;
  _logoutInFlight = true;
  stopCarouselAutoScroll();
  stopWrappedTimers();
  if (_idleCheckInterval) {
    clearInterval(_idleCheckInterval);
    _idleCheckInterval = null;
  }

  // Close any open dropdowns, search popup, or modals immediately
  const dropdown = document.getElementById("user-menu-dropdown");
  if (dropdown) dropdown.hidden = true;
  try {
    closeSearchOverlay();
  } catch {
    // ignore if called pre-init
  }
  closeAllModals();

  // Show unified Cinema Loading transition while resetting to unauthenticated guest view
  if (mainEl) {
    mainEl.innerHTML = `<div class="container" style="padding:72px 0;">${renderCinemaLoader()}</div>`;
  }

  try {
    localStorage.removeItem(IDLE_ACTIVITY_KEY);
    sessionStorage.setItem(LOGOUT_NOTICE_KEY, JSON.stringify({ reason, ts: Date.now() }));
    localStorage.setItem(LOGOUT_BROADCAST_KEY, JSON.stringify({ reason, ts: Date.now() }));
  } catch {
    // ignore storage errors
  }

  if (!skipServer) {
    try {
      await api.logout();
    } catch {
      // still clear client state & reset into unauthenticated view
    }
  }

  // Completely reset all authenticated client state
  state.user = null;
  state.stats = null;
  state.lists = [];
  state.wrappedPreview = false;
  state.wrappedCardIndex = 0;
  state.activeListId = null;
  state.filters.page = 1;
  state.logoutNotice = { reason, ts: Date.now() };
  state.route = "movies";

  // Keep proxy subpath & query tokens intact (never rewrite to bare "/#movies"!)
  setRouteHash("movies");
  updateHeader();

  // Re-fetch fresh unauthenticated home feed & verify guest session from backend
  try {
    const [me, homeData] = await Promise.all([
      api.getMe("").catch(() => ({ user: null })),
      api.getHome("").catch(() => null),
    ]);
    if (me && me.user === null) {
      state.user = null;
      state.stats = null;
    }
    if (homeData) {
      state.carousel.new_releases = homeData.new_releases || [];
      state.carousel.upcoming = homeData.upcoming || [];
      if (homeData.wrapped_status) state.wrappedStatus = homeData.wrapped_status;
    }
  } catch {
    // renderMoviesView will fetch cleanly if needed
  }

  // Consume one-shot notice once displayed in-place (leave 15s grace only if hard-reloaded immediately)
  _logoutInFlight = false;
  updateHeader();
  await renderMoviesView();
  window.scrollTo({ top: 0, behavior: "instant" });

  const toastRegion = document.getElementById("toast-region");
  if (toastRegion) toastRegion.innerHTML = "";

  if (reason === "idle") {
    showToast("💀 Inactive for 30 min — Logged out of cinema!");
    openSessionEndedModal("idle");
  } else {
    showToast("🎬 Logged out of cinema! Click here to relogin anytime.");
  }
}

function checkIdleExpirationNow() {
  if (!state.user || _logoutInFlight) return false;
  const elapsed = Date.now() - getLastActivityMs();
  if (elapsed >= getIdleTimeoutMs()) {
    performLogout({ reason: "idle" });
    return true;
  }
  return false;
}

function startInactivityWatchdog() {
  if (_idleCheckInterval) {
    clearInterval(_idleCheckInterval);
    _idleCheckInterval = null;
  }
  if (!state.user) return;
  _lastServerPing = Date.now();
  recordUserActivity(true);
  _idleCheckInterval = setInterval(checkIdleExpirationNow, 10_000);
}

function initInactivityListeners() {
  const onGesture = () => recordUserActivity(false);
  ["pointerdown", "keydown", "touchstart", "click"].forEach((ev) => {
    window.addEventListener(ev, onGesture, { passive: true });
  });
  window.addEventListener("mousemove", onGesture, { passive: true });
  window.addEventListener("scroll", onGesture, { passive: true });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && state.user) {
      if (!checkIdleExpirationNow()) {
        recordUserActivity(false);
      }
    }
  });
  window.addEventListener("focus", () => {
    if (state.user) checkIdleExpirationNow();
  });

  // Sync logout immediately across multiple browser tabs
  window.addEventListener("storage", (e) => {
    if (e.key === LOGOUT_BROADCAST_KEY && e.newValue && state.user && !_logoutInFlight) {
      let reason = "manual";
      try {
        reason = JSON.parse(e.newValue)?.reason || "manual";
      } catch {
        // ignore
      }
      performLogout({ reason, skipServer: true });
    }
  });

  // Clean hook for automated testing of 30-min idle trigger without waiting 30 real minutes
  window.__cwCheckIdleNow = checkIdleExpirationNow;
}

function consumePendingLogoutNotice() {
  try {
    const raw = sessionStorage.getItem(LOGOUT_NOTICE_KEY);
    if (!raw) return null;
    sessionStorage.removeItem(LOGOUT_NOTICE_KEY);
    const parsed = JSON.parse(raw);
    if (parsed && parsed.reason && Date.now() - Number(parsed.ts || 0) < 60_000) {
      return parsed;
    }
  } catch {
    // ignore
  }
  return null;
}

/* --------------------------------------------------------------------------
   Avatar Helper (Optional Uploaded Picture or Crisp Initials)
   -------------------------------------------------------------------------- */

function renderAvatarContent(user) {
  if (user?.avatar_url) {
    return `<img src="${esc(user.avatar_url)}" alt="${esc(user.name)}" />`;
  }
  return esc(userInitials(user?.name || "U"));
}

/* --------------------------------------------------------------------------
   Top-Bar Expanding Search, Actor Filter/Sort & In-Popup Results Overlay
   -------------------------------------------------------------------------- */

const searchOverlayEl = document.getElementById("search-overlay");
const overlayInputEl = document.getElementById("overlay-search-input");
const overlayClearBtn = document.getElementById("overlay-clear-query");
const overlayCloseBtn = document.getElementById("close-search-overlay");
const overlaySuggestPanel = document.getElementById("overlay-suggest-panel");
const overlaySuggestStatus = document.getElementById("overlay-suggest-status");
const overlaySuggestList = document.getElementById("overlay-suggest-list");
const overlayFilterForm = document.getElementById("overlay-filter-form");
const overlayResultsPanel = document.getElementById("overlay-results-panel");
const overlayResultsSummary = document.getElementById("overlay-results-summary");
const overlayResultsBody = document.getElementById("overlay-results-body");

let _suggestTimer = null;
let _suggestSeq = 0;
let _resultsSeq = 0;
let _currentSuggestions = [];
let _highlightIdx = -1;

// Independent search state inside the dimmed popup (so results STAY inside the popup!)
const popupSearch = {
  q: "",
  actor: "",
  language: "",
  country: "",
  industry: "",
  year: "",
  date_from: "",
  date_to: "",
  sort: "popularity",
  page: 1,
  hasSearched: false,
};

const OVERLAY_INDUSTRY_OPTIONS = [
  { value: "", label: "All Industries" },
  { value: "indian", label: "All Indian Cinema" },
  { value: "Tollywood", label: "Tollywood (Telugu)" },
  { value: "Bollywood", label: "Bollywood (Hindi)" },
  { value: "Kollywood", label: "Kollywood (Tamil)" },
  { value: "Mollywood", label: "Mollywood (Malayalam)" },
  { value: "Sandalwood", label: "Sandalwood (Kannada)" },
  { value: "Regional Indian", label: "Regional Indian (Marathi / Bengali / Punjabi / Gujarati)" },
  { value: "World", label: "Hollywood & World" },
];

function populateOverlaySelects() {
  const langSel = document.getElementById("of-language");
  const countrySel = document.getElementById("of-country");
  const indSel = document.getElementById("of-industry");

  if (langSel) {
    langSel.innerHTML = [
      `<option value="">All Languages</option>`,
      ...(state.meta.languages || []).map((l) => `<option value="${l.code}">${esc(l.name)}</option>`),
    ].join("");
  }
  if (countrySel) {
    countrySel.innerHTML = [
      `<option value="">All Countries</option>`,
      ...(state.meta.countries || []).map((c) => `<option value="${c.code}">${esc(c.name)}</option>`),
    ].join("");
  }
  if (indSel) {
    indSel.innerHTML = OVERLAY_INDUSTRY_OPTIONS.map(
      (opt) => `<option value="${esc(opt.value)}">${esc(opt.label)}</option>`
    ).join("");
  }
}

function syncOverlayInputsFromPopupState() {
  if (overlayInputEl) overlayInputEl.value = popupSearch.q || "";
  if (overlayClearBtn) overlayClearBtn.hidden = !popupSearch.q;

  const setVal = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.value = val || "";
  };
  setVal("of-actor", popupSearch.actor);
  setVal("of-language", popupSearch.language);
  setVal("of-country", popupSearch.country);
  setVal("of-industry", popupSearch.industry);
  setVal("of-year", popupSearch.year);
  setVal("of-date-from", popupSearch.date_from);
  setVal("of-date-to", popupSearch.date_to);
  setVal("of-sort", popupSearch.sort || "popularity");
}

function readPopupStateFromDOM() {
  popupSearch.q = (overlayInputEl?.value || "").trim();
  popupSearch.actor = (document.getElementById("of-actor")?.value || "").trim();
  popupSearch.language = document.getElementById("of-language")?.value || "";
  popupSearch.country = document.getElementById("of-country")?.value || "";
  popupSearch.industry = document.getElementById("of-industry")?.value || "";
  popupSearch.year = (document.getElementById("of-year")?.value || "").trim();
  popupSearch.date_from = document.getElementById("of-date-from")?.value || "";
  popupSearch.date_to = document.getElementById("of-date-to")?.value || "";
  popupSearch.sort = document.getElementById("of-sort")?.value || "popularity";
}

function isSearchOverlayOpen() {
  return Boolean(searchOverlayEl && !searchOverlayEl.hidden);
}

export function openSearchOverlay() {
  if (!searchOverlayEl) return;
  closeAllModals();
  const dropdown = document.getElementById("user-menu-dropdown");
  if (dropdown) dropdown.hidden = true;

  populateOverlaySelects();
  syncOverlayInputsFromPopupState();

  searchOverlayEl.hidden = false;
  document.body.style.overflow = "hidden";

  if (overlayInputEl) {
    overlayInputEl.focus();
    overlayInputEl.select();
    if (overlayInputEl.value.trim()) {
      triggerOverlaySuggestions();
    } else if (overlaySuggestPanel) {
      overlaySuggestPanel.hidden = true;
    }
  }
  if (popupSearch.hasSearched) {
    fetchOverlayResults(popupSearch.page);
  }
}

export function closeSearchOverlay() {
  if (!searchOverlayEl || searchOverlayEl.hidden) return;
  clearTimeout(_suggestTimer);
  _suggestSeq++;
  searchOverlayEl.hidden = true;
  if (!isAnyModalOpen()) {
    document.body.style.overflow = "";
  }
}

function updateOverlayHighlight() {
  if (!overlaySuggestList) return;
  overlaySuggestList.querySelectorAll(".suggest-item").forEach((el, idx) => {
    const isActive = idx === _highlightIdx;
    el.classList.toggle("highlighted", isActive);
    if (isActive) el.scrollIntoView({ block: "nearest" });
  });
}

async function selectOverlaySuggestion(item) {
  if (!item) return;
  // Keep search overlay open underneath so closing Movie Detail returns to user's search!
  if (!item.external && item.id) {
    openMovieModal(item.id);
    return;
  }

  try {
    showToast(`Loading "${item.title}" details…`);
    const res = await api.resolveExternalMovie({
      title: item.title,
      release_date: item.release_date || "",
      release_year: item.release_year || null,
      language: item.language || "en",
      country: item.country || "US",
      director: item.director || "",
      genres: item.genres || ["Drama"],
      runtime: item.runtime || null,
      overview: item.overview || "",
      poster_url: item.poster_url || "",
      raw_poster_url: item.raw_poster_url || "",
      wiki_slug: item.wiki_slug || "",
      source: item.source || "external",
    });
    openMovieModal(res.movie.id);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderOverlaySuggestions(items, term) {
  _currentSuggestions = items;
  _highlightIdx = -1;
  if (!overlaySuggestPanel || !overlaySuggestList) return;

  if (!items.length) {
    if (overlaySuggestStatus) {
      overlaySuggestStatus.textContent = `No instant title match for "${term}"`;
    }
    overlaySuggestList.innerHTML = `
      <div style="padding:14px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <span class="field-hint">Press Enter to search full catalog &amp; live APIs right inside this popup, or add manually.</span>
        <button type="button" class="btn btn-secondary btn-sm" id="suggest-empty-add-btn">+ Add Manually</button>
      </div>
    `;
    overlaySuggestList.querySelector("#suggest-empty-add-btn")?.addEventListener("click", () => {
      openCustomMovieModal();
    });
    overlaySuggestPanel.hidden = false;
    return;
  }

  const liveCount = items.filter((s) => s.external).length;
  if (overlaySuggestStatus) {
    overlaySuggestStatus.textContent =
      liveCount > 0
        ? `${items.length} matching films (Catalog + Live Movie APIs)`
        : `${items.length} matching films`;
  }

  overlaySuggestList.innerHTML = items
    .map((s, idx) => {
      const thumbHtml = s.poster_url
        ? `<img class="suggest-thumb" src="${esc(s.poster_url)}" alt="" decoding="async" />`
        : `<div class="suggest-thumb" style="display:flex;align-items:center;justify-content:center;font-size:0.65rem;color:var(--ink-muted);">FILM</div>`;

      const metaParts = [
        s.release_year || "TBA",
        s.language_name || (s.language ? s.language.toUpperCase() : ""),
        s.director || s.country_name || "",
      ].filter(Boolean);

      return `
        <button type="button" class="suggest-item" data-suggest-idx="${idx}" role="option">
          ${thumbHtml}
          <div style="min-width:0;">
            <div class="suggest-title">${esc(s.title)}</div>
            <div class="suggest-meta">${esc(metaParts.join(" · "))}</div>
          </div>
          <span class="suggest-badge ${s.external ? "live" : ""}">${s.external ? "Live API" : "Catalog"}</span>
        </button>
      `;
    })
    .join("");

  overlaySuggestPanel.hidden = false;

  overlaySuggestList.querySelectorAll("[data-suggest-idx]").forEach((btn) => {
    btn.addEventListener("click", () => selectOverlaySuggestion(items[Number(btn.dataset.suggestIdx)]));
  });
}

function triggerOverlaySuggestions() {
  clearTimeout(_suggestTimer);
  const val = (overlayInputEl?.value || "").trim();
  if (overlayClearBtn) overlayClearBtn.hidden = !val;

  if (!val) {
    _currentSuggestions = [];
    _highlightIdx = -1;
    if (overlaySuggestPanel) overlaySuggestPanel.hidden = true;
    return;
  }

  if (overlaySuggestPanel) overlaySuggestPanel.hidden = false;
  if (overlaySuggestStatus) overlaySuggestStatus.textContent = `Searching catalog & live APIs for "${val}"…`;

  const reqSeq = ++_suggestSeq;
  const actor = (document.getElementById("of-actor")?.value || "").trim();
  const language = document.getElementById("of-language")?.value || "";
  const country = document.getElementById("of-country")?.value || "";
  const year = document.getElementById("of-year")?.value.trim() || "";

  _suggestTimer = setTimeout(async () => {
    try {
      const res = await api.suggestMovies({
        q: val,
        actor,
        language,
        country,
        year,
        include_live: "true",
      });
      if (reqSeq !== _suggestSeq || (overlayInputEl?.value || "").trim() !== val) return;
      renderOverlaySuggestions(res.suggestions || [], val);
    } catch {
      if (reqSeq === _suggestSeq && overlaySuggestStatus) {
        overlaySuggestStatus.textContent = "Search unavailable — press Enter to retry";
      }
    }
  }, 120);
}

/**
 * Render full search & filter results RIGHT INSIDE the dimmed Search Popup
 * (never redirects user away to the homepage!).
 */
async function fetchOverlayResults(page = 1) {
  if (!overlayResultsPanel || !overlayResultsBody) return;
  readPopupStateFromDOM();
  popupSearch.page = page;
  popupSearch.hasSearched = true;
  updateSearchTriggerBadge();

  // Hide compact autocomplete list once full visual poster results load below
  if (overlaySuggestPanel) overlaySuggestPanel.hidden = true;

  overlayResultsPanel.hidden = false;
  if (overlayResultsSummary) {
    overlayResultsSummary.textContent = popupSearch.q || popupSearch.actor
      ? `Searching "${popupSearch.q || popupSearch.actor}" across catalog & live APIs…`
      : "Filtering movies…";
  }
  overlayResultsBody.innerHTML = renderCinemaLoader(true);

  const seq = ++_resultsSeq;
  try {
    const data = await api.searchMovies({
      q: popupSearch.q,
      actor: popupSearch.actor,
      industry: popupSearch.industry,
      language: popupSearch.language,
      country: popupSearch.country,
      year: popupSearch.year,
      date_from: popupSearch.date_from,
      date_to: popupSearch.date_to,
      sort: popupSearch.sort,
      page: popupSearch.page,
      limit: 25,
    });
    if (seq !== _resultsSeq) return;

    const movies = data.results || [];
    const lookup = new Map(movies.map((m) => [m.id, m]));

    if (overlayResultsSummary) {
      const sortLabelMap = {
        actor_asc: " · Sorted by Actor (A–Z)",
        actor_desc: " · Sorted by Actor (Z–A)",
        release_desc: " · Newest First",
        release_asc: " · Oldest First",
        rating_desc: " · Highest Rated",
        title_asc: " · Title A–Z",
      };
      const sortNote = sortLabelMap[popupSearch.sort] || "";
      overlayResultsSummary.textContent =
        movies.length > 0
          ? `Showing ${movies.length} of ${data.total} matching movies${sortNote}`
          : "0 movies matched your filter";
    }

    if (!movies.length) {
      overlayResultsBody.innerHTML = `
        <div class="empty-state" style="padding:32px 18px;">
          <h3>No movies matched this filter</h3>
          <p>Try broadening your actor, year, or language filter, or add this movie manually.</p>
          <button type="button" class="btn btn-primary btn-sm" id="popup-empty-add-btn">+ Add Movie Manually</button>
        </div>
      `;
      overlayResultsBody.querySelector("#popup-empty-add-btn")?.addEventListener("click", () => openCustomMovieModal());
      return;
    }

    overlayResultsBody.innerHTML = `
      <div class="overlay-movie-grid">
        ${movies.map((m) => movieCardHTML(m, { showActors: true })).join("")}
      </div>
      ${
        data.total_pages > 1
          ? `
        <div class="pagination" style="margin-top:20px;">
          <button type="button" class="btn btn-secondary btn-sm" id="popup-pg-prev" ${data.page <= 1 ? "disabled" : ""}>← Previous</button>
          <span class="field-hint">Page ${data.page} of ${data.total_pages}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="popup-pg-next" ${data.page >= data.total_pages ? "disabled" : ""}>Next →</button>
        </div>
      `
          : ""
      }
    `;

    overlayResultsBody.querySelector("#popup-pg-prev")?.addEventListener("click", () => {
      fetchOverlayResults(Math.max(1, data.page - 1));
      overlayResultsBody.scrollTop = 0;
    });
    overlayResultsBody.querySelector("#popup-pg-next")?.addEventListener("click", () => {
      fetchOverlayResults(Math.min(data.total_pages, data.page + 1));
      overlayResultsBody.scrollTop = 0;
    });

    bindMovieCards(overlayResultsBody, lookup);
  } catch (err) {
    if (seq !== _resultsSeq) return;
    overlayResultsBody.innerHTML = `<div class="empty-state" style="padding:28px;"><h3>Search failed</h3><p>${esc(err.message)}</p></div>`;
  }
}

function updateSearchTriggerBadge() {
  const labelEl = document.querySelector("#open-search-btn .nav-search-label");
  if (!labelEl) return;
  const activeCount = [
    popupSearch.q,
    popupSearch.actor,
    popupSearch.language,
    popupSearch.country,
    popupSearch.industry,
    popupSearch.year,
    popupSearch.date_from,
    popupSearch.date_to,
  ].filter(Boolean).length;

  if (popupSearch.q) {
    labelEl.textContent = popupSearch.q.length > 14 ? `${popupSearch.q.slice(0, 14)}…` : popupSearch.q;
  } else if (popupSearch.actor) {
    labelEl.textContent = popupSearch.actor.length > 14 ? `${popupSearch.actor.slice(0, 14)}…` : popupSearch.actor;
  } else if (activeCount > 0) {
    labelEl.textContent = `Filters (${activeCount})`;
  } else {
    labelEl.textContent = "Search";
  }
}

function initSearchOverlay() {
  document.getElementById("open-search-btn")?.addEventListener("click", openSearchOverlay);
  overlayCloseBtn?.addEventListener("click", closeSearchOverlay);

  searchOverlayEl?.addEventListener("click", (e) => {
    if (e.target === searchOverlayEl) closeSearchOverlay();
  });

  overlayClearBtn?.addEventListener("click", () => {
    if (overlayInputEl) {
      overlayInputEl.value = "";
      overlayInputEl.focus();
    }
    popupSearch.q = "";
    overlayClearBtn.hidden = true;
    _currentSuggestions = [];
    _highlightIdx = -1;
    if (overlaySuggestPanel) overlaySuggestPanel.hidden = true;
    updateSearchTriggerBadge();
  });

  document.getElementById("overlay-clear-results")?.addEventListener("click", () => {
    popupSearch.hasSearched = false;
    if (overlayResultsPanel) overlayResultsPanel.hidden = true;
    if (overlayResultsBody) overlayResultsBody.innerHTML = "";
  });

  overlayInputEl?.addEventListener("input", triggerOverlaySuggestions);

  overlayInputEl?.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" && _currentSuggestions.length) {
      e.preventDefault();
      _highlightIdx = (_highlightIdx + 1) % _currentSuggestions.length;
      updateOverlayHighlight();
    } else if (e.key === "ArrowUp" && _currentSuggestions.length) {
      e.preventDefault();
      _highlightIdx = (_highlightIdx - 1 + _currentSuggestions.length) % _currentSuggestions.length;
      updateOverlayHighlight();
    } else if (e.key === "Enter") {
      if (_highlightIdx >= 0 && _currentSuggestions[_highlightIdx]) {
        e.preventDefault();
        selectOverlaySuggestion(_currentSuggestions[_highlightIdx]);
      } else {
        e.preventDefault();
        fetchOverlayResults(1);
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      closeSearchOverlay();
    }
  });

  // Live re-query right inside popup whenever any filter or sort (including Actor Sort!) changes
  const actorInput = document.getElementById("of-actor");
  let actorTimer = null;
  actorInput?.addEventListener("input", () => {
    clearTimeout(actorTimer);
    actorTimer = setTimeout(() => {
      if (actorInput.value.trim().length >= 2 || popupSearch.hasSearched) {
        fetchOverlayResults(1);
      }
    }, 260);
  });

  document.getElementById("of-language")?.addEventListener("change", () => {
    const indSel = document.getElementById("of-industry");
    if (document.getElementById("of-language").value && indSel) indSel.value = "";
    fetchOverlayResults(1);
  });
  document.getElementById("of-country")?.addEventListener("change", () => {
    const indSel = document.getElementById("of-industry");
    if (document.getElementById("of-country").value && indSel) indSel.value = "";
    fetchOverlayResults(1);
  });
  document.getElementById("of-industry")?.addEventListener("change", () => {
    if (document.getElementById("of-industry").value) {
      const l = document.getElementById("of-language");
      const c = document.getElementById("of-country");
      if (l) l.value = "";
      if (c) c.value = "";
    }
    fetchOverlayResults(1);
  });
  ["of-year", "of-date-from", "of-date-to", "of-sort"].forEach((id) => {
    document.getElementById(id)?.addEventListener("change", () => fetchOverlayResults(1));
  });

  overlayFilterForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    fetchOverlayResults(1);
  });

  document.getElementById("of-reset-btn")?.addEventListener("click", () => {
    Object.assign(popupSearch, {
      q: "",
      actor: "",
      industry: "",
      language: "",
      country: "",
      year: "",
      date_from: "",
      date_to: "",
      sort: "popularity",
      page: 1,
      hasSearched: false,
    });
    syncOverlayInputsFromPopupState();
    _currentSuggestions = [];
    _highlightIdx = -1;
    if (overlaySuggestPanel) overlaySuggestPanel.hidden = true;
    if (overlayResultsPanel) overlayResultsPanel.hidden = true;
    if (overlayResultsBody) overlayResultsBody.innerHTML = "";
    updateSearchTriggerBadge();
    overlayInputEl?.focus();
  });

  document.getElementById("of-add-movie-btn")?.addEventListener("click", () => {
    openCustomMovieModal();
  });
}

/* --------------------------------------------------------------------------
   Bulletproof Direct Click Navigation
   -------------------------------------------------------------------------- */

function navigate(route, listId = null) {
  stopCarouselAutoScroll();
  stopWrappedTimers();
  closeSearchOverlay();
  const valid = ["movies", "watchlist", "diary", "lists", "list-detail", "wrapped"];
  state.route = valid.includes(route) ? route : "movies";
  state.activeListId = state.route === "list-detail" ? listId : null;

  const dropdown = document.getElementById("user-menu-dropdown");
  if (dropdown) dropdown.hidden = true;
  closeAllModals();

  const hashTarget = state.route === "list-detail" && listId ? `list/${listId}` : state.route;
  setRouteHash(hashTarget);

  updateHeader();
  renderCurrentRoute();
  window.scrollTo({ top: 0, behavior: "instant" });
}

document.addEventListener("click", (e) => {
  const accentBtn = e.target.closest("[data-set-accent]");
  if (accentBtn) {
    applyAccent(accentBtn.dataset.setAccent);
    return;
  }

  const navBtn = e.target.closest("[data-nav]");
  if (navBtn) {
    e.preventDefault();
    const target = navBtn.dataset.nav;
    const listId = navBtn.dataset.listId ? Number(navBtn.dataset.listId) : null;
    navigate(target, listId);
    return;
  }

  const dropdown = document.getElementById("user-menu-dropdown");
  if (dropdown && !dropdown.hidden && !e.target.closest("#auth-slot")) {
    dropdown.hidden = true;
  }
});

/* --------------------------------------------------------------------------
   Header & Profile Dropdown Controls
   -------------------------------------------------------------------------- */

function isWrappedWindowActive() {
  const ws = state.wrappedStatus || state.stats?.wrapped_status;
  if (ws && typeof ws.is_visible === "boolean") return ws.is_visible;
  if (ws && typeof ws.is_season_active === "boolean") return ws.is_season_active;
  const now = new Date();
  return now.getMonth() === 11 && now.getDate() >= 10 && now.getDate() <= 31;
}

function updateHeader() {
  const activeNav = state.route === "list-detail" ? "lists" : state.route;
  document.querySelectorAll(".nav-btn, .mobile-nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.nav === activeNav);
  });

  const wlCountEl = document.getElementById("nav-watchlist-count");
  if (wlCountEl) {
    const count = state.stats?.watchlist_count || 0;
    wlCountEl.textContent = String(count);
    wlCountEl.hidden = !state.user || count === 0;
  }

  const wrappedActive = isWrappedWindowActive();
  document.querySelectorAll('[data-nav="wrapped"]').forEach((btn) => {
    btn.hidden = !wrappedActive;
  });

  const wrPill = document.getElementById("nav-wrapped-pill");
  if (wrPill) {
    if (wrappedActive) {
      wrPill.textContent = "LIVE";
      wrPill.className = "nav-wrapped-pill is-live";
      wrPill.hidden = false;
    } else {
      wrPill.hidden = true;
    }
  }

  updateSearchTriggerBadge();

  const slot = document.getElementById("auth-slot");
  if (!slot) return;

  if (!state.user) {
    slot.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="header-login-btn">Sign In</button>
      <button type="button" class="btn btn-primary btn-sm" id="header-register-btn">Join Free</button>
    `;
    slot.querySelector("#header-login-btn").addEventListener("click", () => openAuthModal("login"));
    slot.querySelector("#header-register-btn").addEventListener("click", () => openAuthModal("register"));
    return;
  }

  const avatarHtml = renderAvatarContent(state.user);
  const connectedPortals = state.stats?.connected_portals || [];
  const portalBadgeText =
    connectedPortals.length === 2
      ? "BMS + District"
      : connectedPortals.includes("bookmyshow")
        ? "BMS On"
        : connectedPortals.includes("district")
          ? "District On"
          : "Setup";

  slot.innerHTML = `
    <button type="button" class="user-pill" id="user-menu-trigger" aria-expanded="false" aria-haspopup="menu">
      <span class="user-avatar">${avatarHtml}</span>
      <span>${esc(state.user.username)}</span>
    </button>
    <div class="user-menu" id="user-menu-dropdown" hidden role="menu">
      <div class="user-menu-header">
        <span class="user-avatar" style="width:36px;height:36px;font-size:0.82rem;">${avatarHtml}</span>
        <div style="min-width:0;">
          <div class="user-menu-name" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(state.user.name)}</div>
          <div class="user-menu-handle">@${esc(state.user.username)} · ${esc(state.user.preferred_currency)}</div>
        </div>
      </div>
      <button type="button" class="user-menu-btn" id="menu-profile"><span>Profile &amp; Picture</span></button>
      <button type="button" class="user-menu-btn" id="menu-password"><span>Change Password</span></button>
      <button type="button" class="user-menu-btn" id="menu-currency"><span>Currency (${esc(state.user.preferred_currency)})</span></button>
      <div class="user-menu-divider"></div>
      <button type="button" class="user-menu-btn" id="menu-ticket-portals">
        <span>Connect BMS / District</span>
        <span class="menu-portal-pill ${connectedPortals.length ? "connected" : ""}">${esc(portalBadgeText)}</span>
      </button>
      <div class="user-menu-divider"></div>
      <button type="button" class="user-menu-btn" id="menu-add-movie"><span>+ Add Movie Manually</span></button>
      <button type="button" class="user-menu-btn" id="menu-new-list"><span>+ Create Custom List</span></button>
      <button type="button" class="user-menu-btn" id="menu-import-csv"><span>Import Letterboxd CSV</span></button>
      <div class="user-menu-divider"></div>
      <button type="button" class="user-menu-btn danger" id="menu-logout"><span>Sign Out</span></button>
    </div>
  `;

  const trigger = slot.querySelector("#user-menu-trigger");
  const dropdown = slot.querySelector("#user-menu-dropdown");

  trigger.addEventListener("click", (e) => {
    e.stopPropagation();
    const willOpen = dropdown.hidden;
    dropdown.hidden = !willOpen;
    trigger.setAttribute("aria-expanded", String(willOpen));
  });

  slot.querySelector("#menu-profile").addEventListener("click", () => {
    dropdown.hidden = true;
    openProfileModal("profile");
  });
  slot.querySelector("#menu-password").addEventListener("click", () => {
    dropdown.hidden = true;
    openProfileModal("password");
  });
  slot.querySelector("#menu-currency").addEventListener("click", () => {
    dropdown.hidden = true;
    openProfileModal("currency");
  });
  slot.querySelector("#menu-ticket-portals").addEventListener("click", () => {
    dropdown.hidden = true;
    openTicketPortalsModal();
  });
  slot.querySelector("#menu-add-movie").addEventListener("click", () => {
    dropdown.hidden = true;
    openCustomMovieModal();
  });
  slot.querySelector("#menu-new-list").addEventListener("click", () => {
    dropdown.hidden = true;
    openListFormModal();
  });
  slot.querySelector("#menu-import-csv").addEventListener("click", () => {
    dropdown.hidden = true;
    openLetterboxdImportModal("watchlist");
  });
  slot.querySelector("#menu-logout").addEventListener("click", async () => {
    dropdown.hidden = true;
    await performLogout({ reason: "manual" });
  });
}

/* --------------------------------------------------------------------------
   Shared Movie Card Binding
   -------------------------------------------------------------------------- */

function bindMovieCards(root, movieLookup = new Map()) {
  root.querySelectorAll(".movie-card").forEach((card) => {
    const movieId = Number(card.dataset.movieId);

    card.addEventListener("click", (e) => {
      const quickBtn = e.target.closest("[data-quick-action]");
      if (quickBtn) {
        e.stopPropagation();
        handleQuickAction(quickBtn.dataset.quickAction, movieId, movieLookup.get(movieId));
        return;
      }
      openMovieModal(movieId);
    });

    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openMovieModal(movieId);
      }
    });
  });
}

async function handleQuickAction(action, movieId, movieObj) {
  if (!state.user) {
    openAuthModal("login", () => {
      if (isSearchOverlayOpen() && popupSearch.hasSearched) fetchOverlayResults(popupSearch.page);
      renderCurrentRoute();
    });
    return;
  }

  if (action === "watched") {
    openMovieModal(movieId, { precheckWatched: true });
    return;
  }

  try {
    if (action === "watchlist") {
      const currentlyIn = Boolean(movieObj?.user_state?.in_watchlist);
      const res = currentlyIn
        ? await api.removeFromWatchlist(movieId)
        : await api.addToWatchlist(movieId);
      state.stats = res.stats;
      showToast(currentlyIn ? "Removed from Watchlist" : "Saved to Watchlist", currentlyIn ? "default" : "success");
      updateHeader();
      if (isSearchOverlayOpen() && popupSearch.hasSearched) {
        fetchOverlayResults(popupSearch.page);
      }
      renderCurrentRoute();
    } else if (action === "like") {
      const cur = movieObj?.user_state || {};
      const nextLiked = !cur.liked;
      const res = await api.saveMovieLog(movieId, {
        watched: Boolean(cur.watched),
        liked: nextLiked,
        rating: cur.rating ?? null,
        money_spent: cur.money_spent ?? null,
        currency: cur.currency || state.user.preferred_currency,
        theatre_location: cur.theatre_location || "",
        watched_date: cur.watched_date || "",
        notes: cur.notes || "",
      });
      state.stats = res.stats;
      showToast(nextLiked ? "Marked as Liked ♥" : "Removed Like", nextLiked ? "success" : "default");
      updateHeader();
      if (isSearchOverlayOpen() && popupSearch.hasSearched) {
        fetchOverlayResults(popupSearch.page);
      }
      renderCurrentRoute();
    }
  } catch (err) {
    showToast(err.message, "error");
  }
}

/* --------------------------------------------------------------------------
   VIEW 1: Movies Opening Screen (Clean Poster-First Layout)
   -------------------------------------------------------------------------- */

async function renderMoviesView(prefetchedGridData = null) {
  stopCarouselAutoScroll();
  if (!state.carousel.new_releases.length && !state.carousel.upcoming.length) {
    try {
      const homeData = await api.getHome(state.dashboardYear, !state.stats);
      state.carousel.new_releases = homeData.new_releases || [];
      state.carousel.upcoming = homeData.upcoming || [];
      if (homeData.stats) state.stats = homeData.stats;
      if (homeData.wrapped_status) state.wrappedStatus = homeData.wrapped_status;
      updateHeader();
    } catch {
      // continue
    }
  }

  const f = state.filters;
  const activeCarouselList =
    state.carousel.tab === "upcoming" ? state.carousel.upcoming : state.carousel.new_releases;

  const carouselHTML = `
    <section class="carousel-band" aria-label="New Releases and Upcoming Films Carousel">
      <div class="carousel-inner">
        <div class="carousel-head">
          <div class="carousel-head-left">
            <h1 class="carousel-heading">Now Playing &amp; Upcoming</h1>
            <div class="carousel-tabs" role="tablist">
              <button type="button" class="carousel-tab ${state.carousel.tab === "new_releases" ? "active" : ""}" data-carousel-tab="new_releases">
                New Releases
              </button>
              <button type="button" class="carousel-tab ${state.carousel.tab === "upcoming" ? "active" : ""}" data-carousel-tab="upcoming">
                Upcoming Films
              </button>
            </div>
          </div>
          <div class="carousel-controls">
            <button type="button" class="sync-status-btn" id="sync-releases-btn" title="Auto-syncs every 6 hours — click to check for newly released or announced movies right now">
              <span class="sync-dot" aria-hidden="true"></span>
              <span>Auto-Sync Live</span>
            </button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="carousel-arrow" id="carousel-prev" aria-label="Scroll posters left">‹</button>
              <button type="button" class="carousel-arrow" id="carousel-next" aria-label="Scroll posters right">›</button>
            </div>
          </div>
        </div>

        <div class="carousel-viewport">
          <div class="carousel-track" id="release-carousel-track">
            ${activeCarouselList
              .map((m, idx) => {
                const fb = m.fallback_poster_url || `/api/posters/${m.id}.jpg?v=5`;
                return `
                <article class="carousel-card" data-carousel-movie="${m.id}" tabindex="0" role="button" aria-label="Open ${esc(m.title)}">
                  <div class="carousel-poster">
                    <img
                      src="${esc(m.poster_url)}"
                      alt="${esc(m.title)} poster"
                      decoding="async"
                      onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src='${esc(fb)}';}"
                    />
                    <div class="poster-badges">
                      <span class="rank-corner-pill">#${idx + 1}</span>
                      <span class="lang-tag">${esc(m.language_name)}</span>
                    </div>
                    <div class="carousel-release-pill ${m.release_status === "upcoming" ? "upcoming" : ""}">
                      <span>${m.release_status === "upcoming" ? "UPCOMING" : esc(formatReleaseDate(m.release_date, m.release_year))}</span>
                      ${
                        m.release_status === "upcoming"
                          ? `<span>${esc(formatReleaseDate(m.release_date, m.release_year))}</span>`
                          : m.vote_average
                            ? `<span style="color:var(--star-gold);">★ ${m.vote_average.toFixed(1)}</span>`
                            : ""
                      }
                    </div>
                  </div>
                  <div class="carousel-card-title" title="${esc(m.title)}">${esc(m.title)}</div>
                  <div class="carousel-card-sub">${esc(m.industry)} · ${esc(m.director || m.country_name)}</div>
                </article>
              `;
              })
              .join("")}
          </div>
        </div>
      </div>
    </section>
  `;

  const renderYearPills = (availableYears, selectedYear, currentYear, attrName) => {
    const yrs = availableYears && availableYears.length ? availableYears : [currentYear, currentYear - 1];
    const pills = yrs.map((yr) => {
      const yStr = String(yr);
      const label =
        yr === currentYear
          ? `This Year (${yr})`
          : yr === currentYear - 1
            ? `Last Year (${yr})`
            : String(yr);
      const active = String(selectedYear || "") === yStr;
      return `<button type="button" class="year-pill ${active ? "active" : ""}" ${attrName}="${yStr}">${esc(label)}</button>`;
    });
    const allActive = !selectedYear;
    pills.push(
      `<button type="button" class="year-pill ${allActive ? "active" : ""}" ${attrName}="">All Time</button>`
    );
    return pills.join("");
  };

  const renderDashboardInner = (st) => {
    const curYr = st.current_year || new Date().getFullYear();
    const selYr = state.dashboardYear ? String(state.dashboardYear) : "";
    const scopeLabel = selYr ? `${selYr}` : "All-Time";
    const spendTitle = selYr ? `${selYr} Theatre Spend` : "All-Time Spend";
    const watchedTitle = selYr ? `Watched (${selYr})` : "Watched";
    const visits = st.visits_count ?? st.watched_count;
    const rewatches = st.rewatch_count ?? 0;
    const subVisits =
      rewatches > 0
        ? `<span class="ledger-stat-sub">${visits} visits · ${rewatches} ${rewatches === 1 ? "rewatch" : "rewatches"}</span>`
        : visits > 0
          ? `<span class="ledger-stat-sub">${visits} ${visits === 1 ? "visit" : "visits"}</span>`
          : "";
    return `
      <div class="wrapped-dash-head">
        <div class="wrapped-dash-title-group">
          <span class="wrapped-dash-eyebrow">CineWrapped Dashboard</span>
          <h2 class="wrapped-dash-heading">Your ${esc(scopeLabel)} Cinema Wrap</h2>
          ${
            st.top_theatre
              ? `<span class="wrapped-top-venue">Top Venue: <strong>${esc(st.top_theatre)}</strong></span>`
              : ""
          }
        </div>
        <div class="dash-controls-right">
          <label class="year-select-wrap" for="dashboard-year-select">
            <span class="year-select-lbl">Year</span>
            <select class="select year-select" id="dashboard-year-select" aria-label="Filter dashboard by year">
              ${renderYearSelectOptions(st.available_years, selYr, curYr, { includeAllTime: true })}
            </select>
          </label>
          <button type="button" class="btn btn-secondary btn-sm dash-wrapped-btn" id="dash-open-wrapped-btn" data-open-wrapped="${esc(selYr || String(curYr))}">
            🎞 Wrapped
          </button>
        </div>
      </div>
      <div class="ledger-strip" aria-label="Your Cinema Summary">
        <button type="button" class="ledger-stat" data-dash-diary="1">
          <span class="ledger-stat-label">${esc(watchedTitle)}</span>
          <span class="ledger-stat-value">${st.watched_count}</span>
          ${subVisits}
        </button>
        <button type="button" class="ledger-stat" data-dash-diary="1">
          <span class="ledger-stat-label">${esc(spendTitle)}</span>
          <span class="ledger-stat-value accent">${esc(formatMoney(st.total_spent, st.display_currency))}</span>
          ${st.tickets_count > 0 ? `<span class="ledger-stat-sub">${st.tickets_count} ${st.tickets_count === 1 ? "ticket" : "tickets"}</span>` : ""}
        </button>
        <button type="button" class="ledger-stat" data-nav="watchlist">
          <span class="ledger-stat-label">Watchlist</span>
          <span class="ledger-stat-value">${st.watchlist_count}</span>
        </button>
        <button type="button" class="ledger-stat" data-dash-diary="1">
          <span class="ledger-stat-label">Avg Rating</span>
          <span class="ledger-stat-value gold">${st.avg_rating ? `${st.avg_rating.toFixed(1)} ★` : "—"}</span>
        </button>
        <button type="button" class="ledger-stat" data-nav="lists">
          <span class="ledger-stat-label">Custom Lists</span>
          <span class="ledger-stat-value">${st.lists_count}</span>
        </button>
      </div>
    `;
  };

  // Show logout confirmation banner RIGHT AT THE TOP of the main page (immediately visible above the fold!)
  const logoutBannerHTML =
    !state.user && state.logoutNotice
      ? `
        <div class="container logout-banner-container">
          <section class="logout-info-banner ${state.logoutNotice.reason === "idle" ? "is-idle" : "is-manual"}" id="logout-info-banner" role="status" aria-live="polite">
            <div class="logout-banner-left">
              <span class="logout-banner-emoji" aria-hidden="true">${state.logoutNotice.reason === "idle" ? "💀" : "🎬"}</span>
              <div style="min-width:0;">
                <div class="logout-banner-title">Logged out of cinema!</div>
                <div class="logout-banner-sub">
                  ${
                    state.logoutNotice.reason === "idle"
                      ? "You were inactive for over 30 minutes, so your seat was released safely."
                      : "You have been signed out safely and returned to the unauthenticated guest lobby."
                  }
                </div>
              </div>
            </div>
            <div class="logout-banner-actions">
              <button type="button" class="btn btn-primary btn-sm" id="banner-relogin-btn">Click here to relogin</button>
              <button type="button" class="btn btn-ghost btn-sm" id="banner-dismiss-btn" aria-label="Dismiss logout notice">${ICONS.close}</button>
            </div>
          </section>
        </div>
      `
      : "";

  // Annual Cinema Wrapped Banner — exclusively visible Dec 10 through Dec 31 every year (hidden Jan 1 – Dec 9)
  const ws = state.wrappedStatus || state.stats?.wrapped_status;
  const wrappedYr = ws?.year || new Date().getFullYear();
  const wrappedPromoHTML = isWrappedWindowActive()
    ? `
        <section class="home-wrapped-banner is-live" id="home-wrapped-banner">
          <div class="home-wrapped-left">
            <span class="home-wrapped-badge">LIVE NOW · DEC 10 – DEC 31, ${wrappedYr}</span>
            <h3 class="home-wrapped-title">Your ${wrappedYr} Cinema Wrapped Is Live!</h3>
            <p class="home-wrapped-sub">
              7 official 35mm archival story cards calculating your movies, ticket spend, theatre visits, rewatches, top-rated &amp; most-watched films, plus first &amp; last movie of ${wrappedYr}.
            </p>
          </div>
          <div class="home-wrapped-actions">
            <button type="button" class="btn btn-primary btn-sm" id="home-open-wrapped-live">Open ${wrappedYr} Wrapped →</button>
          </div>
        </section>
      `
    : "";

  const stats = state.stats;
  const topStripHTML =
    state.user && stats
      ? `
        <section class="wrapped-dashboard" id="wrapped-dashboard">${renderDashboardInner(stats)}</section>
        ${wrappedPromoHTML}
      `
      : `
        ${wrappedPromoHTML}
        <section class="guest-strip">
          <div>
            <h2>Track Every Movie, 5★ Rating, Theatre Spend &amp; Custom List</h2>
            <p>Sign in or register free to check your year-wise theatre spend, log rewatches, connect BookMyShow / District receipts, and unlock your annual Cinema Wrapped.</p>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" id="strip-register-btn">Create Account</button>
            <button type="button" class="btn btn-secondary" id="strip-login-btn">Sign In</button>
          </div>
        </section>
      `;

  const industryTabs = [
    { id: "", label: "All Cinema" },
    { id: "indian", label: "Indian" },
    { id: "Tollywood", label: "Telugu" },
    { id: "Bollywood", label: "Hindi" },
    { id: "Kollywood", label: "Tamil" },
    { id: "Mollywood", label: "Malayalam" },
    { id: "Sandalwood", label: "Kannada" },
    { id: "Regional Indian", label: "Marathi · Bengali · Punjabi" },
    { id: "World", label: "Hollywood & World" },
  ];

  mainEl.innerHTML = `
    ${logoutBannerHTML}
    ${carouselHTML}
    <div class="container">
      ${topStripHTML}

      <div class="industry-row">
        <div class="industry-tabs" role="tablist" aria-label="Cinema industry quick tabs">
          ${industryTabs
            .map(
              (tab) =>
                `<button type="button" class="industry-chip ${f.industry === tab.id ? "active" : ""}" data-industry="${esc(tab.id)}">${esc(tab.label)}</button>`
            )
            .join("")}
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <button type="button" class="btn btn-secondary btn-sm" id="inline-open-search-btn">Search &amp; Filters</button>
          <button type="button" class="btn btn-ghost btn-sm" id="inline-add-movie-btn">${ICONS.plus} Add Movie</button>
        </div>
      </div>

      <div id="movies-grid-region">
        ${renderCinemaLoader()}
      </div>
    </div>
  `;

  // Bind Carousel tabs, arrows, card clicks, and gentle auto-scroll
  const track = mainEl.querySelector("#release-carousel-track");
  let carouselPaused = false;

  mainEl.querySelectorAll("[data-carousel-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.carousel.tab = btn.dataset.carouselTab;
      renderMoviesView();
    });
  });

  mainEl.querySelector("#carousel-prev")?.addEventListener("click", () => {
    if (track) track.scrollBy({ left: -558, behavior: "smooth" });
  });
  mainEl.querySelector("#carousel-next")?.addEventListener("click", () => {
    if (track) track.scrollBy({ left: 558, behavior: "smooth" });
  });

  mainEl.querySelector("#sync-releases-btn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const labelSpan = btn.querySelector("span:last-child");
    if (labelSpan) labelSpan.textContent = "Syncing…";
    try {
      const res = await api.syncReleases({});
      const homeData = await api.getHome(state.dashboardYear);
      state.carousel.new_releases = homeData.new_releases || [];
      state.carousel.upcoming = homeData.upcoming || [];
      if (homeData.wrapped_status) state.wrappedStatus = homeData.wrapped_status;
      const added = res?.sync?.added || 0;
      const updated = res?.sync?.updated || 0;
      showToast(`Live sync complete (+${added} new, ${updated} updated)`, "success");
      renderMoviesView();
    } catch (err) {
      showToast(err.message, "error");
      btn.disabled = false;
      if (labelSpan) labelSpan.textContent = "Auto-Sync Live";
    }
  });

  if (track) {
    track.addEventListener("mouseenter", () => (carouselPaused = true));
    track.addEventListener("mouseleave", () => (carouselPaused = false));
    track.addEventListener("touchstart", () => (carouselPaused = true), { passive: true });
    _carouselInterval = setInterval(() => {
      if (carouselPaused || isSearchOverlayOpen() || !document.body.contains(track)) return;
      const maxScroll = track.scrollWidth - track.clientWidth;
      if (maxScroll <= 10) return;
      if (track.scrollLeft >= maxScroll - 16) {
        track.scrollTo({ left: 0, behavior: "smooth" });
      } else {
        track.scrollBy({ left: 186, behavior: "smooth" });
      }
    }, 3200);
  }

  mainEl.querySelectorAll("[data-carousel-movie]").forEach((card) => {
    card.addEventListener("click", () => openMovieModal(Number(card.dataset.carouselMovie)));
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openMovieModal(Number(card.dataset.carouselMovie));
      }
    });
  });

  mainEl.querySelector("#banner-relogin-btn")?.addEventListener("click", () => openAuthModal("login"));
  mainEl.querySelector("#banner-dismiss-btn")?.addEventListener("click", () => {
    state.logoutNotice = null;
    try {
      sessionStorage.removeItem(LOGOUT_NOTICE_KEY);
    } catch {
      // ignore
    }
    mainEl.querySelector(".logout-banner-container")?.remove();
  });

  mainEl.querySelector("#strip-register-btn")?.addEventListener("click", () => openAuthModal("register"));
  mainEl.querySelector("#strip-login-btn")?.addEventListener("click", () => openAuthModal("login"));

  mainEl.querySelector("#home-open-wrapped-live")?.addEventListener("click", () => {
    state.wrappedYear = String(ws?.year || new Date().getFullYear());
    state.wrappedPreview = false;
    state.wrappedCardIndex = 0;
    navigate("wrapped");
  });
  mainEl.querySelector("#home-preview-wrapped-btn")?.addEventListener("click", () => {
    state.wrappedYear = String(ws?.year || new Date().getFullYear());
    state.wrappedPreview = true;
    state.wrappedCardIndex = 0;
    navigate("wrapped");
  });
  mainEl.querySelector("#home-open-wrapped-hub")?.addEventListener("click", () => {
    state.wrappedYear = String(ws?.year || new Date().getFullYear());
    state.wrappedPreview = false;
    state.wrappedCardIndex = 0;
    navigate("wrapped");
  });

  function bindDashboardControls() {
    const dashEl = mainEl.querySelector("#wrapped-dashboard");
    if (!dashEl) return;
    dashEl.querySelector("#dashboard-year-select")?.addEventListener("change", async (e) => {
      const nextYear = e.target.value || "";
      state.dashboardYear = nextYear;
      dashEl.classList.add("is-updating");
      try {
        const res = await api.getStatsSummary(nextYear);
        if (res?.stats) {
          state.stats = res.stats;
          if (res.stats.wrapped_status) state.wrappedStatus = res.stats.wrapped_status;
          dashEl.innerHTML = renderDashboardInner(state.stats);
          bindDashboardControls();
        }
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        dashEl.classList.remove("is-updating");
      }
    });
    dashEl.querySelector("#dash-open-wrapped-btn")?.addEventListener("click", (e) => {
      state.wrappedYear = e.currentTarget.dataset.openWrapped || String(new Date().getFullYear());
      state.wrappedPreview = false;
      state.wrappedCardIndex = 0;
      navigate("wrapped");
    });
    dashEl.querySelectorAll("[data-dash-diary]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.diaryFilters.year = state.dashboardYear || "";
        navigate("diary");
      });
    });
  }
  bindDashboardControls();

  mainEl.querySelectorAll("[data-industry]").forEach((btn) => {
    btn.addEventListener("click", () => {
      f.industry = btn.dataset.industry;
      f.page = 1;
      renderMoviesView();
    });
  });

  mainEl.querySelector("#inline-open-search-btn")?.addEventListener("click", openSearchOverlay);
  mainEl.querySelector("#inline-add-movie-btn")?.addEventListener("click", () => openCustomMovieModal());

  await fetchMoviesGrid(prefetchedGridData);
}

async function fetchMoviesGrid(prefetchedData = null) {
  const region = document.getElementById("movies-grid-region");
  if (!region) return;
  const f = state.filters;
  if (!prefetchedData) {
    region.innerHTML = renderCinemaLoader();
  }

  try {
    const data =
      prefetchedData ||
      (await api.searchMovies({
        industry: f.industry,
        sort: "popularity",
        page: f.page,
        limit: 36,
      }));
    const movies = data.results || [];
    const lookup = new Map(movies.map((m) => [m.id, m]));

    if (!movies.length) {
      region.innerHTML = `
        <div class="empty-state">
          <h3>No movies in this category</h3>
          <p>Use the top-bar Search popup to find any Indian or global film or actor dynamically.</p>
          <button type="button" class="btn btn-primary" id="empty-open-search-btn">Open Search &amp; Filters</button>
        </div>
      `;
      region.querySelector("#empty-open-search-btn")?.addEventListener("click", openSearchOverlay);
      return;
    }

    region.innerHTML = `
      <div class="results-bar">
        <span>Showing <strong>${movies.length}</strong> of <strong>${data.total}</strong> movies · Click <strong>Search</strong> (<code>/</code>) above to filter by actor, language, date, or discover any film live</span>
        <span>Click any poster for Release Details, 5★ Rating, Spend, Theatre &amp; Lists</span>
      </div>

      <div class="movie-grid">
        ${movies.map((m) => movieCardHTML(m)).join("")}
      </div>

      ${
        data.total_pages > 1
          ? `
        <div class="pagination">
          <button type="button" class="btn btn-secondary btn-sm" id="pg-prev" ${data.page <= 1 ? "disabled" : ""}>← Previous</button>
          <span class="field-hint">Page ${data.page} of ${data.total_pages}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="pg-next" ${data.page >= data.total_pages ? "disabled" : ""}>Next →</button>
        </div>
      `
          : ""
      }
    `;

    region.querySelector("#pg-prev")?.addEventListener("click", () => {
      f.page = Math.max(1, f.page - 1);
      fetchMoviesGrid();
      window.scrollTo({ top: 380, behavior: "smooth" });
    });
    region.querySelector("#pg-next")?.addEventListener("click", () => {
      f.page = Math.min(data.total_pages, f.page + 1);
      fetchMoviesGrid();
      window.scrollTo({ top: 380, behavior: "smooth" });
    });

    bindMovieCards(region, lookup);
  } catch (err) {
    region.innerHTML = `<div class="empty-state"><h3>Could not load movies</h3><p>${esc(err.message)}</p></div>`;
  }
}

/* --------------------------------------------------------------------------
   VIEW 2: Watchlist (Includes Clean "Import Letterboxd / IMDb CSV" Button)
   -------------------------------------------------------------------------- */

async function renderWatchlist() {
  if (!state.user) {
    mainEl.innerHTML = renderAuthGate(
      "Your Watchlist",
      "Save Indian and global movies you want to watch next, import your Letterboxd CSV directly here, and filter by language, country, or year."
    );
    bindAuthGate();
    return;
  }

  const wf = state.watchlistFilters;
  const langOptions = [
    `<option value="">All Languages</option>`,
    ...state.meta.languages.map((l) => `<option value="${l.code}" ${wf.language === l.code ? "selected" : ""}>${esc(l.name)}</option>`),
  ].join("");
  const countryOptions = [
    `<option value="">All Countries</option>`,
    ...state.meta.countries.map((c) => `<option value="${c.code}" ${wf.country === c.code ? "selected" : ""}>${esc(c.name)}</option>`),
  ].join("");

  mainEl.innerHTML = `
    <div class="container">
      <div class="page-header">
        <div>
          <p class="section-eyebrow">Queued to Watch</p>
          <h1 class="page-title">Watchlist</h1>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary" id="wl-import-csv-btn">Import Letterboxd / IMDb CSV</button>
          <button type="button" class="btn btn-primary" data-nav="movies">+ Browse Movies</button>
        </div>
      </div>

      <form class="filter-bar" id="wl-filter-form">
        <div class="filter-main-row wl-filter-row">
          <div class="field">
            <label for="wl-q">Search Watchlist</label>
            <input type="search" class="input" id="wl-q" value="${esc(wf.q)}" placeholder="Movie, actor or director…" />
          </div>
          <div class="field">
            <label for="wl-lang">Language</label>
            <select class="select" id="wl-lang">${langOptions}</select>
          </div>
          <div class="field">
            <label for="wl-country">Country</label>
            <select class="select" id="wl-country">${countryOptions}</select>
          </div>
          <div class="field">
            <label for="wl-year">Year</label>
            <input type="number" class="input" id="wl-year" value="${esc(wf.year)}" placeholder="e.g. 2025" />
          </div>
          <div class="field">
            <label for="wl-sort">Sort</label>
            <select class="select" id="wl-sort">
              <option value="added_desc" ${wf.sort === "added_desc" ? "selected" : ""}>Recently Added</option>
              <option value="added_asc" ${wf.sort === "added_asc" ? "selected" : ""}>Oldest Added</option>
              <option value="release_desc" ${wf.sort === "release_desc" ? "selected" : ""}>Newest Release</option>
              <option value="title_asc" ${wf.sort === "title_asc" ? "selected" : ""}>Title A–Z</option>
            </select>
          </div>
        </div>
      </form>

      <div id="wl-results">${renderCinemaLoader()}</div>
    </div>
  `;

  mainEl.querySelector("#wl-import-csv-btn").addEventListener("click", () => openLetterboxdImportModal("watchlist"));

  const loadList = async () => {
    wf.q = mainEl.querySelector("#wl-q").value.trim();
    wf.language = mainEl.querySelector("#wl-lang").value;
    wf.country = mainEl.querySelector("#wl-country").value;
    wf.year = mainEl.querySelector("#wl-year").value.trim();
    wf.sort = mainEl.querySelector("#wl-sort").value;

    const target = document.getElementById("wl-results");
    try {
      const data = await api.getWatchlist(wf);
      const movies = data.results || [];
      if (!movies.length) {
        target.innerHTML = `
          <div class="empty-state">
            <h3>Your Watchlist is empty</h3>
            <p>Bookmark movies from the Movies tab or import your Letterboxd / IMDb CSV file directly.</p>
            <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;">
              <button type="button" class="btn btn-primary" data-nav="movies">Explore Movies</button>
              <button type="button" class="btn btn-secondary" id="empty-wl-csv-btn">Import Letterboxd CSV</button>
            </div>
          </div>
        `;
        target.querySelector("#empty-wl-csv-btn")?.addEventListener("click", () => openLetterboxdImportModal("watchlist"));
        return;
      }
      const lookup = new Map(movies.map((m) => [m.id, m]));
      target.innerHTML = `
        <div class="results-bar">
          <span><strong>${movies.length}</strong> ${movies.length === 1 ? "movie" : "movies"} saved in Watchlist</span>
          <span>Click any movie to mark Watched, rate 5★, and log Theatre Spend</span>
        </div>
        <div class="movie-grid">${movies.map((m) => movieCardHTML(m)).join("")}</div>
      `;
      bindMovieCards(target, lookup);
    } catch (err) {
      target.innerHTML = `<div class="empty-state"><h3>Error</h3><p>${esc(err.message)}</p></div>`;
    }
  };

  mainEl.querySelector("#wl-filter-form").addEventListener("submit", (e) => {
    e.preventDefault();
    loadList();
  });
  ["#wl-lang", "#wl-country", "#wl-sort"].forEach((s) => mainEl.querySelector(s).addEventListener("change", loadList));
  mainEl.querySelector("#wl-q").addEventListener("input", loadList);
  mainEl.querySelector("#wl-year").addEventListener("change", loadList);

  await loadList();
}

/* --------------------------------------------------------------------------
   VIEW 3: Diary & Box-Office Spend Wrap
   -------------------------------------------------------------------------- */

async function renderDiary() {
  if (!state.user) {
    mainEl.innerHTML = renderAuthGate(
      "Cinema Diary & Theatre Spend",
      "Track every film you watched, whether you liked it, your 5-star rating, which theatre you visited, and how much you spent."
    );
    bindAuthGate();
    return;
  }

  const df = state.diaryFilters;
  const currentYear = state.stats?.current_year || new Date().getFullYear();

  mainEl.innerHTML = `
    <div class="container">
      <div class="page-header">
        <div>
          <p class="section-eyebrow">Watched History, Rewatches &amp; Spending</p>
          <h1 class="page-title">Diary &amp; Box-Office Spend</h1>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary" id="diary-sync-portals-btn">${ICONS.ticket} Sync BMS / District</button>
          <button type="button" class="btn btn-secondary" id="diary-import-csv-btn">Import Letterboxd CSV</button>
          <a href="/api/diary/export.csv" class="btn btn-secondary">Export Diary CSV</a>
          <button type="button" class="btn btn-primary" data-nav="movies">+ Log Movie</button>
        </div>
      </div>

      <div class="diary-year-strip">
        <span class="diary-year-label">Year-Wise Wrap:</span>
        <div class="diary-year-controls">
          <label class="year-select-wrap" for="diary-year-select">
            <span class="year-select-lbl">Year</span>
            <select class="select year-select" id="diary-year-select" aria-label="Filter theatre spend by year">
              ${renderYearSelectOptions(state.stats?.available_years, df.year, currentYear, { includeAllTime: true })}
            </select>
          </label>
          <button type="button" class="btn btn-secondary btn-sm" id="diary-open-wrapped-btn">🎞 Open Wrapped</button>
        </div>
      </div>

      <form class="filter-bar" id="diary-filter-form">
        <div class="filter-main-row diary-filter-row">
          <div class="field">
            <label for="d-q">Search Movie or Notes</label>
            <input type="search" class="input" id="d-q" value="${esc(df.q)}" placeholder="Movie title, notes…" />
          </div>
          <div class="field">
            <label for="d-theatre">Theatre Location</label>
            <input type="text" class="input" id="d-theatre" list="theatre-suggestions" value="${esc(df.theatre)}" placeholder="Filter by theatre…" />
          </div>
          <label class="checkbox-row" style="padding-bottom:9px;">
            <input type="checkbox" id="d-liked" ${df.liked_only ? "checked" : ""} />
            <span>Liked only</span>
          </label>
          <button type="submit" class="btn btn-primary">Filter</button>
        </div>
      </form>

      <div id="diary-body">${renderCinemaLoader()}</div>
    </div>
  `;

  mainEl.querySelector("#diary-sync-portals-btn").addEventListener("click", () => openTicketPortalsModal());
  mainEl.querySelector("#diary-import-csv-btn").addEventListener("click", () => openLetterboxdImportModal("watched"));
  mainEl.querySelector("#diary-open-wrapped-btn").addEventListener("click", () => {
    state.wrappedYear = df.year || String(currentYear);
    state.wrappedPreview = false;
    state.wrappedCardIndex = 0;
    navigate("wrapped");
  });

  const yearSelectEl = mainEl.querySelector("#diary-year-select");
  yearSelectEl?.addEventListener("change", () => {
    const y = yearSelectEl.value || "";
    df.year = y;
    state.dashboardYear = y;
    loadDiary();
  });

  const loadDiary = async () => {
    df.q = mainEl.querySelector("#d-q").value.trim();
    df.theatre = mainEl.querySelector("#d-theatre").value.trim();
    df.year = yearSelectEl ? yearSelectEl.value : df.year;
    df.liked_only = mainEl.querySelector("#d-liked").checked;

    const target = document.getElementById("diary-body");
    try {
      const data = await api.getDiary({
        q: df.q,
        theatre: df.theatre,
        year: df.year,
        liked_only: df.liked_only ? "true" : "",
      });
      state.stats = data.stats;
      if (data.stats?.wrapped_status) state.wrappedStatus = data.stats.wrapped_status;
      updateHeader();

      if (yearSelectEl && data.stats?.available_years) {
        yearSelectEl.innerHTML = renderYearSelectOptions(data.stats.available_years, df.year, data.stats.current_year || currentYear, {
          includeAllTime: true,
        });
      }

      const spendEntries = Object.entries(data.filtered_spend || {});
      const spendDisplay = spendEntries.length
        ? spendEntries.map(([code, amt]) => formatMoney(amt, code)).join(" + ")
        : formatMoney(0, state.user.preferred_currency);

      const yrPrefix = df.year ? `${df.year} ` : "All-Time ";
      const rwTotal = data.rewatch_count ?? data.stats?.rewatch_count ?? 0;
      const summaryStrip = `
        <section class="ledger-strip diary-summary-strip">
          <div class="ledger-stat">
            <span class="ledger-stat-label">${esc(yrPrefix)}Screenings</span>
            <span class="ledger-stat-value">${data.total}</span>
            <span class="ledger-stat-sub">${data.stats.watched_count} unique · ${rwTotal} ${rwTotal === 1 ? "rewatch" : "rewatches"}</span>
          </div>
          <div class="ledger-stat">
            <span class="ledger-stat-label">${esc(yrPrefix)}Box-Office Spend</span>
            <span class="ledger-stat-value accent">${esc(spendDisplay)}</span>
            ${data.tickets_count ? `<span class="ledger-stat-sub">${data.tickets_count} ${data.tickets_count === 1 ? "ticket" : "tickets"}</span>` : ""}
          </div>
          <div class="ledger-stat">
            <span class="ledger-stat-label">${esc(yrPrefix)}Average Rating</span>
            <span class="ledger-stat-value gold">${data.stats.avg_rating ? `${data.stats.avg_rating.toFixed(1)} ★` : "—"}</span>
          </div>
          <div class="ledger-stat">
            <span class="ledger-stat-label">${esc(yrPrefix)}Top Theatre</span>
            <span class="ledger-stat-value" style="font-size:0.92rem;font-family:var(--font-sans);">${esc(data.stats.top_theatre || "—")}</span>
          </div>
        </section>
      `;

      if (!data.entries.length) {
        target.innerHTML = `
          ${summaryStrip}
          <div class="empty-state">
            <h3>No cinema logs ${df.year ? `in ${esc(df.year)}` : "yet"}</h3>
            <p>${df.year ? `You haven't logged any theatre visits for ${esc(df.year)} yet. Switch to another year above, sync a BMS/District ticket, or log a film!` : "Click any movie to mark it watched, liked, give a 5-star rating, and enter your ticket spend & theatre location."}</p>
            <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;">
              ${df.year ? `<button type="button" class="btn btn-secondary" id="diary-show-all-years-btn">View All Years</button>` : ""}
              <button type="button" class="btn btn-primary" data-nav="movies">Browse Movies</button>
            </div>
          </div>
        `;
        target.querySelector("#diary-show-all-years-btn")?.addEventListener("click", () => {
          df.year = "";
          if (yearSelectEl) yearSelectEl.value = "";
          loadDiary();
        });
        return;
      }

      target.innerHTML = `
        ${summaryStrip}
        <div class="diary-table-wrap">
          <table class="diary-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Film</th>
                <th>Visit</th>
                <th>Rating</th>
                <th>Theatre Location</th>
                <th>Spent</th>
                <th style="text-align:right;">Action</th>
              </tr>
            </thead>
            <tbody>
              ${data.entries
                .map((m) => {
                  const s = m.user_state;
                  const visitBadge = s.is_rewatch
                    ? `<span class="status-badge rewatch">↻ ${s.visit_number}× Rewatch</span>`
                    : `<span class="status-badge ${s.watched ? "ok" : "warn"}">${s.watched ? (s.watch_count >= 2 ? `Watched (1/${s.watch_count})` : "Watched") : "Not Watched"}</span>`;
                  const platTag =
                    s.booking_platform === "bookmyshow"
                      ? " · BMS"
                      : s.booking_platform === "district"
                        ? " · District"
                        : s.booking_platform === "cinepolis"
                          ? " · Cinépolis"
                          : "";
                  const tixSub = `${s.screen_format || "2D"}${s.ticket_count > 1 ? ` · ${s.ticket_count} tix` : ""}${platTag}`;
                  const removeTitle =
                    s.watch_count > 1 && s.visit_id
                      ? `Remove visit #${s.visit_number} of ${m.title}`
                      : `Remove ${m.title} from Diary & Watched list`;
                  return `
                    <tr data-open-movie="${m.id}">
                      <td style="font-family:var(--font-mono);font-size:0.78rem;color:var(--ink-secondary);white-space:nowrap;">
                        ${esc(s.watched_date || "—")}
                      </td>
                      <td>
                        <div class="diary-film-cell">
                          <img class="diary-film-thumb" src="${esc(m.poster_url)}" alt="" decoding="async" />
                          <div>
                            <div style="font-weight:700;display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                              <span>${esc(m.title)}</span>
                              ${s.liked ? `<span style="color:var(--heart-red);font-size:0.86rem;" title="Liked">♥</span>` : ""}
                            </div>
                            <div class="field-hint">${esc(m.language_name)} · ${esc(tixSub)}</div>
                          </div>
                        </div>
                      </td>
                      <td style="white-space:nowrap;">${visitBadge}</td>
                      <td style="font-family:var(--font-mono);color:var(--star-gold);white-space:nowrap;">
                        ${s.rating ? `${formatStarsText(s.rating)} (${s.rating.toFixed(1)})` : "—"}
                      </td>
                      <td>${esc(s.theatre_location || "—")}</td>
                      <td style="font-family:var(--font-mono);color:var(--emerald);font-weight:700;white-space:nowrap;">
                        ${s.money_spent !== null && s.money_spent !== undefined ? esc(formatMoney(s.money_spent, s.currency)) : "—"}
                      </td>
                      <td style="text-align:right;white-space:nowrap;">
                        <div class="diary-row-actions">
                          <button type="button" class="btn btn-ghost btn-sm diary-rewatch-btn" data-open-rewatch="${m.id}" title="Log another screening / rewatch for ${esc(m.title)}">
                            ↻ +Rewatch
                          </button>
                          <button
                            type="button"
                            class="btn btn-danger btn-sm diary-remove-btn"
                            data-remove-diary-movie="${m.id}"
                            data-remove-diary-visit="${s.visit_id || ""}"
                            data-remove-diary-watches="${s.watch_count || 1}"
                            data-remove-diary-title="${esc(m.title)}"
                            title="${esc(removeTitle)}"
                            aria-label="${esc(removeTitle)}"
                          >
                            ✕ Remove
                          </button>
                        </div>
                      </td>
                    </tr>
                  `;
                })
                .join("")}
            </tbody>
          </table>
        </div>

        ${
          data.top_theatres?.length
            ? `
          <div style="margin-top:28px;">
            <p class="section-eyebrow">Venues Visited</p>
            <h2 class="section-title">Spending by Theatre</h2>
            <div class="theatre-breakdown">
              ${data.top_theatres
                .map(
                  (t) => `
                  <div class="theatre-card">
                    <div class="theatre-card-name">${esc(t.theatre)}</div>
                    <div class="theatre-card-meta">
                      <span>${t.visits} ${t.visits === 1 ? "visit" : "visits"}${t.tickets ? ` · ${t.tickets} tix` : ""}</span>
                      <span style="color:var(--accent-hover);font-weight:700;">${esc(formatMoney(t.spent, t.currency))}</span>
                    </div>
                  </div>
                `
                )
                .join("")}
            </div>
          </div>
        `
            : ""
        }
      `;

      target.querySelectorAll("[data-open-rewatch]").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          openMovieModal(Number(btn.dataset.openRewatch), { openRewatch: true });
        });
      });
      target.querySelectorAll("[data-remove-diary-movie]").forEach((btn) => {
        btn.addEventListener("click", async (e) => {
          e.stopPropagation();
          const movieId = Number(btn.dataset.removeDiaryMovie);
          const visitId = Number(btn.dataset.removeDiaryVisit || 0);
          const watchCount = Number(btn.dataset.removeDiaryWatches || 1);
          const title = btn.dataset.removeDiaryTitle || "this movie";
          btn.disabled = true;
          btn.textContent = "…";
          try {
            let res;
            if (watchCount > 1 && visitId) {
              res = await api.deleteMovieVisit(movieId, visitId);
              showToast(`Removed 1 screening of "${title}" from Diary`);
            } else {
              res = await api.deleteMovieLog(movieId);
              showToast(`Removed "${title}" from your Diary & Watched list`);
            }
            try {
              const sResp = await api.getStatsSummary(state.dashboardYear);
              state.stats = sResp?.stats || res?.stats || state.stats;
            } catch {
              if (res?.stats) state.stats = res.stats;
            }
            updateHeader();
            await loadDiary();
          } catch (err) {
            showToast(err.message || "Could not remove movie log", "error");
            btn.disabled = false;
            btn.textContent = "✕ Remove";
          }
        });
      });
      target.querySelectorAll("[data-open-movie]").forEach((row) => {
        row.addEventListener("click", () => openMovieModal(Number(row.dataset.openMovie)));
      });
    } catch (err) {
      target.innerHTML = `<div class="empty-state"><h3>Error</h3><p>${esc(err.message)}</p></div>`;
    }
  };

  const diaryTheatreEl = mainEl.querySelector("#d-theatre");
  if (diaryTheatreEl) {
    attachTheatreAutocomplete(diaryTheatreEl, { onSelect: () => loadDiary() });
  }
  mainEl.querySelector("#diary-filter-form").addEventListener("submit", (e) => {
    e.preventDefault();
    loadDiary();
  });
  mainEl.querySelector("#d-liked").addEventListener("change", loadDiary);
  await loadDiary();
}

/* --------------------------------------------------------------------------
   VIEW 4: Custom Lists (1..N Unlimited Lists) + Detail
   -------------------------------------------------------------------------- */

async function renderLists() {
  if (!state.user) {
    mainEl.innerHTML = renderAuthGate(
      "Unlimited Custom Movie Lists",
      "Create one master list or N custom collections (ranked or unranked) and organize films however you wish."
    );
    bindAuthGate();
    return;
  }

  mainEl.innerHTML = renderCinemaLoader();
  try {
    const res = await api.getLists();
    state.lists = res.lists || [];

    mainEl.innerHTML = `
      <div class="container">
        <div class="page-header">
          <div>
            <p class="section-eyebrow">Curated Collections</p>
            <h1 class="page-title">Your Custom Lists</h1>
          </div>
          <button type="button" class="btn btn-primary" id="new-list-btn">${ICONS.plus} Create New List</button>
        </div>

        ${
          state.lists.length
            ? `
          <div class="lists-grid">
            ${state.lists
              .map(
                (lst) => `
                <article class="list-card" data-nav="list-detail" data-list-id="${lst.id}">
                  <div class="list-mosaic">
                    ${
                      lst.preview_posters.length
                        ? lst.preview_posters.map((src) => `<img src="${esc(src)}" alt="" decoding="async" />`).join("")
                        : `<div class="list-mosaic-empty">Empty list — add movies</div>`
                    }
                  </div>
                  <div class="list-card-body">
                    <div class="list-card-head">
                      <h2 class="list-card-title">${esc(lst.name)}</h2>
                      <span class="list-card-count">${lst.movie_count} ${lst.movie_count === 1 ? "film" : "films"}${lst.is_ranked ? " · Ranked" : ""}</span>
                    </div>
                    <p class="list-card-desc">${esc(lst.description || "Custom movie list")}</p>
                  </div>
                </article>
              `
              )
              .join("")}
          </div>
        `
            : `
          <div class="empty-state">
            <h3>Create your first custom list</h3>
            <p>Create 1 list or N custom lists for your favorite Telugu, Hindi, Tamil, Malayalam, or Hollywood films.</p>
            <button type="button" class="btn btn-primary" id="empty-new-list-btn">${ICONS.plus} Create List</button>
          </div>
        `
        }
      </div>
    `;

    mainEl.querySelector("#new-list-btn")?.addEventListener("click", () =>
      openListFormModal(null, (created) => navigate("list-detail", created.id))
    );
    mainEl.querySelector("#empty-new-list-btn")?.addEventListener("click", () =>
      openListFormModal(null, (created) => navigate("list-detail", created.id))
    );
  } catch (err) {
    mainEl.innerHTML = `<div class="container"><div class="empty-state"><h3>Error</h3><p>${esc(err.message)}</p></div></div>`;
  }
}

async function renderListDetail(listId) {
  if (!state.user) {
    navigate("lists");
    return;
  }
  mainEl.innerHTML = renderCinemaLoader();

  try {
    const { list } = await api.getListDetail(listId);
    const movies = list.movies || [];
    const existingIds = new Set(movies.map((m) => m.id));

    mainEl.innerHTML = `
      <div class="container">
        <div style="margin-bottom:14px;">
          <button type="button" class="btn btn-ghost btn-sm" data-nav="lists">← Back to All Lists</button>
        </div>
        <div class="page-header">
          <div>
            <p class="section-eyebrow">${list.is_ranked ? "Ranked List" : "Custom List"} · ${movies.length} ${movies.length === 1 ? "Movie" : "Movies"}</p>
            <h1 class="page-title">${esc(list.name)}</h1>
            ${list.description ? `<p class="section-subtitle">${esc(list.description)}</p>` : ""}
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary btn-sm" id="edit-list-btn">Edit Details</button>
            <button type="button" class="btn btn-danger btn-sm" id="delete-list-btn">Delete List</button>
          </div>
        </div>

        <div class="list-add-picker">
          <div class="field">
            <label for="list-movie-search">Add Movies to This List</label>
            <input type="search" class="input" id="list-movie-search" placeholder="Search any Indian or world movie to add to this list…" autocomplete="off" />
          </div>
          <div class="picker-results" id="list-picker-results"></div>
        </div>

        ${
          movies.length
            ? `
          <div class="list-detail-items">
            ${movies
              .map(
                (m, idx) => `
                <div class="list-detail-item">
                  <span class="list-pos">${list.is_ranked ? `#${idx + 1}` : "•"}</span>
                  <img src="${esc(m.poster_url)}" alt="${esc(m.title)}" decoding="async" style="width:56px;aspect-ratio:2/3;object-fit:cover;border-radius:6px;cursor:pointer;" data-open-movie="${m.id}" />
                  <div style="min-width:0;cursor:pointer;" data-open-movie="${m.id}">
                    <div style="font-weight:700;font-size:0.98rem;">${esc(m.title)}</div>
                    <div class="field-hint">
                      ${esc(formatReleaseDate(m.release_date, m.release_year))} · ${esc(m.language_name)} · ${esc(m.director || m.industry)}
                      ${m.user_state?.rating ? ` · <span style="color:var(--star-gold);">${formatStarsText(m.user_state.rating)}</span>` : ""}
                    </div>
                  </div>
                  <div class="list-detail-actions">
                    ${idx > 0 ? `<button type="button" class="btn btn-ghost btn-sm" data-move="up" data-idx="${idx}" title="Move up">↑</button>` : ""}
                    ${idx < movies.length - 1 ? `<button type="button" class="btn btn-ghost btn-sm" data-move="down" data-idx="${idx}" title="Move down">↓</button>` : ""}
                    <button type="button" class="btn btn-ghost btn-sm" data-remove-id="${m.id}">Remove</button>
                  </div>
                </div>
              `
              )
              .join("")}
          </div>
        `
            : `<div class="empty-state"><h3>No movies in this list yet</h3><p>Search above to add movies immediately.</p></div>`
        }
      </div>
    `;

    mainEl.querySelector("#edit-list-btn").addEventListener("click", () =>
      openListFormModal(list, () => renderListDetail(listId))
    );
    mainEl.querySelector("#delete-list-btn").addEventListener("click", async () => {
      if (!confirm(`Delete "${list.name}"?`)) return;
      const res = await api.deleteList(listId);
      state.stats = res.stats;
      showToast(`Deleted "${list.name}"`);
      navigate("lists");
    });

    const searchInput = mainEl.querySelector("#list-movie-search");
    const pickerBox = mainEl.querySelector("#list-picker-results");
    let timer = null;
    searchInput.addEventListener("input", () => {
      clearTimeout(timer);
      const q = searchInput.value.trim();
      if (!q) {
        pickerBox.innerHTML = "";
        return;
      }
      timer = setTimeout(async () => {
        const data = await api.searchMovies({ q, limit: 8 });
        pickerBox.innerHTML = (data.results || [])
          .map((m) => {
            const added = existingIds.has(m.id);
            return `
              <div class="picker-row">
                <div style="min-width:0;">
                  <div style="font-size:0.85rem;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(m.title)}</div>
                  <div class="field-hint">${m.release_year || ""} · ${esc(m.language_name)}</div>
                </div>
                <button type="button" class="btn ${added ? "btn-ghost" : "btn-primary"} btn-sm" data-pick-add="${m.id}" ${added ? "disabled" : ""}>
                  ${added ? "Added" : "+ Add"}
                </button>
              </div>
            `;
          })
          .join("");
        pickerBox.querySelectorAll("[data-pick-add]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            await api.addMovieToList(listId, Number(btn.dataset.pickAdd));
            showToast("Added to list", "success");
            renderListDetail(listId);
          });
        });
      }, 200);
    });

    mainEl.querySelectorAll("[data-open-movie]").forEach((el) => {
      el.addEventListener("click", () => openMovieModal(Number(el.dataset.openMovie)));
    });
    mainEl.querySelectorAll("[data-remove-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api.removeMovieFromList(listId, Number(btn.dataset.removeId));
        showToast("Removed from list");
        renderListDetail(listId);
      });
    });
    mainEl.querySelectorAll("[data-move]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.idx);
        const dir = btn.dataset.move === "up" ? -1 : 1;
        const ids = movies.map((m) => m.id);
        [ids[idx], ids[idx + dir]] = [ids[idx + dir], ids[idx]];
        await api.reorderList(listId, ids);
        renderListDetail(listId);
      });
    });
  } catch (err) {
    mainEl.innerHTML = `<div class="container"><div class="empty-state"><h3>List not found</h3><p>${esc(err.message)}</p></div></div>`;
  }
}

/* --------------------------------------------------------------------------
   Shared Auth Gate & Bootstrap
   -------------------------------------------------------------------------- */

function renderAuthGate(title, description) {
  return `
    <div class="container">
      <div class="empty-state" style="max-width:540px;margin:40px auto;">
        <p class="section-eyebrow" style="margin-bottom:6px;">Member Feature</p>
        <h1 class="section-title" style="margin-bottom:10px;">${esc(title)}</h1>
        <p>${esc(description)}</p>
        <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary" id="gate-register-btn">Create Account</button>
          <button type="button" class="btn btn-secondary" id="gate-login-btn">Sign In</button>
        </div>
      </div>
    </div>
  `;
}

function bindAuthGate() {
  mainEl.querySelector("#gate-register-btn")?.addEventListener("click", () => openAuthModal("register"));
  mainEl.querySelector("#gate-login-btn")?.addEventListener("click", () => openAuthModal("login"));
}

async function renderCurrentRoute(prefetchedGridData = null) {
  updateHeader();
  if (state.route === "movies") await renderMoviesView(prefetchedGridData);
  else if (state.route === "watchlist") await renderWatchlist();
  else if (state.route === "diary") await renderDiary();
  else if (state.route === "lists") await renderLists();
  else if (state.route === "list-detail") await renderListDetail(state.activeListId);
  else if (state.route === "wrapped") await renderWrappedView(mainEl, { onNavigate: (r) => navigate(r) });
}

function parseInitialHash() {
  const raw = (window.location.hash || "").replace(/^#/, "");
  if (raw.startsWith("list/")) {
    const id = Number(raw.split("/")[1]);
    if (id) {
      state.route = "list-detail";
      state.activeListId = id;
      return;
    }
  }
  if (raw.startsWith("wrapped/")) {
    const yr = raw.split("/")[1];
    if (/^\d{4}$/.test(yr)) state.wrappedYear = yr;
    state.route = "wrapped";
    return;
  }
  const map = {
    home: "movies",
    discover: "movies",
    movies: "movies",
    watchlist: "watchlist",
    diary: "diary",
    lists: "lists",
    wrapped: "wrapped",
  };
  state.route = map[raw] || "movies";
}

function initTileHoverSpotlight() {
  if (!window.matchMedia || !window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
    return;
  }
  const tileSelector =
    ".movie-card, .carousel-card, .ledger-stat, .list-card, .list-detail-item, .portal-card, .guest-strip, .wrapped-dashboard, .synced-event-row, .home-wrapped-banner, .cw-recap-item, .theatre-card";
  document.addEventListener(
    "pointermove",
    (e) => {
      const tile = e.target?.closest?.(tileSelector);
      if (!tile) return;
      const rect = tile.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const x = Math.round(((e.clientX - rect.left) / rect.width) * 100);
      const y = Math.round(((e.clientY - rect.top) / rect.height) * 100);
      tile.style.setProperty("--mx", `${x}%`);
      tile.style.setProperty("--my", `${y}%`);
    },
    { passive: true }
  );
}

async function bootstrap() {
  initPosterLoader();
  initTileHoverSpotlight();
  initInactivityListeners();

  setLogoutCallback(async ({ reason = "manual" } = {}) => {
    await performLogout({ reason });
  });
  setAuthSuccessCallback(() => {
    state.logoutNotice = null;
    try {
      sessionStorage.removeItem(LOGOUT_NOTICE_KEY);
    } catch {
      // ignore
    }
    startInactivityWatchdog();
  });
  setSessionExpiredCallback(() => {
    if (state.user && !_logoutInFlight) {
      performLogout({ reason: "idle", skipServer: true });
    }
  });

  try {
    applyAccent(localStorage.getItem("cinewrapped_accent") || localStorage.getItem("cineledger_accent_v5") || "crimson");
  } catch {
    applyAccent("crimson");
  }

  initSearchOverlay();

  setRefreshCallback(async () => {
    try {
      const h = await api.getHome(state.dashboardYear);
      state.carousel.new_releases = h.new_releases || state.carousel.new_releases;
      state.carousel.upcoming = h.upcoming || state.carousel.upcoming;
      if (h.stats) state.stats = h.stats;
      if (h.wrapped_status) state.wrappedStatus = h.wrapped_status;
    } catch {
      // ignore
    }
    updateHeader();
    if (isSearchOverlayOpen() && popupSearch.hasSearched) {
      fetchOverlayResults(popupSearch.page);
    }
    renderCurrentRoute();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (isAnyModalOpen()) {
        closeAllModals();
      } else if (isSearchOverlayOpen()) {
        closeSearchOverlay();
      }
      return;
    }
    if (
      e.key === "/" &&
      !e.metaKey &&
      !e.ctrlKey &&
      !e.altKey &&
      !isSearchOverlayOpen() &&
      !isAnyModalOpen() &&
      !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName || "")
    ) {
      e.preventDefault();
      openSearchOverlay();
    }
  });

  window.addEventListener("hashchange", () => {
    parseInitialHash();
    renderCurrentRoute();
  });

  parseInitialHash();

  const pendingNotice = consumePendingLogoutNotice();
  let serverExpired = false;
  let initialGridData = null;

  try {
    const isInitialMovies = state.route === "movies";
    const [meta, me, homeData, gridData] = await Promise.all([
      api.getMeta(),
      api.getMe(state.dashboardYear),
      isInitialMovies ? api.getHome(state.dashboardYear, false).catch(() => null) : Promise.resolve(null),
      isInitialMovies
        ? api
            .searchMovies({
              industry: state.filters.industry,
              sort: "popularity",
              page: state.filters.page,
              limit: 36,
            })
            .catch(() => null)
        : Promise.resolve(null),
    ]);
    state.meta = meta;
    state.user = me.user;
    state.stats = me.stats;
    if (homeData) {
      state.carousel.new_releases = homeData.new_releases || [];
      state.carousel.upcoming = homeData.upcoming || [];
      if (homeData.wrapped_status) state.wrappedStatus = homeData.wrapped_status;
    }
    if (!state.wrappedStatus && me.stats?.wrapped_status) {
      state.wrappedStatus = me.stats.wrapped_status;
    }
    if (gridData) initialGridData = gridData;

    if (me.session_idle_timeout_seconds) {
      state.sessionIdleTimeoutMs = Number(me.session_idle_timeout_seconds) * 1000;
    }
    serverExpired = Boolean(me.session_expired);
    syncTheatreDatalist();
    syncActorDatalist();
    populateOverlaySelects();
    if (state.user) {
      startInactivityWatchdog();
      // Load user's custom lists in the background so homepage never waits for it
      api
        .getLists()
        .then((listsResp) => {
          state.lists = listsResp?.lists || [];
        })
        .catch(() => {});
    }
  } catch (err) {
    showToast(`Startup error: ${err.message}`, "error");
  }

  // If user was logged out (either 30-min idle timeout or manual Sign Out), land on clean unauthenticated main page
  if (!state.user && (serverExpired || pendingNotice)) {
    const reason = serverExpired ? "idle" : pendingNotice.reason;
    state.logoutNotice = { reason };
    state.route = "movies";
    setRouteHash("movies");
  }

  updateHeader();
  await renderCurrentRoute(initialGridData);

  if (!state.user && state.logoutNotice) {
    if (state.logoutNotice.reason === "idle") {
      showToast("💀 Inactive for 30 min — Logged out of cinema!");
      openSessionEndedModal("idle");
    } else {
      showToast("🎬 Logged out of cinema! Click here to relogin anytime.");
    }
  }

  // Handle return from 1-Click Gmail OAuth consent flow
  try {
    const q = new URLSearchParams(window.location.search);
    const gmailSyncStatus = q.get("gmail_sync");
    if (gmailSyncStatus) {
      const imported = Number(q.get("imported") || 0);
      const email = q.get("email") || "";
      const errMsg = q.get("msg") || "";
      q.delete("gmail_sync");
      q.delete("imported");
      q.delete("email");
      q.delete("msg");
      const cleanQs = q.toString();
      window.history.replaceState(
        null,
        "",
        `${window.location.pathname}${cleanQs ? `?${cleanQs}` : ""}${window.location.hash || "#movies"}`
      );
      if (gmailSyncStatus === "connected") {
        showToast(
          imported > 0
            ? `Gmail connected${email ? ` (${email})` : ""}! Auto-synced ${imported} ticket${imported === 1 ? "" : "s"} into your Diary.`
            : `Gmail connected${email ? ` (${email})` : ""}! Future BookMyShow & District tickets will auto-sync.`,
          "success"
        );
      } else if (gmailSyncStatus === "error") {
        showToast(`Gmail connect failed: ${errMsg || "Please try again."}`, "error");
      }
    } else if (state.user && state.meta?.gmail_oauth_configured) {
      // Silently check for newly arrived BMS / District ticket emails (rate-limited server-side to 15 min)
      api
        .syncGmailTickets(true)
        .then(async (res) => {
          if (res && !res.skipped && res.imported > 0) {
            const yrStats = await api.getStatsSummary(state.dashboardYear).catch(() => null);
            state.stats = yrStats?.stats || res.stats || state.stats;
            const titles = (res.synced_titles || []).slice(0, 2).join(", ");
            showToast(
              `Auto-synced ${res.imported} new ticket${res.imported === 1 ? "" : "s"} from Gmail${titles ? `: ${titles}` : ""}`,
              "success"
            );
            renderCurrentRoute();
          }
        })
        .catch(() => {});
    }
  } catch {
    // non-fatal
  }
}

bootstrap();

