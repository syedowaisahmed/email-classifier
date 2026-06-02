import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import msal

from shah_cli.config.settings import settings
from shah_cli.models.email import Email

# Graph API base URL — all endpoints are relative to this
GRAPH_BASE = "https://graph.microsoft.com/v1.0"

# Scopes define what permissions the token grants.
# "offline_access" enables token refresh so the user doesn't re-auth every hour.
SCOPES = ["Mail.Read", "User.Read", "offline_access"]

# MSAL writes a token cache to memory by default.
# SerializableTokenCache lets us persist it to a file so the user only
# goes through Device Code Flow once — subsequent runs load the saved token.
_token_cache = msal.SerializableTokenCache()
_CACHE_FILE = ".token_cache.bin"


def _load_cache() -> None:
    """Load the token cache from disk if it exists."""
    try:
        with open(_CACHE_FILE) as f:
            _token_cache.deserialize(f.read())
    except FileNotFoundError:
        pass


def _save_cache() -> None:
    """Persist the token cache to disk if it changed this session."""
    if _token_cache.has_state_changed:
        with open(_CACHE_FILE, "w") as f:
            f.write(_token_cache.serialize())


def _build_msal_app() -> msal.PublicClientApplication:
    """Create the MSAL app instance that manages authentication."""
    return msal.PublicClientApplication(
        client_id=settings.azure_client_id,
        # "common" works for both personal and work accounts.
        # If your tenant ID is set, use it for work/school accounts only.
        authority=f"https://login.microsoftonline.com/{settings.azure_tenant_id or 'common'}",
        token_cache=_token_cache,
    )


def get_access_token() -> str:
    """Return a valid access token, triggering Device Code Flow if needed.

    Flow:
    1. Try to return a cached token silently (no user interaction).
    2. If no cached token, start Device Code Flow — prints a URL + code
       for the user to visit in their browser.
    3. Poll until the user completes auth, then return the token.
    """
    _load_cache()
    app = _build_msal_app()

    # Step 1: try silent auth from cache
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(SCOPES, account=accounts[0])
        if result and "access_token" in result:
            _save_cache()
            return result["access_token"]

    # Step 2: no cache — start Device Code Flow
    flow = app.initiate_device_flow(scopes=SCOPES)
    if "user_code" not in flow:
        raise RuntimeError(f"Failed to start device flow: {flow.get('error_description')}")

    # Print the instructions for the user
    print("\n" + "─" * 60)
    print(flow["message"])   # e.g. "Go to https://... and enter code ABCD-1234"
    print("─" * 60 + "\n")

    # Step 3: poll until the user completes it (MSAL handles the polling)
    result = app.acquire_token_by_device_flow(flow)

    if "access_token" not in result:
        raise RuntimeError(f"Auth failed: {result.get('error_description')}")

    _save_cache()
    return result["access_token"]


# ---------------------------------------------------------------------------
# Graph API fetching
# ---------------------------------------------------------------------------

def _parse_email(raw: dict) -> Email:
    """Convert a single Graph API message dict into an Email model."""
    # Graph API returns a nested sender object
    sender = raw.get("from", {}).get("emailAddress", {}).get("address", "unknown")

    # receivedDateTime is an ISO 8601 string — Pydantic parses it automatically
    received_at = raw.get("receivedDateTime", datetime.now(timezone.utc).isoformat())

    # body can be HTML or plain text depending on the message
    body = raw.get("body", {}).get("content", "")

    return Email(
        id=raw["id"],
        sender=sender,
        subject=raw.get("subject", "(no subject)"),
        body=body,
        received_at=received_at,
        is_read=raw.get("isRead", False),
        conversation_id=raw.get("conversationId", ""),
    )


async def fetch_emails(days: int = 3) -> list[Email]:
    """Fetch emails from the last N days via the Graph API.

    Uses a single paginated async request loop — Graph API returns
    at most 100 messages per page and provides a @odata.nextLink URL
    for the next page when there are more results.
    """
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}"}

    # Build the date filter — Graph API uses ISO 8601 format
    since = datetime.now(timezone.utc) - timedelta(days=days)
    since_str = since.strftime("%Y-%m-%dT%H:%M:%SZ")

    # $select limits the fields returned — reduces payload size significantly.
    # $orderby sorts newest-first.
    # $top sets page size (max 100 per Graph API limit).
    # $filter restricts to emails received after our cutoff date.
    params = {
        "$select": "id,subject,from,body,receivedDateTime,isRead,conversationId",
        "$orderby": "receivedDateTime desc",
        "$top": "100",
        "$filter": f"receivedDateTime ge {since_str}",
    }

    url = f"{GRAPH_BASE}/me/messages"
    emails: list[Email] = []

    async with httpx.AsyncClient(headers=headers, timeout=30) as client:
        while url:
            response = await client.get(url, params=params if url == f"{GRAPH_BASE}/me/messages" else {})
            response.raise_for_status()
            data = response.json()

            for raw in data.get("value", []):
                emails.append(_parse_email(raw))

            # If there's a next page, Graph API gives us a ready-made URL
            url = data.get("@odata.nextLink")

    return emails


def fetch_emails_sync(days: int = 3) -> list[Email]:
    """Synchronous wrapper around fetch_emails for use in non-async contexts."""
    return asyncio.run(fetch_emails(days))
