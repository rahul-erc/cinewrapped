/**
 * CineWrapped REST API Client
 */

let _onSessionExpired = null;
export function setSessionExpiredCallback(fn) {
  _onSessionExpired = fn;
}

async function request(path, options = {}) {
  const config = {
    credentials: "same-origin",
    headers: { ...(options.headers || {}) },
    ...options,
  };

  if (config.body && !(config.body instanceof FormData)) {
    config.headers["Content-Type"] = "application/json";
    config.body = JSON.stringify(config.body);
  }

  const res = await fetch(path, config);
  const contentType = res.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const data = isJson ? await res.json() : await res.text();

  if (res.status === 401 && res.headers.get("x-session-expired") === "idle") {
    if (typeof _onSessionExpired === "function") {
      _onSessionExpired();
    }
  }

  if (!res.ok) {
    const message =
      (data && typeof data === "object" && (data.detail || data.message)) ||
      (typeof data === "string" && data) ||
      `Request failed (${res.status})`;
    const err = new Error(Array.isArray(message) ? message.map((m) => m.msg).join(", ") : message);
    err.status = res.status;
    err.sessionExpired = res.headers.get("x-session-expired") === "idle";
    throw err;
  }
  return data;
}

function qs(params) {
  const sp = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      sp.set(k, String(v).trim());
    }
  });
  const str = sp.toString();
  return str ? `?${str}` : "";
}

export const api = {
  getMeta: () => request("/api/meta"),
  getHome: (year = "", includeStats = true) =>
    request(`/api/home${qs({ year, include_stats: includeStats ? "" : "0" })}`),
  getStatsSummary: (year = "") => request(`/api/stats/summary${qs({ year })}`),
  getSyncStatus: () => request("/api/sync/status"),
  syncReleases: (body = {}) => request("/api/sync/releases", { method: "POST", body }),

  // Auth, Profile Picture, Idle Keepalive & Change Password
  getMe: (year = "") => request(`/api/auth/me${qs({ year })}`),
  pingSession: () => request("/api/auth/ping", { method: "POST" }),
  register: (body) => request("/api/auth/register", { method: "POST", body }),
  login: (body) => request("/api/auth/login", { method: "POST", body }),
  logout: () => request("/api/auth/logout", { method: "POST" }),
  updatePreferences: (body) => request("/api/auth/preferences", { method: "PATCH", body }),
  changePassword: (body) => request("/api/auth/change-password", { method: "POST", body }),
  uploadAvatar: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request("/api/auth/avatar", { method: "POST", body: fd });
  },
  deleteAvatar: () => request("/api/auth/avatar", { method: "DELETE" }),

  // Movies, Fast Live Suggestions & External Resolution
  searchMovies: (params) => request(`/api/movies${qs(params)}`),
  suggestMovies: (params) => request(`/api/movies/suggest${qs(params)}`),
  resolveExternalMovie: (body) => request("/api/movies/resolve-external", { method: "POST", body }),
  getMovie: (id) => request(`/api/movies/${id}`),
  createMovie: (body) => request("/api/movies", { method: "POST", body }),

  // Movie Logging & Rewatches (Per-Screening Visits)
  saveMovieLog: (movieId, body) => request(`/api/movies/${movieId}/log`, { method: "PUT", body }),
  deleteMovieLog: (movieId) => request(`/api/movies/${movieId}/log`, { method: "DELETE" }),
  getMovieVisits: (movieId) => request(`/api/movies/${movieId}/visits`),
  addMovieRewatch: (movieId, body) => request(`/api/movies/${movieId}/rewatch`, { method: "POST", body }),
  updateMovieVisit: (movieId, visitId, body) =>
    request(`/api/movies/${movieId}/visits/${visitId}`, { method: "PUT", body }),
  deleteMovieVisit: (movieId, visitId) =>
    request(`/api/movies/${movieId}/visits/${visitId}`, { method: "DELETE" }),

  // Annual Cinema Wrapped (Teaser after Dec 4 · Official Trigger Dec 10)
  getWrappedStatus: () => request("/api/wrapped/status"),
  getWrapped: (year, { preview = false } = {}) =>
    request(`/api/wrapped/${encodeURIComponent(year)}${preview ? "?preview=true" : ""}`),
  getPostersBatch: (movieIds) =>
    request("/api/posters-batch", { method: "POST", body: { ids: movieIds } }),

  // Watchlist
  getWatchlist: (params) => request(`/api/watchlist${qs(params)}`),
  addToWatchlist: (movieId) => request(`/api/watchlist/${movieId}`, { method: "POST" }),
  removeFromWatchlist: (movieId) => request(`/api/watchlist/${movieId}`, { method: "DELETE" }),

  // Diary & Spend
  getDiary: (params) => request(`/api/diary${qs(params)}`),

  // Custom Lists (1..N)
  getLists: () => request("/api/lists"),
  createList: (body) => request("/api/lists", { method: "POST", body }),
  getListDetail: (listId) => request(`/api/lists/${listId}`),
  updateList: (listId, body) => request(`/api/lists/${listId}`, { method: "PATCH", body }),
  deleteList: (listId) => request(`/api/lists/${listId}`, { method: "DELETE" }),
  addMovieToList: (listId, movieId) =>
    request(`/api/lists/${listId}/items`, { method: "POST", body: { movie_id: movieId } }),
  removeMovieFromList: (listId, movieId) =>
    request(`/api/lists/${listId}/items/${movieId}`, { method: "DELETE" }),
  reorderList: (listId, movieIds) =>
    request(`/api/lists/${listId}/reorder`, { method: "PUT", body: { movie_ids: movieIds } }),

  // Letterboxd / IMDb CSV Import
  importCsvFile: (file, target = "watchlist") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("target", target);
    return request("/api/import/csv", { method: "POST", body: fd });
  },
  importCsvText: (csv_text, target = "watchlist") =>
    request("/api/import/csv-text", { method: "POST", body: { csv_text, target } }),

  // BookMyShow & District Ticket Sync Portals
  getTicketPortals: () => request("/api/integrations/portals"),
  updateTicketPortal: (portal, body) =>
    request(`/api/integrations/portals/${encodeURIComponent(portal)}`, { method: "PUT", body }),
  rotateTicketPortalToken: (portal) =>
    request(`/api/integrations/portals/${encodeURIComponent(portal)}/rotate-token`, { method: "POST" }),
  getTicketSamples: () => request("/api/integrations/tickets/samples"),
  parseImportTicket: (body) =>
    request("/api/integrations/tickets/parse-import", { method: "POST", body }),
  importTicketEml: (file, portal = "auto") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("portal", portal);
    return request("/api/integrations/tickets/import-eml", { method: "POST", body: fd });
  },

  // 1-Click Built-In Gmail OAuth Auto-Sync
  getGmailConnectUrl: () => request("/api/integrations/gmail/connect"),
  syncGmailTickets: (auto = false) =>
    request(`/api/integrations/gmail/sync${auto ? "?auto=true" : ""}`, { method: "POST" }),
  disconnectGmail: () => request("/api/integrations/gmail/disconnect", { method: "DELETE" }),
  deleteTicketEvent: (eventId) =>
    request(`/api/integrations/tickets/events/${eventId}`, { method: "DELETE" }),
};


