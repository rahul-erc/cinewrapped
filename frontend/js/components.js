/**
 * Reusable CineWrapped UI components & modals
 */

import { api } from "./api.js?v=13";
import {
  esc,
  formatMoney,
  formatReleaseDate,
  formatRuntime,
  formatStarsText,
  state,
  todayISO,
  userInitials,
} from "./state.js?v=13";

let _onDataChanged = () => {};
export function setRefreshCallback(fn) {
  _onDataChanged = fn;
}

let _onLogout = null;
export function setLogoutCallback(fn) {
  _onLogout = fn;
}

let _onAuthSuccess = () => {};
export function setAuthSuccessCallback(fn) {
  _onAuthSuccess = fn;
}

export function renderCinemaLoader(compact = false) {
  return `
    <div class="loading-state ${compact ? "loading-state-compact" : ""}">
      <div class="cinema-loader" role="status" aria-live="polite" aria-label="Cinema Loading">
        <span class="cinema-loader-ring" aria-hidden="true"></span>
        <span class="cinema-loader-ring-inner" aria-hidden="true"></span>
        <span class="cinema-loader-label">
          <span class="cinema-loader-word">Cinema</span>
          <span class="cinema-loader-sub">Loading</span>
        </span>
      </div>
    </div>
  `;
}

export function showToast(message, variant = "default") {
  const region = document.getElementById("toast-region");
  if (!region) return;
  const el = document.createElement("div");
  el.className = `toast ${variant}`;
  el.textContent = message;
  region.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    el.style.transition = "opacity 200ms ease, transform 200ms ease";
    setTimeout(() => el.remove(), 220);
  }, 3000);
}

export const ICONS = {
  eye: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>`,
  heart: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21l7.8-7.6 1-1a5.5 5.5 0 0 0 0-7.8Z"/></svg>`,
  heartFill: `<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" stroke="currentColor" stroke-width="1.5"><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21l7.8-7.6 1-1a5.5 5.5 0 0 0 0-7.8Z"/></svg>`,
  bookmark: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`,
  bookmarkFill: `<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" stroke="currentColor" stroke-width="1.5"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`,
  close: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg>`,
  plus: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 5v14M5 12h14"/></svg>`,
  ticket: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/></svg>`,
};

/* --------------------------------------------------------------------------
   Movie Poster Card
   -------------------------------------------------------------------------- */

export function movieCardHTML(movie, { showActors = false } = {}) {
  const st = movie.user_state || {};
  const watched = Boolean(st.watched);
  const watchCount = Number(st.watch_count || (watched ? 1 : 0));
  const liked = Boolean(st.liked);
  const inWatchlist = Boolean(st.in_watchlist);
  const rating = st.rating;
  const spent = st.money_spent;
  const fallbackUrl = movie.fallback_poster_url || `/api/posters/${movie.id}.jpg?v=5`;
  const leadActor = (movie.cast_members || "").split(",").slice(0, 2).join(", ").trim();

  return `
    <article class="movie-card" data-movie-id="${movie.id}" tabindex="0" role="button" aria-label="Open ${esc(movie.title)} details">
      <div class="poster-wrap">
        <img
          src="${esc(movie.poster_url)}"
          alt="${esc(movie.title)} theatrical poster"
          decoding="async"
          onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src='${esc(fallbackUrl)}';}"
        />
        <div class="poster-badges">
          <span class="lang-tag">${esc(movie.language_name)}</span>
          <div class="status-pills">
            ${watchCount >= 2 ? `<span class="status-dot rewatch" title="Watched ${watchCount} times (${watchCount - 1} ${watchCount - 1 === 1 ? "rewatch" : "rewatches"})">${watchCount}×</span>` : watched ? `<span class="status-dot watched" title="Watched">✓</span>` : ""}
            ${liked ? `<span class="status-dot liked" title="Liked">♥</span>` : ""}
            ${inWatchlist ? `<span class="status-dot watchlist" title="In Watchlist">★</span>` : ""}
          </div>
        </div>
        <div class="poster-quick-bar">
          <button
            type="button"
            class="quick-icon-btn ${watched ? "is-watched" : ""}"
            data-quick-action="watched"
            data-movie-id="${movie.id}"
            title="${watched ? "Edit Cinema Log" : "Mark Watched & Log"}"
          >${ICONS.eye}</button>
          <button
            type="button"
            class="quick-icon-btn ${liked ? "is-liked" : ""}"
            data-quick-action="like"
            data-movie-id="${movie.id}"
            title="${liked ? "Remove Like" : "Like Movie"}"
          >${liked ? ICONS.heartFill : ICONS.heart}</button>
          <button
            type="button"
            class="quick-icon-btn ${inWatchlist ? "is-on-watchlist" : ""}"
            data-quick-action="watchlist"
            data-movie-id="${movie.id}"
            title="${inWatchlist ? "Remove from Watchlist" : "Add to Watchlist"}"
          >${inWatchlist ? ICONS.bookmarkFill : ICONS.bookmark}</button>
        </div>
      </div>
      <div class="card-info">
        <div class="card-title" title="${esc(movie.title)}">${esc(movie.title)}</div>
        <div class="card-sub">
          <span>${esc(formatReleaseDate(movie.release_date, movie.release_year))}</span>
          ${movie.vote_average ? `<span style="color:var(--star-gold);">★ ${movie.vote_average.toFixed(1)}</span>` : ""}
        </div>
        ${showActors && leadActor ? `<div class="card-actors" title="${esc(movie.cast_members)}">${esc(leadActor)}</div>` : ""}
        ${
          rating || (spent !== null && spent !== undefined && spent > 0)
            ? `<div class="card-rating-row">
                ${rating ? `<span>${formatStarsText(rating)}</span>` : ""}
                ${spent > 0 ? `<span class="card-spend-chip">${esc(formatMoney(spent, st.currency))}</span>` : ""}
              </div>`
            : ""
        }
      </div>
    </article>
  `;
}

/* --------------------------------------------------------------------------
   Interactive 5-Star Half-Step Rating Widget
   -------------------------------------------------------------------------- */

function starSvg(fillMode, uid) {
  if (fillMode === "full") {
    return `<svg viewBox="0 0 24 24"><path fill="#f5b82e" stroke="#f5b82e" stroke-width="1.2" d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.3 6.1 20.5l1.2-6.5L2.5 9.4l6.6-.9L12 2.5z"/></svg>`;
  }
  if (fillMode === "half") {
    return `<svg viewBox="0 0 24 24">
      <defs>
        <linearGradient id="hs-${uid}" x1="0" x2="1" y1="0" y2="0">
          <stop offset="50%" stop-color="#f5b82e"/>
          <stop offset="50%" stop-color="transparent"/>
        </linearGradient>
      </defs>
      <path fill="url(#hs-${uid})" stroke="#f5b82e" stroke-width="1.4" d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.3 6.1 20.5l1.2-6.5L2.5 9.4l6.6-.9L12 2.5z"/>
    </svg>`;
  }
  return `<svg viewBox="0 0 24 24"><path fill="none" stroke="rgba(255,255,255,0.28)" stroke-width="1.4" d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.3 6.1 20.5l1.2-6.5L2.5 9.4l6.6-.9L12 2.5z"/></svg>`;
}

function renderStarsControl(container, value, onChange) {
  let hoverVal = null;

  function paint() {
    const activeVal = hoverVal !== null ? hoverVal : value || 0;
    const slots = [1, 2, 3, 4, 5]
      .map((starNum) => {
        const halfVal = starNum - 0.5;
        let mode = "empty";
        if (activeVal >= starNum) mode = "full";
        else if (activeVal >= halfVal) mode = "half";
        return `
          <span class="star-slot">
            ${starSvg(mode, `${starNum}-${Math.random().toString(36).slice(2, 6)}`)}
            <button type="button" class="star-half-btn left" data-val="${halfVal}" aria-label="Rate ${halfVal} stars"></button>
            <button type="button" class="star-half-btn right" data-val="${starNum}" aria-label="Rate ${starNum} stars"></button>
          </span>
        `;
      })
      .join("");

    container.innerHTML = `
      <div class="stars-interactive" role="radiogroup" aria-label="5 star rating">${slots}</div>
      <div class="star-readout">
        <span>${activeVal ? `${activeVal.toFixed(1)} / 5.0` : "Unrated"}</span>
        ${value ? `<button type="button" class="btn btn-ghost btn-sm" id="clear-star-btn">Clear</button>` : ""}
      </div>
    `;

    container.querySelectorAll(".star-half-btn").forEach((btn) => {
      const val = parseFloat(btn.dataset.val);
      btn.addEventListener("mouseenter", () => {
        hoverVal = val;
        paint();
      });
      btn.addEventListener("click", () => {
        value = value === val ? null : val;
        hoverVal = null;
        onChange(value);
        paint();
      });
    });

    container.querySelector(".stars-interactive").addEventListener("mouseleave", () => {
      if (hoverVal !== null) {
        hoverVal = null;
        paint();
      }
    });

    container.querySelector("#clear-star-btn")?.addEventListener("click", () => {
      value = null;
      hoverVal = null;
      onChange(null);
      paint();
    });
  }

  paint();
}

/* --------------------------------------------------------------------------
   Modal Lifecycle
   -------------------------------------------------------------------------- */

export function closeAllModals() {
  ["movie-modal-backdrop", "auth-modal-backdrop", "form-modal-backdrop"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.hidden = true;
  });
  document.getElementById("form-modal-content")?.classList.remove("modal-portals-wide");
  const searchOpen = document.getElementById("search-overlay") && !document.getElementById("search-overlay").hidden;
  if (!searchOpen) {
    document.body.style.overflow = "";
  }
}

function showBackdrop(id) {
  closeAllModals();
  const el = document.getElementById(id);
  if (el) {
    el.hidden = false;
    document.body.style.overflow = "hidden";
  }
}

/* --------------------------------------------------------------------------
   Movie Detail + Release Details + Cinema Logger Modal
   -------------------------------------------------------------------------- */

export async function openMovieModal(movieId, { precheckWatched = false, openRewatch = false } = {}) {
  const backdrop = document.getElementById("movie-modal-backdrop");
  const content = document.getElementById("movie-modal-content");
  showBackdrop("movie-modal-backdrop");
  content.innerHTML = renderCinemaLoader();

  try {
    const [{ movie }, listsResp] = await Promise.all([
      api.getMovie(movieId),
      state.user ? api.getLists() : Promise.resolve({ lists: [] }),
    ]);
    if (state.user) state.lists = listsResp.lists || [];
    renderMovieModalContent(content, movie, { precheckWatched, openRewatch });
  } catch (err) {
    content.innerHTML = `
      <div style="padding:36px;text-align:center;">
        <p>${esc(err.message)}</p>
        <button class="btn btn-secondary" id="close-err-modal">Close</button>
      </div>
    `;
    content.querySelector("#close-err-modal")?.addEventListener("click", closeAllModals);
  }

  backdrop.onclick = (e) => {
    if (e.target === backdrop) closeAllModals();
  };
}

const FORMAT_OPTIONS = ["2D", "3D", "IMAX 2D", "IMAX 3D", "Dolby Atmos", "PCX", "Laser 2D", "4DX", "OTT"];
const PLATFORM_OPTIONS = [
  { id: "manual", label: "Manual" },
  { id: "bookmyshow", label: "BookMyShow" },
  { id: "district", label: "District" },
  { id: "cinema_direct", label: "Cinema Direct" },
  { id: "ott", label: "Home / OTT" },
];
const PLATFORM_BADGE_MAP = {
  bookmyshow: { label: "BMS", cls: "bms" },
  district: { label: "District", cls: "district" },
  cinema_direct: { label: "Direct", cls: "direct" },
  manual: { label: "Manual", cls: "manual" },
  ott: { label: "OTT", cls: "ott" },
};

