"""
Threads sign-in state to every page as `request.state.current_user`
(a dict or None) without touching each route handler — every template
already receives `request` via `templates.TemplateResponse(request, ...)`,
so `base.html`'s nav reads `request.state.current_user` directly.

Must run after Starlette's SessionMiddleware (registered in app/main.py),
since it reads `request.session`.
"""

import time

from starlette.middleware.base import BaseHTTPMiddleware

from app.services.auth import refresh_session_deduped
from app.services.draft import get_active_season_name
from app.services.f1_schedule import get_upcoming_races
from app.services.youtube import is_channel_live

AUTH_SESSION_KEYS = (
    "access_token",
    "refresh_token",
    "expires_at",
    "auth_user_id",
    "participant_id",
    "role",
    "is_active",
    "display_name",
    "avatar_url",
)

# Refresh a little before the access token actually expires so a request
# that lands right at the boundary doesn't race it.
REFRESH_LEEWAY_SECONDS = 60


class CurrentUserMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        session = request.session
        expires_at = session.get("expires_at")

        # One-shot flash message: /auth/callback stashes this in the
        # session on a failed sign-in, popped here so it survives the
        # redirect to "/" but shows at most once.
        request.state.auth_error = session.pop("auth_error", None)

        # Same one-shot pattern, for /auth/signup's "league is full" case —
        # kept separate from auth_error since sign-in itself succeeded
        # there; only joining the roster didn't.
        request.state.join_error = session.pop("join_error", None)

        # In-memory-cached (see app/services/youtube.py) so this never
        # blocks this request — a stale/cold cache just kicks off its own
        # refresh in the background and this request sees the last-known
        # value immediately (see ensure_live_cache_fresh_soon's docstring
        # for why that matters: a plain in-memory cache resets to empty
        # on every process restart, so without this the first request
        # after a deploy or a Fly.io cold start used to pay a real,
        # possibly-slow API round trip inline).
        request.state.youtube_live = is_channel_live()

        # Nav's Racing dropdown shows the next Formula Tour race next to
        # its series card. get_active_season_name/get_upcoming_races both
        # read through Supabase (get_upcoming_races moved onto the
        # schedule_rounds table once the calendar stopped being hardcoded
        # dicts), so this costs a couple of DB round trips on every
        # request now rather than being pure in-memory math. "season" is
        # stamped on here (not part of _format_race's own dict) so the
        # nav card can link straight to that round's race preview page
        # without the template needing to look up the active season itself.
        current_season = get_active_season_name()
        upcoming_ft_races = get_upcoming_races(int(current_season)) if current_season else []
        request.state.next_ft_race = (
            {**upcoming_ft_races[0], "season": int(current_season)} if upcoming_ft_races else None
        )

        # The Supabase access token itself only lives ~1hr — without this,
        # anyone idle (or asleep) longer than that gets silently signed out
        # and has to redo Discord OAuth. Swap it for a fresh one via the
        # long-lived refresh_token instead of treating this as a real logout.
        if expires_at and session.get("refresh_token") and expires_at <= time.time() + REFRESH_LEEWAY_SECONDS:
            refreshed = await refresh_session_deduped(session["refresh_token"])
            if refreshed:
                session["access_token"] = refreshed.access_token
                session["refresh_token"] = refreshed.refresh_token
                session["expires_at"] = refreshed.expires_at
                expires_at = refreshed.expires_at

        if expires_at and expires_at > time.time():
            role = session.get("role", "member")
            request.state.current_user = {
                "participant_id": session.get("participant_id"),
                "role": role,
                "is_admin": role in ("owner", "admin"),
                "is_owner": role == "owner",
                "is_active": session.get("is_active", False),
                "display_name": session.get("display_name"),
                "avatar_url": session.get("avatar_url"),
            }
        else:
            request.state.current_user = None
            # Only clear a *stale* auth session (expires_at was set, but has
            # passed) — never touch the rest of the session, since it may be
            # mid-login (oauth_verifier, set by /auth/login and read by
            # /auth/callback moments later on the very next request).
            if expires_at:
                for key in AUTH_SESSION_KEYS:
                    session.pop(key, None)

        return await call_next(request)
