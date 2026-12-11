"""Zero-dependency 1-Click Google Gmail OAuth 2.0 & automated BookMyShow/District ticket sync.

Lets end-users connect Gmail with a single click inside CineWrapped (no manual Google Apps
Script, no triggers, no copy-pasting). Tokens are encrypted at rest with a key derived from
JWT_SECRET using pure-Python SHA-256 stream + HMAC-SHA256 authentication.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html as html_lib
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from .config import JWT_SECRET, get_google_oauth_config, is_gmail_oauth_configured
from .database import db_session
from .ticket_sync import ingest_ticket_booking, update_user_portal_connection

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

GMAIL_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly "
    "https://www.googleapis.com/auth/userinfo.email"
)

# Strict Gmail search query: ONLY official BookMyShow, District & Cinépolis / Cinépolis India
# booking confirmation emails — explicitly excluding offers, promos, ads, OTPs, and cancellations.
GMAIL_TICKET_QUERY = (
    "(from:bookmyshow.com OR from:district.in OR from:cinepolis.com OR from:cinepolisindia.com "
    'OR (from:zomato.com ("District" OR "Movie Ticket" OR "Cinema"))) '
    '("Booking Confirmed" OR "Tickets Confirmed" OR "Ticket Confirmed" OR "Your tickets" '
    'OR "Booking ID" OR "Order ID" OR "Confirmation Number" OR "Confirmation ID" '
    'OR "Booking Reference" OR "E-Ticket" OR "M-Ticket") '
    '-subject:(offer OR offers OR discount OR cashback OR promo OR "coming soon" OR "book now" '
    'OR "now showing" OR trailer OR "rate your" OR review OR cancelled OR canceled OR refund OR otp OR "verify your") '
    "newer_than:365d"
)

AUTO_SYNC_COOLDOWN_SECONDS = 15 * 60  # Auto-sync silently at most once every 15 minutes on app load


# ---------------------------------------------------------------------------
# Authenticated Encryption for Stored OAuth Tokens (Stdlib-Only)
# ---------------------------------------------------------------------------


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _derive_keys(secret: str | None = None) -> tuple[bytes, bytes]:
    master = (secret or JWT_SECRET).encode("utf-8")
    enc_key = hashlib.sha256(b"cinewrapped:gmail_enc:v1:" + master).digest()
    mac_key = hashlib.sha256(b"cinewrapped:gmail_mac:v1:" + master).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    chunks: list[bytes] = []
    counter = 0
    total = 0
    while total < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        chunks.append(block)
        total += len(block)
        counter += 1
    return b"".join(chunks)[:length]


def encrypt_secret(plaintext: str, *, secret: str | None = None) -> str:
    if not plaintext:
        return ""
    enc_key, mac_key = _derive_keys(secret)
    nonce = secrets.token_bytes(16)
    raw = plaintext.encode("utf-8")
    ks = _keystream(enc_key, nonce, len(raw))
    ct = bytes(a ^ b for a, b in zip(raw, ks))
    tag = hmac.new(mac_key, b"v1:" + nonce + ct, hashlib.sha256).digest()
    return f"enc:v1:{_b64u_encode(nonce)}.{_b64u_encode(ct)}.{_b64u_encode(tag)}"


def decrypt_secret(ciphertext: str, *, secret: str | None = None) -> str:
    if not ciphertext:
        return ""
    if not ciphertext.startswith("enc:v1:"):
        return ciphertext
    try:
        body = ciphertext[len("enc:v1:") :]
        nonce_b64, ct_b64, tag_b64 = body.split(".", 2)
        nonce = _b64u_decode(nonce_b64)
        ct = _b64u_decode(ct_b64)
        tag = _b64u_decode(tag_b64)
        enc_key, mac_key = _derive_keys(secret)
        expected = hmac.new(mac_key, b"v1:" + nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            return ""
        ks = _keystream(enc_key, nonce, len(ct))
        return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Signed CSRF State Token for OAuth Callback
# ---------------------------------------------------------------------------


def create_oauth_state(user_id: int, redirect_uri: str, *, ttl_seconds: int = 600) -> str:
    payload = {
        "uid": int(user_id),
        "r": redirect_uri,
        "exp": int(time.time()) + ttl_seconds,
        "n": secrets.token_urlsafe(8),
    }
    raw = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64u_encode(hmac.new(JWT_SECRET.encode("utf-8"), f"gmail_state:{raw}".encode("utf-8"), hashlib.sha256).digest())
    return f"{raw}.{sig}"


def verify_oauth_state(state_token: str) -> dict[str, Any] | None:
    try:
        raw, sig = state_token.split(".", 1)
        expected = _b64u_encode(
            hmac.new(JWT_SECRET.encode("utf-8"), f"gmail_state:{raw}".encode("utf-8"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64u_decode(raw).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


# ---------------------------------------------------------------------------
# OAuth 2.0 Helpers & Gmail REST Client
# ---------------------------------------------------------------------------


def resolve_redirect_uri(base_url: str) -> str:
    cfg = get_google_oauth_config()
    if cfg["redirect_uri"]:
        return cfg["redirect_uri"]
    return f"{base_url.rstrip('/')}/api/integrations/gmail/callback"


def build_google_auth_url(user_id: int, base_url: str) -> str:
    cfg = get_google_oauth_config()
    if not cfg["client_id"] or not cfg["client_secret"]:
        raise RuntimeError(
            "Google Gmail OAuth is not configured on this server yet. "
            "Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in Vercel Environment Variables."
        )
    redirect_uri = resolve_redirect_uri(base_url)
    state = create_oauth_state(user_id, redirect_uri)
    params = urllib.parse.urlencode(
        {
            "client_id": cfg["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": GMAIL_SCOPES,
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
            "state": state,
        }
    )
    return f"{GOOGLE_AUTH_URL}?{params}"


def _http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    form_data: dict[str, str] | None = None,
    timeout: float = 12.0,
) -> dict[str, Any]:
    req_headers = dict(headers or {})
    data: bytes | None = None
    if form_data is not None:
        data = urllib.parse.urlencode(form_data).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        raise RuntimeError(f"Google API HTTP {exc.code}: {err_body}") from exc


def exchange_code_for_tokens(code: str, redirect_uri: str) -> dict[str, Any]:
    cfg = get_google_oauth_config()
    return _http_json(
        GOOGLE_TOKEN_URL,
        method="POST",
        form_data={
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )


def refresh_google_access_token(refresh_token: str) -> dict[str, Any]:
    cfg = get_google_oauth_config()
    return _http_json(
        GOOGLE_TOKEN_URL,
        method="POST",
        form_data={
            "refresh_token": refresh_token,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "grant_type": "refresh_token",
        },
    )


def fetch_gmail_profile_email(access_token: str) -> str:
    data = _http_json(
        f"{GMAIL_API_BASE}/profile",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    return str(data.get("emailAddress") or "").strip()


# ---------------------------------------------------------------------------
# Gmail Message MIME Payload Extraction
# ---------------------------------------------------------------------------


def _strip_html(raw_html: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)
    cleaned = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_gmail_message_parts(message_json: dict[str, Any]) -> dict[str, str]:
    """Extract subject, sender, and clean plain text from a Gmail API `format=full` message."""
    payload = message_json.get("payload") or {}
    headers = payload.get("headers") or []
    header_map: dict[str, str] = {}
    for h in headers:
        name = str(h.get("name") or "").lower()
        if name and name not in header_map:
            header_map[name] = str(h.get("value") or "")

    plain_parts: list[str] = []
    html_parts: list[str] = []

    def _walk(part: dict[str, Any]) -> None:
        mime = str(part.get("mimeType") or "").lower()
        body_data = (part.get("body") or {}).get("data") or ""
        if body_data and mime in ("text/plain", "text/html"):
            try:
                decoded = _b64u_decode(body_data).decode("utf-8", errors="ignore")
                if mime == "text/plain":
                    plain_parts.append(decoded)
                else:
                    html_parts.append(decoded)
            except Exception:
                pass
        for child in part.get("parts") or []:
            _walk(child)

    _walk(payload)
    body_text = "\n".join(p.strip() for p in plain_parts if p.strip()).strip()
    if not body_text and html_parts:
        body_text = _strip_html("\n".join(html_parts))
    if not body_text:
        body_text = str(message_json.get("snippet") or "").strip()

    return {
        "subject": header_map.get("subject", ""),
        "sender": header_map.get("from", ""),
        "text": body_text[:60000],
    }


# ---------------------------------------------------------------------------
# Persistence & Sync Orchestration
# ---------------------------------------------------------------------------


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_epoch(ts: str) -> float:
    if not ts:
        return 0.0
    try:
        clean = ts.replace("Z", "+00:00")
        return datetime.fromisoformat(clean).timestamp()
    except Exception:
        return 0.0


def get_gmail_connection_status(user_id: int, base_url: str = "") -> dict[str, Any]:
    configured = is_gmail_oauth_configured()
    callback_url = resolve_redirect_uri(base_url) if base_url else "/api/integrations/gmail/callback"
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT gmail_email, connected, last_synced_at, last_error, updated_at
            FROM gmail_oauth_connections
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

    if not row or not row["connected"]:
        return {
            "configured": configured,
            "connected": False,
            "gmail_email": "",
            "last_synced_at": "",
            "last_error": "",
            "should_auto_sync": False,
            "callback_url": callback_url,
        }

    last_ts = row["last_synced_at"] or ""
    age = time.time() - _parse_iso_epoch(last_ts) if last_ts else AUTO_SYNC_COOLDOWN_SECONDS + 1
    return {
        "configured": configured,
        "connected": True,
        "gmail_email": row["gmail_email"] or "",
        "last_synced_at": last_ts,
        "last_error": row["last_error"] or "",
        "should_auto_sync": configured and age >= AUTO_SYNC_COOLDOWN_SECONDS,
        "callback_url": callback_url,
    }


def save_gmail_connection(
    user_id: int,
    *,
    gmail_email: str,
    access_token: str,
    refresh_token: str,
    expires_in: int,
    scope: str = "",
) -> None:
    expires_at = int(time.time()) + max(60, int(expires_in or 3600)) - 30
    enc_access = encrypt_secret(access_token)
    enc_refresh = encrypt_secret(refresh_token) if refresh_token else ""

    with db_session() as conn:
        existing = conn.execute(
            "SELECT id, refresh_token FROM gmail_oauth_connections WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if existing:
            keep_refresh = enc_refresh or (existing["refresh_token"] or "")
            conn.execute(
                """
                UPDATE gmail_oauth_connections
                SET gmail_email = ?, access_token = ?, refresh_token = ?,
                    token_expires_at = ?, scope = ?, connected = 1,
                    last_error = '', updated_at = CURRENT_TIMESTAMP
                WHERE user_id = ?
                """,
                (gmail_email, enc_access, keep_refresh, expires_at, scope, user_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO gmail_oauth_connections (
                    user_id, gmail_email, access_token, refresh_token,
                    token_expires_at, scope, connected, last_error
                ) VALUES (?, ?, ?, ?, ?, ?, 1, '')
                """,
                (user_id, gmail_email, enc_access, enc_refresh, expires_at, scope),
            )

    # Auto-enable BookMyShow, District & Cinépolis portals with the connected Gmail address
    # so zero extra manual toggles are needed after 1-click Gmail connect.
    for portal in ("bookmyshow", "district", "cinepolis"):
        update_user_portal_connection(
            user_id=user_id,
            portal=portal,
            connected=True,
            account_email=gmail_email,
            default_city="",
            auto_mark_watched=True,
            auto_remove_watchlist=True,
        )


