"""BookMyShow & District (by Zomato) Ticket Booking Auto-Sync Engine for CineWrapped.

Because neither BookMyShow nor District exposes a public consumer OAuth API, CineWrapped
provides the legitimate, production-ready integration architecture used by modern trackers:

1. Per-user portal connections (BookMyShow, District, or both) persisted in SQLite.
2. Dedicated confirmation parser for BookMyShow & District booking emails, SMS, WhatsApp
   receipts, and `.eml` files — extracting Movie Title, Theatre/Venue, Show Date & Time,
   Seat numbers, Booking ID (for strict deduplication), and Total Price Paid (INR).
3. Per-user authenticated Auto-Sync Webhook (`POST /api/integrations/tickets/webhook/{token}`)
   plus a ready-to-paste 1-click Gmail Apps Script / mobile automation trigger so every
   future BookMyShow or District confirmation email auto-logs directly into the user's
   CineWrapped Diary & Spend ledger without manual entry.
"""

from __future__ import annotations

import email
import html as html_lib
import re
import secrets
from datetime import date, datetime
from email.policy import default as email_default_policy
from html.parser import HTMLParser
from typing import Any

from .database import db_session

VALID_PORTALS = ("bookmyshow", "district", "cinepolis")

PORTAL_META: dict[str, dict[str, str]] = {
    "bookmyshow": {
        "id": "bookmyshow",
        "name": "BookMyShow",
        "short_name": "BMS",
        "tagline": "Auto-sync Indian cinema tickets, IMAX venues & ₹ spend from BMS receipts.",
        "sender_domains": "bookmyshow.com",
    },
    "district": {
        "id": "district",
        "name": "District by Zomato",
        "short_name": "District",
        "tagline": "Auto-sync movie bookings, multiplex screens & ₹ total paid from District receipts.",
        "sender_domains": "district.in, zomato.com",
    },
    "cinepolis": {
        "id": "cinepolis",
        "name": "Cinépolis India",
        "short_name": "Cinépolis",
        "tagline": "Auto-sync Cinépolis / Cinépolis India direct e-tickets, Audi screens & ₹ spend.",
        "sender_domains": "cinepolis.com, cinepolisindia.com",
    },
}

SAMPLE_BOOKING_RECEIPTS: dict[str, dict[str, str]] = {
    "bookmyshow": {
        "portal": "bookmyshow",
        "subject": "Your BookMyShow Tickets are Confirmed! — Ramayana",
        "sender": "tickets@bookmyshow.com",
        "text": (
            "BookMyShow Booking Confirmed!\n"
            "Booking ID: BMSW849201\n"
            "Movie: Ramayana (Hindi) (UA 13+) - IMAX 2D\n"
            "Venue: AMB Cinemas: Gachibowli, Hyderabad (Screen 1 - Laser)\n"
            "Date: 07 Dec 2026\n"
            "Show Time: 07:30 PM\n"
            "Seats: RECLINER - J12, J13 (2 Tickets)\n"
            "Total Amount Paid: Rs. 1,180.40\n"
        ),
    },
    "district": {
        "portal": "district",
        "subject": "Booking Confirmed on District by Zomato — Kalki 2898 AD",
        "sender": "orders@district.in",
        "text": (
            "District by Zomato — Movie Ticket Confirmed\n"
            "Order ID: DIST-9045218\n"
            "Film: Kalki 2898 AD (Telugu) (IMAX 3D)\n"
            "Cinema: PVR ICON: Phoenix Palladium, Mumbai\n"
            "Show Date: 05 Dec 2026 | 06:45 PM\n"
            "Seats: PRIME - F8, F9 (2 Tickets)\n"
            "Amount Paid: ₹960.00\n"
        ),
    },
    "cinepolis": {
        "portal": "cinepolis",
        "subject": "Cinépolis India Booking Confirmation — Pushpa 2: The Rule",
        "sender": "noreply@cinepolisindia.com",
        "text": (
            "Cinépolis E-Ticket Confirmed\n"
            "Confirmation Number: CIN9948210\n"
            "Movie: Pushpa 2: The Rule (Telugu) (UA 16+) - Dolby Atmos\n"
            "Cinema: Cinépolis Lulu Mall, Kochi (Audi 2)\n"
            "Show Date: 08 Dec 2026\n"
            "Show Time: 08:15 PM\n"
            "Seats: EXECUTIVE - G6, G7 (2 Tickets)\n"
            "Grand Total: ₹680.00\n"
        ),
    },
}

# Strict allowlisted ticketing platform sender domains for automated Gmail scanning
_ALLOWED_TICKETING_DOMAINS: tuple[tuple[str, str], ...] = (
    ("bookmyshow.com", "bookmyshow"),
    ("district.in", "district"),
    ("cinepolisindia.com", "cinepolis"),
    ("cinepolis.com", "cinepolis"),
    ("zomato.com", "district"),  # Only accepted when District / movie cinema cues are also present
)

_PROMO_OR_NON_BOOKING_SUBJECT_RE = re.compile(
    r"\b(?:offer|offers|discount|cashback|promo|flat\s+\d+|%\s*off|coming\s+soon|book\s+now|"
    r"now\s+showing|tickets?\s+(?:are\s+)?live|advance\s+booking|trailer|teaser|rate\s+your|"
    r"review\s+your|how\s+was|cancelled|canceled|cancellation|refund|otp|one[\s\-]time\s+password|"
    r"verify\s+your|verification\s+code|login\s+alert|newsletter|exclusive\s+deal|win\s+free|"
    r"contest|gift\s+card|voucher|food\s+order|order\s+delivered|table\s+booking|dining)\b",
    re.IGNORECASE,
)

