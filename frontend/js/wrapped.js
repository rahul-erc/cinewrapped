/**
 * CineWrapped Annual Cinema Wrapped Experience
 *
 * Implements all 7 archival 35mm vertical 9:16 templates matching the official
 * CineWrapped HD design system:
 *   1. movie-count  — Crimson Burgundy ("YYYY WAS A MOVIE")
 *   2. spending     — Forest Emerald + Gold ("BOX OFFICE RECEIPT")
 *   3. cinema       — Slate Indigo + Amber ("MY CINEMA HOME OF YYYY")
 *   4. top-5        — Warm Gold + Crimson ("MY TOP 5 MOVIES")
 *   5. languages    — Royal Plum + Burgundy ("MY TOP LANGUAGES")
 *   6. personality  — Antique Bronze Gold ("MY YYYY CINEMA PERSONALITY IS")
 *   7. complete     — Crimson + Plum Ticket Stub ("OFFICIAL ARCHIVE COMPLETE")
 *
 * Includes:
 *   - Strict December release gate (Teaser after Dec 4, Official Trigger Dec 10)
 *   - Live ticking countdown timer to Dec 10, YYYY
 *   - Optional Early-Access Preview mode before Dec 10 (clearly badged)
 *   - Interactive Story Deck (progress bar, arrow keys, swipe) + 7-Card Gallery
 *   - Zero-dependency Canvas 2D HD (1080×1920) & 4K (2160×3840) PNG exporter
 */

import { api } from "./api.js";
import { openAuthModal, openMovieModal, renderCinemaLoader, showToast } from "./components.js";
import { buildDynamicYearsList, esc, formatMoney, state } from "./state.js";

const CARD_DEFS = [
  { id: "movie-count", label: "Movies", short: "01 · Count" },
  { id: "spending", label: "Spend", short: "02 · Receipt" },
  { id: "cinema", label: "Cinema Home", short: "03 · Venue" },
  { id: "top-5", label: "Top 5", short: "04 · Top 5" },
  { id: "languages", label: "Languages", short: "05 · Languages" },
  { id: "personality", label: "Personality", short: "06 · Persona" },
  { id: "complete", label: "Complete Wrap", short: "07 · Complete" },
];

const CLAPPER_SVG = `
  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.9" aria-hidden="true">
    <path d="M4 11v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8H4Z"/>
    <path d="m4 11 16-4.3-1-3.7a1.5 1.5 0 0 0-1.8-1L4.6 5.4A1.5 1.5 0 0 0 3.5 7.2L4 11Z"/>
    <path d="m8 4.4 2.5 4.8M13.5 3l2.5 4.7"/>
  </svg>
`;

const LAUREL_SVG = `
  <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
    <path d="M7 20c-3.5-2.5-4.5-7-2.5-11.5M17 20c3.5-2.5 4.5-7 2.5-11.5"/>
    <path d="M4.5 12h3M5.5 8.5l2.5 1.2M6 15.8l2.5-1M19.5 12h-3M18.5 8.5L16 9.7M18 15.8l-2.5-1"/>
    <circle cx="12" cy="11" r="2.2" fill="currentColor" stroke="none"/>
  </svg>
`;

let _countdownTimer = null;
let _keyHandler = null;

export function stopWrappedTimers() {
  if (_countdownTimer) {
    clearInterval(_countdownTimer);
    _countdownTimer = null;
  }
  if (_keyHandler) {
    document.removeEventListener("keydown", _keyHandler);
    _keyHandler = null;
  }
}

function sprocketsHTML(count = 14) {
  return `<div class="cw-sprockets" aria-hidden="true">${"<span></span>".repeat(count)}</div>`;
}

function cardHeaderHTML(w, isPreview) {
  const b = w.active_badges || {};
  const sub = isPreview
    ? `EARLY PREVIEW · OFFICIAL DROP DEC 10, ${w.year}`
    : `OFFICIAL ARCHIVE · DEC ${w.year}`;
  return `
    <div class="cw-card-head">
      <div class="cw-head-brand">
        <span class="cw-clapper-box">${CLAPPER_SVG}</span>
        <div class="cw-head-titles">
          <span class="cw-head-main">CINEMA WRAPPED ${w.year}</span>
          <span class="cw-head-sub">${esc(sub)}</span>
        </div>
      </div>
      <div class="cw-platform-pill" title="Sources: BookMyShow · District · CineWrapped">
        <span class="cw-plat-sq bms ${b.bms ? "on" : ""}">B</span>
        <span class="cw-plat-sq dist ${b.district ? "on" : ""}">D</span>
        <span class="cw-plat-sq cw ${b.cinewrapped !== false ? "on" : ""}">C</span>
      </div>
    </div>
  `;
}

