"""Server-side configuration and cinema metadata catalogs for CineWrapped.

Configure TMDB_API_KEY once in .env (or your host environment variables).
End-users never need to enter an API key in the browser.
"""

from __future__ import annotations

import os
import secrets
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
FRONTEND_DIR = BASE_DIR / "frontend"
REAL_POSTERS_DIR = DATA_DIR / "real_posters"
IS_VERCEL: bool = bool(os.environ.get("VERCEL", "").strip())


def _load_dotenv(env_path: Path) -> None:
    """Load KEY=VALUE lines from .env if present (without overriding real env vars)."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")


def _get_or_create_jwt_secret() -> str:
    env_secret = os.environ.get("JWT_SECRET", "").strip()
    if env_secret and env_secret != "change-this-to-a-long-random-secret-string":
        return env_secret
    candidate_paths = (
        [Path("/tmp/.cinewrapped_jwt_secret")]
        if IS_VERCEL
        else [DATA_DIR / ".jwt_secret", Path("/tmp/.cinewrapped_jwt_secret")]
    )
    for secret_file in candidate_paths:
        try:
            secret_file.parent.mkdir(parents=True, exist_ok=True)
            if secret_file.is_file():
                saved = secret_file.read_text(encoding="utf-8").strip()
                if saved:
                    return saved
            generated = secrets.token_urlsafe(48)
            secret_file.write_text(generated, encoding="utf-8")
            try:
                os.chmod(secret_file, 0o600)
            except OSError:
                pass
            return generated
        except OSError:
            continue
    return secrets.token_urlsafe(48)


JWT_SECRET: str = _get_or_create_jwt_secret()
JWT_TTL_SECONDS: int = 60 * 60 * 24 * 14  # 14 days (Bearer / explicit tokens)
SESSION_IDLE_TIMEOUT_SECONDS: int = int(
    os.environ.get("SESSION_IDLE_TIMEOUT_SECONDS", str(30 * 60))
)  # 30 min sliding idle timeout
AUTH_COOKIE_NAME: str = "cinewrapped_session"
COOKIE_SECURE: bool = os.environ.get("COOKIE_SECURE", "1" if IS_VERCEL else "0").strip().lower() in (
    "1",
    "true",
    "yes",
)

_BUNDLED_DB = DATA_DIR / ("cineledger.db" if (DATA_DIR / "cineledger.db").is_file() else "cinewrapped.db")
BUNDLED_SEED_DB_PATH: Path = _BUNDLED_DB

if os.environ.get("DB_PATH", "").strip():
    DB_PATH: Path = Path(os.environ["DB_PATH"].strip())
    if not DB_PATH.is_absolute():
        DB_PATH = (BASE_DIR / DB_PATH).resolve()
elif IS_VERCEL:
    # Vercel's deployment bundle is read-only; copy the bundled seed DB into /tmp once per cold start
    # when running without DATABASE_URL / POSTGRES_URL. Configure Neon Postgres (AWS) or AWS RDS via
    # DATABASE_URL for permanent cloud persistence.
    DB_PATH = Path("/tmp/cinewrapped.db")
    if not DB_PATH.is_file() and _BUNDLED_DB.is_file():
        try:
            shutil.copy2(_BUNDLED_DB, DB_PATH)
        except OSError:
            pass
else:
    DB_PATH = _BUNDLED_DB

AVATARS_DIR: Path = Path(
    os.environ.get("AVATARS_DIR", "/tmp/cinewrapped_avatars" if IS_VERCEL else str(DATA_DIR / "avatars"))
)


def get_database_url() -> str:
    """Return normalized PostgreSQL URL if configured via DATABASE_URL / POSTGRES_URL / NEON_DATABASE_URL."""
    for env_key in ("DATABASE_URL", "POSTGRES_URL", "NEON_DATABASE_URL", "POSTGRES_PRISMA_URL"):
        raw = os.environ.get(env_key, "").strip()
        if not raw:
            continue
        if raw.startswith("postgres://"):
            return "postgresql://" + raw[len("postgres://") :]
        if raw.startswith("postgresql://"):
            return raw
    return ""


def is_postgres_configured() -> bool:
    """Return True when a PostgreSQL cloud database URL is configured."""
    return bool(get_database_url())


def get_s3_config() -> dict[str, str]:
    """Return optional AWS S3 (or S3-compatible R2/MinIO) storage settings from environment."""
    bucket = (os.environ.get("S3_BUCKET", "") or os.environ.get("AWS_S3_BUCKET", "")).strip()
    region = (os.environ.get("AWS_REGION", "") or os.environ.get("AWS_DEFAULT_REGION", "") or "ap-south-1").strip()
    access_key = os.environ.get("AWS_ACCESS_KEY_ID", "").strip()
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip()
    session_token = os.environ.get("AWS_SESSION_TOKEN", "").strip()
    endpoint_url = os.environ.get("S3_ENDPOINT_URL", "").strip().rstrip("/")
    raw_prefix = os.environ.get("S3_PREFIX", "cinewrapped").strip().strip("/")
    prefix = f"{raw_prefix}/" if raw_prefix else ""
    return {
        "bucket": bucket,
        "region": region,
        "access_key": access_key,
        "secret_key": secret_key,
        "session_token": session_token,
        "endpoint_url": endpoint_url,
        "prefix": prefix,
    }


def get_google_oauth_config() -> dict[str, str]:
    """Return optional one-time Google OAuth 2.0 credentials for 1-click Gmail ticket auto-sync."""
    return {
        "client_id": os.environ.get("GOOGLE_CLIENT_ID", "").strip(),
        "client_secret": os.environ.get("GOOGLE_CLIENT_SECRET", "").strip(),
        "redirect_uri": os.environ.get("GOOGLE_OAUTH_REDIRECT_URI", "").strip(),
    }


def is_gmail_oauth_configured() -> bool:
    """Return True when server-side Google OAuth credentials are set for 1-click Gmail sync."""
    cfg = get_google_oauth_config()
    return bool(cfg["client_id"] and cfg["client_secret"])


def get_tmdb_api_key() -> str:
    """Return one-time server-configured TMDB v3 API key from environment / .env."""
    return os.environ.get("TMDB_API_KEY", "").strip()


SUPPORTED_CURRENCIES: dict[str, dict[str, str]] = {
    "INR": {"code": "INR", "symbol": "₹", "name": "Indian Rupee"},
    "USD": {"code": "USD", "symbol": "$", "name": "US Dollar"},
    "EUR": {"code": "EUR", "symbol": "€", "name": "Euro"},
    "GBP": {"code": "GBP", "symbol": "£", "name": "British Pound"},
    "JPY": {"code": "JPY", "symbol": "¥", "name": "Japanese Yen"},
    "KRW": {"code": "KRW", "symbol": "₩", "name": "South Korean Won"},
}

LANGUAGE_CATALOG: dict[str, str] = {
    "te": "Telugu",
    "hi": "Hindi",
    "ta": "Tamil",
    "ml": "Malayalam",
    "kn": "Kannada",
    "mr": "Marathi",
    "bn": "Bengali",
    "pa": "Punjabi",
    "gu": "Gujarati",
    "or": "Odia",
    "en": "English",
    "ko": "Korean",
    "ja": "Japanese",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "de": "German",
    "zh": "Mandarin",
    "fa": "Persian",
}

INDUSTRY_CATALOG: list[dict[str, str]] = [
    {"id": "indian", "label": "All Indian Cinema"},
    {"id": "Tollywood", "label": "Telugu"},
    {"id": "Bollywood", "label": "Hindi"},
    {"id": "Kollywood", "label": "Tamil"},
    {"id": "Mollywood", "label": "Malayalam"},
    {"id": "Sandalwood", "label": "Kannada"},
    {"id": "Regional Indian", "label": "Marathi · Bengali · Punjabi"},
    {"id": "World", "label": "Hollywood & World"},
]

COUNTRY_CATALOG: dict[str, str] = {
    "IN": "India",
    "US": "United States",
    "KR": "South Korea",
    "JP": "Japan",
    "GB": "United Kingdom",
    "FR": "France",
    "ES": "Spain",
    "IT": "Italy",
    "DE": "Germany",
    "CA": "Canada",
    "AU": "Australia",
    "HK": "Hong Kong",
    "IR": "Iran",
}

POPULAR_THEATRES: list[str] = [
    "AMB Cinemas — Hyderabad",
    "Prasads Multiplex PCX — Hyderabad",
    "AAA Cinemas — Hyderabad",
    "PVR IMAX Phoenix Palladium — Mumbai",
    "PVR ICON Versova — Mumbai",
    "Sathyam Cinemas (SPI) — Chennai",
    "PVR VR Mall — Chennai",
    "PVR IMAX Forum Mall — Bengaluru",
    "INOX Mantri Square — Bengaluru",
    "Cinepolis Lulu Mall — Kochi",
    "PVR Director's Cut Ambience — Delhi NCR",
    "INOX South City — Kolkata",
    "PVR Pavillion — Pune",
    "AMC Lincoln Square IMAX — New York",
    "BFI IMAX — London",
    "Home / Streaming (OTT)",
]