function renderMovieModalContent(container, movie, { precheckWatched = false, openRewatch = false } = {}) {
  const st = movie.user_state || {
    watched: false,
    liked: false,
    rating: null,
    money_spent: null,
    currency: state.user?.preferred_currency || "INR",
    theatre_location: "",
    watched_date: "",
    notes: "",
    watch_count: 0,
    rewatch_count: 0,
    total_tickets: 0,
    visits: [],
    in_watchlist: false,
    list_ids: [],
  };

  let visitsList = Array.isArray(st.visits) ? [...st.visits] : [];
  let rewatchDrawerOpen = Boolean(openRewatch);
  let logDraft = {
    watched: precheckWatched ? true : Boolean(st.watched || visitsList.length > 0),
    liked: Boolean(st.liked),
    rating: st.rating,
    in_watchlist: Boolean(st.in_watchlist),
    list_ids: new Set(st.list_ids || []),
  };

  const defaultCurr = st.currency || state.user?.preferred_currency || "INR";
  const currencyOptions = state.meta.currencies
    .map(
      (c) =>
        `<option value="${c.code}" ${defaultCurr === c.code ? "selected" : ""}>${c.symbol} ${c.code}</option>`
    )
    .join("");
  const formatOptionsHTML = (selected = "2D") =>
    FORMAT_OPTIONS.map((f) => `<option value="${esc(f)}" ${selected === f ? "selected" : ""}>${esc(f)}</option>`).join("");
  const platformOptionsHTML = (selected = "manual") =>
    PLATFORM_OPTIONS.map((p) => `<option value="${p.id}" ${selected === p.id ? "selected" : ""}>${esc(p.label)}</option>`).join("");

  const renderRewatchSection = () => {
    const wc = visitsList.length || (logDraft.watched ? 1 : 0);
    const rwc = Math.max(0, visitsList.length - 1);
    const totalTickets = visitsList.reduce((acc, v) => acc + Number(v.ticket_count || 1), 0);
    const totalSpent = visitsList.reduce((acc, v) => acc + (v.money_spent !== null && v.money_spent !== undefined ? Number(v.money_spent) : 0), 0);
    const lastVisit = visitsList.length ? visitsList[visitsList.length - 1] : null;
    const visitRowsHTML = visitsList.length
      ? visitsList
          .slice()
          .reverse()
          .map((v) => {
            const pMeta = PLATFORM_BADGE_MAP[v.booking_platform] || PLATFORM_BADGE_MAP.manual;
            const label = v.visit_number === 1 ? "Watch #1" : `Rewatch #${v.visit_number - 1} (${v.visit_number}×)`;
            return `
              <div class="visit-row ${v.visit_number > 1 ? "is-rewatch" : ""}" data-visit-id="${v.id}">
                <div class="visit-row-main">
                  <div class="visit-row-top">
                    <span class="visit-num-pill ${v.visit_number > 1 ? "rewatch" : ""}">${esc(label)}</span>
                    <span class="visit-date">${esc(v.watched_date || "Date TBA")}</span>
                    <span class="visit-fmt-chip">${esc(v.screen_format || "2D")}</span>
                    <span class="visit-plat-chip ${pMeta.cls}">${esc(pMeta.label)}</span>
                  </div>
                  <div class="visit-row-meta">
                    <span>${esc(v.theatre_location || "No venue logged")}</span>
                    <span>· ${v.ticket_count || 1} ${(v.ticket_count || 1) === 1 ? "ticket" : "tickets"}</span>
                    ${v.notes ? `<span class="visit-note">· ${esc(v.notes)}</span>` : ""}
                  </div>
                </div>
                <div class="visit-row-right">
                  <strong class="visit-price">${v.money_spent !== null && v.money_spent !== undefined ? esc(formatMoney(v.money_spent, v.currency || defaultCurr)) : "—"}</strong>
                  <button type="button" class="visit-del-btn" data-delete-visit="${v.id}" title="Remove this screening" aria-label="Remove screening ${v.visit_number}">×</button>
                </div>
              </div>
            `;
          })
          .join("")
      : `<p class="field-hint" style="margin:0;">Save your first watch below or click <strong>+ Rewatch</strong> to log multiple theatre screenings with separate ticket prices &amp; venues.</p>`;

    return `
      <div class="rewatch-section" id="rewatch-section">
        <div class="rewatch-head">
          <div>
            <span class="rewatch-title">Screenings &amp; Rewatch Counter</span>
            <span class="rewatch-summary" id="rewatch-counter-summary">
              <strong>${wc}×</strong> watched · <strong>${rwc}</strong> ${rwc === 1 ? "rewatch" : "rewatches"}${
                visitsList.length ? ` · ${totalTickets} tix · ${esc(formatMoney(totalSpent, lastVisit?.currency || defaultCurr))}` : ""
              }
            </span>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" id="toggle-rewatch-drawer-btn">
            ${rewatchDrawerOpen ? "Close" : `↻ + Add Rewatch${wc >= 1 ? ` (#${wc + 1})` : ""}`}
          </button>
        </div>

        <div class="rewatch-drawer" id="rewatch-drawer" ${rewatchDrawerOpen ? "" : "hidden"}>
          <div class="rewatch-drawer-title">Log Rewatch Screening #${wc + 1}</div>
          <div class="form-grid-2">
            <div class="field">
              <label for="rw-money-spent">Ticket Price / Spend</label>
              <div class="spend-input-group">
                <select class="select" id="rw-currency" aria-label="Rewatch currency">${currencyOptions}</select>
                <input type="number" class="input" id="rw-money-spent" min="0" step="any" placeholder="e.g. 520" />
              </div>
            </div>
            <div class="field">
              <label for="rw-watched-date">Rewatch Date</label>
              <input type="date" class="input" id="rw-watched-date" value="${todayISO()}" />
            </div>
          </div>
          <div class="field">
            <label for="rw-theatre-location">Theatre / Venue</label>
            <input type="text" class="input" id="rw-theatre-location" list="theatre-suggestions" placeholder="e.g. AMB Cinemas — Hyderabad, PVR IMAX…" value="${esc(lastVisit?.theatre_location || st.theatre_location || "")}" />
          </div>
          <div class="form-grid-3">
            <div class="field">
              <label for="rw-tickets">Tickets</label>
              <input type="number" class="input" id="rw-tickets" min="1" max="50" value="1" />
            </div>
            <div class="field">
              <label for="rw-format">Format</label>
              <select class="select" id="rw-format">${formatOptionsHTML(lastVisit?.screen_format || "2D")}</select>
            </div>
            <div class="field">
              <label for="rw-platform">Booked Via</label>
              <select class="select" id="rw-platform">${platformOptionsHTML("manual")}</select>
            </div>
          </div>
          <div class="field">
            <label for="rw-notes">Rewatch Note (Optional)</label>
            <input type="text" class="input" id="rw-notes" maxlength="1000" placeholder="e.g. IMAX rewatch with friends, crazy interval response…" />
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="btn btn-ghost btn-sm" id="cancel-rewatch-btn">Cancel</button>
            <button type="button" class="btn btn-primary btn-sm" id="save-rewatch-btn">Save Rewatch Screening</button>
          </div>
        </div>

        ${visitsList.length ? `<div class="visits-history" id="visits-history-list">${visitRowsHTML}</div>` : `<div style="margin-top:8px;">${visitRowsHTML}</div>`}
      </div>
    `;
  };

  const renderReviewListsSection = () => {
    const selectedNames = state.lists.filter((l) => logDraft.list_ids.has(l.id)).map((l) => l.name);
    const items = state.lists.length
      ? state.lists
          .map((lst) => {
            const checked = logDraft.list_ids.has(lst.id);
            return `
              <label class="list-check-item ${checked ? "selected" : ""}">
                <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                  <input type="checkbox" class="movie-list-checkbox" data-list-id="${lst.id}" ${checked ? "checked" : ""} />
                  <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(lst.name)}</span>
                </span>
                <span class="field-hint">${lst.movie_count} ${lst.movie_count === 1 ? "film" : "films"}</span>
              </label>
            `;
          })
          .join("")
      : `<p class="field-hint" style="margin:0;">No custom lists yet — create your first list below.</p>`;

    return `
      <div class="review-lists-section" id="review-lists-section">
        <div class="review-lists-head">
          <label style="margin:0;">Add to Lists (${logDraft.list_ids.size})</label>
          <span class="field-hint">${selectedNames.length ? `Saved in ${selectedNames.length} ${selectedNames.length === 1 ? "list" : "lists"}` : "Select existing or create new"}</span>
        </div>
        ${
          selectedNames.length
            ? `<div class="review-selected-chips">${selectedNames
                .map((n) => `<span class="filter-tag">${esc(n)}</span>`)
                .join("")}</div>`
            : ""
        }
        <div class="lists-check-stack">${items}</div>
        <div class="inline-create-list" id="inline-create-list-row">
          <input type="text" class="input" id="inline-list-name" placeholder="Create a new list &amp; add this movie…" maxlength="90" />
          <button type="button" class="btn btn-secondary btn-sm" id="inline-create-list-btn">+ Create &amp; Add</button>
        </div>
      </div>
    `;
  };

  const renderLeftListsSummary = () => {
    if (!state.user) {
      return `
        <div class="lists-picker-box">
          <p class="lists-picker-title">Custom Lists</p>
          <p class="field-hint" style="margin:0;">Sign in to save this movie to 1 or more custom lists.</p>
        </div>
      `;
    }
    const count = logDraft.list_ids.size;
    const names = state.lists.filter((l) => logDraft.list_ids.has(l.id)).map((l) => l.name);
    return `
      <div class="lists-picker-box" id="modal-lists-box">
        <p class="lists-picker-title">In Your Lists (${count})</p>
        ${
          names.length
            ? `<div class="review-selected-chips">${names.map((n) => `<span class="filter-tag">${esc(n)}</span>`).join("")}</div>`
            : `<p class="field-hint" style="margin:0;">Not in any custom list yet.</p>`
        }
        <button type="button" class="btn btn-ghost btn-sm" id="jump-to-review-lists-btn" style="width:100%;">
          ${ICONS.plus} Add / Create List in Review
        </button>
      </div>
    `;
  };

  container.innerHTML = `
    <button type="button" class="modal-close" id="movie-modal-close" aria-label="Close modal">${ICONS.close}</button>
    <div class="movie-modal-layout">
      <div class="movie-modal-left">
        <img class="movie-modal-poster" src="${esc(movie.poster_url)}" alt="${esc(movie.title)} poster" />
        <button
          type="button"
          class="btn ${logDraft.in_watchlist ? "btn-active-gold" : "btn-secondary"}"
          id="modal-watchlist-btn"
          style="width:100%;"
        >
          ${logDraft.in_watchlist ? ICONS.bookmarkFill : ICONS.bookmark}
          <span>${logDraft.in_watchlist ? "In Your Watchlist" : "Add to Watchlist"}</span>
        </button>
        <div id="modal-lists-summary-wrapper">${renderLeftListsSummary()}</div>
      </div>

      <div class="movie-modal-right">
        <div>
          <h2 class="movie-detail-title" id="movie-modal-title">${esc(movie.title)}</h2>
          ${
            movie.original_title && movie.original_title !== movie.title
              ? `<p class="movie-detail-orig">${esc(movie.original_title)}</p>`
              : ""
          }
        </div>

        <div class="meta-strip">
          <span class="meta-chip accent">${esc(movie.industry || movie.language_name)}</span>
          <span class="meta-chip">${esc(movie.certificate || "UA")}</span>
          ${movie.runtime ? `<span class="meta-chip">${formatRuntime(movie.runtime)}</span>` : ""}
          ${movie.vote_average ? `<span class="meta-chip" style="color:var(--star-gold);">★ ${movie.vote_average.toFixed(1)} / 10</span>` : ""}
          ${movie.genres.map((g) => `<span class="meta-chip">${esc(g)}</span>`).join("")}
        </div>

        <!-- Complete Release Details Box -->
        <div class="release-details-grid">
          <div><span>Release Date: </span><strong>${esc(formatReleaseDate(movie.release_date, movie.release_year))}</strong></div>
          <div><span>Language &amp; Country: </span><strong>${esc(movie.language_name)} · ${esc(movie.country_name)}</strong></div>
          ${movie.director ? `<div><span>Director: </span><strong>${esc(movie.director)}</strong></div>` : ""}
          ${movie.imdb_id ? `<div><span>IMDb / TMDB: </span><strong>${esc(movie.imdb_id)}${movie.tmdb_id ? ` · #${movie.tmdb_id}` : ""}</strong></div>` : ""}
          ${movie.cast_members ? `<div style="grid-column:1 / -1;"><span>Starring: </span><strong>${esc(movie.cast_members)}</strong></div>` : ""}
        </div>

        ${movie.overview ? `<p class="movie-overview">${esc(movie.overview)}</p>` : ""}

        ${
          state.user
            ? `
          <form class="logger-panel" id="movie-log-form">
            <div class="logger-panel-head">
              <h3>Review, Rating, Spend, Theatre &amp; Lists</h3>
              <span class="field-hint">${st.watched ? "Saved in Diary" : "Not logged yet"}</span>
            </div>

            <div class="toggle-action-row">
              <button type="button" class="toggle-pill-btn ${logDraft.watched ? "active-watched" : ""}" id="toggle-watched-btn">
                ${ICONS.eye}
                <span>${logDraft.watched ? "Watched" : "Not Watched"}</span>
              </button>
              <button type="button" class="toggle-pill-btn ${logDraft.liked ? "active-liked" : ""}" id="toggle-liked-btn">
                ${logDraft.liked ? ICONS.heartFill : ICONS.heart}
                <span>${logDraft.liked ? "Liked" : "Not Liked"}</span>
              </button>
              <button type="button" class="toggle-pill-btn ${visitsList.length >= 2 ? "active-rewatch" : ""}" id="quick-rewatch-pill-btn">
                <span aria-hidden="true">↻</span>
                <span id="quick-rewatch-pill-label">${visitsList.length >= 2 ? `Rewatch (${visitsList.length}×)` : "Rewatch"}</span>
              </button>
            </div>

            <!-- Rewatch Counter & Individual Theatre Visits (Price, Venue, Date, Format per Screening) -->
            <div id="modal-rewatch-wrapper">${renderRewatchSection()}</div>

            <div class="field">
              <label>5-Star Rating</label>
              <div class="star-rating-box" id="modal-star-rating"></div>
            </div>

            <div class="form-grid-2">
              <div class="field">
                <label for="log-money-spent">${visitsList.length >= 2 ? "Total Spend Across Visits" : "Money Spent (Tickets / Snacks)"}</label>
                <div class="spend-input-group">
                  <select class="select" id="log-currency" aria-label="Currency" ${visitsList.length >= 2 ? "disabled" : ""}>${currencyOptions}</select>
                  <input
                    type="number"
                    class="input"
                    id="log-money-spent"
                    min="0"
                    step="any"
                    placeholder="e.g. 450"
                    ${visitsList.length >= 2 ? "readonly title='Managed via individual screenings above'" : ""}
                    value="${st.money_spent !== null && st.money_spent !== undefined ? st.money_spent : ""}"
                  />
                </div>
              </div>

              <div class="field">
                <label for="log-watched-date">${visitsList.length >= 2 ? "Latest Watched Date" : "Watched Date"}</label>
                <input
                  type="date"
                  class="input"
                  id="log-watched-date"
                  ${visitsList.length >= 2 ? "readonly" : ""}
                  value="${esc(st.watched_date || (logDraft.watched ? todayISO() : ""))}"
                />
              </div>
            </div>

            <div class="field">
              <label for="log-theatre-location">${visitsList.length >= 2 ? "Latest Theatre / Venue" : "Theatre Location / Venue"}</label>
              <input
                type="text"
                class="input"
                id="log-theatre-location"
                list="theatre-suggestions"
                placeholder="e.g. AMB Cinemas — Hyderabad, PVR IMAX — Mumbai, Home / OTT"
                ${visitsList.length >= 2 ? "readonly" : ""}
                value="${esc(st.theatre_location || "")}"
              />
            </div>

            <div class="form-grid-3" ${visitsList.length >= 2 ? "hidden" : ""}>
              <div class="field">
                <label for="log-ticket-count">Tickets</label>
                <input type="number" class="input" id="log-ticket-count" min="1" max="50" value="${visitsList[0]?.ticket_count || 1}" />
              </div>
              <div class="field">
                <label for="log-screen-format">Format</label>
                <select class="select" id="log-screen-format">${formatOptionsHTML(visitsList[0]?.screen_format || "2D")}</select>
              </div>
              <div class="field">
                <label for="log-booking-platform">Booked Via</label>
                <select class="select" id="log-booking-platform">${platformOptionsHTML(visitsList[0]?.booking_platform || "manual")}</select>
              </div>
            </div>

            <div class="field">
              <label for="log-notes">Personal Notes / Review (Optional)</label>
              <textarea class="textarea" id="log-notes" placeholder="Screen format, theatre experience, quick thoughts…">${esc(st.notes || "")}</textarea>
            </div>

            <!-- Integrated Add to Lists (Existing Lists + Create New List) right inside the Review Form -->
            <div id="modal-lists-wrapper">${renderReviewListsSection()}</div>

            ${
              logDraft.in_watchlist
                ? `<label class="checkbox-row">
                    <input type="checkbox" id="log-remove-watchlist" checked />
                    <span>Remove from Watchlist automatically when marked Watched</span>
                  </label>`
                : ""
            }

            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;padding-top:4px;">
              ${
                st.watched ||
                st.liked ||
                st.rating !== null && st.rating !== undefined ||
                st.money_spent !== null && st.money_spent !== undefined ||
                visitsList.length > 0 ||
                Boolean(st.theatre_location) ||
                Boolean(st.notes)
                  ? `<button type="button" class="btn btn-danger btn-sm" id="delete-log-btn" title="Completely remove this movie from your Diary, Watched count, and Spend">✕ Remove Movie Log</button>`
                  : `<span></span>`
              }
              <button type="submit" class="btn btn-primary" id="save-log-btn">Save Cinema Log</button>
            </div>
          </form>
        `
            : `
          <div class="logger-panel">
            <div class="logger-panel-head">
              <h3>Review, 5-Star Rating, Spend, Theatre &amp; Lists</h3>
            </div>
            <p class="field-hint" style="margin:0;font-size:0.88rem;">
              Sign in or create an account to save your watched status, likes, star ratings, ticket spend, theatre location, watchlist, and custom lists.
            </p>
            <div>
              <button type="button" class="btn btn-primary" id="modal-signin-prompt">Sign In / Register</button>
            </div>
          </div>
        `
        }
      </div>
    </div>
  `;

  container.querySelector("#movie-modal-close")?.addEventListener("click", closeAllModals);
  container.querySelector("#modal-signin-prompt")?.addEventListener("click", () => {
    openAuthModal("login", () => openMovieModal(movie.id));
  });

  const refreshYearStats = async (fallbackStats) => {
    try {
      const sResp = await api.getStatsSummary(state.dashboardYear);
      if (sResp?.stats) {
        state.stats = sResp.stats;
        return;
      }
    } catch {
      // fallback below
    }
    if (fallbackStats) state.stats = fallbackStats;
  };

  const wlBtn = container.querySelector("#modal-watchlist-btn");
  wlBtn?.addEventListener("click", async () => {
    if (!state.user) {
      openAuthModal("login", () => openMovieModal(movie.id));
      return;
    }
    try {
      if (logDraft.in_watchlist) {
        const res = await api.removeFromWatchlist(movie.id);
        logDraft.in_watchlist = false;
        await refreshYearStats(res.stats);
        showToast(`Removed "${movie.title}" from Watchlist`);
      } else {
        const res = await api.addToWatchlist(movie.id);
        logDraft.in_watchlist = true;
        await refreshYearStats(res.stats);
        showToast(`Saved "${movie.title}" to Watchlist`, "success");
      }
      wlBtn.className = `btn ${logDraft.in_watchlist ? "btn-active-gold" : "btn-secondary"}`;
      wlBtn.innerHTML = `${logDraft.in_watchlist ? ICONS.bookmarkFill : ICONS.bookmark}<span>${
        logDraft.in_watchlist ? "In Your Watchlist" : "Add to Watchlist"
      }</span>`;
      _onDataChanged();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  function bindLeftSummaryJump() {
    container.querySelector("#jump-to-review-lists-btn")?.addEventListener("click", () => {
      const sec = container.querySelector("#review-lists-section");
      if (sec) {
        sec.scrollIntoView({ behavior: "smooth", block: "center" });
        container.querySelector("#inline-list-name")?.focus();
      }
    });
  }
  bindLeftSummaryJump();

  function bindListsPicker() {
    const wrapper = container.querySelector("#modal-lists-wrapper");
    const summaryWrap = container.querySelector("#modal-lists-summary-wrapper");
    if (!wrapper || !state.user) return;

    const refreshBothListUIs = () => {
      wrapper.innerHTML = renderReviewListsSection();
      if (summaryWrap) {
        summaryWrap.innerHTML = renderLeftListsSummary();
        bindLeftSummaryJump();
      }
      bindListsPicker();
    };

    wrapper.querySelectorAll(".movie-list-checkbox").forEach((cb) => {
      cb.addEventListener("change", async () => {
        const listId = Number(cb.dataset.listId);
        try {
          if (cb.checked) {
            await api.addMovieToList(listId, movie.id);
            logDraft.list_ids.add(listId);
            showToast("Added to list", "success");
          } else {
            await api.removeMovieFromList(listId, movie.id);
            logDraft.list_ids.delete(listId);
            showToast("Removed from list");
          }
          const listsResp = await api.getLists();
          state.lists = listsResp.lists || [];
          refreshBothListUIs();
          _onDataChanged();
        } catch (err) {
          cb.checked = !cb.checked;
          showToast(err.message, "error");
        }
      });
    });

    const createAndAddList = async () => {
      const input = wrapper.querySelector("#inline-list-name");
      const btn = wrapper.querySelector("#inline-create-list-btn");
      const name = (input?.value || "").trim();
      if (!name) {
        input?.focus();
        return;
      }
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Adding…";
      }
      try {
        const res = await api.createList({ name, description: "", is_ranked: false, movie_id: movie.id });
        await refreshYearStats(res.stats);
        logDraft.list_ids.add(res.list.id);
        const listsResp = await api.getLists();
        state.lists = listsResp.lists || [];
        refreshBothListUIs();
        showToast(`Created "${name}" & added film`, "success");
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
        if (btn) {
          btn.disabled = false;
          btn.textContent = "+ Create & Add";
        }
      }
    };

    wrapper.querySelector("#inline-create-list-btn")?.addEventListener("click", createAndAddList);
    wrapper.querySelector("#inline-list-name")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        createAndAddList();
      }
    });
  }
  bindListsPicker();

  if (!state.user) return;

  const starBox = container.querySelector("#modal-star-rating");
  renderStarsControl(starBox, logDraft.rating, (newVal) => {
    logDraft.rating = newVal;
    if (newVal && !logDraft.watched) {
      logDraft.watched = true;
      syncToggleButtons();
    }
  });

  const watchedBtn = container.querySelector("#toggle-watched-btn");
  const likedBtn = container.querySelector("#toggle-liked-btn");
  const dateInput = container.querySelector("#log-watched-date");

  function syncToggleButtons() {
    watchedBtn.className = `toggle-pill-btn ${logDraft.watched ? "active-watched" : ""}`;
    watchedBtn.innerHTML = `${ICONS.eye}<span>${logDraft.watched ? "Watched" : "Not Watched"}</span>`;
    likedBtn.className = `toggle-pill-btn ${logDraft.liked ? "active-liked" : ""}`;
    likedBtn.innerHTML = `${logDraft.liked ? ICONS.heartFill : ICONS.heart}<span>${logDraft.liked ? "Liked" : "Not Liked"}</span>`;
    if (logDraft.watched && dateInput && !dateInput.value) {
      dateInput.value = todayISO();
    }
  }

  watchedBtn.addEventListener("click", () => {
    logDraft.watched = !logDraft.watched;
    syncToggleButtons();
  });

  likedBtn.addEventListener("click", () => {
    logDraft.liked = !logDraft.liked;
    syncToggleButtons();
  });

  function updateRewatchPill() {
    const pill = container.querySelector("#quick-rewatch-pill-btn");
    const lbl = container.querySelector("#quick-rewatch-pill-label");
    if (!pill || !lbl) return;
    pill.className = `toggle-pill-btn ${visitsList.length >= 2 ? "active-rewatch" : ""}`;
    lbl.textContent = visitsList.length >= 2 ? `Rewatch (${visitsList.length}×)` : "Rewatch";
  }

  function bindRewatchEvents() {
    const rwWrap = container.querySelector("#modal-rewatch-wrapper");
    if (!rwWrap) return;

    const repaintRewatch = () => {
      rwWrap.innerHTML = renderRewatchSection();
      updateRewatchPill();
      bindRewatchEvents();
    };

    rwWrap.querySelector("#toggle-rewatch-drawer-btn")?.addEventListener("click", () => {
      rewatchDrawerOpen = !rewatchDrawerOpen;
      repaintRewatch();
      if (rewatchDrawerOpen) {
        rwWrap.querySelector("#rw-money-spent")?.focus();
      }
    });

    rwWrap.querySelector("#cancel-rewatch-btn")?.addEventListener("click", () => {
      rewatchDrawerOpen = false;
      repaintRewatch();
    });

    rwWrap.querySelector("#save-rewatch-btn")?.addEventListener("click", async () => {
      const btn = rwWrap.querySelector("#save-rewatch-btn");
      const spentRaw = rwWrap.querySelector("#rw-money-spent")?.value.trim() || "";
      const ticketsRaw = Number(rwWrap.querySelector("#rw-tickets")?.value || 1);
      const rwPayload = {
        money_spent: spentRaw === "" ? null : Number(spentRaw),
        currency: rwWrap.querySelector("#rw-currency")?.value || defaultCurr,
        watched_date: rwWrap.querySelector("#rw-watched-date")?.value.trim() || todayISO(),
        theatre_location: rwWrap.querySelector("#rw-theatre-location")?.value.trim() || "",
        ticket_count: Number.isFinite(ticketsRaw) && ticketsRaw >= 1 ? Math.min(50, Math.round(ticketsRaw)) : 1,
        screen_format: rwWrap.querySelector("#rw-format")?.value || "2D",
        booking_platform: rwWrap.querySelector("#rw-platform")?.value || "manual",
        notes: rwWrap.querySelector("#rw-notes")?.value.trim() || "",
      };
      btn.disabled = true;
      btn.textContent = "Saving…";
      try {
        const res = await api.addMovieRewatch(movie.id, rwPayload);
        await refreshYearStats(res.stats);
        api.getMeta().then((m) => {
          state.meta = m;
          syncTheatreDatalist();
        });
        const wc = res.watch_count || (visitsList.length + 1);
        showToast(
          wc >= 2
            ? `Logged rewatch #${wc - 1} (${wc}× total) for "${movie.title}"`
            : `Logged screening for "${movie.title}"`,
          "success"
        );
        renderMovieModalContent(container, res.movie, { precheckWatched: true, openRewatch: false });
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Save Rewatch Screening";
      }
    });

    rwWrap.querySelectorAll("[data-delete-visit]").forEach((delBtn) => {
      delBtn.addEventListener("click", async () => {
        const vid = Number(delBtn.dataset.deleteVisit);
        delBtn.disabled = true;
        try {
          const res = await api.deleteMovieVisit(movie.id, vid);
          await refreshYearStats(res.stats);
          showToast(`Removed screening from "${movie.title}"`);
          renderMovieModalContent(container, res.movie, { precheckWatched: false, openRewatch: false });
          _onDataChanged();
        } catch (err) {
          showToast(err.message, "error");
          delBtn.disabled = false;
        }
      });
    });

    const rwTheatreInput = rwWrap.querySelector("#rw-theatre-location");
    if (rwTheatreInput) attachTheatreAutocomplete(rwTheatreInput);
  }
  bindRewatchEvents();

  const mainTheatreInput = container.querySelector("#log-theatre-location");
  if (mainTheatreInput) attachTheatreAutocomplete(mainTheatreInput);

  container.querySelector("#quick-rewatch-pill-btn")?.addEventListener("click", () => {
    rewatchDrawerOpen = true;
    const rwWrap = container.querySelector("#modal-rewatch-wrapper");
    if (rwWrap) {
      rwWrap.innerHTML = renderRewatchSection();
      updateRewatchPill();
      bindRewatchEvents();
      rwWrap.scrollIntoView({ behavior: "smooth", block: "nearest" });
      rwWrap.querySelector("#rw-money-spent")?.focus();
    }
  });

  if (openRewatch) {
    setTimeout(() => {
      container.querySelector("#modal-rewatch-wrapper")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      container.querySelector("#rw-money-spent")?.focus();
    }, 60);
  }

  container.querySelector("#movie-log-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const saveBtn = container.querySelector("#save-log-btn");
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";

    const moneyRaw = container.querySelector("#log-money-spent").value.trim();
    const ticketsVal = Number(container.querySelector("#log-ticket-count")?.value || 1);
    const payload = {
      watched: logDraft.watched,
      liked: logDraft.liked,
      rating: logDraft.rating,
      money_spent: moneyRaw === "" ? null : Number(moneyRaw),
      currency: container.querySelector("#log-currency").value,
      ticket_count: Number.isFinite(ticketsVal) && ticketsVal >= 1 ? Math.min(50, Math.round(ticketsVal)) : 1,
      screen_format: container.querySelector("#log-screen-format")?.value || "",
      booking_platform: container.querySelector("#log-booking-platform")?.value || "",
      theatre_location: container.querySelector("#log-theatre-location").value.trim(),
      watched_date: dateInput.value.trim(),
      notes: container.querySelector("#log-notes").value.trim(),
      remove_from_watchlist: Boolean(container.querySelector("#log-remove-watchlist")?.checked),
    };

    try {
      const res = await api.saveMovieLog(movie.id, payload);
      await refreshYearStats(res.stats);
      api.getMeta().then((m) => {
        state.meta = m;
        syncTheatreDatalist();
      });
      showToast(`Saved log for "${movie.title}"`, "success");
      closeAllModals();
      _onDataChanged();
    } catch (err) {
      showToast(err.message, "error");
      saveBtn.disabled = false;
      saveBtn.textContent = "Save Cinema Log";
    }
  });

  container.querySelector("#delete-log-btn")?.addEventListener("click", async () => {
    try {
      const res = await api.deleteMovieLog(movie.id);
      await refreshYearStats(res.stats);
      showToast(`Removed "${movie.title}" from your Diary & Watched list`);
      closeAllModals();
      _onDataChanged();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

/* --------------------------------------------------------------------------
   Auth Modal (Sign In + Register)
   -------------------------------------------------------------------------- */

export function openAuthModal(initialMode = "login", onAuthenticated = null) {
  const backdrop = document.getElementById("auth-modal-backdrop");
  const content = document.getElementById("auth-modal-content");
  showBackdrop("auth-modal-backdrop");
  let mode = initialMode;

  function render() {
    const currOptions = state.meta.currencies
      .map((c) => `<option value="${c.code}" ${c.code === "INR" ? "selected" : ""}>${c.symbol} ${c.code} — ${c.name}</option>`)
      .join("");

    content.innerHTML = `
      <button type="button" class="modal-close" id="auth-modal-close" aria-label="Close modal">${ICONS.close}</button>
      <p class="section-eyebrow" style="margin-bottom:4px;">CineWrapped Account</p>
      <h2 class="section-title" id="auth-modal-title" style="margin-bottom:16px;">
        ${mode === "login" ? "Welcome Back" : "Create Free Account"}
      </h2>

      <div class="auth-tabs">
        <button type="button" class="auth-tab ${mode === "login" ? "active" : ""}" id="tab-login">Sign In</button>
        <button type="button" class="auth-tab ${mode === "register" ? "active" : ""}" id="tab-register">Register</button>
      </div>

      <div class="form-error" id="auth-error" hidden></div>

      ${
        mode === "login"
          ? `
        <form class="auth-form" id="login-form">
          <div class="field">
            <label for="login-identifier">Email or Username</label>
            <input type="text" class="input" id="login-identifier" required placeholder="you@example.com or username" autocomplete="username" />
          </div>
          <div class="field">
            <label for="login-password">Password</label>
            <input type="password" class="input" id="login-password" required placeholder="Enter your password" autocomplete="current-password" />
          </div>
          <button type="submit" class="btn btn-primary btn-lg">Sign In</button>
        </form>
      `
          : `
        <form class="auth-form" id="register-form">
          <div class="field">
            <label for="reg-name">Full Name</label>
            <input type="text" class="input" id="reg-name" required minlength="2" placeholder="Your name" />
          </div>
          <div class="form-grid-2">
            <div class="field">
              <label for="reg-username">Username</label>
              <input type="text" class="input" id="reg-username" required minlength="3" placeholder="moviebuff" />
            </div>
            <div class="field">
              <label for="reg-currency">Currency</label>
              <select class="select" id="reg-currency">${currOptions}</select>
            </div>
          </div>
          <div class="field">
            <label for="reg-email">Email Address</label>
            <input type="email" class="input" id="reg-email" required placeholder="you@example.com" autocomplete="email" />
          </div>
          <div class="field">
            <label for="reg-password">Password</label>
            <input type="password" class="input" id="reg-password" required minlength="6" placeholder="At least 6 characters" autocomplete="new-password" />
          </div>
          <button type="submit" class="btn btn-primary btn-lg">Create Account</button>
        </form>
      `
      }
    `;

    content.querySelector("#auth-modal-close")?.addEventListener("click", closeAllModals);
    content.querySelector("#tab-login")?.addEventListener("click", () => {
      mode = "login";
      render();
    });
    content.querySelector("#tab-register")?.addEventListener("click", () => {
      mode = "register";
      render();
    });

    const errBox = content.querySelector("#auth-error");
    const showErr = (msg) => {
      errBox.textContent = msg;
      errBox.hidden = false;
    };

    const finishAuth = async (res, greeting) => {
      state.user = res.user;
      state.logoutNotice = null;
      if (res.session_idle_timeout_seconds) {
        state.sessionIdleTimeoutMs = Number(res.session_idle_timeout_seconds) * 1000;
      }
      const [listsResp, yearStats] = await Promise.all([
        api.getLists().catch(() => ({ lists: [] })),
        api.getStatsSummary(state.dashboardYear).catch(() => null),
      ]);
      state.stats = yearStats?.stats || res.stats;
      state.lists = listsResp.lists || [];
      _onAuthSuccess();
      closeAllModals();
      showToast(greeting, "success");
      _onDataChanged();
      if (onAuthenticated) onAuthenticated(res.user);
    };

    content.querySelector("#login-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      errBox.hidden = true;
      try {
        const res = await api.login({
          identifier: content.querySelector("#login-identifier").value.trim(),
          password: content.querySelector("#login-password").value,
        });
        await finishAuth(res, `Welcome back, ${res.user.name}`);
      } catch (err) {
        showErr(err.message);
      }
    });

    content.querySelector("#register-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      errBox.hidden = true;
      try {
        const res = await api.register({
          name: content.querySelector("#reg-name").value.trim(),
          username: content.querySelector("#reg-username").value.trim(),
          email: content.querySelector("#reg-email").value.trim(),
          password: content.querySelector("#reg-password").value,
          preferred_currency: content.querySelector("#reg-currency").value,
        });
        await finishAuth(res, `Account created — welcome, ${res.user.name}!`);
      } catch (err) {
        showErr(err.message);
      }
    });
  }

  render();
  backdrop.onclick = (e) => {
    if (e.target === backdrop) closeAllModals();
  };
}

/* --------------------------------------------------------------------------
   Custom Movie, List & Preferences Modals
   -------------------------------------------------------------------------- */

export function openCustomMovieModal(onCreated = null) {
  if (!state.user) {
    openAuthModal("login", () => openCustomMovieModal(onCreated));
    return;
  }
  const backdrop = document.getElementById("form-modal-backdrop");
  const content = document.getElementById("form-modal-content");
  showBackdrop("form-modal-backdrop");

  const langOpts = state.meta.languages.map((l) => `<option value="${l.code}">${esc(l.name)}</option>`).join("");
  const countryOpts = state.meta.countries.map((c) => `<option value="${c.code}">${esc(c.name)}</option>`).join("");

  content.innerHTML = `
    <button type="button" class="modal-close" id="form-modal-close" aria-label="Close modal">${ICONS.close}</button>
    <p class="section-eyebrow" style="margin-bottom:4px;">Expand Catalog</p>
    <h2 class="section-title" id="form-modal-title" style="margin-bottom:16px;">Add a Movie Manually</h2>
    <div class="form-error" id="custom-movie-err" hidden></div>
    <form class="auth-form" id="custom-movie-form">
      <div class="field">
        <label for="cm-title">Movie Title *</label>
        <input type="text" class="input" id="cm-title" required placeholder="e.g. Game Changer, Coolie, OG…" />
      </div>
      <div class="form-grid-2">
        <div class="field">
          <label for="cm-language">Language</label>
          <select class="select" id="cm-language">${langOpts}</select>
        </div>
        <div class="field">
          <label for="cm-country">Country</label>
          <select class="select" id="cm-country">${countryOpts}</select>
        </div>
      </div>
      <div class="form-grid-2">
        <div class="field">
          <label for="cm-date">Release Date</label>
          <input type="date" class="input" id="cm-date" />
        </div>
        <div class="field">
          <label for="cm-runtime">Runtime (mins)</label>
          <input type="number" class="input" id="cm-runtime" min="1" max="600" placeholder="e.g. 162" />
        </div>
      </div>
      <div class="form-grid-2">
        <div class="field">
          <label for="cm-director">Director</label>
          <input type="text" class="input" id="cm-director" placeholder="Director name" />
        </div>
        <div class="field">
          <label for="cm-cast">Lead Cast (comma-separated)</label>
          <input type="text" class="input" id="cm-cast" placeholder="Actor 1, Actor 2" />
        </div>
      </div>
      <div class="form-grid-2">
        <div class="field">
          <label for="cm-genres">Genres</label>
          <input type="text" class="input" id="cm-genres" placeholder="Action, Drama, Thriller" />
        </div>
        <div class="field">
          <label for="cm-poster">Poster Image URL (optional)</label>
          <input type="url" class="input" id="cm-poster" placeholder="Auto-fetched from official sources if blank" />
        </div>
      </div>
      <div class="field">
        <label for="cm-overview">Synopsis</label>
        <textarea class="textarea" id="cm-overview" placeholder="Short description…"></textarea>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:10px;">
        <button type="button" class="btn btn-ghost" id="cm-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">Add Movie</button>
      </div>
    </form>
  `;

  content.querySelector("#form-modal-close")?.addEventListener("click", closeAllModals);
  content.querySelector("#cm-cancel")?.addEventListener("click", closeAllModals);

  content.querySelector("#custom-movie-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = content.querySelector("#custom-movie-err");
    errBox.hidden = true;
    const runtimeRaw = content.querySelector("#cm-runtime").value.trim();
    try {
      const res = await api.createMovie({
        title: content.querySelector("#cm-title").value.trim(),
        language: content.querySelector("#cm-language").value,
        country: content.querySelector("#cm-country").value,
        release_date: content.querySelector("#cm-date").value,
        runtime: runtimeRaw ? Number(runtimeRaw) : null,
        director: content.querySelector("#cm-director").value.trim(),
        cast_members: content.querySelector("#cm-cast").value.trim(),
        genres: content.querySelector("#cm-genres").value.split(",").map((g) => g.trim()).filter(Boolean),
        poster_url: content.querySelector("#cm-poster").value.trim(),
        overview: content.querySelector("#cm-overview").value.trim(),
      });
      closeAllModals();
      showToast(`Added "${res.movie.title}"`, "success");
      _onDataChanged();
      if (onCreated) onCreated(res.movie);
      else openMovieModal(res.movie.id);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.hidden = false;
    }
  });

  backdrop.onclick = (e) => {
    if (e.target === backdrop) closeAllModals();
  };
}