function cardFooterHTML(w) {
  return `
    <div class="cw-card-foot">
      <div class="cw-foot-archive">${esc(w.footer_summary || `OFFICIAL ARCHIVE · ${w.unique_movies} FILMS`)}</div>
      <div class="cw-foot-row">
        <span class="cw-foot-next"><span class="cw-laurel">${LAUREL_SVG}</span> SEE YOU AT THE MOVIES IN ${w.next_year}</span>
        <span class="cw-foot-tag">${esc(w.hashtag || `#CinemaWrapped${w.year}`)}</span>
      </div>
    </div>
  `;
}

function formatWrappedMoney(amount, currency, { whole = false } = {}) {
  const n = Number(amount || 0);
  if (whole) return formatMoney(Math.round(n), currency);
  return formatMoney(n, currency);
}

function renderCardBody(cardId, w) {
  const curr = w.display_currency || "INR";

  if (cardId === "movie-count") {
    return `
      <div class="cw-body-center">
        <p class="cw-kicker light">${w.year} WAS A MOVIE</p>
        <div class="cw-hero-num">${w.unique_movies}</div>
        <p class="cw-gold-sub">MOVIES WATCHED</p>
        <div class="cw-hairline"></div>
        <div class="cw-stat-row-3">
          <div class="cw-mini-stat">
            <span class="cw-mini-val">${w.cinema_visits}</span>
            <span class="cw-mini-lbl">CINEMA VISITS</span>
          </div>
          <div class="cw-mini-stat">
            <span class="cw-mini-val">${w.tickets_booked}</span>
            <span class="cw-mini-lbl">TICKETS BOOKED</span>
          </div>
          <div class="cw-mini-stat">
            <span class="cw-mini-val gold">${w.rewatch_count}</span>
            <span class="cw-mini-lbl">REWATCHES</span>
          </div>
        </div>
      </div>
    `;
  }

  if (cardId === "spending") {
    const spendFormatted = formatWrappedMoney(w.total_spend, curr);
    const avgTix = w.avg_ticket_price > 0 ? formatWrappedMoney(w.avg_ticket_price, curr, { whole: true }) : "—";
    const peakM = w.spend_peak_month?.name || w.peak_month?.name || "—";
    return `
      <div class="cw-body-center">
        <p class="cw-kicker gold">BOX OFFICE RECEIPT</p>
        <h3 class="cw-display-heading">MY ${w.year} CINEMA<br/>SPEND</h3>
        <div class="cw-hero-money">${esc(spendFormatted)}</div>
        <div class="cw-glass-bar cols-2">
          <div class="cw-glass-cell">
            <span class="cw-glass-val">${esc(avgTix)}</span>
            <span class="cw-glass-lbl">AVG TICKET PRICE</span>
          </div>
          <div class="cw-glass-cell">
            <span class="cw-glass-val serif-clean">${esc(peakM)}</span>
            <span class="cw-glass-lbl">PEAK MONTH</span>
          </div>
        </div>
        ${
          w.max_ticket_visit
            ? `<p class="cw-subtle-note">Top ticket: <strong>${esc(w.max_ticket_visit.title)}</strong> (${esc(formatWrappedMoney(w.max_ticket_visit.money_spent, w.max_ticket_visit.currency))})</p>`
            : ""
        }
      </div>
    `;
  }

  if (cardId === "cinema") {
    const tc = w.top_cinema;
    const subtitle = tc
      ? [tc.chain, tc.city].filter(Boolean).join(" · ") || "Primary Theatre"
      : "Add theatre venues to crown your cinema home";
    return `
      <div class="cw-body-center">
        <span class="cw-gold-pill">MY CINEMA HOME OF ${w.year}</span>
        <h3 class="cw-venue-title">${esc(tc ? tc.name.toUpperCase() : "NO VENUE LOGGED YET")}</h3>
        <p class="cw-italic-sub">${esc(subtitle)}</p>
        <div class="cw-glass-bar cols-3">
          <div class="cw-glass-cell">
            <span class="cw-glass-val gold">${tc ? tc.visits : 0}</span>
            <span class="cw-glass-lbl">VISITS</span>
          </div>
          <div class="cw-glass-cell">
            <span class="cw-glass-val">${tc ? tc.tickets : 0}</span>
            <span class="cw-glass-lbl">TICKETS</span>
          </div>
          <div class="cw-glass-cell">
            <span class="cw-glass-val fmt">${esc((tc?.top_format || w.top_format || "2D").toUpperCase())}</span>
            <span class="cw-glass-lbl">FORMAT</span>
          </div>
        </div>
      </div>
    `;
  }

  if (cardId === "top-5") {
    const list = w.top_5_movies || [];
    const rows = list.length
      ? list
          .map((m, idx) => {
            const rank = String(idx + 1).padStart(2, "0");
            const badgeText = m.watch_count >= 2 ? `${m.watch_count}×` : m.rating ? `${m.rating.toFixed(1)}★` : "1×";
            const meta = [m.language_name, m.release_year, m.rating && m.watch_count >= 2 ? `★ ${m.rating.toFixed(1)}` : ""]
              .filter(Boolean)
              .join(" · ");
            return `
              <button type="button" class="cw-top5-row" data-cw-movie="${m.id}">
                <span class="cw-top5-rank">${rank}</span>
                <img class="cw-top5-poster" src="${esc(m.poster_url)}" alt="${esc(m.title)}" data-movie-id="${m.id}" loading="lazy" />
                <span class="cw-top5-info">
                  <span class="cw-top5-title">${esc(m.title.toUpperCase())}</span>
                  <span class="cw-top5-meta">${esc(meta)}</span>
                </span>
                <span class="cw-top5-badge">${esc(badgeText)}</span>
              </button>
            `;
          })
          .join("")
      : `<div class="cw-empty-card-note">Log watched movies in ${w.year} to reveal your Top 5.</div>`;

    return `
      <div class="cw-body-list">
        <p class="cw-kicker gold left">THE MAIN CHARACTERS OF ${w.year}</p>
        <h3 class="cw-display-heading left">MY TOP 5 MOVIES</h3>
        <div class="cw-top5-stack">${rows}</div>
      </div>
    `;
  }

  if (cardId === "languages") {
    const langs = w.top_languages || [];
    const rows = langs.length
      ? langs
          .map((l, idx) => {
            const rank = String(idx + 1).padStart(2, "0");
            const width = Math.max(4, Math.min(100, Number(l.percent || 0)));
            return `
              <div class="cw-lang-item">
                <div class="cw-lang-head">
                  <span class="cw-lang-name"><span class="cw-lang-num">${rank}</span> ${esc(l.language.toUpperCase())}</span>
                  <span class="cw-lang-pct">${l.percent}%</span>
                </div>
                <div class="cw-lang-track">
                  <div class="cw-lang-fill" style="width:${width}%;"></div>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div class="cw-empty-card-note">No language distribution recorded in ${w.year} yet.</div>`;

    const genres = (w.top_genres || []).slice(0, 4);
    const genreStrip = genres.length
      ? `<div class="cw-genre-chips">${genres
          .map((g) => `<span class="cw-genre-chip">${esc(g.genre)} · ${g.percent}%</span>`)
          .join("")}</div>`
      : "";

    return `
      <div class="cw-body-list">
        <p class="cw-kicker gold left">LANGUAGE SPECTRUM</p>
        <h3 class="cw-display-heading left">MY TOP<br/>LANGUAGES</h3>
        <div class="cw-lang-stack">${rows}</div>
        ${genreStrip}
      </div>
    `;
  }

  if (cardId === "personality") {
    const p = w.personality || {};
    return `
      <div class="cw-body-center">
        <span class="cw-gold-pill">${esc((p.badge || "OFFICIAL ARCHIVE").toUpperCase())}</span>
        <p class="cw-kicker light" style="margin-top:16px;">MY ${w.year} CINEMA PERSONALITY IS</p>
        <h3 class="cw-persona-title">${esc((p.title || "THE CINEMA DEVOTEE").toUpperCase())}</h3>
        <p class="cw-italic-gold">${esc(p.tagline || "")}</p>
        <p class="cw-persona-desc">${esc(p.description || "")}</p>
      </div>
    `;
  }

  // Card 7: Complete Summary Poster (with Top 6 posters, ticket-stub cutouts, ledger, 2x4 grid, platform bar)
  const top6 = w.top_6_movies || [];
  const slots = Array.from({ length: 6 }, (_, i) => top6[i] || null);
  const postersRow = slots
    .map((m, idx) => {
      if (!m) {
        return `<div class="cw-top6-slot empty"><span class="cw-top6-rank">#${idx + 1}</span></div>`;
      }
      const badge = m.watch_count >= 2 ? `${m.watch_count}×` : m.rating ? `${m.rating.toFixed(1)}★` : "1×";
      return `
        <button type="button" class="cw-top6-slot" data-cw-movie="${m.id}" title="${esc(m.title)}">
          <img src="${esc(m.poster_url)}" alt="${esc(m.title)}" data-movie-id="${m.id}" loading="lazy" />
          <span class="cw-top6-rank">#${idx + 1}</span>
          <span class="cw-top6-badge">${esc(badge)}</span>
        </button>
      `;
    })
    .join("");

  const mw = w.most_watched;
  const tr = w.top_rated;
  const tc = w.top_cinema;
  const tl = (w.top_languages || [])[0];
  const fm = w.first_movie;
  const lm = w.last_movie;
  const p = w.personality || {};
  const runners = (w.runners_up || [])
    .map((r, i) => `#${i + 2} ${r.title} (${r.watch_count}×)`)
    .join(" · ");
  const plats = w.booking_platforms || [];
  const platLabels = plats.map((pl) => `${pl.label} ${pl.percent}%`).join(" · ");
  const platSegs = plats
    .map((pl) => `<span style="width:${pl.percent}%;background:${pl.color};" title="${esc(pl.label)}: ${pl.percent}%"></span>`)
    .join("");

  return `
    <div class="cw-complete-body">
      <div class="cw-top6-head">
        <span>🎞 TOP 6 OFFICIAL SELECTION</span>
        <span>★ MOST WATCHED IN ${w.year}</span>
      </div>
      <div class="cw-top6-grid">${postersRow}</div>

      <div class="cw-stub-divider">
        <span class="cw-stub-notch left" aria-hidden="true"></span>
        <span class="cw-stub-line"></span>
        <span class="cw-stub-label">BOX OFFICE LEDGER</span>
        <span class="cw-stub-line"></span>
        <span class="cw-stub-notch right" aria-hidden="true"></span>
      </div>

      <div class="cw-ledger-4">
        <div class="cw-ledger-cell">
          <span class="cw-ledger-val">${w.unique_movies}</span>
          <span class="cw-ledger-lbl">MOVIES</span>
        </div>
        <div class="cw-ledger-cell">
          <span class="cw-ledger-val gold">${w.cinema_visits}</span>
          <span class="cw-ledger-lbl">VISITS</span>
        </div>
        <div class="cw-ledger-cell">
          <span class="cw-ledger-val">${w.tickets_booked}</span>
          <span class="cw-ledger-lbl">TICKETS</span>
        </div>
        <div class="cw-ledger-cell">
          <span class="cw-ledger-val crimson">${esc(formatWrappedMoney(w.total_spend, curr, { whole: true }))}</span>
          <span class="cw-ledger-lbl">TOTAL SPEND</span>
        </div>
      </div>

      <div class="cw-info-grid-8">
        <div class="cw-info-tile">
          <span class="cw-tile-k gold">👑 MOST WATCHED</span>
          <span class="cw-tile-v">${esc(mw ? mw.title.toUpperCase() : "—")}</span>
          <span class="cw-tile-s">${mw ? `${mw.watch_count}× watched · ${mw.tickets} ${mw.tickets === 1 ? "ticket" : "tickets"}` : "No entries"}</span>
        </div>
        <div class="cw-info-tile">
          <span class="cw-tile-k gold">🏅 CINEMA PERSONALITY</span>
          <span class="cw-tile-v">${esc((p.title || "—").toUpperCase())}</span>
          <span class="cw-tile-s italic">${esc(p.tagline || "")}</span>
        </div>
        <div class="cw-info-tile">
          <span class="cw-tile-k gold">📍 FAVOURITE CINEMA</span>
          <span class="cw-tile-v">${esc(tc ? tc.name.toUpperCase() : "—")}</span>
          <span class="cw-tile-s">${tc ? `${tc.visits} ${tc.visits === 1 ? "visit" : "visits"}${tc.city ? ` · ${tc.city}` : ""}` : "No venue logged"}</span>
        </div>
        <div class="cw-info-tile">
          <span class="cw-tile-k gold">🌐 LANGUAGE &amp; PEAK</span>
          <span class="cw-tile-v">${tl ? `${esc(tl.language.toUpperCase())} (${tl.percent}%)` : "—"}</span>
          <span class="cw-tile-s">${w.peak_month?.visits ? `Peak: ${esc(w.peak_month.name)} (${w.peak_month.visits} visits)` : "—"}</span>
        </div>
        <div class="cw-info-tile">
          <span class="cw-tile-k teal">🎬 FIRST ${w.year} MOVIE</span>
          <span class="cw-tile-v">${esc(fm ? fm.title.toUpperCase() : "—")}</span>
          <span class="cw-tile-s">${esc(fm?.watched_date || "—")}</span>
        </div>
        <div class="cw-info-tile">
          <span class="cw-tile-k rose">✨ LAST ${w.year} MOVIE</span>
          <span class="cw-tile-v">${esc(lm ? lm.title.toUpperCase() : "—")}</span>
          <span class="cw-tile-s">${esc(lm?.watched_date || "—")}</span>
        </div>
        <div class="cw-info-tile">
          <span class="cw-tile-k gold">★ TOP RATED FILM</span>
          <span class="cw-tile-v">${tr ? `${esc(tr.title.toUpperCase())} (${tr.rating.toFixed(1)}★)` : "—"}</span>
          <span class="cw-tile-s">${esc(runners || (w.avg_rating ? `Avg rating: ${w.avg_rating.toFixed(1)}★` : "Rate movies to populate"))}</span>
        </div>
        <div class="cw-info-tile">
          <span class="cw-tile-k ember">🔥 REWATCHES &amp; STREAK</span>
          <span class="cw-tile-v">${w.rewatch_count} ${w.rewatch_count === 1 ? "REWATCH" : "REWATCHES"} · ${w.longest_streak_days}D STREAK</span>
          <span class="cw-tile-s">${w.max_ticket_visit ? `Max: ${esc(w.max_ticket_visit.title)} (${esc(formatWrappedMoney(w.max_ticket_visit.money_spent, w.max_ticket_visit.currency, { whole: true }))})` : "—"}</span>
        </div>
      </div>

      <div class="cw-plat-box">
        <div class="cw-plat-head">
          <span>🎟 BOOKING PLATFORMS</span>
          <span class="cw-plat-legend">${esc(platLabels || "NO BOOKINGS")}</span>
        </div>
        <div class="cw-plat-bar">${platSegs || '<span style="width:100%;background:rgba(255,255,255,0.08);"></span>'}</div>
      </div>
    </div>
  `;
}