_PROMO_OR_NON_BOOKING_BODY_RE = re.compile(
    r"\b(?:booking\s+(?:has\s+been\s+)?cancell?ed|ticket\s+cancell?ed|refund\s+(?:has\s+been\s+)?(?:initiated|processed)|"
    r"one[\s\-]time\s+password|your\s+otp\s+is|table\s+reservation|restaurant\s+booking|your\s+food\s+order|"
    r"delivery\s+partner|order\s+from\s+restaurant)\b",
    re.IGNORECASE,
)

_NON_MOVIE_EVENT_RE = re.compile(
    r"\b(?:stand[\s\-]?up\s+comedy|live\s+concert|music\s+festival|cricket\s+match|ipl\s+20\d{2}|"
    r"football\s+match|stadium\s+gate|dining\s+reservation|table\s+for\s+\d+|amusement\s+park|water\s+park)\b",
    re.IGNORECASE,
)

_CINEMA_CUE_RE = re.compile(
    r"\b(?:movie|film|cinema|cinemas|multiplex|theatre|theater|screen\s*\d|audi\s*\d|imax|4dx|dolby|"
    r"pvr|inox|cinepolis|cinépolis|amb\s+cinemas|prasads|sathyam|miraj|movietime|carnival|recliner|2d|3d)\b",
    re.IGNORECASE,
)

_BOOKING_CONFIRMATION_RE = re.compile(
    r"\b(?:booking\s+confirmed|tickets?\s+(?:are\s+)?confirmed|booking\s+is\s+confirmed|"
    r"booking\s+confirmation|ticket\s+confirmation|booking\s+successful|order\s+confirmed|"
    r"your\s+(?:e[\-\s]?ticket|m[\-\s]?ticket|movie\s+tickets?)|here\s+are\s+your\s+tickets|"
    r"booking\s*id|order\s*id|confirmation\s*(?:id|no\.?|number|code)|booking\s*ref(?:erence)?|"
    r"transaction\s*id)\b",
    re.IGNORECASE,
)


def _extract_sender_domain(sender: str) -> str:
    m = re.search(r"([A-Za-z0-9._%+\-]+)@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})", sender or "")
    return m.group(2).lower() if m else ""


def is_verified_ticketing_email(sender: str, subject: str, raw_text: str) -> tuple[bool, str]:
    """Strictly verify an automated Gmail message is a real movie booking confirmation from BMS/District/Cinépolis."""
    domain = _extract_sender_domain(sender)
    matched_portal = ""
    for allowed_dom, portal_id in _ALLOWED_TICKETING_DOMAINS:
        if domain == allowed_dom or domain.endswith(f".{allowed_dom}"):
            matched_portal = portal_id
            break
    if not matched_portal:
        return False, f"Sender domain '{domain or 'unknown'}' is not BookMyShow, District, or Cinépolis."

    subj = (subject or "").strip()
    body = raw_text or ""
    if "<html" in body.lower() or "<table" in body.lower() or "<div" in body.lower():
        body = html_to_plain_text(body)
    combined = f"{subj}\n{body}"

    # Zomato sends millions of food delivery emails — accept zomato.com ONLY for District movie bookings!
    if domain == "zomato.com" or domain.endswith(".zomato.com"):
        if "district" not in combined.lower() or not _CINEMA_CUE_RE.search(combined):
            return False, "Skipping non-District Zomato email (food/dining)."

    if _PROMO_OR_NON_BOOKING_SUBJECT_RE.search(subj):
        return False, "Skipping promotional, offer, OTP, or cancelled email."

    if _PROMO_OR_NON_BOOKING_BODY_RE.search(body[:2500]):
        return False, "Skipping cancelled, refund, OTP, or food-delivery email."

    if _NON_MOVIE_EVENT_RE.search(combined) and not _CINEMA_CUE_RE.search(combined):
        return False, "Skipping non-movie live event or dining booking."

    if not _BOOKING_CONFIRMATION_RE.search(combined):
        return False, "Email does not contain a confirmed ticket booking cue."

    # Require at least one concrete screening/payment detail (prevents newsletters/ads slipping through)
    has_screen_or_seat = bool(
        re.search(
            r"\b(?:seat|seats|row|audi\s*\d|screen\s*\d|recliner|balcony|executive|prime|gold\s+class|"
            r"show\s*time|showtime|\d{1,2}:\d{2}\s*(?:am|pm))\b",
            combined,
            re.IGNORECASE,
        )
    )
    has_payment_or_id = bool(
        re.search(
            r"(?:booking\s*id|order\s*id|confirmation\s*(?:id|no\.?|number|code)|booking\s*ref|"
            r"total\s*(?:amount\s*)?paid|amount\s*paid|grand\s*total|convenience\s*fee|ticket\s*price)",
            combined,
            re.IGNORECASE,
        )
    )
    if not (has_screen_or_seat or has_payment_or_id):
        return False, "Email lacks concrete booking ID, seat, showtime, or payment confirmation details."

    return True, matched_portal


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip = True
        elif t in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4"):
            self._parts.append("\n")
        elif t in ("td", "th"):
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip = False
        elif t in ("p", "div", "tr", "li"):
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip and data:
            self._parts.append(data)

    def get_text(self) -> str:
        joined = html_lib.unescape("".join(self._parts))
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in joined.splitlines()]
        return "\n".join(ln for ln in lines if ln)


