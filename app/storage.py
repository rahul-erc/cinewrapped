"""Zero-dependency AWS S3 (SigV4) & durable database media storage for CineWrapped.

Handles uploaded user profile avatars with automatic multi-tier persistence:
  1. AWS S3 bucket (or Cloudflare R2 / MinIO via S3_ENDPOINT_URL) when configured.
  2. PostgreSQL / SQLite `users.avatar_data` base64 column — ensures avatars survive
     Vercel serverless cold starts & redeploys even with zero extra cloud buckets.
  3. Local filesystem cache (`AVATARS_DIR`) for fast warm-instance serving.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from .config import AVATARS_DIR, IS_VERCEL, get_s3_config, is_postgres_configured


def is_s3_configured() -> bool:
    """Return True when S3 bucket + access credentials are configured."""
    cfg = get_s3_config()
    return bool(cfg["bucket"] and cfg["access_key"] and cfg["secret_key"])


def get_media_storage_mode() -> str:
    """Return active media storage backend identifier for `/api/meta` diagnostics."""
    if is_s3_configured():
        return "aws_s3"
    if is_postgres_configured() or IS_VERCEL:
        return "database"
    return "local"


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def build_s3_sigv4_request(
    method: str,
    object_key: str,
    payload: bytes = b"",
    *,
    content_type: str | None = None,
    config: dict[str, str] | None = None,
    now_utc: datetime | None = None,
) -> tuple[str, dict[str, str]]:
    """Construct signed AWS S3 URL and HTTP headers using AWS Signature Version 4."""
    cfg = config or get_s3_config()
    bucket = cfg["bucket"]
    region = cfg["region"] or "ap-south-1"
    access_key = cfg["access_key"]
    secret_key = cfg["secret_key"]
    session_token = cfg.get("session_token", "")
    endpoint_url = cfg.get("endpoint_url", "").rstrip("/")

    clean_key = object_key.lstrip("/")
    quoted_key = urllib.parse.quote(clean_key, safe="/-_.~")

    # Use path-style URLs for custom endpoints (R2/MinIO) or dotted bucket names; virtual-hosted for standard AWS S3.
    if endpoint_url or "." in bucket:
        base = endpoint_url or f"https://s3.{region}.amazonaws.com"
        parsed = urllib.parse.urlsplit(base)
        host = parsed.netloc
        base_path = parsed.path.rstrip("/")
        quoted_bucket = urllib.parse.quote(bucket, safe="-_.~")
        canonical_uri = f"{base_path}/{quoted_bucket}/{quoted_key}"
        url = f"{parsed.scheme}://{host}{canonical_uri}"
    else:
        host = f"{bucket}.s3.{region}.amazonaws.com"
        canonical_uri = f"/{quoted_key}"
        url = f"https://{host}{canonical_uri}"

    dt = now_utc or datetime.now(timezone.utc)
    amz_date = dt.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = dt.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()

    headers_to_sign: dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if session_token:
        headers_to_sign["x-amz-security-token"] = session_token

    sorted_keys = sorted(headers_to_sign.keys())
    canonical_headers = "".join(f"{k}:{headers_to_sign[k]}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)

    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            "",  # canonical query string
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )

    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, "s3")
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    request_headers: dict[str, str] = {
        "Host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": authorization,
    }
    if session_token:
        request_headers["x-amz-security-token"] = session_token
    if content_type:
        request_headers["Content-Type"] = content_type

    return url, request_headers


def _avatar_s3_key(user_id: int) -> str:
    prefix = get_s3_config()["prefix"]
    return f"{prefix}avatars/user_{user_id}.jpg"


def s3_put_bytes(
    object_key: str,
    data: bytes,
    *,
    content_type: str = "application/octet-stream",
    timeout: float = 10.0,
) -> bool:
    if not is_s3_configured():
        return False
    url, headers = build_s3_sigv4_request("PUT", object_key, data, content_type=content_type)
    req = urllib.request.Request(url, data=data, headers=headers, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def s3_get_bytes(object_key: str, *, timeout: float = 8.0) -> bytes | None:
    if not is_s3_configured():
        return None
    url, headers = build_s3_sigv4_request("GET", object_key)
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return resp.read()
    except Exception:
        return None
    return None


def s3_delete(object_key: str, *, timeout: float = 8.0) -> bool:
    if not is_s3_configured():
        return False
    url, headers = build_s3_sigv4_request("DELETE", object_key)
    req = urllib.request.Request(url, headers=headers, method="DELETE")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return True
        return False
    except Exception:
        return False


def save_user_avatar(conn: Any, user_id: int, avatar_bytes: bytes, avatar_url: str) -> str:
    """Persist user avatar to AWS S3 (if configured), DB `avatar_data` (always durable), and local cache."""
    # 1. Best-effort local disk cache for warm requests
    try:
        AVATARS_DIR.mkdir(parents=True, exist_ok=True)
        (AVATARS_DIR / f"user_{user_id}.jpg").write_bytes(avatar_bytes)
    except OSError:
        pass

    # 2. Optional AWS S3 upload
    uploaded_s3 = False
    if is_s3_configured():
        uploaded_s3 = s3_put_bytes(_avatar_s3_key(user_id), avatar_bytes, content_type="image/jpeg")

    # 3. Always store compact base64 JPEG in users.avatar_data so Postgres deployments remain
    # 100% self-contained & permanent even if S3 is not configured or temporarily unreachable.
    encoded = base64.b64encode(avatar_bytes).decode("ascii")
    conn.execute(
        "UPDATE users SET avatar_url = ?, avatar_data = ? WHERE id = ?",
        (avatar_url, encoded, user_id),
    )
    return "aws_s3" if uploaded_s3 else get_media_storage_mode()


def load_user_avatar(conn: Any, user_id: int) -> bytes | None:
    """Load user avatar from warm local cache -> AWS S3 -> durable DB `users.avatar_data`."""
    # 1. Warm local file cache
    cache_path = AVATARS_DIR / f"user_{user_id}.jpg"
    if cache_path.is_file():
        try:
            raw = cache_path.read_bytes()
            if raw:
                return raw
        except OSError:
            pass

    # 2. AWS S3 (if configured)
    if is_s3_configured():
        s3_raw = s3_get_bytes(_avatar_s3_key(user_id))
        if s3_raw:
            try:
                AVATARS_DIR.mkdir(parents=True, exist_ok=True)
                cache_path.write_bytes(s3_raw)
            except OSError:
                pass
            return s3_raw

    # 3. Durable DB base64 fallback (Neon Postgres / AWS RDS / SQLite)
    row = conn.execute("SELECT avatar_data FROM users WHERE id = ?", (user_id,)).fetchone()
    if row and row["avatar_data"]:
        try:
            raw = base64.b64decode(row["avatar_data"])
            if raw:
                try:
                    AVATARS_DIR.mkdir(parents=True, exist_ok=True)
                    cache_path.write_bytes(raw)
                except OSError:
                    pass
                return raw
        except Exception:
            return None

    return None


def delete_user_avatar(conn: Any, user_id: int) -> None:
    """Remove user avatar from local cache, AWS S3 (if configured), and database."""
    cache_path = AVATARS_DIR / f"user_{user_id}.jpg"
    if cache_path.is_file():
        try:
            cache_path.unlink()
        except OSError:
            pass

    if is_s3_configured():
        s3_delete(_avatar_s3_key(user_id))

    conn.execute("UPDATE users SET avatar_url = '', avatar_data = '' WHERE id = ?", (user_id,))