export function renderWrappedCardHTML(cardId, w, { isPreview = false, compact = false } = {}) {
  return `
    <article class="cw-card cw-theme-${esc(cardId)} ${compact ? "is-compact" : ""}" data-cw-card="${esc(cardId)}">
      <div class="cw-outer-frame">
        ${sprocketsHTML(compact ? 11 : 14)}
        <div class="cw-inner-frame">
          ${cardHeaderHTML(w, isPreview)}
          ${renderCardBody(cardId, w)}
          ${cardFooterHTML(w)}
        </div>
        ${sprocketsHTML(compact ? 11 : 14)}
      </div>
    </article>
  `;
}

/* --------------------------------------------------------------------------
   High-Resolution Canvas 2D PNG Exporter (1080×1920 HD or 2160×3840 4K)
   -------------------------------------------------------------------------- */

function loadImage(src) {
  return new Promise((resolve) => {
    if (!src) return resolve(null);
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = src;
  });
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

function wrapText(ctx, text, maxWidth, maxLines = 3) {
  const words = String(text || "").split(/\s+/).filter(Boolean);
  const lines = [];
  let current = "";
  for (const word of words) {
    const test = current ? `${current} ${word}` : word;
    if (ctx.measureText(test).width <= maxWidth) {
      current = test;
    } else {
      if (current) lines.push(current);
      current = word;
      if (lines.length === maxLines - 1) break;
    }
  }
  if (current) lines.push(current);
  if (lines.length > maxLines) lines.length = maxLines;
  return lines;
}

export async function downloadWrappedCardPNG(w, cardId, { isPreview = false, scale = 1 } = {}) {
  const W = 1080 * scale;
  const H = 1920 * scale;
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);

  // Base vertical dark gradient & radial spotlight matching each template
  const themes = {
    "movie-count": { base: "#050203", g1: [540, 560, 760, "rgba(128,16,34,0.88)"], g2: [540, 1280, 720, "rgba(60,8,16,0.45)"] },
    spending: { base: "#030a08", g1: [800, 480, 680, "rgba(128,100,26,0.58)"], g2: [240, 560, 820, "rgba(16,66,54,0.78)"] },
    cinema: { base: "#03060c", g1: [540, 460, 640, "rgba(116,92,36,0.52)"], g2: [540, 1120, 820, "rgba(16,34,76,0.75)"] },
    "top-5": { base: "#050202", g1: [800, 420, 700, "rgba(126,96,24,0.56)"], g2: [220, 700, 780, "rgba(74,16,22,0.72)"] },
    languages: { base: "#040103", g1: [340, 380, 740, "rgba(66,34,132,0.82)"], g2: [680, 1460, 720, "rgba(92,14,24,0.55)"] },
    personality: { base: "#050401", g1: [540, 560, 760, "rgba(112,86,28,0.68)"], g2: [540, 1240, 720, "rgba(48,36,12,0.35)"] },
    complete: { base: "#040104", g1: [520, 360, 680, "rgba(118,16,34,0.76)"], g2: [780, 1000, 760, "rgba(58,18,74,0.52)"] },
  };
  const th = themes[cardId] || themes["movie-count"];
  ctx.fillStyle = th.base;
  ctx.fillRect(0, 0, 1080, 1920);
  [th.g2, th.g1].forEach(([gx, gy, gr, col]) => {
    const rg = ctx.createRadialGradient(gx, gy, 0, gx, gy, gr);
    rg.addColorStop(0, col);
    rg.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = rg;
    ctx.fillRect(0, 0, 1080, 1920);
  });

  // Outer & inner hairline frame
  ctx.strokeStyle = "rgba(255,255,255,0.14)";
  ctx.lineWidth = 1.5;
  ctx.strokeRect(24, 24, 1032, 1872);
  ctx.strokeStyle = "rgba(255,255,255,0.10)";
  ctx.strokeRect(36, 58, 1008, 1804);

  // 35mm film sprocket holes
  for (let i = 0; i < 14; i++) {
    const sx = 54 + i * 71;
    ctx.strokeStyle = "rgba(255,255,255,0.14)";
    ctx.fillStyle = "rgba(0,0,0,0.45)";
    drawRoundedRect(ctx, sx, 34, 18, 13, 3);
    ctx.fill();
    ctx.stroke();
    drawRoundedRect(ctx, sx, 1873, 18, 13, 3);
    ctx.fill();
    ctx.stroke();
  }

  // Header
  ctx.strokeStyle = "rgba(229,178,58,0.55)";
  ctx.strokeRect(66, 82, 58, 58);
  ctx.fillStyle = "#e5b23a";
  ctx.font = "700 28px 'Plus Jakarta Sans', sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("🎬", 95, 121);

  ctx.textAlign = "left";
  ctx.fillStyle = "#e5b23a";
  ctx.font = "700 22px 'JetBrains Mono', monospace";
  ctx.fillText(`CINEMA WRAPPED ${w.year}`, 144, 106);
  ctx.fillStyle = "rgba(255,255,255,0.55)";
  ctx.font = "500 15px 'JetBrains Mono', monospace";
  ctx.fillText(isPreview ? `EARLY PREVIEW · DEC 10, ${w.year}` : `OFFICIAL ARCHIVE · DEC ${w.year}`, 144, 131);

  // Mini platform badges
  ctx.strokeStyle = "rgba(255,255,255,0.16)";
  ctx.strokeRect(872, 86, 140, 48);
  const pCols = [
    ["B", "#e52e3d", w.active_badges?.bms],
    ["D", "#7c3aed", w.active_badges?.district],
    ["C", "#e5b23a", true],
  ];
  pCols.forEach(([ch, col, on], idx) => {
    const bx = 886 + idx * 41;
    ctx.fillStyle = on ? col : "rgba(255,255,255,0.08)";
    drawRoundedRect(ctx, bx, 96, 30, 28, 4);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.font = "800 14px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.fillText(ch, bx + 15, 115);
  });

  // Header & Footer rules
  ctx.strokeStyle = "rgba(255,255,255,0.10)";
  ctx.beginPath();
  ctx.moveTo(66, 162);
  ctx.lineTo(1014, 162);
  ctx.moveTo(66, 1742);
  ctx.lineTo(1014, 1742);
  ctx.stroke();

  // Fetch base64 posters cleanly if card uses posters
  const posterMap = new Map();
  if (cardId === "top-5" || cardId === "complete") {
    const ids = (cardId === "top-5" ? w.top_5_movies : w.top_6_movies).map((m) => m.id);
    if (ids.length) {
      try {
        const batch = await api.getPostersBatch(ids);
        const dict = batch?.posters || {};
        await Promise.all(
          ids.map(async (id) => {
            const src = dict[String(id)] || `/posters/movie_${id}.jpg?v=5`;
            const img = await loadImage(src);
            if (img) posterMap.set(id, img);
          })
        );
      } catch {
        // fallback handled gracefully
      }
    }
  }

  const curr = w.display_currency || "INR";
  const dispFont = "'Unbounded', 'Plus Jakarta Sans', sans-serif";
  const monoFont = "'JetBrains Mono', monospace";
  const serifFont = "'Playfair Display', Georgia, serif";

  if (cardId === "movie-count") {
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(255,255,255,0.82)";
    ctx.font = `600 28px ${monoFont}`;
    ctx.fillText(`${w.year}  W A S  A  M O V I E`, 540, 700);
    ctx.fillStyle = "#ffffff";
    ctx.font = `900 210px ${dispFont}`;
    ctx.fillText(String(w.unique_movies), 540, 915);
    ctx.fillStyle = "#e5b23a";
    ctx.font = `700 38px ${dispFont}`;
    ctx.fillText("MOVIES WATCHED", 540, 995);
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.beginPath();
    ctx.moveTo(86, 1075);
    ctx.lineTo(994, 1075);
    ctx.stroke();
    const cols = [
      [String(w.cinema_visits), "CINEMA VISITS", "#ffffff"],
      [String(w.tickets_booked), "TICKETS BOOKED", "#ffffff"],
      [String(w.rewatch_count), "REWATCHES", "#e5b23a"],
    ];
    cols.forEach(([val, lbl, col], idx) => {
      const cx = 230 + idx * 310;
      ctx.fillStyle = col;
      ctx.font = `800 72px ${dispFont}`;
      ctx.fillText(val, cx, 1190);
      ctx.fillStyle = "rgba(255,255,255,0.58)";
      ctx.font = `500 19px ${monoFont}`;
      ctx.fillText(lbl, cx, 1235);
    });
  } else if (cardId === "spending") {
    ctx.textAlign = "center";
    ctx.fillStyle = "#e5b23a";
    ctx.font = `600 24px ${monoFont}`;
    ctx.fillText("BOX OFFICE RECEIPT", 540, 720);
    ctx.fillStyle = "#ffffff";
    ctx.font = `800 50px ${dispFont}`;
    ctx.fillText(`MY ${w.year} CINEMA`, 540, 800);
    ctx.fillText("SPEND", 540, 862);
    ctx.fillStyle = "#f2c14e";
    const moneyTxt = formatWrappedMoney(w.total_spend, curr);
    ctx.font = `900 ${moneyTxt.length > 10 ? 74 : 96}px ${dispFont}`;
    ctx.fillText(moneyTxt, 540, 990);
    ctx.fillStyle = "rgba(0,0,0,0.44)";
    ctx.strokeStyle = "rgba(255,255,255,0.14)";
    ctx.fillRect(86, 1055, 908, 148);
    ctx.strokeRect(86, 1055, 908, 148);
    ctx.fillStyle = "#ffffff";
    ctx.font = `800 44px ${dispFont}`;
    ctx.fillText(w.avg_ticket_price > 0 ? formatWrappedMoney(w.avg_ticket_price, curr, { whole: true }) : "—", 315, 1130);
    ctx.fillText(w.spend_peak_month?.name || w.peak_month?.name || "—", 765, 1130);
    ctx.fillStyle = "rgba(255,255,255,0.55)";
    ctx.font = `500 18px ${monoFont}`;
    ctx.fillText("AVG TICKET PRICE", 315, 1172);
    ctx.fillText("PEAK MONTH", 765, 1172);
  } else if (cardId === "cinema") {
    const tc = w.top_cinema;
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(229,178,58,0.12)";
    ctx.strokeStyle = "rgba(229,178,58,0.45)";
    ctx.fillRect(300, 670, 480, 48);
    ctx.strokeRect(300, 670, 480, 48);
    ctx.fillStyle = "#e5b23a";
    ctx.font = `600 20px ${monoFont}`;
    ctx.fillText(`MY CINEMA HOME OF ${w.year}`, 540, 701);
    ctx.fillStyle = "#ffffff";
    ctx.font = `800 54px ${dispFont}`;
    const vLines = wrapText(ctx, (tc?.name || "NO VENUE LOGGED").toUpperCase(), 890, 3);
    vLines.forEach((ln, i) => ctx.fillText(ln, 540, 800 + i * 68));
    const subY = 800 + vLines.length * 68 + 12;
    ctx.fillStyle = "rgba(255,255,255,0.78)";
    ctx.font = `italic 500 34px ${serifFont}`;
    ctx.fillText(tc ? [tc.chain, tc.city].filter(Boolean).join(" · ") : "Add theatre visits", 540, subY);
    const barY = subY + 58;
    ctx.fillStyle = "rgba(0,0,0,0.45)";
    ctx.strokeStyle = "rgba(255,255,255,0.14)";
    ctx.fillRect(80, barY, 920, 152);
    ctx.strokeRect(80, barY, 920, 152);
    const stats3 = [
      [String(tc?.visits || 0), "VISITS", "#f2c14e"],
      [String(tc?.tickets || 0), "TICKETS", "#ffffff"],
      [(tc?.top_format || "2D").toUpperCase(), "FORMAT", "#ffffff"],
    ];
    stats3.forEach(([val, lbl, col], i) => {
      const cx = 235 + i * 305;
      ctx.fillStyle = col;
      ctx.font = `800 ${val.length > 6 ? 32 : 48}px ${dispFont}`;
      ctx.fillText(val, cx, barY + 78);
      ctx.fillStyle = "rgba(255,255,255,0.55)";
      ctx.font = `500 18px ${monoFont}`;
      ctx.fillText(lbl, cx, barY + 120);
    });
  } else if (cardId === "top-5") {
    ctx.textAlign = "left";
    ctx.fillStyle = "#e5b23a";
    ctx.font = `600 22px ${monoFont}`;
    ctx.fillText(`THE MAIN CHARACTERS OF ${w.year}`, 76, 470);
    ctx.fillStyle = "#ffffff";
    ctx.font = `800 52px ${dispFont}`;
    ctx.fillText("MY TOP 5 MOVIES", 76, 536);
    (w.top_5_movies || []).forEach((m, i) => {
      const ry = 590 + i * 176;
      ctx.fillStyle = "rgba(0,0,0,0.46)";
      ctx.strokeStyle = "rgba(255,255,255,0.13)";
      ctx.fillRect(76, ry, 928, 150);
      ctx.strokeRect(76, ry, 928, 150);
      ctx.fillStyle = "#f2c14e";
      ctx.font = `800 40px ${dispFont}`;
      ctx.textAlign = "center";
      ctx.fillText(String(i + 1).padStart(2, "0"), 130, ry + 89);
      const img = posterMap.get(m.id);
      if (img) {
        ctx.drawImage(img, 180, ry + 18, 78, 114);
      } else {
        ctx.fillStyle = "rgba(255,255,255,0.08)";
        ctx.fillRect(180, ry + 18, 78, 114);
      }
      ctx.textAlign = "left";
      ctx.fillStyle = "#ffffff";
      ctx.font = `700 26px ${dispFont}`;
      const titleLine = wrapText(ctx, m.title.toUpperCase(), 580, 1)[0] || m.title;
      ctx.fillText(titleLine, 282, ry + 74);
      ctx.fillStyle = "rgba(255,255,255,0.58)";
      ctx.font = `500 20px 'Plus Jakarta Sans', sans-serif`;
      ctx.fillText([m.language_name, m.release_year, m.rating ? `★ ${m.rating.toFixed(1)}` : ""].filter(Boolean).join(" · "), 282, ry + 110);
      const badge = m.watch_count >= 2 ? `${m.watch_count}×` : m.rating ? `${m.rating.toFixed(1)}★` : "1×";
      ctx.fillStyle = "#e52e3d";
      drawRoundedRect(ctx, 908, ry + 51, 70, 46, 6);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.font = `800 22px ${monoFont}`;
      ctx.fillText(badge, 943, ry + 81);
    });
  } else if (cardId === "languages") {
    ctx.textAlign = "left";
    ctx.fillStyle = "#e5b23a";
    ctx.font = `600 22px ${monoFont}`;
    ctx.fillText("LANGUAGE SPECTRUM", 76, 650);
    ctx.fillStyle = "#ffffff";
    ctx.font = `800 54px ${dispFont}`;
    ctx.fillText("MY TOP", 76, 720);
    ctx.fillText("LANGUAGES", 76, 786);
    (w.top_languages || []).forEach((l, i) => {
      const ly = 870 + i * 108;
      ctx.fillStyle = "#ffffff";
      ctx.font = `700 26px ${dispFont}`;
      ctx.textAlign = "left";
      ctx.fillText(`${String(i + 1).padStart(2, "0")}  ${l.language.toUpperCase()}`, 76, ly);
      ctx.fillStyle = "#f2c14e";
      ctx.textAlign = "right";
      ctx.font = `700 26px ${monoFont}`;
      ctx.fillText(`${l.percent}%`, 1004, ly);
      ctx.fillStyle = "rgba(255,255,255,0.12)";
      ctx.fillRect(76, ly + 18, 928, 24);
      const grad = ctx.createLinearGradient(76, 0, 1004, 0);
      grad.addColorStop(0, "#e52e3d");
      grad.addColorStop(0.55, "#f97316");
      grad.addColorStop(1, "#f2c14e");
      ctx.fillStyle = grad;
      ctx.fillRect(76, ly + 18, Math.max(24, (928 * l.percent) / 100), 24);
    });
  } else if (cardId === "personality") {
    const p = w.personality || {};
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(229,178,58,0.12)";
    ctx.strokeStyle = "rgba(229,178,58,0.45)";
    ctx.fillRect(280, 690, 520, 48);
    ctx.strokeRect(280, 690, 520, 48);
    ctx.fillStyle = "#e5b23a";
    ctx.font = `600 20px ${monoFont}`;
    ctx.fillText((p.badge || "OFFICIAL ARCHIVE").toUpperCase(), 540, 721);
    ctx.fillStyle = "rgba(255,255,255,0.75)";
    ctx.font = `500 23px ${monoFont}`;
    ctx.fillText(`MY ${w.year} CINEMA PERSONALITY IS`, 540, 800);
    ctx.fillStyle = "#ffffff";
    ctx.font = `900 58px ${dispFont}`;
    const pLines = wrapText(ctx, (p.title || "THE CINEMA DEVOTEE").toUpperCase(), 880, 3);
    pLines.forEach((ln, i) => ctx.fillText(ln, 540, 892 + i * 74));
    const tagY = 892 + pLines.length * 74 + 14;
    ctx.fillStyle = "#e5b23a";
    ctx.font = `italic 500 34px ${serifFont}`;
    ctx.fillText(p.tagline || "", 540, tagY);
    ctx.fillStyle = "rgba(255,255,255,0.82)";
    ctx.font = `400 26px 'Plus Jakarta Sans', sans-serif`;
    wrapText(ctx, p.description || "", 760, 4).forEach((ln, i) => ctx.fillText(ln, 540, tagY + 72 + i * 40));
  } else {
    // Complete Summary Poster
    ctx.textAlign = "left";
    ctx.fillStyle = "#e5b23a";
    ctx.font = `600 18px ${monoFont}`;
    ctx.fillText("TOP 6 OFFICIAL SELECTION", 66, 392);
    ctx.textAlign = "right";
    ctx.fillText(`★ MOST WATCHED IN ${w.year}`, 1014, 392);

    const cardW = 148;
    const gap = 12;
    for (let i = 0; i < 6; i++) {
      const m = (w.top_6_movies || [])[i];
      const px = 66 + i * (cardW + gap);
      ctx.fillStyle = "rgba(255,255,255,0.06)";
      ctx.strokeStyle = "rgba(255,255,255,0.16)";
      ctx.fillRect(px, 412, cardW, 222);
      if (m && posterMap.get(m.id)) {
        ctx.drawImage(posterMap.get(m.id), px, 412, cardW, 222);
      }
      ctx.strokeRect(px, 412, cardW, 222);
      ctx.fillStyle = "rgba(0,0,0,0.78)";
      ctx.fillRect(px + 6, 418, 34, 24);
      ctx.fillStyle = "#f2c14e";
      ctx.font = `700 14px ${monoFont}`;
      ctx.textAlign = "center";
      ctx.fillText(`#${i + 1}`, px + 23, 435);
      if (m) {
        const b = m.watch_count >= 2 ? `${m.watch_count}×` : m.rating ? `${m.rating.toFixed(1)}★` : "1×";
        ctx.fillStyle = "#e52e3d";
        ctx.fillRect(px + cardW - 44, 604, 38, 24);
        ctx.fillStyle = "#ffffff";
        ctx.fillText(b, px + cardW - 25, 621);
      }
    }

    // Perforation + label
    ctx.setLineDash([6, 6]);
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.beginPath();
    ctx.moveTo(66, 672);
    ctx.lineTo(1014, 672);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#0e0610";
    ctx.fillRect(425, 654, 230, 34);
    ctx.strokeStyle = "rgba(255,255,255,0.18)";
    ctx.strokeRect(425, 654, 230, 34);
    ctx.fillStyle = "rgba(255,255,255,0.78)";
    ctx.textAlign = "center";
    ctx.font = `600 15px ${monoFont}`;
    ctx.fillText("BOX OFFICE LEDGER", 540, 677);

    // 4-col ledger
    ctx.fillStyle = "rgba(0,0,0,0.48)";
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.fillRect(66, 706, 948, 128);
    ctx.strokeRect(66, 706, 948, 128);
    const l4 = [
      [String(w.unique_movies), "MOVIES", "#ffffff"],
      [String(w.cinema_visits), "VISITS", "#f2c14e"],
      [String(w.tickets_booked), "TICKETS", "#ffffff"],
      [formatWrappedMoney(w.total_spend, curr, { whole: true }), "TOTAL SPEND", "#e52e3d"],
    ];
    l4.forEach(([val, lbl, col], i) => {
      const cx = 184 + i * 237;
      ctx.fillStyle = col;
      ctx.font = `800 ${val.length > 7 ? 32 : 44}px ${dispFont}`;
      ctx.fillText(val, cx, 774);
      ctx.fillStyle = "rgba(255,255,255,0.55)";
      ctx.font = `500 14px ${monoFont}`;
      ctx.fillText(lbl, cx, 808);
    });

    // 8 info tiles
    const mw = w.most_watched;
    const tc = w.top_cinema;
    const tl = (w.top_languages || [])[0];
    const tr = w.top_rated;
    const tiles = [
      ["MOST WATCHED", (mw?.title || "—").toUpperCase(), mw ? `${mw.watch_count}× watched · ${mw.tickets} tickets` : "—"],
      ["CINEMA PERSONALITY", (w.personality?.title || "—").toUpperCase(), w.personality?.tagline || ""],
      ["FAVOURITE CINEMA", (tc?.name || "—").toUpperCase(), tc ? `${tc.visits} visits${tc.city ? ` · ${tc.city}` : ""}` : "—"],
      ["LANGUAGE & PEAK", tl ? `${tl.language.toUpperCase()} (${tl.percent}%)` : "—", w.peak_month?.visits ? `Peak: ${w.peak_month.name} (${w.peak_month.visits})` : "—"],
      [`FIRST ${w.year} MOVIE`, (w.first_movie?.title || "—").toUpperCase(), w.first_movie?.watched_date || "—"],
      [`LAST ${w.year} MOVIE`, (w.last_movie?.title || "—").toUpperCase(), w.last_movie?.watched_date || "—"],
      ["TOP RATED FILM", tr ? `${tr.title.toUpperCase()} (${tr.rating.toFixed(1)}★)` : "—", w.avg_rating ? `Avg rating: ${w.avg_rating.toFixed(1)}★` : "—"],
      ["REWATCHES & STREAK", `${w.rewatch_count} REWATCHES · ${w.longest_streak_days}D`, w.max_ticket_visit ? `Max: ${w.max_ticket_visit.title}` : "—"],
    ];
    tiles.forEach(([k, v, s], idx) => {
      const col = idx % 2;
      const row = Math.floor(idx / 2);
      const tx = 66 + col * 482;
      const ty = 856 + row * 150;
      ctx.fillStyle = "rgba(0,0,0,0.44)";
      ctx.strokeStyle = "rgba(255,255,255,0.12)";
      ctx.fillRect(tx, ty, 466, 134);
      ctx.strokeRect(tx, ty, 466, 134);
      ctx.textAlign = "left";
      ctx.fillStyle = "#e5b23a";
      ctx.font = `600 13px ${monoFont}`;
      ctx.fillText(k, tx + 22, ty + 32);
      ctx.fillStyle = "#ffffff";
      ctx.font = `700 22px ${dispFont}`;
      const vl = wrapText(ctx, v, 422, 2);
      vl.forEach((ln, li) => ctx.fillText(ln, tx + 22, ty + 68 + li * 26));
      ctx.fillStyle = "rgba(255,255,255,0.62)";
      ctx.font = `400 16px 'Plus Jakarta Sans', sans-serif`;
      ctx.fillText(wrapText(ctx, s, 422, 1)[0] || "", tx + 22, ty + 116);
    });

    // Platform bar
    ctx.fillStyle = "rgba(0,0,0,0.44)";
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.fillRect(66, 1466, 948, 86);
    ctx.strokeRect(66, 1466, 948, 86);
    ctx.textAlign = "left";
    ctx.fillStyle = "rgba(255,255,255,0.75)";
    ctx.font = `600 14px ${monoFont}`;
    ctx.fillText("BOOKING PLATFORMS", 86, 1498);
    ctx.textAlign = "right";
    ctx.fillText((w.booking_platforms || []).map((pl) => `${pl.label} ${pl.percent}%`).join(" · "), 994, 1498);
    let px = 86;
    const totalW = 908;
    (w.booking_platforms || []).forEach((pl) => {
      const sw = Math.max(12, (totalW * pl.percent) / 100);
      ctx.fillStyle = pl.color;
      ctx.fillRect(px, 1516, Math.min(sw, 994 - px), 18);
      px += sw;
    });
  }

  // Footer
  ctx.textAlign = "center";
  ctx.fillStyle = "rgba(255,255,255,0.45)";
  ctx.font = `500 13px ${monoFont}`;
  ctx.fillText(w.footer_summary || "", 540, 1782);
  ctx.textAlign = "left";
  ctx.fillStyle = "rgba(255,255,255,0.82)";
  ctx.font = `600 17px ${monoFont}`;
  ctx.fillText(`★ SEE YOU AT THE MOVIES IN ${w.next_year}`, 66, 1828);
  ctx.textAlign = "right";
  ctx.fillStyle = "#e5b23a";
  ctx.fillText(w.hashtag || `#CinemaWrapped${w.year}`, 1014, 1828);

  const link = document.createElement("a");
  link.download = `cinema-wrapped-${w.year}-${cardId}-${W}x${H}.png`;
  link.href = canvas.toDataURL("image/png");
  link.click();
}

