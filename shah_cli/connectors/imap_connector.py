import email
import imaplib
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.message import Message

from shah_cli.config.settings import settings
from shah_cli.models.email import Email

# imaplib has a default line length limit that breaks on large emails.
# Raising it prevents truncation of long email bodies.
imaplib._MAXLINE = 10_000_000


def _decode_header_value(raw: str | bytes | None) -> str:
    """Decode an RFC 2047 encoded email header into a plain string.

    Email headers can be encoded like: =?utf-8?b?SGVsbG8gV29ybGQ=?=
    decode_header() handles all encodings (base64, quoted-printable, etc).
    """
    if not raw:
        return ""
    parts = decode_header(str(raw))
    decoded = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(chunk)
    return " ".join(decoded).strip()


def _get_body(msg: Message) -> str:
    """Extract the best available body from a MIME email message.

    Email messages can be:
    - Simple: one plain text or HTML part
    - Multipart/alternative: both plain text AND HTML (pick HTML — it has more info)
    - Multipart/mixed: body + attachments (extract body part only)

    We prefer HTML over plain text because the HTML cleaner will strip it —
    HTML often contains richer content (links, structure) than the plain part.
    """
    if msg.is_multipart():
        html_part = None
        text_part = None

        for part in msg.walk():
            content_type = part.get_content_type()
            disposition = str(part.get("Content-Disposition", ""))

            # Skip attachments
            if "attachment" in disposition:
                continue

            if content_type == "text/html" and html_part is None:
                html_part = part
            elif content_type == "text/plain" and text_part is None:
                text_part = part

        # Prefer HTML, fall back to plain text
        chosen = html_part or text_part
        if chosen:
            payload = chosen.get_payload(decode=True)
            charset = chosen.get_content_charset() or "utf-8"
            return payload.decode(charset, errors="replace") if payload else ""
        return ""

    else:
        # Single-part message
        payload = msg.get_payload(decode=True)
        charset = msg.get_content_charset() or "utf-8"
        return payload.decode(charset, errors="replace") if payload else ""


def _parse_date(date_str: str | None) -> datetime:
    """Parse an email Date header into a timezone-aware datetime.

    Falls back to now() if parsing fails — better than crashing.
    """
    if not date_str:
        return datetime.now(timezone.utc)
    try:
        # email.utils.parsedate_to_datetime handles all RFC 2822 date formats
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(date_str)
        # Ensure timezone-aware
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


def fetch_emails(days: int = 3) -> list[Email]:
    """Connect to the IMAP server and fetch emails from the last N days.

    Uses SSL (port 993) — credentials never travel in plaintext.

    Steps:
    1. Connect and authenticate.
    2. Select the INBOX folder.
    3. Search for messages newer than `days` days ago using IMAP SINCE filter.
    4. Fetch each message, parse it into an Email model.
    5. Return the list, newest first.
    """
    if not settings.email_address or not settings.email_password:
        raise ValueError(
            "EMAIL_ADDRESS and EMAIL_PASSWORD must be set in .env\n"
            "For Outlook.com use an App Password from account.microsoft.com"
        )

    since_date = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")

    # IMAP4_SSL opens an encrypted connection on port 993
    with imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port) as conn:
        # Login — for Outlook.com this must be an App Password
        conn.login(settings.email_address, settings.email_password)

        # Select INBOX (read-only=True means we don't mark messages as read)
        conn.select("INBOX", readonly=True)

        # SINCE filter returns messages received on or after the given date.
        # Returns a list of message ID byte strings e.g. [b"1 2 3 47 48"]
        status, data = conn.search(None, f"SINCE {since_date}")
        if status != "OK" or not data[0]:
            return []

        message_ids = data[0].split()
        # Newest first — IMAP returns oldest first by default
        message_ids = list(reversed(message_ids))

        emails: list[Email] = []

        for msg_id in message_ids:
            # RFC822 fetches the complete raw email in standard format
            status, msg_data = conn.fetch(msg_id, "(RFC822)")
            if status != "OK" or not msg_data[0]:
                continue

            raw_bytes = msg_data[0][1]
            msg = email.message_from_bytes(raw_bytes)

            sender = _decode_header_value(msg.get("From", ""))
            subject = _decode_header_value(msg.get("Subject", "(no subject)"))
            body = _get_body(msg)
            received_at = _parse_date(msg.get("Date"))

            # Use Message-ID as the unique identifier.
            # Strip angle brackets: <abc@mail.com> → abc@mail.com
            msg_id_str = msg.get("Message-ID", str(msg_id.decode()))
            msg_id_str = msg_id_str.strip().strip("<>")

            emails.append(Email(
                id=msg_id_str,
                sender=sender,
                subject=subject,
                body=body,
                received_at=received_at,
                is_read=False,
                conversation_id=msg.get("Thread-Index", ""),
            ))

    return emails


def fetch_emails_sync(days: int = 3) -> list[Email]:
    """Synchronous wrapper — same interface as the Graph API connector."""
    return fetch_emails(days=days)
