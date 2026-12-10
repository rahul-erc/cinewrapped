/**
 * Bulletproof Poster & Image Hydrator for CineWrapped.
 *
 * - Normal browsers load official cached JPEGs directly via StaticFiles (/posters/movie_{id}.jpg).
 * - If a preview proxy/sandbox blocks direct <img> URLs (while allowing JSON fetch),
 *   this module detects it automatically and batch-hydrates EVERY visible movie poster,
 *   live suggestion thumbnail, and profile avatar via JSON data:image/jpeg;base64 URIs!
 */

const _posterCache = new Map(); // movieId (string) -> data URI
const _proxyCache = new Map(); // external url -> data URI
const _avatarCache = new Map(); // userId -> data URI
const _inFlightIds = new Set();

let _useJsonTransport = false;
let _hydrateTimer = null;

function parseMovieIdFromSrc(src) {
  if (!src || src.startsWith("data:")) return null;
  let m = src.match(/\/posters\/movie_(\d+)\.jpg/i);
  if (m) return m[1];
  m = src.match(/\/api\/posters\/(\d+)\.jpg/i);
  if (m) return m[1];
  return null;
}

function parseProxyUrlFromSrc(src) {
  if (!src || src.startsWith("data:")) return null;
  if (!src.includes("/api/poster-proxy")) return null;
  try {
    const u = new URL(src, window.location.origin);
    return u.searchParams.get("url");
  } catch {
    return null;
  }
}

function parseAvatarIdFromSrc(src) {
  if (!src || src.startsWith("data:")) return null;
  const m = src.match(/\/api\/avatars\/(\d+)\.jpg/i);
  return m ? m[1] : null;
}

async function fetchBatchPosters(ids) {
  const unique = [...new Set(ids.map(String))].filter((id) => !_posterCache.has(id) && !_inFlightIds.has(id));
  if (!unique.length) return;

  for (let i = 0; i < unique.length; i += 45) {
    const chunk = unique.slice(i, i + 45);
    chunk.forEach((id) => _inFlightIds.add(id));
    try {
      const res = await fetch("/api/posters-batch", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: chunk.map(Number) }),
      });
      if (res.ok) {
        const data = await res.json();
        Object.entries(data.posters || {}).forEach(([mid, uri]) => {
          _posterCache.set(String(mid), uri);
        });
      }
    } catch {
      // ignore transient errors
    } finally {
      chunk.forEach((id) => _inFlightIds.delete(id));
    }
  }
}

async function fetchSingleProxy(extUrl) {
  if (_proxyCache.has(extUrl)) return _proxyCache.get(extUrl);
  try {
    const res = await fetch(`/api/poster-proxy-data?url=${encodeURIComponent(extUrl)}`, {
      credentials: "same-origin",
    });
    if (res.ok) {
      const data = await res.json();
      if (data.data_uri) {
        _proxyCache.set(extUrl, data.data_uri);
        return data.data_uri;
      }
    }
  } catch {
    // ignore
  }
  return null;
}

async function fetchSingleAvatar(userId) {
  const key = String(userId);
  try {
    const res = await fetch(`/api/avatars-data/${key}`, { credentials: "same-origin" });
    if (res.ok) {
      const data = await res.json();
      if (data.data_uri) {
        _avatarCache.set(key, data.data_uri);
        return data.data_uri;
      }
    }
  } catch {
    // ignore
  }
  return null;
}