def html_to_plain_text(html_content: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(html_content)
    return parser.get_text()


def extract_eml_payload(raw_bytes: bytes) -> dict[str, str]:
    """Parse an uploaded `.eml` or plain `.txt` confirmation file into subject, sender, and body text."""
    try:
        msg = email.message_from_bytes(raw_bytes, policy=email_default_policy)
    except Exception:
        msg = None

    if msg is not None and (msg.get("Subject") or msg.get("From") or msg.is_multipart()):
        subject = str(msg.get("Subject") or "")
        sender = str(msg.get("From") or "")
        plain_parts: list[str] = []
        html_parts: list[str] = []
        if msg.is_multipart():
            for part in msg.walk():
                ctype = (part.get_content_type() or "").lower()
                if ctype == "text/plain":
                    try:
                        plain_parts.append(part.get_content())
                    except Exception:
                        pass
                elif ctype == "text/html":
                    try:
                        html_parts.append(part.get_content())
                    except Exception:
                        pass
        else:
            ctype = (msg.get_content_type() or "").lower()
            try:
                body = msg.get_content()
                if ctype == "text/html":
                    html_parts.append(body)
                else:
                    plain_parts.append(body)
            except Exception:
                pass

        body_text = "\n".join(plain_parts).strip()
        if not body_text and html_parts:
            body_text = html_to_plain_text("\n".join(html_parts))
        if body_text:
            return {"subject": subject, "sender": sender, "text": body_text}

    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = raw_bytes.decode("latin-1", errors="ignore")
    if "<html" in decoded.lower() or "<table" in decoded.lower():
        decoded = html_to_plain_text(decoded)
    return {"subject": "", "sender": "", "text": decoded.strip()}


def detect_portal(raw_text: str, subject: str = "", sender: str = "", portal_hint: str = "auto") -> str:
    hint = (portal_hint or "auto").strip().lower()
    if hint in VALID_PORTALS:
        return hint
    domain = _extract_sender_domain(sender)
    for allowed_dom, portal_id in _ALLOWED_TICKETING_DOMAINS:
        if domain == allowed_dom or domain.endswith(f".{allowed_dom}"):
            return portal_id
    blob = f"{sender}\n{subject}\n{raw_text}".lower()
    if any(k in blob for k in ("cinepolisindia", "cinepolis.com", "cinépolis e-ticket", "cinepolis booking")):
        return "cinepolis"
    if any(k in blob for k in ("district.in", "district by zomato", "zomato district", "dist-", "on district")):
        return "district"
    if any(k in blob for k in ("bookmyshow", "bms", "in.bookmyshow")):
        return "bookmyshow"
    if "cinepolis" in blob or "cinépolis" in blob:
        return "cinepolis"
    return "bookmyshow"


def _clean_movie_title(raw_title: str) -> str:
    t = re.sub(r"\s+", " ", raw_title).strip(" -|–—:\t\r\n")
    # Remove trailing format/certificate/language tags common in BMS, District & Cinépolis receipts
    t = re.sub(
        r"\s*[-–|]\s*(?:IMAX\s*(?:2D|3D)?|4DX|ICE|DOLBY\s*ATMOS|SCREENX|2D|3D|HINDI|TELUGU|TAMIL|MALAYALAM|KANNADA|ENGLISH)\b.*$",
        "",
        t,
        flags=re.IGNORECASE,
    )
    for _ in range(4):
        updated = re.sub(
            r"\s*\(\s*(?:U/A|UA|U|A|S|PG-13|R|Hindi|Telugu|Tamil|Malayalam|Kannada|English|Marathi|Bengali|Punjabi|2D|3D|IMAX(?:\s*2D|\s*3D)?|4DX|Dolby(?:\s*Atmos)?|with\s+Subtitles)[^)]*\)\s*$",
            "",
            t,
            flags=re.IGNORECASE,
        ).strip(" -|–—:")
        if updated == t:
            break
        t = updated
    return t.strip()


def _parse_date_to_iso(text: str) -> str:
    s = text.strip()
    if not s:
        return ""
    m_iso = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", s)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).isoformat()
        except ValueError:
            pass

    month_map = {
        "jan": 1, "january": 1,
        "feb": 2, "february": 2,
        "mar": 3, "march": 3,
        "apr": 4, "april": 4,
        "may": 5,
        "jun": 6, "june": 6,
        "jul": 7, "july": 7,
        "aug": 8, "august": 8,
        "sep": 9, "sept": 9, "september": 9,
        "oct": 10, "october": 10,
        "nov": 11, "november": 11,
        "dec": 12, "december": 12,
    }
    m_dmy = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?[\s,\-]+([A-Za-z]{3,9})[\s,\-]+(20\d{2})\b",
        s,
    )
    if m_dmy:
        mon = month_map.get(m_dmy.group(2).lower())
        if mon:
            try:
                return date(int(m_dmy.group(3)), mon, int(m_dmy.group(1))).isoformat()
            except ValueError:
                pass

    m_mdy = re.search(
        r"\b([A-Za-z]{3,9})[\s]+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b",
        s,
    )
    if m_mdy:
        mon = month_map.get(m_mdy.group(1).lower())
        if mon:
            try:
                return date(int(m_mdy.group(3)), mon, int(m_mdy.group(2))).isoformat()
            except ValueError:
                pass

    m_slash = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", s)
    if m_slash:
        d1, d2, yr = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        # Indian tickets use DD/MM/YYYY
        try:
            return date(yr, d2, d1).isoformat()
        except ValueError:
            try:
                return date(yr, d1, d2).isoformat()
            except ValueError:
                pass

    # Fallback: DD Mon without year -> assume current year
    m_dm = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s]+([A-Za-z]{3,9})\b", s)
    if m_dm:
        mon = month_map.get(m_dm.group(2).lower())
        if mon:
            try:
                return date(date.today().year, mon, int(m_dm.group(1))).isoformat()
            except ValueError:
                pass
    return ""


