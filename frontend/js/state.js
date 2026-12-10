/**
 * Shared client state & formatting utilities
 */

export const state = {
  user: null,
  stats: null,
  meta: {
    languages: [],
    countries: [],
    industries: [],
    currencies: [
      { code: "INR", symbol: "₹", name: "Indian Rupee" },
      { code: "USD", symbol: "$", name: "US Dollar" },
      { code: "EUR", symbol: "€", name: "Euro" },
      { code: "GBP", symbol: "£", name: "British Pound" },
    ],
    theatres: [],
    actors: [],
    tmdb_configured: false,
    total_catalog_movies: 0,
    indian_movies_count: 0,
  },
  lists: [],
  carousel: {
    tab: "new_releases", // "new_releases" | "upcoming"
    new_releases: [],
    upcoming: [],
  },
  route: "movies",
  activeListId: null,
  dashboardYear: String(new Date().getFullYear()), // current year by default; "" = All Time
  wrappedStatus: null,
  wrappedYear: String(new Date().getFullYear()),
  wrappedPreview: false,
  wrappedViewMode: "story", // "story" | "gallery"
  wrappedCardIndex: 0,
  logoutNotice: null, // { reason: "manual" | "idle" }
  sessionIdleTimeoutMs: 30 * 60 * 1000, // 30 minutes default
  filters: {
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
  },
  watchlistFilters: {
    q: "",
    language: "",
    country: "",
    year: "",
    sort: "added_desc",
  },
  diaryFilters: {
    q: "",
    year: "",
    theatre: "",
    liked_only: false,
  },
};

/**
 * Dynamically build year dropdown options spanning [currentYear + 5 .. currentYear - 5]
 * plus any older years present in the user's history.
 */
export function buildDynamicYearsList(availableYears = [], currentYear = new Date().getFullYear()) {
  const cur = Number(currentYear) || new Date().getFullYear();
  const set = new Set();
  for (let y = cur + 5; y >= cur - 5; y--) set.add(y);
  (availableYears || []).forEach((y) => {
    const n = Number(y);
    if (Number.isFinite(n) && n >= 1990 && n <= cur + 10) set.add(n);
  });
  return Array.from(set).sort((a, b) => b - a);
}

export function renderYearSelectOptions(availableYears, selectedYear, currentYear, { includeAllTime = true } = {}) {
  const cur = Number(currentYear) || new Date().getFullYear();
  const sel = selectedYear !== undefined && selectedYear !== null ? String(selectedYear) : "";
  const years = buildDynamicYearsList(availableYears, cur);
  const opts = years.map((yr) => {
    const yStr = String(yr);
    let label = yStr;
    if (yr === cur) label = `${yr} · This Year`;
    else if (yr === cur - 1) label = `${yr} · Last Year`;
    else if (yr > cur) label = `${yr} · Upcoming`;
    return `<option value="${yStr}" ${sel === yStr ? "selected" : ""}>${label}</option>`;
  });
  if (includeAllTime) {
    opts.push(`<option value="" ${sel === "" ? "selected" : ""}>All Time (All Years)</option>`);
  }
  return opts.join("");
}

export function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function currencySymbol(code) {
  const c = (code || state.user?.preferred_currency || "INR").toUpperCase();
  const match = state.meta.currencies.find((item) => item.code === c);
  return match ? match.symbol : `${c} `;
}

export function formatMoney(amount, code) {
  if (amount === null || amount === undefined || amount === "") return "—";
  const num = Number(amount);
  if (Number.isNaN(num)) return "—";
  const sym = currencySymbol(code);
  const formatted =
    num % 1 === 0
      ? num.toLocaleString("en-IN")
      : num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${sym}${formatted}`;
}

export function formatReleaseDate(dateStr, yearFallback) {
  if (!dateStr) return yearFallback ? String(yearFallback) : "TBA";
  const parts = dateStr.split("-");
  if (parts.length !== 3) return dateStr;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const mIdx = Number(parts[1]) - 1;
  const day = Number(parts[2]);
  if (mIdx >= 0 && mIdx < 12 && day >= 1) {
    return `${day} ${months[mIdx]} ${parts[0]}`;
  }
  return dateStr;
}

export function formatStarsText(rating) {
  if (!rating) return "";
  const full = Math.floor(rating);
  const half = rating % 1 >= 0.5;
  return "★".repeat(full) + (half ? "½" : "");
}

export function formatRuntime(mins) {
  if (!mins) return "";
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

export function todayISO() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function userInitials(name) {
  const parts = String(name || "U").trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts[1]?.[0] || parts[0]?.[1] || "")).toUpperCase();
}