/* --------------------------------------------------------------------------
   Countdown helper (to Dec 10, YYYY 00:00 local)
   -------------------------------------------------------------------------- */

function getCountdownParts(year) {
  const target = new Date(year, 11, 10, 0, 0, 0, 0).getTime();
  const diff = Math.max(0, target - Date.now());
  const days = Math.floor(diff / 86_400_000);
  const hours = Math.floor((diff % 86_400_000) / 3_600_000);
  const mins = Math.floor((diff % 3_600_000) / 60_000);
  const secs = Math.floor((diff % 60_000) / 1000);
  return {
    diff,
    days: String(days).padStart(2, "0"),
    hours: String(hours).padStart(2, "0"),
    mins: String(mins).padStart(2, "0"),
    secs: String(secs).padStart(2, "0"),
  };
}

/* --------------------------------------------------------------------------
   Main Route View Renderer (#wrapped)
   -------------------------------------------------------------------------- */

export async function renderWrappedView(mainEl, { onNavigate } = {}) {
  stopWrappedTimers();

  if (!state.user) {
    const curYr = state.wrappedStatus?.year || new Date().getFullYear();
    mainEl.innerHTML = `
      <div class="container">
        <div class="auth-gate cw-auth-gate">
          <span class="cw-gold-pill">OFFICIAL ARCHIVE · TRIGGERS DEC 10</span>
          <h1 style="margin-top:14px;">Your ${curYr} Cinema Wrapped</h1>
          <p>Sign in to unlock your personalized 7-card 35mm Cinema Wrapped archive — counting movies watched, theatre visits, ticket spend, rewatches, top-rated &amp; most-watched films, first &amp; last movie of the year, and downloadable HD cards.</p>
          <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;margin-top:16px;">
            <button type="button" class="btn btn-primary" id="cw-gate-login">Sign In / Try Demo</button>
            <button type="button" class="btn btn-secondary" id="cw-gate-register">Create Free Account</button>
          </div>
        </div>
      </div>
    `;
    mainEl.querySelector("#cw-gate-login")?.addEventListener("click", () => openAuthModal("login"));
    mainEl.querySelector("#cw-gate-register")?.addEventListener("click", () => openAuthModal("register"));
    return;
  }

  const curYr = state.stats?.current_year || new Date().getFullYear();
  const selectedYear = Number(state.wrappedYear) || curYr;

  mainEl.innerHTML = `<div class="container">${renderCinemaLoader()}</div>`;

  let payload;
  try {
    payload = await api.getWrapped(selectedYear, { preview: Boolean(state.wrappedPreview) });
  } catch (err) {
    mainEl.innerHTML = `
      <div class="container">
        <div class="empty-state">
          <h3>Could not load Cinema Wrapped</h3>
          <p>${esc(err.message)}</p>
          <button type="button" class="btn btn-primary" id="cw-retry-btn">Try Again</button>
        </div>
      </div>
    `;
    mainEl.querySelector("#cw-retry-btn")?.addEventListener("click", () => renderWrappedView(mainEl, { onNavigate }));
    return;
  }

  const avail = payload.availability;
  const isPreview = Boolean(payload.is_preview);
  const w = payload.wrapped;
  const years = buildDynamicYearsList(payload.available_years || state.stats?.available_years, curYr);

  const yearOptionsHTML = years
    .map((yr) => {
      let tag = "";
      if (yr < curYr) tag = " · Archive";
      else if (yr === curYr) {
        tag = state.wrappedStatus?.is_unlocked || avail.is_unlocked ? " · LIVE" : " · Drops Dec 10";
      } else {
        tag = " · Future";
      }
      return `<option value="${yr}" ${yr === selectedYear ? "selected" : ""}>${yr}${tag}</option>`;
    })
    .join("");

  const headerHTML = `
    <div class="cw-page-head">
      <div>
        <p class="section-eyebrow" style="color:var(--star-gold);">Official 35mm Annual Archive · Triggers Dec 10</p>
        <h1 class="page-title">Cinema Wrapped ${selectedYear}</h1>
      </div>
      <div class="cw-toolbar">
        <label class="year-select-wrap" for="wrapped-year-select">
          <span class="year-select-lbl">Year</span>
          <select class="select year-select" id="wrapped-year-select" aria-label="Select Cinema Wrapped year">
            ${yearOptionsHTML}
          </select>
        </label>
        ${
          w && w.has_data
            ? `
          <div class="cw-mode-switch" role="group" aria-label="Wrapped display mode">
            <button type="button" class="cw-mode-btn ${state.wrappedViewMode === "story" ? "active" : ""}" data-cw-mode="story">Story Deck</button>
            <button type="button" class="cw-mode-btn ${state.wrappedViewMode === "gallery" ? "active" : ""}" data-cw-mode="gallery">All 7 Cards</button>
          </div>
        `
            : ""
        }
      </div>
    </div>
  `;

  // Locked / Countdown Gate (strictly enforces Dec 10 official trigger unless user opts into preview)
  if (!w) {
    const isCountdown = avail.status === "countdown";
    const isFuture = avail.status === "future";
    const cd = getCountdownParts(selectedYear);
    mainEl.innerHTML = `
      <div class="container">
        ${headerHTML}
        <section class="cw-gate-card ${isCountdown ? "is-countdown" : ""}" id="wrapped-lock-gate">
          ${sprocketsHTML(16)}
          <div class="cw-gate-inner">
            <span class="cw-gold-pill">${
              isCountdown
                ? `DECEMBER TEASER · OPENS DEC 10, ${selectedYear}`
                : isFuture
                  ? `UPCOMING ARCHIVE · DEC 10, ${selectedYear}`
                  : `LOCKED UNTIL DECEMBER 10, ${selectedYear}`
            }</span>
            <h2 class="cw-gate-title">
              ${
                isCountdown
                  ? `${selectedYear} Cinema Wrapped Drops Soon`
                  : isFuture
                    ? `Keep Watching Through ${selectedYear}`
                    : `${selectedYear} Wrapped Is Brewing`
              }
            </h2>
            <p class="cw-gate-desc">
              ${esc(avail.message)} Every year, the teaser section opens after <strong>December 4</strong> and your full 7-card review officially triggers on <strong>December 10</strong> — dynamically counting movies, spend, theatre visits, rewatches, top-rated &amp; most-watched films, and your first &amp; last movie of the year.
            </p>
            ${
              !isFuture
                ? `
              <div class="cw-countdown-grid" id="cw-countdown-grid" aria-label="Countdown to December 10">
                <div class="cw-cd-box"><span class="cw-cd-val" id="cd-days">${cd.days}</span><span class="cw-cd-lbl">DAYS</span></div>
                <div class="cw-cd-box"><span class="cw-cd-val" id="cd-hours">${cd.hours}</span><span class="cw-cd-lbl">HOURS</span></div>
                <div class="cw-cd-box"><span class="cw-cd-val" id="cd-mins">${cd.mins}</span><span class="cw-cd-lbl">MINS</span></div>
                <div class="cw-cd-box"><span class="cw-cd-val" id="cd-secs">${cd.secs}</span><span class="cw-cd-lbl">SECS</span></div>
              </div>
            `
                : ""
            }
            <div class="cw-gate-actions">
              ${
                !isFuture
                  ? `<button type="button" class="btn btn-primary" id="wrapped-preview-btn">Preview ${selectedYear} Wrapped (Early Access)</button>`
                  : ""
              }
              <button type="button" class="btn btn-secondary" data-jump-wrapped-year="${curYr - 1}">View ${curYr - 1} Archive</button>
              <button type="button" class="btn btn-ghost" data-jump-wrapped-year="${curYr - 2}">View ${curYr - 2} Archive</button>
            </div>
            <p class="field-hint" style="margin-top:10px;">
              ${
                isFuture
                  ? "Future years become available for review starting December 10 of that year."
                  : "Early Access Preview lets you test your dynamic 7-card templates right now — official auto-unlock still fires on Dec 10."
              }
            </p>
          </div>
          ${sprocketsHTML(16)}
        </section>
      </div>
    `;

    bindCommonWrappedEvents(mainEl, { onNavigate });
    mainEl.querySelector("#wrapped-preview-btn")?.addEventListener("click", () => {
      state.wrappedPreview = true;
      state.wrappedCardIndex = 0;
      renderWrappedView(mainEl, { onNavigate });
    });

    if (!isFuture) {
      _countdownTimer = setInterval(() => {
        const p = getCountdownParts(selectedYear);
        const dEl = document.getElementById("cd-days");
        if (!dEl) return stopWrappedTimers();
        dEl.textContent = p.days;
        document.getElementById("cd-hours").textContent = p.hours;
        document.getElementById("cd-mins").textContent = p.mins;
        document.getElementById("cd-secs").textContent = p.secs;
      }, 1000);
    }
    return;
  }

  // Unlocked or Preview — check if user logged any screenings in this year
  const previewRibbonHTML = isPreview
    ? `
      <div class="cw-preview-ribbon" id="cw-preview-ribbon" role="status">
        <span><strong>Early Access Preview</strong> · Your official ${selectedYear} Cinema Wrapped auto-triggers on <strong>Dec 10, ${selectedYear}</strong> (${avail.days_until_unlock} ${avail.days_until_unlock === 1 ? "day" : "days"} left).</span>
        <button type="button" class="btn btn-ghost btn-sm" id="cw-exit-preview-btn">Back to Countdown</button>
      </div>
    `
    : "";

  if (!w.has_data) {
    mainEl.innerHTML = `
      <div class="container">
        ${headerHTML}
        ${previewRibbonHTML}
        <div class="empty-state">
          <h3>No screenings logged for ${selectedYear} yet</h3>
          <p>Log movies watched, add rewatches with ticket prices &amp; venues, or sync BookMyShow / District receipts to generate your ${selectedYear} Cinema Wrapped cards automatically.</p>
          <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;margin-top:12px;">
            <button type="button" class="btn btn-primary" id="cw-go-movies">Log a Movie</button>
            <button type="button" class="btn btn-secondary" data-jump-wrapped-year="${curYr - 1}">Check ${curYr - 1} Archive</button>
          </div>
        </div>
      </div>
    `;
    bindCommonWrappedEvents(mainEl, { onNavigate });
    mainEl.querySelector("#cw-go-movies")?.addEventListener("click", () => onNavigate?.("movies"));
    return;
  }

  const idx = Math.max(0, Math.min(CARD_DEFS.length - 1, Number(state.wrappedCardIndex) || 0));
  state.wrappedCardIndex = idx;
  const activeDef = CARD_DEFS[idx];

  // Quick numeric recap strip (always shows all user-requested metrics cleanly alongside visual 35mm cards)
  const recapStripHTML = `
    <div class="cw-recap-strip" aria-label="${selectedYear} key highlights">
      <div class="cw-recap-item"><span>Movies</span><strong>${w.unique_movies}</strong></div>
      <div class="cw-recap-item"><span>Visits</span><strong class="gold">${w.cinema_visits}</strong></div>
      <div class="cw-recap-item"><span>Rewatches</span><strong class="accent">${w.rewatch_count}</strong></div>
      <div class="cw-recap-item"><span>Total Spend</span><strong class="accent">${esc(formatWrappedMoney(w.total_spend, w.display_currency, { whole: true }))}</strong></div>
      <div class="cw-recap-item"><span>Top Rated</span><strong class="gold">${w.top_rated ? `${esc(w.top_rated.title)} (${w.top_rated.rating.toFixed(1)}★)` : "—"}</strong></div>
      <div class="cw-recap-item"><span>Most Watched</span><strong>${w.most_watched ? `${esc(w.most_watched.title)} (${w.most_watched.watch_count}×)` : "—"}</strong></div>
      <div class="cw-recap-item"><span>First Film</span><strong>${w.first_movie ? `${esc(w.first_movie.title)}` : "—"}</strong></div>
      <div class="cw-recap-item"><span>Last Film</span><strong>${w.last_movie ? `${esc(w.last_movie.title)}` : "—"}</strong></div>
    </div>
  `;

  let bodyHTML = "";
  if (state.wrappedViewMode === "gallery") {
    bodyHTML = `
      <div class="cw-gallery-actions">
        <span class="field-hint">All 7 official 35mm archival templates dynamically computed for <strong>@${esc(w.username)}</strong> (${selectedYear})</span>
        <button type="button" class="btn btn-secondary btn-sm" id="cw-download-all-btn">Download Complete Set (7 PNGs)</button>
      </div>
      <div class="cw-gallery-grid" id="cw-gallery-grid">
        ${CARD_DEFS.map(
          (def, i) => `
          <div class="cw-gallery-item">
            <div class="cw-gallery-item-top">
              <span class="cw-gallery-tag">${esc(def.short)}</span>
              <div style="display:flex;gap:6px;">
                <button type="button" class="btn btn-ghost btn-sm" data-cw-focus="${i}">Expand</button>
                <button type="button" class="btn btn-secondary btn-sm" data-cw-dl="${def.id}" data-cw-scale="1">HD PNG</button>
              </div>
            </div>
            ${renderWrappedCardHTML(def.id, w, { isPreview, compact: true })}
          </div>
        `
        ).join("")}
      </div>
    `;
  } else {
    bodyHTML = `
      <div class="cw-story-shell" id="cw-story-shell">
        <div class="cw-story-progress" role="tablist" aria-label="Cinema Wrapped story slides">
          ${CARD_DEFS.map(
            (def, i) => `
            <button
              type="button"
              class="cw-prog-seg ${i === idx ? "active" : i < idx ? "done" : ""}"
              data-cw-slide="${i}"
              title="${esc(def.short)}"
              aria-label="Slide ${i + 1}: ${esc(def.label)}"
              aria-selected="${i === idx ? "true" : "false"}"
            ></button>
          `
          ).join("")}
        </div>

        <div class="cw-story-pills">
          ${CARD_DEFS.map(
            (def, i) => `
            <button type="button" class="cw-slide-chip ${i === idx ? "active" : ""}" data-cw-slide="${i}">
              ${esc(def.label)}
            </button>
          `
          ).join("")}
        </div>

        <div class="cw-stage-row">
          <button type="button" class="cw-nav-arrow" id="cw-prev-card" aria-label="Previous card" ${idx === 0 ? "disabled" : ""}>‹</button>
          <div class="cw-stage-slot" id="cw-stage-slot">
            ${renderWrappedCardHTML(activeDef.id, w, { isPreview })}
          </div>
          <button type="button" class="cw-nav-arrow" id="cw-next-card" aria-label="Next card" ${idx === CARD_DEFS.length - 1 ? "disabled" : ""}>›</button>
        </div>

        <div class="cw-story-actions">
          <button type="button" class="btn btn-primary btn-sm" id="cw-dl-hd" data-cw-dl="${activeDef.id}" data-cw-scale="1">
            ↓ Download HD (1080×1920)
          </button>
          <button type="button" class="btn btn-secondary btn-sm" id="cw-dl-4k" data-cw-dl="${activeDef.id}" data-cw-scale="2">
            ↓ Download 4K (2160×3840)
          </button>
          <button type="button" class="btn btn-ghost btn-sm" data-cw-mode="gallery">
            View All 7 Templates
          </button>
        </div>
      </div>
    `;
  }

  mainEl.innerHTML = `
    <div class="container">
      ${headerHTML}
      ${previewRibbonHTML}
      ${recapStripHTML}
      ${bodyHTML}
    </div>
  `;

  bindCommonWrappedEvents(mainEl, { onNavigate });
  mainEl.querySelector(".cw-slide-chip.active")?.scrollIntoView({ inline: "center", block: "nearest" });

  const goSlide = (nextIdx) => {
    const clamped = Math.max(0, Math.min(CARD_DEFS.length - 1, nextIdx));
    if (clamped === state.wrappedCardIndex && state.wrappedViewMode === "story") return;
    state.wrappedCardIndex = clamped;
    state.wrappedViewMode = "story";
    renderWrappedView(mainEl, { onNavigate });
  };

  mainEl.querySelectorAll("[data-cw-slide]").forEach((btn) => {
    btn.addEventListener("click", () => goSlide(Number(btn.dataset.cwSlide)));
  });
  mainEl.querySelectorAll("[data-cw-focus]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.wrappedCardIndex = Number(btn.dataset.cwFocus);
      state.wrappedViewMode = "story";
      renderWrappedView(mainEl, { onNavigate });
    });
  });
  mainEl.querySelector("#cw-prev-card")?.addEventListener("click", () => goSlide(idx - 1));
  mainEl.querySelector("#cw-next-card")?.addEventListener("click", () => goSlide(idx + 1));

  // Click any movie inside Top 5 or Top 6 poster strip to open its detail/rewatch modal
  mainEl.querySelectorAll("[data-cw-movie]").forEach((btn) => {
    btn.addEventListener("click", () => openMovieModal(Number(btn.dataset.cwMovie)));
  });

  // Download HD / 4K card PNG buttons
  mainEl.querySelectorAll("[data-cw-dl]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const cid = btn.dataset.cwDl;
      const sc = Number(btn.dataset.cwScale || 1);
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = sc === 2 ? "Rendering 4K…" : "Rendering…";
      try {
        await downloadWrappedCardPNG(w, cid, { isPreview, scale: sc });
        showToast(`Downloaded ${selectedYear} ${cid} (${sc === 2 ? "4K" : "HD"} PNG)`, "success");
      } catch (err) {
        showToast(`Export error: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = orig;
      }
    });
  });

  mainEl.querySelector("#cw-download-all-btn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "Exporting 7 cards…";
    try {
      for (const def of CARD_DEFS) {
        await downloadWrappedCardPNG(w, def.id, { isPreview, scale: 1 });
        await new Promise((r) => setTimeout(r, 220));
      }
      showToast(`Exported all 7 Cinema Wrapped ${selectedYear} HD cards!`, "success");
    } catch (err) {
      showToast(`Export error: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Download Complete Set (7 PNGs)";
    }
  });

  // Touch swipe inside story slot
  const stageSlot = mainEl.querySelector("#cw-stage-slot");
  if (stageSlot) {
    let startX = 0;
    stageSlot.addEventListener("touchstart", (e) => {
      startX = e.touches?.[0]?.clientX || 0;
    }, { passive: true });
    stageSlot.addEventListener("touchend", (e) => {
      const dx = (e.changedTouches?.[0]?.clientX || 0) - startX;
      if (Math.abs(dx) > 48) {
        if (dx < 0 && idx < CARD_DEFS.length - 1) goSlide(idx + 1);
        else if (dx > 0 && idx > 0) goSlide(idx - 1);
      }
    }, { passive: true });
  }

  // Keyboard navigation in story mode
  if (state.wrappedViewMode === "story") {
    _keyHandler = (e) => {
      if (state.route !== "wrapped") return;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName || "")) return;
      if (e.key === "ArrowRight" && idx < CARD_DEFS.length - 1) goSlide(idx + 1);
      else if (e.key === "ArrowLeft" && idx > 0) goSlide(idx - 1);
    };
    document.addEventListener("keydown", _keyHandler);
  }
}

function bindCommonWrappedEvents(mainEl, { onNavigate }) {
  mainEl.querySelector("#wrapped-year-select")?.addEventListener("change", (e) => {
    state.wrappedYear = e.target.value;
    state.wrappedPreview = false;
    state.wrappedCardIndex = 0;
    renderWrappedView(mainEl, { onNavigate });
  });
  mainEl.querySelectorAll("[data-jump-wrapped-year]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.wrappedYear = btn.dataset.jumpWrappedYear;
      state.wrappedPreview = false;
      state.wrappedCardIndex = 0;
      renderWrappedView(mainEl, { onNavigate });
    });
  });
  mainEl.querySelectorAll("[data-cw-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.wrappedViewMode = btn.dataset.cwMode;
      renderWrappedView(mainEl, { onNavigate });
    });
  });
  mainEl.querySelector("#cw-exit-preview-btn")?.addEventListener("click", () => {
    state.wrappedPreview = false;
    renderWrappedView(mainEl, { onNavigate });
  });
}