def disconnect_gmail_for_user(user_id: int) -> None:
    token_to_revoke = ""
    with db_session() as conn:
        row = conn.execute(
            "SELECT access_token, refresh_token FROM gmail_oauth_connections WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row:
            token_to_revoke = decrypt_secret(row["refresh_token"] or "") or decrypt_secret(row["access_token"] or "")
        conn.execute("DELETE FROM gmail_oauth_connections WHERE user_id = ?", (user_id,))

    if token_to_revoke:
        try:
            _http_json(GOOGLE_REVOKE_URL, method="POST", form_data={"token": token_to_revoke}, timeout=5.0)
        except Exception:
            pass


def _get_valid_access_token(user_id: int) -> tuple[str, str]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT gmail_email, access_token, refresh_token, token_expires_at, connected
            FROM gmail_oauth_connections
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row or not row["connected"]:
        raise RuntimeError("Gmail is not connected for this account.")

    access_token = decrypt_secret(row["access_token"] or "")
    refresh_token = decrypt_secret(row["refresh_token"] or "")
    expires_at = int(row["token_expires_at"] or 0)
    gmail_email = row["gmail_email"] or ""

    if access_token and expires_at > int(time.time()) + 60:
        return access_token, gmail_email

    if not refresh_token:
        raise RuntimeError("Gmail authorization expired. Please reconnect Gmail.")

    refreshed = refresh_google_access_token(refresh_token)
    new_access = str(refreshed.get("access_token") or "").strip()
    if not new_access:
        raise RuntimeError("Failed to refresh Gmail access token. Please reconnect Gmail.")
    new_expires_at = int(time.time()) + max(60, int(refreshed.get("expires_in") or 3600)) - 30
    with db_session() as conn:
        conn.execute(
            """
            UPDATE gmail_oauth_connections
            SET access_token = ?, token_expires_at = ?, last_error = '', updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
            """,
            (encrypt_secret(new_access), new_expires_at, user_id),
        )
    return new_access, gmail_email


def sync_gmail_tickets_for_user(
    user_id: int,
    *,
    max_results: int = 40,
    auto_only: bool = False,
    _messages_fetcher: Any = None,
) -> dict[str, Any]:
    """Scan a user's Gmail strictly for confirmed BookMyShow, District & Cinépolis ticket receipts."""
    if not is_gmail_oauth_configured() and _messages_fetcher is None:
        return {"ok": False, "skipped": True, "imported": 0, "reason": "not_configured"}

    if auto_only:
        status = get_gmail_connection_status(user_id)
        if not status["connected"] or not status["should_auto_sync"]:
            return {"ok": True, "skipped": True, "imported": 0, "synced_titles": []}

    now_iso = _utc_now_iso()
    try:
        if _messages_fetcher is not None:
            messages = _messages_fetcher(user_id, max_results)
        else:
            access_token, _ = _get_valid_access_token(user_id)
            auth_headers = {"Authorization": f"Bearer {access_token}"}
            list_url = (
                f"{GMAIL_API_BASE}/messages?"
                + urllib.parse.urlencode({"q": GMAIL_TICKET_QUERY, "maxResults": min(50, max(1, max_results))})
            )
            listing = _http_json(list_url, headers=auth_headers)
            msg_stubs = listing.get("messages") or []
            messages = []
            for stub in msg_stubs[:max_results]:
                mid = stub.get("id")
                if not mid:
                    continue
                msg_json = _http_json(
                    f"{GMAIL_API_BASE}/messages/{urllib.parse.quote(str(mid))}?format=full",
                    headers=auth_headers,
                )
                messages.append(extract_gmail_message_parts(msg_json))
    except Exception as exc:
        err_msg = str(exc)[:240]
        with db_session() as conn:
            conn.execute(
                "UPDATE gmail_oauth_connections SET last_error = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?",
                (err_msg, user_id),
            )
        return {"ok": False, "error": err_msg, "imported": 0, "checked": 0, "synced_titles": []}

    checked = 0
    imported = 0
    skipped_duplicates = 0
    skipped_non_tickets = 0
    synced_titles: list[str] = []

    for msg in messages:
        text = (msg.get("text") or "").strip()
        if len(text) < 12:
            continue
        checked += 1
        try:
            res = ingest_ticket_booking(
                user_id=user_id,
                raw_text=text,
                portal_hint="auto",
                subject=msg.get("subject") or "",
                sender=msg.get("sender") or "",
                source_channel="gmail_oauth",
                require_connected=False,
                strict_email_mode=True,
            )
            if res.get("duplicate"):
                skipped_duplicates += 1
            else:
                imported += 1
                title = (res.get("parsed") or {}).get("movie_title") or ""
                if title:
                    synced_titles.append(title)
        except Exception:
            # Promotional, offer, OTP, food delivery, or cancelled emails are strictly skipped
            skipped_non_tickets += 1
            continue

    with db_session() as conn:
        conn.execute(
            """
            UPDATE gmail_oauth_connections
            SET last_synced_at = ?, last_error = '', updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
            """,
            (now_iso, user_id),
        )

    return {
        "ok": True,
        "skipped": False,
        "checked": checked,
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "skipped_non_tickets": skipped_non_tickets,
        "synced_titles": synced_titles,
        "last_synced_at": now_iso,
    }


def sync_all_connected_gmail_users(max_users: int = 50) -> dict[str, Any]:
    """Background cron helper: sync new BookMyShow, District & Cinépolis emails for all Gmail-connected users."""
    if not is_gmail_oauth_configured():
        return {"enabled": False, "users_synced": 0, "tickets_imported": 0}
    with db_session() as conn:
        rows = conn.execute(
            "SELECT user_id FROM gmail_oauth_connections WHERE connected = 1 LIMIT ?",
            (max_users,),
        ).fetchall()
    users_synced = 0
    tickets_imported = 0
    for r in rows:
        res = sync_gmail_tickets_for_user(int(r["user_id"]), max_results=25, auto_only=False)
        if res.get("ok"):
            users_synced += 1
            tickets_imported += int(res.get("imported") or 0)
    return {"enabled": True, "users_synced": users_synced, "tickets_imported": tickets_imported}