export function openListFormModal(existingList = null, onSaved = null) {
  if (!state.user) {
    openAuthModal("login", () => openListFormModal(existingList, onSaved));
    return;
  }
  const backdrop = document.getElementById("form-modal-backdrop");
  const content = document.getElementById("form-modal-content");
  showBackdrop("form-modal-backdrop");

  const isEdit = Boolean(existingList);
  content.innerHTML = `
    <button type="button" class="modal-close" id="form-modal-close" aria-label="Close modal">${ICONS.close}</button>
    <p class="section-eyebrow" style="margin-bottom:4px;">Custom Lists</p>
    <h2 class="section-title" id="form-modal-title" style="margin-bottom:16px;">${isEdit ? "Edit List" : "Create New List"}</h2>
    <div class="form-error" id="list-form-err" hidden></div>
    <form class="auth-form" id="list-create-form">
      <div class="field">
        <label for="lf-name">List Name *</label>
        <input type="text" class="input" id="lf-name" required maxlength="100" value="${esc(existingList?.name || "")}" placeholder="e.g. Best Telugu Thrillers, Must-Watch 2025…" />
      </div>
      <div class="field">
        <label for="lf-desc">Description</label>
        <textarea class="textarea" id="lf-desc" placeholder="What connects the movies in this list?">${esc(existingList?.description || "")}</textarea>
      </div>
      <label class="checkbox-row">
        <input type="checkbox" id="lf-ranked" ${existingList?.is_ranked ? "checked" : ""} />
        <span>Ranked list (#1, #2, #3… positions)</span>
      </label>
      <div style="display:flex;justify-content:flex-end;gap:10px;">
        <button type="button" class="btn btn-ghost" id="lf-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Save Changes" : "Create List"}</button>
      </div>
    </form>
  `;

  content.querySelector("#form-modal-close")?.addEventListener("click", closeAllModals);
  content.querySelector("#lf-cancel")?.addEventListener("click", closeAllModals);

  content.querySelector("#list-create-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = content.querySelector("#list-form-err");
    errBox.hidden = true;
    const payload = {
      name: content.querySelector("#lf-name").value.trim(),
      description: content.querySelector("#lf-desc").value.trim(),
      is_ranked: content.querySelector("#lf-ranked").checked,
    };
    try {
      const res = isEdit ? await api.updateList(existingList.id, payload) : await api.createList(payload);
      if (res.stats) state.stats = res.stats;
      const listsResp = await api.getLists();
      state.lists = listsResp.lists || [];
      closeAllModals();
      showToast(isEdit ? "List updated" : `Created "${res.list.name}"`, "success");
      _onDataChanged();
      if (onSaved) onSaved(res.list);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.hidden = false;
    }
  });

  backdrop.onclick = (e) => {
    if (e.target === backdrop) closeAllModals();
  };
}

