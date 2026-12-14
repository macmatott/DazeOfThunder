"""
Email+password sign-in via Supabase Auth. Discord OAuth was the original
identity system (server-side PKCE flow — this site is server-rendered
with an explicit no-hand-written-JS convention, and Supabase's normal
browser flow expects a JS SDK to read tokens back from a URL fragment,
which doesn't fit here) but has been fully cut over and removed.

No PKCE dance needed for sign-up/sign-in themselves (credentials go
straight to Supabase over HTTPS), but every call still uses a fresh,
throwaway client rather than the shared public_client() singleton — that
client is a process-wide singleton (see app/db/supabase_client.py), and
saving a session onto it would leak one visitor's session into every
other visitor's anonymous reads.
"""

from __future__ import annotations

import asyncio

from supabase import create_client
from supabase_auth.types import Session

from app.config import settings


def derive_display_name(user_metadata: dict) -> str:
    return (
        user_metadata.get("full_name")
        or user_metadata.get("name")
        or user_metadata.get("user_name")
        or "Member"
    )


def sign_up_with_email(email: str, password: str) -> Session | None:
    """Returns None if the Supabase project has "Confirm email" turned on
    — Supabase creates the user but withholds a session until they click
    the confirmation link, so the caller has to handle that case (show a
    "check your email" notice instead of logging them straight in)."""
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    response = client.auth.sign_up({"email": email, "password": password})
    return response.session


def sign_in_with_email(email: str, password: str) -> Session:
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    response = client.auth.sign_in_with_password({"email": email, "password": password})
    return response.session


def send_password_reset(email: str, redirect_to: str) -> None:
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    client.auth.reset_password_for_email(email, {"redirect_to": redirect_to})


def verify_recovery_token(token_hash: str) -> Session:
    """Redeems the token_hash a "forgot password" email link lands with —
    see /auth/reset-password. Requires the Supabase project's recovery
    email template to link to our own route with ?token_hash=...&type=
    recovery rather than Supabase's hosted /verify redirect (which hands
    tokens back as a URL fragment only a browser-side script can read)."""
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    response = client.auth.verify_otp({"token_hash": token_hash, "type": "recovery"})
    return response.session


def _update_session_user(access_token: str, refresh_token: str, attributes: dict) -> Session:
    # Fresh throwaway client, same reasoning as exchange_code: set_session
    # writes onto the client's own storage, and update_user reads the
    # session back off of it. set_session() rotates access/refresh_token
    # if the passed-in access_token had already expired — returning the
    # full (possibly rotated) session, not just the user, so the caller
    # can re-save valid tokens into the browser's cookie instead of
    # leaving it holding ones Supabase may have already invalidated.
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    client.auth.set_session(access_token, refresh_token)
    client.auth.update_user(attributes)
    return client.auth.get_session()


def set_new_password(access_token: str, refresh_token: str, password: str) -> Session:
    """Forgot-password flow: finishes it once verify_recovery_token's
    session has been redeemed (see /auth/reset-password)."""
    return _update_session_user(access_token, refresh_token, {"password": password})


def refresh_session(refresh_token: str) -> Session:
    # Supabase access tokens are short-lived (~1hr) — CurrentUserMiddleware
    # calls this to silently renew one via its long-lived refresh_token
    # instead of signing the user out every time the access token expires.
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    response = client.auth.refresh_session(refresh_token)
    return response.session


# In-process only (single Fly machine, no cross-process coordination
# needed) — see refresh_session_deduped.
_pending_refreshes: dict[str, asyncio.Task] = {}


async def refresh_session_deduped(refresh_token: str) -> Session | None:
    """Wraps refresh_session so concurrent callers holding the *same*
    refresh_token share one underlying call instead of racing it.

    Supabase invalidates a refresh_token the instant it's used and
    issues a new one — so two nearly-simultaneous requests (e.g. the
    header's 60s poll landing alongside an ordinary page load, right as
    the ~1hr access token is due to expire) would otherwise both try to
    redeem it: one succeeds, the other fails with an "already used"
    error. CurrentUserMiddleware used to treat that failure exactly
    like a genuinely dead token and wipe the whole session, signing the
    user out — a real, reproducible bug caused by request timing, not
    actual token expiry.

    The first caller for a given refresh_token starts the real refresh
    and every other caller racing it just awaits that same in-flight
    task, so they all resolve to the one successful (or one failed)
    result together instead of stepping on each other. A failure still
    surfaces as None here, same as the old try/except-around-the-call
    did for its single caller."""

    async def _do_refresh() -> Session | None:
        try:
            return await asyncio.to_thread(refresh_session, refresh_token)
        except Exception:
            return None

    task = _pending_refreshes.get(refresh_token)
    if task is None:
        task = asyncio.ensure_future(_do_refresh())
        _pending_refreshes[refresh_token] = task
        task.add_done_callback(lambda _t: _pending_refreshes.pop(refresh_token, None))
    return await task