def parse_ticket_confirmation(
    raw_text: str,
    portal_hint: str = "auto",
    subject: str = "",
    sender: str = "",
    *,
    strict_email_mode: bool = False,
) -> dict[str, Any]:
    """Extract movie title, theatre/venue, date, time, seats, booking ID & price from a BMS, District, or Cinépolis receipt."""
    body = raw_text or ""
    if "<html" in body.lower() or "<table" in body.lower() or "<div" in body.lower():
        body = html_to_plain_text(body)
    body = html_lib.unescape(body).replace("\r\n", "\n").strip()
    if len(body) < 8 and not subject.strip():
        raise ValueError("Please paste a BookMyShow, District, or Cinépolis ticket confirmation message or upload a .eml file.")

    if strict_email_mode:
        ok, reason = is_verified_ticketing_email(sender, subject, body)
        if not ok:
            raise ValueError(reason)

    portal = detect_portal(body, subject=subject, sender=sender, portal_hint=portal_hint)
    combined = f"{subject}\n{body}"
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]

    # 1. Booking / Order / Confirmation ID (supports same-line AND next-line HTML table cells)
    booking_id = ""
    m_bid = re.search(
        r"(?:Booking\s*ID|Order\s*ID|Ticket\s*ID|Confirmation\s*(?:ID|No\.?|Number|Code|#)|Ref(?:erence)?\s*(?:ID|No\.?)|Transaction\s*ID)\s*[:#\-]?\s*\n?\s*([A-Z0-9][A-Z0-9\-]{4,28})",
        combined,
        flags=re.IGNORECASE,
    )
    if m_bid:
        cand = m_bid.group(1).strip().upper()
        if any(ch.isdigit() for ch in cand) and cand not in ("CONFIRMED", "BOOKING", "TICKETS", "SCREEN", "AMOUNT"):
            booking_id = cand

    # 2. Movie Title
    movie_title = ""
    m_title = re.search(
        r"^(?:Movie|Film|Show|Title)\s*[:\-]\s*(.+)$",
        body,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if m_title:
        movie_title = _clean_movie_title(m_title.group(1))

    if not movie_title:
        # Stacked HTML cell: "Movie" / "Film" on one line, title on next line
        for idx, ln in enumerate(lines[:-1]):
            if re.fullmatch(r"(?:Movie|Film|Movie\s*Name|Film\s*Name)\s*:?", ln, flags=re.IGNORECASE):
                cand = _clean_movie_title(lines[idx + 1])
                if 2 <= len(cand) <= 90:
                    movie_title = cand
                    break

    if not movie_title:
        # Real BMS / District / Cinépolis HTML card pattern: Title on line i, followed by "(UA 13+)" or "Telugu, 2D" on line i+1
        for idx in range(len(lines) - 1):
            nxt = lines[idx + 1]
            if re.search(
                r"^(?:\(?(?:U/A|UA|U|A)\s*\d*\+?\)?\s*[\|•,\-]?\s*)?(?:Hindi|Telugu|Tamil|Malayalam|Kannada|English|Marathi|Bengali|Punjabi)\b.*(?:2D|3D|IMAX|4DX|Dolby|Laser|ICE|ScreenX)?",
                nxt,
                flags=re.IGNORECASE,
            ):
                cand = _clean_movie_title(lines[idx])
                if 2 <= len(cand) <= 85 and not re.search(
                    r"^(?:booking|order|ticket|your|dear|hi|hello|thank|confirmed|venue|cinema|theatre|date|time|seats|total|amount|rs\.?|₹)",
                    cand,
                    flags=re.IGNORECASE,
                ):
                    movie_title = cand
                    break

    if not movie_title:
        # SMS / subject pattern: "Your tickets for Kalki 2898 AD at PVR IMAX..." or "Confirmed for Ramayana at AMB Cinemas"
        m_sms = re.search(
            r"(?:tickets?\s+for|booked\s+for|booking\s+confirmed\s+for|confirmed\s+for)\s+(.+?)(?:\s+(?:at|on|in|@)\s+|\s*[\n!|—]|$)",
            combined,
            flags=re.IGNORECASE,
        )
        if m_sms:
            cand = _clean_movie_title(m_sms.group(1))
            if 2 <= len(cand) <= 85 and not re.search(r"\b(?:your|movie|show|now|bookmyshow|district|cinepolis)\b", cand, re.I):
                movie_title = cand

    if not movie_title and subject:
        # Only extract from subject if subject explicitly confirms tickets/booking
        if (not strict_email_mode) or re.search(r"\b(?:confirm|ticket|booking|e-ticket|m-ticket)\b", subject, re.I):
            m_subj = re.search(r"[—\-:|]\s*([^—\-:|]{2,80})$", subject.strip())
            if m_subj and not re.search(r"bookmyshow|district|zomato|cinepolis|cinépolis|confirmed|ticket|booking", m_subj.group(1), re.I):
                movie_title = _clean_movie_title(m_subj.group(1))

    if not movie_title or len(movie_title) < 2:
        raise ValueError(
            "Could not detect a movie title in this confirmation. Include a line like 'Movie: <Title>' or paste the full BMS/District/Cinépolis receipt."
        )

    # 3. Theatre / Venue
    theatre = ""
    m_venue = re.search(
        r"^(?:Venue|Cinema|Theatre|Theater|Multiplex|Location|Auditorium)\s*[:\-]\s*(.+)$",
        body,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if m_venue:
        theatre = re.sub(r"\s+", " ", m_venue.group(1)).strip(" -|")

    if not theatre:
        m_at = re.search(
            r"\b(?:at\s+)?((?:PVR|INOX|AMB\s+Cinemas|Cin[eé]polis|Sathyam|AGS|SPI|Prasads|Miraj|Asian|AAA\s+Cinemas|Lulu|Carnival|Mukta|Movietime|Mayajaal|Urvashi)[^.\n|]{2,90})",
            body,
            flags=re.IGNORECASE,
        )
        if m_at:
            theatre = re.split(r"\s+on\s+\d{1,2}[\s/\-]", m_at.group(1), maxsplit=1)[0].strip(" ,-|")

    # 4. Show Date
    show_date = ""
    m_date_line = re.search(
        r"^(?:Show\s*Date|Date|Date\s*&\s*Time|Showtime)\s*[:\-]\s*(.+)$",
        body,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if m_date_line:
        show_date = _parse_date_to_iso(m_date_line.group(1))
    if not show_date:
        show_date = _parse_date_to_iso(body)
    if not show_date:
        show_date = date.today().isoformat()

    # 5. Show Time
    show_time = ""
    m_time = re.search(r"\b(\d{1,2}:\d{2}\s*(?:AM|PM))\b", body, flags=re.IGNORECASE)
    if m_time:
        show_time = re.sub(r"\s+", " ", m_time.group(1).upper())

    # 6. Seats & Ticket Count
    seats = ""
    m_seats = re.search(
        r"^(?:Seats?|Seat\s*No\.?s?|Tickets?)\s*[:\-]\s*(.+)$",
        body,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if m_seats:
        seats = re.sub(r"\s+", " ", m_seats.group(1)).strip()

    ticket_count = 1
    m_cnt = re.search(r"\b(\d{1,2})\s*(?:Tickets?|Seats?)\b", body, flags=re.IGNORECASE)
    if m_cnt:
        ticket_count = max(1, min(20, int(m_cnt.group(1))))
    elif seats:
        seat_tokens = re.findall(r"\b[A-Z]{1,2}\d{1,2}\b", seats)
        if seat_tokens:
            ticket_count = max(1, min(20, len(seat_tokens)))

    # 7. Total Amount Paid (Price — supports same-line AND stacked label/value lines)
    money_spent = 0.0
    price_patterns = [
        r"(?:Total\s*Amount\s*Paid|Grand\s*Total|Amount\s*Paid|Total\s*Paid|Total\s*Payable|Paid\s*Amount|Total\s*Amount)\s*[:\-]?\s*\n?\s*(?:Rs\.?|₹|INR)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
        r"(?:Rs\.?|₹|INR)\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
    ]
    for pat in price_patterns:
        matches = re.findall(pat, body, flags=re.IGNORECASE)
        if matches:
            vals = []
            for m in matches:
                try:
                    v = float(m.replace(",", ""))
                    if 20.0 <= v <= 100000.0:
                        vals.append(v)
                except ValueError:
                    pass
            if vals:
                money_spent = round(vals[-1], 2)
                break

    if strict_email_mode:
        # Final sanity gate: real cinema tickets always carry at least one concrete booking detail
        if not any([booking_id, theatre, seats, show_time, money_spent > 0]):
            raise ValueError("Skipping email: no concrete booking ID, theatre, seat, showtime, or paid amount found.")

    return {
        "portal": portal,
        "portal_name": PORTAL_META[portal]["name"],
        "booking_id": booking_id,
        "movie_title": movie_title,
        "theatre_location": theatre[:160],
        "show_date": show_date,
        "show_time": show_time,
        "seats": seats[:120],
        "ticket_count": ticket_count,
        "money_spent": money_spent,
        "currency": "INR",
    }


def _ensure_user_portal_rows(conn: Any, user_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM ticket_portal_connections WHERE user_id = ?",
        (user_id,),
    ).fetchall()
    existing = {r["portal"]: dict(r) for r in rows}
    for portal in VALID_PORTALS:
        if portal not in existing:
            token = f"cw_{portal[:3]}_{secrets.token_urlsafe(18)}"
            conn.execute(
                """
                INSERT INTO ticket_portal_connections (user_id, portal, connected, sync_token)
                VALUES (?, ?, 0, ?)
                """,
                (user_id, portal, token),
            )
    refreshed = conn.execute(
        "SELECT * FROM ticket_portal_connections WHERE user_id = ? ORDER BY portal ASC",
        (user_id,),
    ).fetchall()
    return [dict(r) for r in refreshed]


def get_user_portal_state(user_id: int, base_url: str = "") -> dict[str, Any]:
    with db_session() as conn:
        rows = _ensure_user_portal_rows(conn, user_id)
        events = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM ticket_sync_events
                WHERE user_id = ? AND source_channel != 'dismissed'
                ORDER BY created_at DESC, id DESC
                LIMIT 20
                """,
                (user_id,),
            ).fetchall()
        ]

    base = base_url.rstrip("/")
    portals: dict[str, Any] = {}
    for row in rows:
        p = row["portal"]
        meta = PORTAL_META[p]
        webhook_path = f"/api/integrations/tickets/webhook/{row['sync_token']}"
        portals[p] = {
            **meta,
            "connected": bool(row["connected"]),
            "account_email": row["account_email"] or "",
            "default_city": row["default_city"] or "",
            "auto_mark_watched": bool(row["auto_mark_watched"]),
            "auto_remove_watchlist": bool(row["auto_remove_watchlist"]),
            "sync_token": row["sync_token"],
            "webhook_path": webhook_path,
            "webhook_url": f"{base}{webhook_path}" if base else webhook_path,
            "last_synced_at": row["last_synced_at"] or "",
        }

    bms_url = portals["bookmyshow"]["webhook_url"]
    dist_url = portals["district"]["webhook_url"]
    cinepolis_url = portals["cinepolis"]["webhook_url"]
    gmail_script = generate_gmail_apps_script(bms_url, dist_url, cinepolis_url)

    connected_list = [p for p, info in portals.items() if info["connected"]]
    from .gmail_oauth import get_gmail_connection_status

    gmail_oauth = get_gmail_connection_status(user_id, base_url=base)
    return {
        "portals": portals,
        "connected_portals": connected_list,
        "gmail_oauth": gmail_oauth,
        "events": events,
        "gmail_apps_script": gmail_script,
    }


def update_user_portal_connection(
    user_id: int,
    portal: str,
    connected: bool,
    account_email: str = "",
    default_city: str = "",
    auto_mark_watched: bool = True,
    auto_remove_watchlist: bool = True,
) -> dict[str, Any]:
    p = portal.strip().lower()
    if p not in VALID_PORTALS:
        raise ValueError("Portal must be 'bookmyshow' or 'district'.")
    with db_session() as conn:
        _ensure_user_portal_rows(conn, user_id)
        conn.execute(
            """
            UPDATE ticket_portal_connections
            SET connected = ?,
                account_email = ?,
                default_city = ?,
                auto_mark_watched = ?,
                auto_remove_watchlist = ?,
                connected_at = CASE WHEN ? = 1 THEN CURRENT_TIMESTAMP ELSE connected_at END
            WHERE user_id = ? AND portal = ?
            """,
            (
                1 if connected else 0,
                account_email.strip()[:120],
                default_city.strip()[:80],
                1 if auto_mark_watched else 0,
                1 if auto_remove_watchlist else 0,
                1 if connected else 0,
                user_id,
                p,
            ),
        )
    return get_user_portal_state(user_id)


def rotate_portal_sync_token(user_id: int, portal: str) -> str:
    p = portal.strip().lower()
    if p not in VALID_PORTALS:
        raise ValueError("Portal must be 'bookmyshow' or 'district'.")
    new_token = f"cw_{p[:3]}_{secrets.token_urlsafe(18)}"
    with db_session() as conn:
        _ensure_user_portal_rows(conn, user_id)
        conn.execute(
            "UPDATE ticket_portal_connections SET sync_token = ? WHERE user_id = ? AND portal = ?",
            (new_token, user_id, p),
        )
    return new_token


def _match_or_create_movie(conn: Any, title: str, show_date: str) -> int:
    clean = title.strip()
    row = conn.execute(
        "SELECT id FROM movies WHERE LOWER(title) = LOWER(?) ORDER BY popularity DESC LIMIT 1",
        (clean,),
    ).fetchone()
    if row:
        return int(row["id"])

    norm_target = re.sub(r"[^a-z0-9]", "", clean.lower())
    candidates = conn.execute(
        "SELECT id, title FROM movies WHERE title LIKE ? ORDER BY popularity DESC LIMIT 25",
        (f"%{clean.split()[0]}%",),
    ).fetchall()
    for c in candidates:
        if re.sub(r"[^a-z0-9]", "", c["title"].lower()) == norm_target:
            return int(c["id"])

    prefix_row = conn.execute(
        "SELECT id FROM movies WHERE LOWER(title) LIKE LOWER(?) ORDER BY popularity DESC LIMIT 1",
        (f"{clean}%",),
    ).fetchone()
    if prefix_row:
        return int(prefix_row["id"])

    # Create a clean movie entry so newly released regional titles are never lost
    yr = int(show_date[:4]) if (len(show_date) >= 4 and show_date[:4].isdigit()) else date.today().year
    cur = conn.execute(
        """
        INSERT INTO movies (
            title, original_title, release_date, release_year, release_status,
            language, language_name, country, country_name, industry, genres, overview, source
        )
        VALUES (?, ?, ?, ?, 'released', 'hi', 'Hindi', 'IN', 'India', 'Bollywood', '["Drama"]', '', 'ticket_sync')
        """,
        (clean, clean, show_date or f"{yr}-01-01", yr),
    )
    return int(cur.lastrowid)


def ingest_ticket_booking(
    user_id: int,
    raw_text: str,
    portal_hint: str = "auto",
    subject: str = "",
    sender: str = "",
    source_channel: str = "receipt_paste",
    require_connected: bool = False,
    strict_email_mode: bool = False,
) -> dict[str, Any]:
    """Parse a BookMyShow/District/Cinépolis booking confirmation and auto-log it into the user's ledger."""
    parsed = parse_ticket_confirmation(
        raw_text=raw_text,
        portal_hint=portal_hint,
        subject=subject,
        sender=sender,
        strict_email_mode=strict_email_mode,
    )
    portal = parsed["portal"]

    with db_session() as conn:
        _ensure_user_portal_rows(conn, user_id)
        conn_row = conn.execute(
            "SELECT * FROM ticket_portal_connections WHERE user_id = ? AND portal = ?",
            (user_id, portal),
        ).fetchone()

        if require_connected and not (conn_row and conn_row["connected"]):
            raise PermissionError(
                f"{PORTAL_META[portal]['name']} auto-sync is currently disconnected for this account."
            )

        # Deduplicate by booking_id if present, else fallback to same portal + title + date + time + amount.
        # If a user previously removed/dismissed a synced ticket, Gmail auto-sync skips it permanently
        # so unwanted movies never reappear; manual paste/EML upload clears the tombstone and re-imports.
        dup = None
        if parsed["booking_id"]:
            dup = conn.execute(
                """
                SELECT * FROM ticket_sync_events
                WHERE user_id = ? AND portal = ? AND booking_id = ?
                LIMIT 1
                """,
                (user_id, portal, parsed["booking_id"]),
            ).fetchone()
        else:
            dup = conn.execute(
                """
                SELECT * FROM ticket_sync_events
                WHERE user_id = ? AND portal = ?
                  AND LOWER(movie_title) = LOWER(?)
                  AND show_date = ? AND show_time = ? AND ABS(money_spent - ?) < 0.01
                LIMIT 1
                """,
                (user_id, portal, parsed["movie_title"], parsed["show_date"], parsed["show_time"], parsed["money_spent"]),
            ).fetchone()

        if dup:
            if dup["source_channel"] == "dismissed" and source_channel != "gmail_oauth":
                conn.execute("DELETE FROM ticket_sync_events WHERE id = ? AND user_id = ?", (dup["id"], user_id))
            else:
                msg = (
                    f"Booking {parsed['booking_id']} from {PORTAL_META[portal]['name']} was already synced."
                    if parsed["booking_id"]
                    else f"Booking for '{parsed['movie_title']}' on {parsed['show_date']} was already synced."
                )
                if dup["source_channel"] == "dismissed":
                    msg = f"Skipped '{parsed['movie_title']}' (previously removed by user)."
                return {
                    "duplicate": True,
                    "dismissed": dup["source_channel"] == "dismissed",
                    "event": dict(dup),
                    "movie_id": dup["movie_id"],
                    "parsed": parsed,
                    "message": msg,
                }

        theatre = parsed["theatre_location"]
        if not theatre and conn_row and conn_row["default_city"]:
            theatre = f"Theatre — {conn_row['default_city']}"

        movie_id = _match_or_create_movie(conn, parsed["movie_title"], parsed["show_date"])
        movie_row = conn.execute("SELECT id, title FROM movies WHERE id = ?", (movie_id,)).fetchone()
        canonical_title = movie_row["title"] if movie_row else parsed["movie_title"]

        auto_watched = bool(conn_row["auto_mark_watched"]) if conn_row else True
        auto_rm_wl = bool(conn_row["auto_remove_watchlist"]) if conn_row else True

        note_bits = [f"Synced via {PORTAL_META[portal]['name']}"]
        if parsed["booking_id"]:
            note_bits.append(f"ID {parsed['booking_id']}")
        if parsed["show_time"]:
            note_bits.append(parsed["show_time"])
        if parsed["seats"]:
            note_bits.append(f"Seats: {parsed['seats']}")
        sync_note = " · ".join(note_bits)

        existing_log = conn.execute(
            "SELECT * FROM user_movie_logs WHERE user_id = ? AND movie_id = ?",
            (user_id, movie_id),
        ).fetchone()

        if existing_log:
            # Preserve existing rating/liked/notes while updating venue, spend, and date
            prev_spent = float(existing_log["money_spent"] or 0.0)
            new_spent = round(prev_spent + parsed["money_spent"], 2) if parsed["money_spent"] > 0 else (prev_spent or None)
            prev_notes = (existing_log["notes"] or "").strip()
            merged_notes = f"{prev_notes}\n{sync_note}".strip() if prev_notes and sync_note not in prev_notes else (prev_notes or sync_note)
            conn.execute(
                """
                UPDATE user_movie_logs
                SET watched = ?,
                    money_spent = ?,
                    currency = ?,
                    theatre_location = CASE WHEN ? != '' THEN ? ELSE theatre_location END,
                    watched_date = CASE WHEN ? != '' THEN ? ELSE watched_date END,
                    notes = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = ? AND movie_id = ?
                """,
                (
                    1 if (auto_watched or existing_log["watched"]) else 0,
                    new_spent,
                    parsed["currency"],
                    theatre,
                    theatre,
                    parsed["show_date"],
                    parsed["show_date"],
                    merged_notes[:2000],
                    user_id,
                    movie_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO user_movie_logs (
                    user_id, movie_id, watched, liked, rating,
                    money_spent, currency, theatre_location, watched_date, notes
                )
                VALUES (?, ?, ?, 0, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    movie_id,
                    1 if auto_watched else 0,
                    parsed["money_spent"] if parsed["money_spent"] > 0 else None,
                    parsed["currency"],
                    theatre,
                    parsed["show_date"],
                    sync_note[:2000],
                ),
            )

        if auto_rm_wl and auto_watched:
            conn.execute("DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?", (user_id, movie_id))

        # Record individual screening visit so repeat BMS/District bookings count as rewatches
        existing_visits = conn.execute(
            "SELECT COUNT(*) FROM movie_visits WHERE user_id = ? AND movie_id = ?",
            (user_id, movie_id),
        ).fetchone()[0]
        from .wrapped import infer_screen_format

        fmt_hint = f"{subject} {raw_text} {theatre}"
        screen_fmt = infer_screen_format(fmt_hint)
        visit_date = parsed["show_date"] or date.today().isoformat()
        conn.execute(
            """
            INSERT INTO movie_visits (
                user_id, movie_id, watched_date, money_spent, currency,
                ticket_count, theatre_location, screen_format, booking_platform,
                is_rewatch, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                movie_id,
                visit_date,
                parsed["money_spent"] if parsed["money_spent"] > 0 else None,
                parsed["currency"],
                max(1, int(parsed.get("ticket_count") or 1)),
                theatre,
                screen_fmt,
                portal,
                1 if existing_visits > 0 else 0,
                sync_note[:2000],
            ),
        )

        cur = conn.execute(
            """
            INSERT INTO ticket_sync_events (
                user_id, portal, booking_id, movie_id, movie_title,
                theatre_location, show_date, show_time, seats,
                ticket_count, money_spent, currency, source_channel
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                portal,
                parsed["booking_id"],
                movie_id,
                canonical_title,
                theatre,
                parsed["show_date"],
                parsed["show_time"],
                parsed["seats"],
                parsed["ticket_count"],
                parsed["money_spent"],
                parsed["currency"],
                source_channel,
            ),
        )
        event_id = int(cur.lastrowid)
        conn.execute(
            """
            UPDATE ticket_portal_connections
            SET last_synced_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND portal = ?
            """,
            (user_id, portal),
        )
        event_row = dict(conn.execute("SELECT * FROM ticket_sync_events WHERE id = ?", (event_id,)).fetchone())

    return {
        "duplicate": False,
        "event": event_row,
        "movie_id": movie_id,
        "parsed": {**parsed, "movie_title": canonical_title, "theatre_location": theatre},
        "message": f"Logged '{canonical_title}' ({theatre or 'Theatre'}, ₹{parsed['money_spent']:.0f}) from {PORTAL_META[portal]['name']}.",
    }


def lookup_user_by_sync_token(sync_token: str) -> dict[str, Any] | None:
    tok = (sync_token or "").strip()
    if not tok:
        return None
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM ticket_portal_connections WHERE sync_token = ?",
            (tok,),
        ).fetchone()
    return dict(row) if row else None


def delete_ticket_sync_event(user_id: int, event_id: int) -> bool:
    """Dismiss a synced ticket event (preventing Gmail re-import) and undo its matching auto-logged visit/log cleanly."""
    with db_session() as conn:
        ev = conn.execute(
            "SELECT * FROM ticket_sync_events WHERE id = ? AND user_id = ? AND source_channel != 'dismissed'",
            (event_id, user_id),
        ).fetchone()
        if not ev:
            return False

        mid = ev["movie_id"]
        portal = ev["portal"]
        show_date = ev["show_date"] or ""
        conn.execute(
            "UPDATE ticket_sync_events SET source_channel = 'dismissed' WHERE id = ? AND user_id = ?",
            (event_id, user_id),
        )

        if mid:
            # Remove one matching visit logged by this ticketing platform
            visit = conn.execute(
                """
                SELECT id FROM movie_visits
                WHERE user_id = ? AND movie_id = ? AND booking_platform = ?
                  AND (? = '' OR watched_date = ?)
                ORDER BY id DESC
                LIMIT 1
                """,
                (user_id, mid, portal, show_date, show_date),
            ).fetchone()
            if visit:
                conn.execute("DELETE FROM movie_visits WHERE id = ? AND user_id = ?", (visit["id"], user_id))

            remaining = conn.execute(
                "SELECT watched_date, money_spent, currency, theatre_location FROM movie_visits WHERE user_id = ? AND movie_id = ? ORDER BY id ASC",
                (user_id, mid),
            ).fetchall()
            if remaining:
                total_sp = round(sum(float(r["money_spent"] or 0.0) for r in remaining), 2)
                last_v = remaining[-1]
                conn.execute(
                    """
                    UPDATE user_movie_logs
                    SET money_spent = ?, theatre_location = ?, watched_date = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ? AND movie_id = ?
                    """,
                    (
                        total_sp if total_sp > 0 else None,
                        last_v["theatre_location"] or "",
                        last_v["watched_date"] or "",
                        user_id,
                        mid,
                    ),
                )
            else:
                # If user never rated or liked this movie manually, remove the auto-created log completely
                log_row = conn.execute(
                    "SELECT rating, liked FROM user_movie_logs WHERE user_id = ? AND movie_id = ?",
                    (user_id, mid),
                ).fetchone()
                if log_row and log_row["rating"] is None and not int(log_row["liked"] or 0):
                    conn.execute("DELETE FROM user_movie_logs WHERE user_id = ? AND movie_id = ?", (user_id, mid))
                elif log_row:
                    conn.execute(
                        "UPDATE user_movie_logs SET money_spent = NULL, updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND movie_id = ?",
                        (user_id, mid),
                    )
    return True


def generate_gmail_apps_script(
    bms_webhook_url: str,
    district_webhook_url: str,
    cinepolis_webhook_url: str = "",
) -> str:
    cp_url = cinepolis_webhook_url or bms_webhook_url
    return f"""// CineWrapped Auto-Sync for BookMyShow, District & Cinépolis India (Google Apps Script)
// 1. Open https://script.google.com -> New Project -> paste this script.
// 2. Add a Time-driven Trigger (every 10 or 15 minutes) for syncCineWrappedTickets().
const BMS_WEBHOOK = "{bms_webhook_url}";
const DISTRICT_WEBHOOK = "{district_webhook_url}";
const CINEPOLIS_WEBHOOK = "{cp_url}";

function syncCineWrappedTickets() {{
  const label = GmailApp.getUserLabelByName("CineWrapped-Synced")
    || GmailApp.createLabel("CineWrapped-Synced");
  const query = '(from:bookmyshow.com OR from:district.in OR from:cinepolis.com OR from:cinepolisindia.com) ("Booking Confirmed" OR "Booking ID" OR "Order ID" OR "Confirmation Number" OR "E-Ticket") -subject:(offer OR discount OR cashback OR promo OR cancelled OR refund OR otp) -label:CineWrapped-Synced newer_than:60d';
  const threads = GmailApp.search(query, 0, 20);
  threads.forEach((thread) => {{
    thread.getMessages().forEach((msg) => {{
      const sender = msg.getFrom() || "";
      const subject = msg.getSubject() || "";
      const low = (sender + " " + subject).toLowerCase();
      const url = /cinepolis/.test(low)
        ? CINEPOLIS_WEBHOOK
        : (/district\\.in|district by zomato/.test(low) ? DISTRICT_WEBHOOK : BMS_WEBHOOK);
      UrlFetchApp.fetch(url, {{
        method: "post",
        contentType: "application/json",
        muteHttpExceptions: true,
        payload: JSON.stringify({{
          sender: sender,
          subject: subject,
          text: msg.getPlainBody() || "",
          html: msg.getBody() || ""
        }})
      }});
    }});
    thread.addLabel(label);
  }});
}}"""