export function openProfileModal(focusSection = "profile") {
  if (!state.user) {
    openAuthModal("login", () => openProfileModal(focusSection));
    return;
  }
  const backdrop = document.getElementById("form-modal-backdrop");
  const content = document.getElementById("form-modal-content");
  showBackdrop("form-modal-backdrop");

  function renderProfileModal() {
    if (!state.user) {
      closeAllModals();
      return;
    }

    const currOpts = state.meta.currencies
      .map(
        (c) =>
          `<option value="${c.code}" ${state.user.preferred_currency === c.code ? "selected" : ""}>${c.symbol} ${c.code} — ${c.name}</option>`
      )
      .join("");

    const avatarInner = state.user.avatar_url
      ? `<img src="${esc(state.user.avatar_url)}" alt="${esc(state.user.name)} profile picture" />`
      : `<span>${esc(userInitials(state.user.name))}</span>`;

    content.innerHTML = `
      <button type="button" class="modal-close" id="form-modal-close" aria-label="Close modal">${ICONS.close}</button>
      <p class="section-eyebrow" style="margin-bottom:4px;">Profile &amp; Account</p>
      <h2 class="section-title" id="form-modal-title" style="margin-bottom:16px;">Your Profile</h2>

      <!-- Profile Picture (Optional — keeps crisp initials if not uploaded) -->
      <div class="profile-avatar-row">
        <div class="profile-avatar-lg" id="profile-avatar-preview">${avatarInner}</div>
        <div style="min-width:0;flex:1;">
          <div style="font-weight:800;font-size:1.02rem;line-height:1.2;">${esc(state.user.name)}</div>
          <div class="field-hint" style="margin:2px 0 10px;font-family:var(--font-mono);">@${esc(state.user.username)} · ${esc(state.user.email)}</div>
          <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
            <input type="file" id="profile-avatar-file" accept="image/png,image/jpeg,image/webp,image/gif" hidden />
            <button type="button" class="btn btn-secondary btn-sm" id="profile-upload-avatar-btn">
              ${state.user.avatar_url ? "Change Picture" : "Add Picture"}
            </button>
            ${
              state.user.avatar_url
                ? `<button type="button" class="btn btn-ghost btn-sm" id="profile-remove-avatar-btn">Use Initials</button>`
                : `<span class="field-hint">Optional — initials shown by default</span>`
            }
          </div>
        </div>
      </div>

      <!-- Display Name & Preferred Currency -->
      <form class="auth-form" id="prefs-form">
        <div class="form-grid-2">
          <div class="field">
            <label for="pref-name">Display Name</label>
            <input type="text" class="input" id="pref-name" required minlength="2" value="${esc(state.user.name)}" />
          </div>
          <div class="field">
            <label for="pref-currency">Currency</label>
            <select class="select" id="pref-currency">${currOpts}</select>
          </div>
        </div>
        <div style="display:flex;justify-content:flex-end;">
          <button type="submit" class="btn btn-primary btn-sm" id="pref-save-btn">Save Name &amp; Currency</button>
        </div>
      </form>

      <div class="profile-section-divider"></div>

      <!-- Change Password -->
      <form class="auth-form" id="change-password-form">
        <div style="display:flex;align-items:center;justify-content:space-between;">
          <p class="section-eyebrow" style="margin:0;">Security</p>
          <span class="field-hint">Minimum 6 characters</span>
        </div>
        <h3 style="margin:0;font-size:1.05rem;font-weight:800;">Change Password</h3>
        <div class="form-error" id="cp-error" hidden></div>
        <div class="field">
          <label for="cp-current">Current Password</label>
          <input type="password" class="input" id="cp-current" required autocomplete="current-password" placeholder="Enter current password" />
        </div>
        <div class="form-grid-2">
          <div class="field">
            <label for="cp-new">New Password</label>
            <input type="password" class="input" id="cp-new" required minlength="6" autocomplete="new-password" placeholder="At least 6 characters" />
          </div>
          <div class="field">
            <label for="cp-confirm">Confirm New Password</label>
            <input type="password" class="input" id="cp-confirm" required minlength="6" autocomplete="new-password" placeholder="Re-enter new password" />
          </div>
        </div>
        <div style="display:flex;justify-content:flex-end;">
          <button type="submit" class="btn btn-secondary btn-sm" id="cp-submit-btn">Update Password</button>
        </div>
      </form>

      <div class="profile-section-divider"></div>

      <!-- Sign Out -->
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <div>
          <div style="font-weight:700;font-size:0.9rem;">Sign out of CineWrapped</div>
          <div class="field-hint">Ends your session on this browser.</div>
        </div>
        <button type="button" class="btn btn-danger btn-sm" id="profile-signout-btn">Sign Out</button>
      </div>
    `;

    content.querySelector("#form-modal-close")?.addEventListener("click", closeAllModals);

    // Avatar Upload & Remove
    const avatarInput = content.querySelector("#profile-avatar-file");
    const uploadBtn = content.querySelector("#profile-upload-avatar-btn");
    uploadBtn?.addEventListener("click", () => avatarInput?.click());
    avatarInput?.addEventListener("change", async () => {
      const file = avatarInput.files?.[0];
      if (!file) return;
      uploadBtn.disabled = true;
      uploadBtn.textContent = "Uploading…";
      try {
        const res = await api.uploadAvatar(file);
        state.user = res.user;
        showToast("Profile picture updated", "success");
        renderProfileModal();
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
        uploadBtn.disabled = false;
        uploadBtn.textContent = state.user.avatar_url ? "Change Picture" : "Add Picture";
      }
    });

    content.querySelector("#profile-remove-avatar-btn")?.addEventListener("click", async () => {
      try {
        const res = await api.deleteAvatar();
        state.user = res.user;
        showToast("Reverted to initials avatar");
        renderProfileModal();
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // Save Name & Currency
    content.querySelector("#prefs-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const saveBtn = content.querySelector("#pref-save-btn");
      saveBtn.disabled = true;
      saveBtn.textContent = "Saving…";
      try {
        const res = await api.updatePreferences({
          name: content.querySelector("#pref-name").value.trim(),
          preferred_currency: content.querySelector("#pref-currency").value,
        });
        state.user = res.user;
        state.stats = res.stats;
        showToast("Profile & currency updated", "success");
        renderProfileModal();
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
        saveBtn.disabled = false;
        saveBtn.textContent = "Save Name & Currency";
      }
    });

    // Change Password
    content.querySelector("#change-password-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = content.querySelector("#cp-error");
      errBox.hidden = true;
      const curPwd = content.querySelector("#cp-current").value;
      const newPwd = content.querySelector("#cp-new").value;
      const confirmPwd = content.querySelector("#cp-confirm").value;

      if (newPwd.length < 6) {
        errBox.textContent = "New password must be at least 6 characters.";
        errBox.hidden = false;
        return;
      }
      if (newPwd !== confirmPwd) {
        errBox.textContent = "New password and confirmation do not match.";
        errBox.hidden = false;
        return;
      }

      const btn = content.querySelector("#cp-submit-btn");
      btn.disabled = true;
      btn.textContent = "Updating…";
      try {
        await api.changePassword({ current_password: curPwd, new_password: newPwd });
        content.querySelector("#cp-current").value = "";
        content.querySelector("#cp-new").value = "";
        content.querySelector("#cp-confirm").value = "";
        showToast("Password changed successfully", "success");
      } catch (err) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      } finally {
        btn.disabled = false;
        btn.textContent = "Update Password";
      }
    });

    // Sign Out
    content.querySelector("#profile-signout-btn")?.addEventListener("click", async () => {
      if (typeof _onLogout === "function") {
        await _onLogout({ reason: "manual" });
        return;
      }
      try {
        await api.logout();
        state.user = null;
        state.stats = null;
        state.lists = [];
        closeAllModals();
        showToast("Logged out of cinema!");
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  renderProfileModal();

  if (focusSection === "password") {
    const el = content.querySelector("#cp-current");
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(() => el.focus(), 80);
    }
  } else if (focusSection === "currency") {
    const el = content.querySelector("#pref-currency");
    if (el) setTimeout(() => el.focus(), 80);
  }

  backdrop.onclick = (e) => {
    if (e.target === backdrop) closeAllModals();
  };
}

export const openPreferencesModal = openProfileModal;

export function openLetterboxdImportModal(defaultTarget = "watchlist") {
  if (!state.user) {
    openAuthModal("login", () => openLetterboxdImportModal(defaultTarget));
    return;
  }
  const backdrop = document.getElementById("form-modal-backdrop");
  const content = document.getElementById("form-modal-content");
  showBackdrop("form-modal-backdrop");

  content.innerHTML = `
    <button type="button" class="modal-close" id="form-modal-close" aria-label="Close modal">${ICONS.close}</button>
    <p class="section-eyebrow" style="margin-bottom:4px;">Letterboxd &amp; IMDb Import</p>
    <h2 class="section-title" id="form-modal-title" style="margin-bottom:8px;">Import Letterboxd CSV</h2>
    <p class="field-hint" style="margin:0 0 16px;font-size:0.86rem;">
      Upload your exported <code>watchlist.csv</code>, <code>watched.csv</code>, <code>ratings.csv</code>, or <code>diary.csv</code> from Letterboxd or IMDb.
      <a href="/api/import/sample.csv" style="color:var(--accent-hover);text-decoration:underline;margin-left:4px;">Download sample CSV</a>
    </p>
    <form class="auth-form" id="modal-csv-form">
      <div class="form-grid-2">
        <div class="field">
          <label for="mcsv-file">Choose CSV File</label>
          <input type="file" class="input" id="mcsv-file" accept=".csv,text/csv" />
        </div>
        <div class="field">
          <label for="mcsv-target">Import Into</label>
          <select class="select" id="mcsv-target">
            <option value="watchlist" ${defaultTarget === "watchlist" ? "selected" : ""}>Watchlist</option>
            <option value="watched" ${defaultTarget === "watched" ? "selected" : ""}>Watched Diary Logs</option>
            <option value="auto" ${defaultTarget === "auto" ? "selected" : ""}>Auto-detect</option>
          </select>
        </div>
      </div>
      <div class="field">
        <label for="mcsv-paste">Or Paste Letterboxd / IMDb CSV Rows</label>
        <textarea class="textarea" id="mcsv-paste" placeholder="Name,Year&#10;Kalki 2898 AD,2024&#10;Manjummel Boys,2024"></textarea>
      </div>
      <div id="mcsv-result"></div>
      <div style="display:flex;justify-content:flex-end;gap:10px;">
        <button type="button" class="btn btn-ghost" id="mcsv-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary" id="mcsv-submit">Import CSV</button>
      </div>
    </form>
  `;

  content.querySelector("#form-modal-close")?.addEventListener("click", closeAllModals);
  content.querySelector("#mcsv-cancel")?.addEventListener("click", closeAllModals);

  content.querySelector("#modal-csv-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fileInput = content.querySelector("#mcsv-file");
    const pasteInput = content.querySelector("#mcsv-paste");
    const target = content.querySelector("#mcsv-target").value;
    const out = content.querySelector("#mcsv-result");
    const submitBtn = content.querySelector("#mcsv-submit");
    submitBtn.disabled = true;
    submitBtn.textContent = "Importing…";

    try {
      let res;
      if (fileInput.files && fileInput.files[0]) {
        res = await api.importCsvFile(fileInput.files[0], target);
      } else if (pasteInput.value.trim()) {
        res = await api.importCsvText(pasteInput.value.trim(), target);
      } else {
        out.innerHTML = `<div class="form-error">Please select a CSV file or paste CSV rows.</div>`;
        submitBtn.disabled = false;
        submitBtn.textContent = "Import CSV";
        return;
      }
      state.stats = res.stats;
      const s = res.summary;
      showToast(`Imported ${s.watchlist_added} watchlist / ${s.logs_saved} diary items`, "success");
      closeAllModals();
      _onDataChanged();
    } catch (err) {
      out.innerHTML = `<div class="form-error">${esc(err.message)}</div>`;
      submitBtn.disabled = false;
      submitBtn.textContent = "Import CSV";
    }
  });

  backdrop.onclick = (e) => {
    if (e.target === backdrop) closeAllModals();
  };
}

export async function openTicketPortalsModal() {
  if (!state.user) {
    openAuthModal("login", () => openTicketPortalsModal());
    return;
  }
  const backdrop = document.getElementById("form-modal-backdrop");
  const content = document.getElementById("form-modal-content");
  showBackdrop("form-modal-backdrop");
  content.classList.add("modal-portals-wide");
  content.innerHTML = renderCinemaLoader(true);

  let portalData = null;
  let sampleReceipts = null;

  async function loadAndRender() {
    try {
      const [pData, sData] = await Promise.all([
        api.getTicketPortals(),
        sampleReceipts ? Promise.resolve({ samples: sampleReceipts }) : api.getTicketSamples().catch(() => ({ samples: {} })),
      ]);
      portalData = pData;
      sampleReceipts = sData.samples || {};
      if (state.stats) {
        state.stats.connected_portals = pData.connected_portals || [];
      }
      render();
    } catch (err) {
      content.innerHTML = `
        <button type="button" class="modal-close" id="form-modal-close" aria-label="Close modal">${ICONS.close}</button>
        <div class="form-error" style="margin-top:16px;">${esc(err.message)}</div>
      `;
      content.querySelector("#form-modal-close")?.addEventListener("click", closePortals);
    }
  }

  function closePortals() {
    content.classList.remove("modal-portals-wide");
    closeAllModals();
  }

  function renderPortalCard(p) {
    const badgeCls =
      p.id === "bookmyshow"
        ? "portal-brand-bms"
        : p.id === "cinepolis"
          ? "portal-brand-cinepolis"
          : "portal-brand-district";
    return `
      <div class="portal-card ${p.connected ? "connected" : ""}" data-portal-card="${p.id}">
        <div class="portal-card-head">
          <div class="portal-brand-row">
            <span class="portal-brand-badge ${badgeCls}">${esc(p.short_name)}</span>
            <div>
              <div class="portal-card-title">${esc(p.name)}</div>
              <div class="portal-card-status ${p.connected ? "on" : ""}">
                ${p.connected ? "● Connected to your account" : "○ Not connected"}
              </div>
            </div>
          </div>
          <button
            type="button"
            class="btn btn-sm ${p.connected ? "btn-secondary" : "btn-primary"}"
            data-toggle-portal="${p.id}"
            data-next-state="${p.connected ? "0" : "1"}"
          >
            ${p.connected ? "Disconnect" : "Connect"}
          </button>
        </div>

        <p class="portal-card-desc">${esc(p.tagline)}</p>

        <div class="portal-mini-fields">
          <div class="field">
            <label for="portal-email-${p.id}">Booking Email / Phone (Optional)</label>
            <input type="text" class="input" id="portal-email-${p.id}" value="${esc(p.account_email)}" placeholder="${esc(state.user.email)}" />
          </div>
          <div class="field">
            <label for="portal-city-${p.id}">Default City</label>
            <input type="text" class="input" id="portal-city-${p.id}" value="${esc(p.default_city)}" placeholder="Hyderabad, Mumbai, Bengaluru…" />
          </div>
        </div>

        <div class="portal-check-row">
          <label class="checkbox-row">
            <input type="checkbox" id="portal-watched-${p.id}" ${p.auto_mark_watched ? "checked" : ""} />
            <span>Auto-mark Watched</span>
          </label>
          <label class="checkbox-row">
            <input type="checkbox" id="portal-rmwl-${p.id}" ${p.auto_remove_watchlist ? "checked" : ""} />
            <span>Remove from Watchlist</span>
          </label>
        </div>

        <div class="portal-card-foot">
          <span class="field-hint">${p.last_synced_at ? `Last synced: ${esc(p.last_synced_at.slice(0, 16))}` : "Ready to sync tickets"}</span>
          <button type="button" class="btn btn-ghost btn-sm" data-save-portal="${p.id}">Save Preferences</button>
        </div>
      </div>
    `;
  }

  function render() {
    const bms = portalData.portals.bookmyshow;
    const dist = portalData.portals.district;
    const cinepolis = portalData.portals.cinepolis;
    const allPortals = [bms, dist, cinepolis].filter(Boolean);
    const gmail = portalData.gmail_oauth || { configured: false, connected: false, gmail_email: "", last_synced_at: "", callback_url: "" };
    const allConnected = allPortals.every((p) => p.connected);
    const anyConnected = allPortals.some((p) => p.connected);
    const events = portalData.events || [];
    const portalBadge = (pid) => {
      if (pid === "bookmyshow") return { cls: "portal-brand-bms", label: "BMS" };
      if (pid === "cinepolis") return { cls: "portal-brand-cinepolis", label: "Cinépolis" };
      return { cls: "portal-brand-district", label: "District" };
    };

    content.innerHTML = `
      <button type="button" class="modal-close" id="form-modal-close" aria-label="Close modal">${ICONS.close}</button>
      <p class="section-eyebrow" style="margin-bottom:4px;">Ticket Sync Portals</p>
      <h2 class="section-title" id="form-modal-title" style="margin-bottom:8px;">Connect BookMyShow, District &amp; Cinépolis</h2>
      <p class="field-hint" style="margin-bottom:14px;">
        Connect your Gmail once and CineWrapped scans <strong>strictly</strong> for confirmed movie ticket emails from <strong>BookMyShow</strong>, <strong>District by Zomato</strong>, and <strong>Cinépolis India</strong> — automatically ignoring offers, ads, OTPs, and cancellations.
      </p>

      <!-- 1-Click Built-In Gmail Auto-Sync Card -->
      <div class="gmail-auto-card ${gmail.connected ? "is-connected" : ""}" id="gmail-auto-sync-card">
        <div class="gmail-auto-head">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
              <span class="portal-brand-badge" style="background:rgba(229,9,20,0.16);border-color:rgba(229,9,20,0.45);color:#fff;">1-Click Auto-Sync</span>
              <span class="portal-card-status ${gmail.connected ? "on" : ""}">
                ${gmail.connected ? `Connected · ${esc(gmail.gmail_email || "Gmail")}` : gmail.configured ? "Ready to Connect" : "Admin Setup Needed"}
              </span>
            </div>
            <h3 style="margin:0;font-size:1.02rem;font-weight:800;">Automatic Gmail Ticket Sync</h3>
            <p class="field-hint" style="margin:4px 0 0;">
              ${
                gmail.connected
                  ? `Scans read-only strictly from BookMyShow, District &amp; Cinépolis / CinépolisIndia booking confirmations on app open + daily.${gmail.last_synced_at ? ` Last synced: ${esc(gmail.last_synced_at.slice(0, 16).replace("T", " "))} UTC` : ""}`
                  : gmail.configured
                    ? "Click once to grant read-only Gmail access. CineWrapped scans ONLY confirmed tickets from BookMyShow, District & Cinépolis India — zero scripts or manual triggers."
                    : "Site owner: add free GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET once in Vercel Environment Variables so every user gets 1-click Gmail auto-sync."
              }
            </p>
            ${gmail.last_error ? `<p class="field-hint" style="margin:6px 0 0;color:var(--crimson);">Sync note: ${esc(gmail.last_error)}</p>` : ""}
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            ${
              gmail.connected
                ? `
                  <button type="button" class="btn btn-primary btn-sm" id="gmail-sync-now-btn">Sync Gmail Now</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="gmail-disconnect-btn">Disconnect</button>
                `
                : gmail.configured
                  ? `<button type="button" class="btn btn-primary btn-sm" id="gmail-connect-btn">Connect Gmail Automatically</button>`
                  : `<button type="button" class="btn btn-secondary btn-sm" id="gmail-connect-btn" disabled title="Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in Vercel Environment Variables">Connect Gmail (Configure OAuth)</button>`
            }
          </div>
        </div>
        ${
          !gmail.configured && gmail.callback_url
            ? `
              <div class="webhook-url-bar" style="margin-top:10px;">
                <input type="text" class="input webhook-url-input" readonly value="${esc(gmail.callback_url)}" id="gmail-callback-url-input" aria-label="Google OAuth Callback URL" />
                <button type="button" class="btn btn-secondary btn-sm" data-copy-target="gmail-callback-url-input">Copy OAuth Redirect URI</button>
              </div>
            `
            : ""
        }
      </div>

      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin:14px 0 12px;">
        <span class="status-badge ${anyConnected ? "ok" : "warn"}">
          ${allConnected ? "BMS, District & Cinépolis Connected" : anyConnected ? `${portalData.connected_portals.map((k) => portalData.portals[k]?.short_name || k).join(" + ")} Connected` : "No portals connected yet"}
        </span>
        ${
          !allConnected
            ? `<button type="button" class="btn btn-secondary btn-sm" id="connect-both-portals-btn">Enable All 3 Platforms</button>`
            : ""
        }
      </div>

      <div class="portal-cards-grid">
        ${allPortals.map((p) => renderPortalCard(p)).join("")}
      </div>

      <div class="profile-section-divider"></div>

      <!-- Instant Receipt / Email / SMS Ticket Import -->
      <div class="portal-sync-box">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
          <div>
            <p class="section-eyebrow" style="margin:0 0 2px;">Instant Sync</p>
            <h3 style="margin:0;font-size:1.02rem;font-weight:800;">Paste Booking Confirmation or Upload <code>.eml</code></h3>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-ghost btn-sm" id="sample-bms-btn">Test Sample BMS</button>
            <button type="button" class="btn btn-ghost btn-sm" id="sample-district-btn">Test Sample District</button>
            <button type="button" class="btn btn-ghost btn-sm" id="sample-cinepolis-btn">Test Sample Cinépolis</button>
          </div>
        </div>

        <form class="auth-form" id="ticket-parse-form">
          <div class="form-grid-2">
            <div class="field">
              <label for="tp-portal">Portal Source</label>
              <select class="select" id="tp-portal">
                <option value="auto">Auto-Detect (BMS / District / Cinépolis)</option>
                <option value="bookmyshow">BookMyShow (BMS)</option>
                <option value="district">District by Zomato</option>
                <option value="cinepolis">Cinépolis India</option>
              </select>
            </div>
            <div class="field">
              <label for="tp-eml-file">Upload .eml / .txt Receipt</label>
              <input type="file" class="input" id="tp-eml-file" accept=".eml,.txt,message/rfc822,text/plain" />
            </div>
          </div>

          <div class="field">
            <label for="tp-raw-text">Or Paste BMS / District / Cinépolis Confirmation Email, SMS, or WhatsApp Text</label>
            <textarea class="textarea" id="tp-raw-text" rows="4" placeholder="Paste your BookMyShow, District, or Cinépolis booking receipt (Movie, Venue, Date, Seats, Total Paid ₹)..."></textarea>
          </div>

          <div id="tp-result"></div>

          <div style="display:flex;justify-content:flex-end;gap:10px;flex-wrap:wrap;">
            <button type="submit" class="btn btn-primary btn-sm" id="tp-submit-btn">${ICONS.ticket} Extract &amp; Add to Diary</button>
          </div>
        </form>
      </div>

      <div class="profile-section-divider"></div>

      <!-- Advanced / Developer Fallback (Collapsed by Default) -->
      <details class="portal-webhook-details">
        <summary class="portal-webhook-summary">
          <span>Advanced Options (Manual Webhook / iOS Shortcuts / Apps Script)</span>
          <span class="field-hint">Optional fallback</span>
        </summary>
        <div class="portal-webhook-body">
          <p class="field-hint" style="margin:0 0 10px;">
            Only needed if you prefer custom iOS Shortcuts, Android MacroDroid, Zapier, or a self-hosted Google Apps Script instead of 1-Click Gmail Auto-Sync above.
          </p>
          ${allPortals
            .map(
              (p) => `
            <div class="webhook-row">
              <div class="webhook-row-label">
                <strong>${esc(p.name)} Webhook</strong>
                <span class="portal-card-status ${p.connected ? "on" : ""}">${p.connected ? "Active" : "Paused (connect above)"}</span>
              </div>
              <div class="webhook-url-bar">
                <input type="text" class="input webhook-url-input" readonly value="${esc(p.webhook_url)}" id="wh-url-${p.id}" />
                <button type="button" class="btn btn-secondary btn-sm" data-copy-target="wh-url-${p.id}">Copy</button>
                <button type="button" class="btn btn-ghost btn-sm" data-rotate-token="${p.id}">Rotate</button>
              </div>
            </div>
          `
            )
            .join("")}
          <div class="field" style="margin-top:10px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <label for="gmail-apps-script-box">Optional Google Apps Script (Advanced)</label>
              <button type="button" class="btn btn-secondary btn-sm" data-copy-target="gmail-apps-script-box">Copy Gmail Script</button>
            </div>
            <textarea class="textarea" id="gmail-apps-script-box" rows="5" readonly style="font-family:var(--font-mono);font-size:0.73rem;">${esc(portalData.gmail_apps_script)}</textarea>
          </div>
        </div>
      </details>

      ${
        events.length
          ? `
        <div class="profile-section-divider"></div>
        <div>
          <p class="section-eyebrow" style="margin:0 0 8px;">Recently Synced Tickets (${events.length})</p>
          <div class="synced-events-list">
            ${events
              .slice(0, 8)
              .map((ev) => {
                const b = portalBadge(ev.portal);
                return `
              <div class="synced-event-row">
                <span class="portal-brand-badge ${b.cls}">${b.label}</span>
                <div style="min-width:0;flex:1;">
                  <div style="font-weight:700;font-size:0.86rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(ev.movie_title)}</div>
                  <div class="field-hint" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                    ${esc(ev.theatre_location || "Theatre")}${ev.show_date ? ` · ${esc(ev.show_date)}` : ""}${ev.booking_id ? ` · #${esc(ev.booking_id)}` : ""}
                  </div>
                </div>
                <div style="font-family:var(--font-mono);font-weight:700;color:var(--emerald);white-space:nowrap;">
                  ${ev.money_spent > 0 ? esc(formatMoney(ev.money_spent, ev.currency || "INR")) : "—"}
                </div>
                <button type="button" class="btn btn-danger btn-sm synced-event-del-btn" data-delete-ticket-event="${ev.id}" title="Remove this synced ticket from Diary" aria-label="Remove synced ticket ${esc(ev.movie_title)}">✕</button>
              </div>
            `;
              })
              .join("")}
          </div>
        </div>
      `
          : ""
      }
    `;

    content.querySelector("#form-modal-close")?.addEventListener("click", closePortals);

    // Remove a wrongly-synced or unwanted ticket event in 1 click
    content.querySelectorAll("[data-delete-ticket-event]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const eid = Number(btn.dataset.deleteTicketEvent);
        btn.disabled = true;
        try {
          const res = await api.deleteTicketEvent(eid);
          if (res.portal_state) portalData = res.portal_state;
          if (res.stats) state.stats = res.stats;
          showToast("Synced ticket removed from Diary.", "default");
          render();
          _onDataChanged();
        } catch (err) {
          showToast(err.message, "error");
          btn.disabled = false;
        }
      });
    });

    // 1-Click Automated Gmail OAuth Connect
    content.querySelector("#gmail-connect-btn")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      if (btn.disabled) return;
      btn.disabled = true;
      btn.textContent = "Opening Google…";
      try {
        const res = await api.getGmailConnectUrl();
        if (res.auth_url) {
          window.location.href = res.auth_url;
        }
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Connect Gmail Automatically";
      }
    });

    // Manual "Sync Gmail Now" button
    content.querySelector("#gmail-sync-now-btn")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Scanning Gmail…";
      try {
        const res = await api.syncGmailTickets(false);
        if (res.portal_state) portalData = res.portal_state;
        if (res.stats) state.stats = res.stats;
        if (res.ok === false) {
          showToast(res.error || "Gmail sync failed", "error");
        } else if (res.imported > 0) {
          showToast(
            `Synced ${res.imported} new ticket${res.imported === 1 ? "" : "s"} from Gmail!`,
            "success"
          );
        } else {
          showToast("Gmail is up to date — no new BMS, District, or Cinépolis tickets found.", "default");
        }
        render();
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Sync Gmail Now";
      }
    });

    // Disconnect Gmail OAuth
    content.querySelector("#gmail-disconnect-btn")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Disconnecting…";
      try {
        const res = await api.disconnectGmail();
        if (res.portal_state) portalData = res.portal_state;
        showToast("Gmail auto-sync disconnected.", "default");
        render();
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Disconnect";
      }
    });

    // Enable All 3 Portals button
    content.querySelector("#connect-both-portals-btn")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Connecting…";
      try {
        for (const pid of ["bookmyshow", "district", "cinepolis"]) {
          const emailVal = content.querySelector(`#portal-email-${pid}`)?.value.trim() || state.user.email;
          const cityVal = content.querySelector(`#portal-city-${pid}`)?.value.trim() || "";
          const res = await api.updateTicketPortal(pid, {
            connected: true,
            account_email: emailVal,
            default_city: cityVal,
            auto_mark_watched: content.querySelector(`#portal-watched-${pid}`)?.checked ?? true,
            auto_remove_watchlist: content.querySelector(`#portal-rmwl-${pid}`)?.checked ?? true,
          });
          portalData = res;
          if (res.stats) state.stats = res.stats;
        }
        showToast("Enabled BookMyShow, District & Cinépolis India", "success");
        render();
        _onDataChanged();
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Enable All 3 Platforms";
      }
    });

    // Individual Connect / Disconnect buttons
    content.querySelectorAll("[data-toggle-portal]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.togglePortal;
        const nextConnected = btn.dataset.nextState === "1";
        btn.disabled = true;
        try {
          const res = await api.updateTicketPortal(pid, {
            connected: nextConnected,
            account_email: content.querySelector(`#portal-email-${pid}`)?.value.trim() || state.user.email,
            default_city: content.querySelector(`#portal-city-${pid}`)?.value.trim() || "",
            auto_mark_watched: content.querySelector(`#portal-watched-${pid}`)?.checked ?? true,
            auto_remove_watchlist: content.querySelector(`#portal-rmwl-${pid}`)?.checked ?? true,
          });
          portalData = res;
          if (res.stats) state.stats = res.stats;
          showToast(
            `${portalData.portals[pid].name} ${nextConnected ? "connected" : "disconnected"}`,
            nextConnected ? "success" : "default"
          );
          render();
          _onDataChanged();
        } catch (err) {
          showToast(err.message, "error");
          btn.disabled = false;
        }
      });
    });

    // Save preferences per portal
    content.querySelectorAll("[data-save-portal]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.savePortal;
        const current = portalData.portals[pid];
        btn.disabled = true;
        try {
          const res = await api.updateTicketPortal(pid, {
            connected: current.connected,
            account_email: content.querySelector(`#portal-email-${pid}`)?.value.trim() || "",
            default_city: content.querySelector(`#portal-city-${pid}`)?.value.trim() || "",
            auto_mark_watched: content.querySelector(`#portal-watched-${pid}`)?.checked ?? true,
            auto_remove_watchlist: content.querySelector(`#portal-rmwl-${pid}`)?.checked ?? true,
          });
          portalData = res;
          if (res.stats) state.stats = res.stats;
          showToast(`${current.name} preferences saved`, "success");
          render();
        } catch (err) {
          showToast(err.message, "error");
          btn.disabled = false;
        }
      });
    });

    // Copy buttons
    content.querySelectorAll("[data-copy-target]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const target = content.querySelector(`#${btn.dataset.copyTarget}`);
        if (!target) return;
        try {
          await navigator.clipboard.writeText(target.value);
          showToast("Copied to clipboard", "success");
        } catch {
          target.select();
          document.execCommand("copy");
          showToast("Copied to clipboard", "success");
        }
      });
    });

    // Rotate webhook token
    content.querySelectorAll("[data-rotate-token]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.rotateToken;
        btn.disabled = true;
        try {
          portalData = await api.rotateTicketPortalToken(pid);
          showToast(`Rotated ${portalData.portals[pid].short_name} webhook token`, "success");
          render();
        } catch (err) {
          showToast(err.message, "error");
          btn.disabled = false;
        }
      });
    });

    // Sample BMS / District / Cinépolis buttons
    const fillSample = (key) => {
      const sample = sampleReceipts?.[key];
      if (!sample) return;
      const sel = content.querySelector("#tp-portal");
      const ta = content.querySelector("#tp-raw-text");
      if (sel) sel.value = key;
      if (ta) {
        ta.value = sample.text;
        ta.focus();
      }
    };
    content.querySelector("#sample-bms-btn")?.addEventListener("click", () => fillSample("bookmyshow"));
    content.querySelector("#sample-district-btn")?.addEventListener("click", () => fillSample("district"));
    content.querySelector("#sample-cinepolis-btn")?.addEventListener("click", () => fillSample("cinepolis"));

    // Parse & import ticket confirmation form
    content.querySelector("#ticket-parse-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = content.querySelector("#tp-submit-btn");
      const out = content.querySelector("#tp-result");
      const file = content.querySelector("#tp-eml-file")?.files?.[0];
      const rawText = content.querySelector("#tp-raw-text")?.value.trim() || "";
      const portalSel = content.querySelector("#tp-portal")?.value || "auto";

      if (!file && !rawText) {
        out.innerHTML = `<div class="form-error">Paste a BookMyShow or District confirmation receipt, click a Sample button, or upload a .eml file.</div>`;
        return;
      }

      submitBtn.disabled = true;
      submitBtn.textContent = "Syncing…";
      out.innerHTML = "";
      try {
        const res = file
          ? await api.importTicketEml(file, portalSel)
          : await api.parseImportTicket({ raw_text: rawText, portal: portalSel });

        if (res.stats) state.stats = res.stats;
        if (res.portal_state) portalData = res.portal_state;
        showToast(res.message || "Ticket synced to Diary!", res.duplicate ? "default" : "success");
        render();
        const refreshedOut = content.querySelector("#tp-result");
        if (refreshedOut) {
          refreshedOut.innerHTML = `
            <div class="status-badge ${res.duplicate ? "warn" : "ok"}" style="width:100%;justify-content:flex-start;padding:9px 12px;border-radius:var(--radius-sm);">
              ${esc(res.message)}
            </div>
          `;
        }
        _onDataChanged();
      } catch (err) {
        out.innerHTML = `<div class="form-error">${esc(err.message)}</div>`;
        submitBtn.disabled = false;
        submitBtn.innerHTML = `${ICONS.ticket} Extract &amp; Add to Diary`;
      }
    });
  }

  backdrop.onclick = (e) => {
    if (e.target === backdrop) closePortals();
  };

  await loadAndRender();
}