export async function hydrateImagesIn(root = document) {
  const imgs = Array.from(root.querySelectorAll("img"));
  const neededMovieIds = [];
  const movieImgEls = [];
  const proxyImgEls = [];
  const avatarImgEls = [];

  for (const img of imgs) {
    const rawSrc = img.getAttribute("src") || "";
    if (!rawSrc || rawSrc.startsWith("data:")) continue;
    // If direct image already loaded fine and we aren't forced into JSON mode, skip
    if (!_useJsonTransport && img.complete && img.naturalWidth > 0) continue;

    const mid = img.dataset.posterMovieId || parseMovieIdFromSrc(rawSrc);
    if (mid) {
      img.dataset.posterMovieId = mid;
      if (_posterCache.has(mid)) {
        img.src = _posterCache.get(mid);
      } else {
        neededMovieIds.push(mid);
        movieImgEls.push([img, mid]);
      }
      continue;
    }

    const proxyUrl = img.dataset.proxyPosterUrl || parseProxyUrlFromSrc(rawSrc);
    if (proxyUrl) {
      img.dataset.proxyPosterUrl = proxyUrl;
      if (_proxyCache.has(proxyUrl)) {
        img.src = _proxyCache.get(proxyUrl);
      } else {
        proxyImgEls.push([img, proxyUrl]);
      }
      continue;
    }

    const uid = parseAvatarIdFromSrc(rawSrc);
    if (uid) {
      avatarImgEls.push([img, uid]);
    }
  }

  if (neededMovieIds.length) {
    await fetchBatchPosters(neededMovieIds);
    for (const [img, mid] of movieImgEls) {
      const uri = _posterCache.get(mid);
      if (uri && document.body.contains(img)) {
        img.src = uri;
      }
    }
  }

  if (proxyImgEls.length) {
    await Promise.all(
      proxyImgEls.map(async ([img, url]) => {
        const uri = await fetchSingleProxy(url);
        if (uri && document.body.contains(img)) {
          img.style.visibility = "visible";
          img.src = uri;
        }
      })
    );
  }

  if (avatarImgEls.length) {
    await Promise.all(
      avatarImgEls.map(async ([img, uid]) => {
        const uri = await fetchSingleAvatar(uid);
        if (uri && document.body.contains(img)) {
          img.src = uri;
        }
      })
    );
  }
}

function scheduleHydrate() {
  clearTimeout(_hydrateTimer);
  _hydrateTimer = setTimeout(() => {
    hydrateImagesIn(document);
  }, 45);
}

function activateJsonTransport() {
  if (!_useJsonTransport) {
    _useJsonTransport = true;
  }
  scheduleHydrate();
}

export function initPosterLoader() {
  // 1) Global capture listener: if ANY movie/proxy/avatar <img> fails to load directly, seamlessly hydrate over JSON
  document.addEventListener(
    "error",
    (e) => {
      const el = e.target;
      if (!el || el.tagName !== "IMG") return;
      const src = el.getAttribute("src") || "";
      if (!src || src.startsWith("data:")) return;
      if (parseMovieIdFromSrc(src) || parseProxyUrlFromSrc(src) || parseAvatarIdFromSrc(src)) {
        activateJsonTransport();
      }
    },
    true
  );

  // 2) Proactive lightweight probe: detects sandboxed preview environments where <img> requests stall or are blocked
  const probe = new Image();
  let settled = false;
  probe.onload = () => {
    settled = true;
    if (probe.naturalWidth === 0) activateJsonTransport();
  };
  probe.onerror = () => {
    settled = true;
    activateJsonTransport();
  };
  probe.src = "/posters/movie_1.jpg?v=5";

  setTimeout(() => {
    if (!settled) {
      activateJsonTransport();
    } else if (!_useJsonTransport) {
      // Double-check if visible carousel posters stalled
      const stalled = Array.from(document.querySelectorAll(".carousel-poster img, .poster-wrap img")).some(
        (img) => !img.complete || img.naturalWidth === 0
      );
      if (stalled) activateJsonTransport();
    }
  }, 950);

  // 3) MutationObserver keeps every dynamically rendered modal, popup, carousel, and table hydrated when JSON mode is active
  const obs = new MutationObserver(() => {
    if (_useJsonTransport) scheduleHydrate();
  });
  obs.observe(document.body, { childList: true, subtree: true });
}