export function openSessionEndedModal(reason = "idle") {
  const backdrop = document.getElementById("auth-modal-backdrop");
  const content = document.getElementById("auth-modal-content");
  if (!backdrop || !content) return;
  showBackdrop("auth-modal-backdrop");

  const isIdle = reason === "idle";
  const quips = [
    "You snoozed past the post-credits scene! Our usher swept the popcorn and released your seat after 30 minutes of inactivity.",
    "The projector reel flatlined after 30 minutes of silence. Time to grab fresh popcorn and jump back in!",
    "Credits rolled, lights came on, security checked row J… you were idle for 30+ minutes so we locked up your wrap safely.",
  ];
  const quip = isIdle
    ? quips[Math.floor(Date.now() / 60000) % quips.length]
    : "Your show has wrapped up safely and you’re back on the unauthenticated lobby page.";

  content.innerHTML = `
    <button type="button" class="modal-close" id="auth-modal-close" aria-label="Close modal">${ICONS.close}</button>
    <div class="session-ended-body" id="session-ended-modal" data-logout-reason="${esc(reason)}">
      <span class="session-ended-pill ${isIdle ? "idle" : "manual"}">
        ${isIdle ? "30 MIN IDLE · SESSION EXPIRED" : "SIGNED OUT · SAFE EXIT"}
      </span>

      <div class="dead-cinema-stage ${isIdle ? "is-idle" : "is-manual"}" aria-hidden="true">
        <div class="dead-projector-ring"></div>
        <div class="dead-projector-beam"></div>
        ${
          isIdle
            ? `
          <span class="dead-orbit-item orbit-zzz">💤</span>
          <span class="dead-orbit-item orbit-popcorn">🍿</span>
          <span class="dead-orbit-item orbit-reel">🎬</span>
          <span class="dead-emoji-hero">💀</span>
          <span class="dead-signal-tag">NO SIGNAL</span>
        `
            : `
          <span class="dead-orbit-item orbit-popcorn">🍿</span>
          <span class="dead-orbit-item orbit-reel">🎟️</span>
          <span class="dead-emoji-hero manual-wave">🎬</span>
          <span class="dead-signal-tag">FIN · THE END</span>
        `
        }
      </div>

      <h2 class="section-title session-ended-title" id="auth-modal-title">Logged out of cinema!</h2>
      <p class="session-ended-quip">${esc(quip)}</p>

      <div class="session-ended-actions">
        <button type="button" class="btn btn-primary btn-lg session-relogin-btn" id="session-relogin-btn">
          Click here to relogin
        </button>
        <p class="session-relogin-hint">
          Miss your watchlist &amp; spend wrap?
          <button type="button" class="session-relogin-link" id="session-relogin-link">Click here to relogin →</button>
        </p>
        <button type="button" class="btn btn-ghost btn-sm" id="session-guest-btn">
          Continue Browsing as Guest
        </button>
      </div>
    </div>
  `;

  const goRelogin = () => {
    openAuthModal("login");
  };

  content.querySelector("#auth-modal-close")?.addEventListener("click", closeAllModals);
  content.querySelector("#session-guest-btn")?.addEventListener("click", closeAllModals);
  content.querySelector("#session-relogin-btn")?.addEventListener("click", goRelogin);
  content.querySelector("#session-relogin-link")?.addEventListener("click", goRelogin);

  backdrop.onclick = (e) => {
    if (e.target === backdrop) closeAllModals();
  };
}

export function isAnyModalOpen() {
  return ["movie-modal-backdrop", "auth-modal-backdrop", "form-modal-backdrop"].some((id) => {
    const el = document.getElementById(id);
    return Boolean(el && !el.hidden);
  });
}

export function syncTheatreDatalist() {
  const dl = document.getElementById("theatre-suggestions");
  if (!dl) return;
  dl.innerHTML = (state.meta.theatres || []).map((t) => `<option value="${esc(t)}"></option>`).join("");
}

const THEATRE_SYNONYMS = {
  bangalore: ["bengaluru", "bangalore"],
  bengaluru: ["bengaluru", "bangalore"],
  blr: ["bengaluru", "bangalore"],
  hyd: ["hyderabad"],
  hyderabad: ["hyderabad"],
  vja: ["vijayawada"],
  bza: ["vijayawada"],
  bezawada: ["vijayawada"],
  vijayawada: ["vijayawada"],
  madras: ["chennai"],
  maa: ["chennai"],
  chennai: ["chennai"],
  vizag: ["visakhapatnam"],
  bombay: ["mumbai"],
  gurgaon: ["gurugram", "delhi"],
  ncr: ["delhi", "gurugram"],
};

function _normTheatre(str) {
  return String(str || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

function _extractTheatreCity(name) {
  const em = String(name || "").split("—");
  if (em.length >= 2) return em[em.length - 1].trim();
  const comma = String(name || "").split(",");
  if (comma.length >= 2) {
    const tail = comma[comma.length - 1].trim();
    if (tail.length <= 24) return tail;
  }
  return "";
}

/**
 * Attach a rich, instant-filter theatre autocomplete dropdown (covering Bengaluru/Bangalore,
 * Hyderabad, Chennai, Vijayawada & more) while allowing 100% free manual entry for any custom theatre.
 */
export function attachTheatreAutocomplete(inputEl, { onSelect } = {}) {
  if (!inputEl || inputEl.dataset.theatreAcBound === "1") return;
  inputEl.dataset.theatreAcBound = "1";
  // Disable native datalist popup on enhanced inputs to avoid double menus while keeping <datalist> synced
  inputEl.removeAttribute("list");
  inputEl.setAttribute("autocomplete", "off");

  const parent = inputEl.parentElement;
  if (parent) parent.classList.add("theatre-ac-wrap");

  const menu = document.createElement("div");
  menu.className = "theatre-ac-menu";
  menu.hidden = true;
  menu.setAttribute("role", "listbox");
  (parent || document.body).appendChild(menu);

  let activeCity = "";
  let activeIndex = -1;
  let renderedItems = [];

  const CITIES = [
    { key: "", label: "All Cities" },
    { key: "bengaluru", label: "Bengaluru" },
    { key: "hyderabad", label: "Hyderabad" },
    { key: "chennai", label: "Chennai" },
    { key: "vijayawada", label: "Vijayawada" },
  ];

  function getMatches(rawQuery) {
    const list = state.meta.theatres || [];
    const qNorm = _normTheatre(rawQuery);
    const tokens = qNorm.split(/\s+/).filter(Boolean);

    const scored = [];
    for (let i = 0; i < list.length; i++) {
      const label = list[i];
      const norm = _normTheatre(label);
      if (activeCity && !norm.includes(activeCity)) continue;
      if (tokens.length > 0) {
        let allMatch = true;
        for (const tok of tokens) {
          const alts = THEATRE_SYNONYMS[tok] || [tok];
          if (!alts.some((a) => norm.includes(a))) {
            allMatch = false;
            break;
          }
        }
        if (!allMatch) continue;
      }
      let score = i;
      if (qNorm && norm.startsWith(qNorm)) score -= 5000;
      else if (tokens.length && norm.startsWith(tokens[0])) score -= 2000;
      scored.push({ label, score });
    }
    scored.sort((a, b) => a.score - b.score);
    return scored.slice(0, 32).map((x) => x.label);
  }

  function closeMenu() {
    menu.hidden = true;
    activeIndex = -1;
  }

  function choose(value) {
    inputEl.value = value;
    closeMenu();
    inputEl.dispatchEvent(new Event("change", { bubbles: true }));
    if (typeof onSelect === "function") onSelect(value);
  }

  function renderMenu() {
    if (inputEl.readOnly || inputEl.disabled) {
      closeMenu();
      return;
    }
    const raw = inputEl.value.trim();
    const matches = getMatches(raw);
    const exactExists = raw && matches.some((m) => _normTheatre(m) === _normTheatre(raw));
    renderedItems = [...matches];
    const showCustom = Boolean(raw && !exactExists);
    if (showCustom) renderedItems.push(raw);

    const cityBar = `
      <div class="theatre-ac-cities" role="group" aria-label="Filter theatres by city">
        ${CITIES.map(
          (c) => `
          <button type="button" class="theatre-ac-city-pill ${activeCity === c.key ? "active" : ""}" data-ac-city="${c.key}">
            ${esc(c.label)}
          </button>
        `
        ).join("")}
      </div>
    `;

    const rowsHTML = matches
      .map((name, idx) => {
        const city = _extractTheatreCity(name);
        const venue = city && name.includes("—") ? name.split("—")[0].trim() : name;
        return `
          <button type="button" class="theatre-ac-item ${idx === activeIndex ? "active" : ""}" role="option" data-ac-idx="${idx}">
            <span class="theatre-ac-name">${esc(venue)}</span>
            ${city ? `<span class="theatre-ac-city">${esc(city)}</span>` : ""}
          </button>
        `;
      })
      .join("");

    const customHTML = showCustom
      ? `
        <button type="button" class="theatre-ac-item theatre-ac-custom ${matches.length === activeIndex ? "active" : ""}" role="option" data-ac-idx="${matches.length}">
          <span class="theatre-ac-name">+ Use custom theatre: "${esc(raw)}"</span>
          <span class="theatre-ac-city">Custom</span>
        </button>
      `
      : "";

    const emptyHTML =
      !matches.length && !showCustom
        ? `<div class="theatre-ac-empty">Start typing a theatre or city (e.g. Bengaluru, Hyderabad, Chennai, Vijayawada) — or type any custom venue.</div>`
        : "";

    menu.innerHTML = `${cityBar}<div class="theatre-ac-list">${rowsHTML}${customHTML}${emptyHTML}</div>`;
    menu.hidden = false;

    menu.querySelectorAll("[data-ac-city]").forEach((pill) => {
      pill.addEventListener("mousedown", (e) => e.preventDefault());
      pill.addEventListener("click", (e) => {
        e.preventDefault();
        activeCity = pill.dataset.acCity || "";
        activeIndex = -1;
        renderMenu();
        inputEl.focus();
      });
    });

    menu.querySelectorAll("[data-ac-idx]").forEach((itemBtn) => {
      itemBtn.addEventListener("mousedown", (e) => e.preventDefault());
      itemBtn.addEventListener("click", (e) => {
        e.preventDefault();
        const idx = Number(itemBtn.dataset.acIdx);
        if (renderedItems[idx] !== undefined) choose(renderedItems[idx]);
      });
    });
  }

  inputEl.addEventListener("focus", () => {
    if (!inputEl.readOnly && !inputEl.disabled) renderMenu();
  });

  inputEl.addEventListener("input", () => {
    activeIndex = -1;
    renderMenu();
  });

  inputEl.addEventListener("keydown", (e) => {
    if (menu.hidden) {
      if (e.key === "ArrowDown" && !inputEl.readOnly) {
        e.preventDefault();
        renderMenu();
      }
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (renderedItems.length) {
        activeIndex = (activeIndex + 1) % renderedItems.length;
        renderMenu();
        menu.querySelector(`[data-ac-idx="${activeIndex}"]`)?.scrollIntoView({ block: "nearest" });
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (renderedItems.length) {
        activeIndex = (activeIndex - 1 + renderedItems.length) % renderedItems.length;
        renderMenu();
        menu.querySelector(`[data-ac-idx="${activeIndex}"]`)?.scrollIntoView({ block: "nearest" });
      }
    } else if (e.key === "Enter" && activeIndex >= 0 && renderedItems[activeIndex] !== undefined) {
      e.preventDefault();
      choose(renderedItems[activeIndex]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      closeMenu();
    }
  });

  inputEl.addEventListener("blur", () => {
    setTimeout(() => closeMenu(), 120);
  });
}

export function syncActorDatalist() {
  const dl = document.getElementById("actor-suggestions");
  if (!dl) return;
  dl.innerHTML = (state.meta.actors || []).map((a) => `<option value="${esc(a)}"></option>`).join("");
}
