"""
Driver Draft order + the shared turn-based/timer primitives the live
Teammate + Constructor Draft (app/services/constructor_draft.py) builds
on. Since 2027, the Driver Draft itself has no live ceremony — the admin
sets draft_state.draft_order directly (save_draft_order), and that order
is "complete" the moment it's saved. The back half of that order then
becomes team captains for the live, turn-based Teammate + Constructor
Draft, which keeps its full ceremony (timers, celebration clips, easter
eggs) unchanged. Reads/writes go through admin_client() — every route
calling into this module has already verified who's asking via the
signed session cookie, same pattern as app/services/participants.py.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.db.supabase_client import admin_client
from app.services.presence import record_heartbeat

# The league's home timezone (matches the "9:00 PM EST" sim-session
# convention in f1_schedule.py) — the draft-scheduling form is entered
# and displayed in this zone, converted to/from UTC for storage.
LEAGUE_TIMEZONE = ZoneInfo("America/New_York")

# Seconds a participant has to make their pick before the best remaining
# option is auto-picked for them — used by the live Teammate + Constructor
# Draft's pairing/naming phases (constructor_draft.py reuses this constant
# via compute_seconds_remaining/is_pick_expired below).
PICK_TIMER_SECONDS = 30

# team_name (as stored on f1_drivers, from Jolpica's Constructor.name) ->
# logo filename under app/static/img/constructors/.
CONSTRUCTOR_LOGOS = {
    "Alpine F1 Team": "2026alpinelogo.svg",
    "Aston Martin": "2026astonmartinlogowhite.svg",
    "Audi": "2026audilogowhite.svg",
    "Cadillac F1 Team": "2026cadillaclogowhite.svg",
    "Ferrari": "2026ferrarilogo.svg",
    "Haas F1 Team": "2026haaslogo.svg",
    "McLaren": "2026mclarenlogo.svg",
    "Mercedes": "2026mercedeslogowhite.svg",
    "Racing Bulls": "2026racingbullslogo.svg",
    "Red Bull Racing": "2026redbullracinglogo.svg",
    "Williams": "2026williamslogo.svg",
}


def logo_url_for_team(team_name: str) -> str | None:
    filename = CONSTRUCTOR_LOGOS.get(team_name)
    return f"/static/img/constructors/{filename}" if filename else None


# The official entrant name (CONSTRUCTOR_LOGOS' keys) is what driver
# matching, draft option lists, and stats lookups key off of, so it can't
# just be shortened there — but a few entrants' official name carries a
# "F1 Team" suffix that reads awkwardly as a page heading. This is a
# display-only override for those, used via the short_team_name Jinja
# filter (registered in app/routers/pages.py) rather than touched at the
# data layer.
CONSTRUCTOR_SHORT_NAMES = {
    "Alpine F1 Team": "Alpine",
    "Cadillac F1 Team": "Cadillac",
}


def short_team_name(team_name: str | None) -> str | None:
    if not team_name:
        return team_name
    return CONSTRUCTOR_SHORT_NAMES.get(team_name, team_name)


# team_name -> side-view car render filename under
# app/static/img/constructors/cars/, for the Teams page cards.
CONSTRUCTOR_CARS = {
    "Alpine F1 Team": "2026alpinecarright.avif",
    "Aston Martin": "2026astonmartincarright.avif",
    "Audi": "2026audicarright.avif",
    "Cadillac F1 Team": "2026cadillaccarright.avif",
    "Ferrari": "2026ferraricarright.avif",
    "Haas F1 Team": "2026haascarright.avif",
    "McLaren": "2026mclarencarright.avif",
    "Mercedes": "2026mercedescarright.avif",
    "Racing Bulls": "2026racingbullscarright.avif",
    "Red Bull Racing": "2026redbullracingcarright.avif",
    "Williams": "2026williamscarright.avif",
}


def car_image_url_for_team(team_name: str) -> str | None:
    filename = CONSTRUCTOR_CARS.get(team_name)
    return f"/static/img/constructors/cars/{filename}" if filename else None


# Real livery/brand colors — used to color a named Constructors' team's
# bars on the standings page's Team Breakdown chart, and each team's own
# line on the landing page's Constructors' Points by Round chart, by
# their real F1 team. Same keys as CONSTRUCTOR_LOGOS above. Exact hex
# values as provided for the current season, not approximated.
CONSTRUCTOR_COLORS = {
    "Alpine F1 Team": "#00A1E8",
    "Aston Martin": "#229971",
    "Audi": "#FF2D00",
    "Cadillac F1 Team": "#AAAAAD",
    "Ferrari": "#E8002D",
    "Haas F1 Team": "#DEE1E2",
    "McLaren": "#FF8000",
    "Mercedes": "#27F4D2",
    "Racing Bulls": "#6692FF",
    "Red Bull Racing": "#3671C6",
    "Williams": "#1868DB",
}


def color_for_team(team_name: str) -> str | None:
    return CONSTRUCTOR_COLORS.get(team_name)


# Each team's real secondary livery shade — exact hex as provided for
# the current season (a darker tone of the same primary, not a
# deliberately distinct accent hue like the previous values here). Also
# colors the Team Breakdown chart's second-highest-scoring member's bar.
CONSTRUCTOR_SECONDARY_COLORS = {
    "Alpine F1 Team": "#004E70",
    "Aston Martin": "#0F4331",
    "Audi": "#751500",
    "Cadillac F1 Team": "#58585B",
    "Ferrari": "#5C0012",
    "Haas F1 Team": "#667175",
    "McLaren": "#804000",
    "Mercedes": "#067E6A",
    "Racing Bulls": "#0038C2",
    "Red Bull Racing": "#142948",
    "Williams": "#082145",
}


def secondary_color_for_team(team_name: str) -> str | None:
    return CONSTRUCTOR_SECONDARY_COLORS.get(team_name)


# A third livery accent, for this league's one 3-person team's lowest-
# scoring member's bar — only ever needed by a 3+ person team, but kept
# here for every team the same way the other two are, since who ends
# up on a 3-person roster isn't fixed.
CONSTRUCTOR_TERTIARY_COLORS = {
    "Alpine F1 Team": "#FFFFFF",
    "Aston Martin": "#FFFFFF",
    "Audi": "#FFFFFF",
    "Cadillac F1 Team": "#A9A9A9",
    "Ferrari": "#FFFFFF",
    "Haas F1 Team": "#C9A961",
    "McLaren": "#FFFFFF",
    "Mercedes": "#DA1F87",
    "Racing Bulls": "#FF3B3B",
    "Red Bull Racing": "#DC0000",
    "Williams": "#041E42",
}


def tertiary_color_for_team(team_name: str) -> str | None:
    return CONSTRUCTOR_TERTIARY_COLORS.get(team_name)


class DraftError(Exception):
    """Base for draft-flow errors the router turns into friendly messages."""


class DraftNotLiveError(DraftError):
    pass


class DraftCompleteError(DraftError):
    pass


class NotYourTurnError(DraftError):
    pass


def validate_draft_order(submitted_ids: list[str], valid_ids: set[str]) -> None:
    if not submitted_ids:
        raise ValueError("Draft order can't be empty.")
    if len(submitted_ids) != len(set(submitted_ids)):
        raise ValueError("Each participant can only appear once in the draft order.")
    if set(submitted_ids) != valid_ids:
        raise ValueError("Draft order must include every current participant exactly once.")


def get_season_id(name: str) -> str | None:
    client = admin_client()
    result = client.table("seasons").select("id").eq("name", name).execute()
    return result.data[0]["id"] if result.data else None


def parse_draft_scheduled_at(local_value: str) -> str:
    """"2026-03-15T19:00" (a <input type="datetime-local"> value, entered
    in LEAGUE_TIMEZONE) -> UTC ISO string for storage."""
    naive = datetime.fromisoformat(local_value)
    return naive.replace(tzinfo=LEAGUE_TIMEZONE).astimezone(timezone.utc).isoformat()


def format_draft_scheduled_at_local(scheduled_at_iso: str) -> str:
    """Reverse of parse_draft_scheduled_at, for re-populating the form's
    <input type="datetime-local"> with the currently-set value."""
    dt = datetime.fromisoformat(scheduled_at_iso).astimezone(LEAGUE_TIMEZONE)
    return dt.strftime("%Y-%m-%dT%H:%M")


def set_draft_scheduled_at(season_id: str, scheduled_at_iso: str | None) -> None:
    """scheduled_at_iso=None clears it (hides the header countdown
    without needing to launch the draft)."""
    client = admin_client()
    client.table("seasons").update({"draft_scheduled_at": scheduled_at_iso}).eq(
        "id", season_id
    ).execute()


def get_season(season_id: str) -> dict | None:
    client = admin_client()
    result = client.table("seasons").select("*").eq("id", season_id).execute()
    return result.data[0] if result.data else None


def list_seasons() -> list[dict]:
    """Every season row, ascending by name — for an admin season picker
    (e.g. the Schedule section's calendar editor) and the Seasons
    section's own list (which also needs is_active/car_image, for its
    Activate buttons and car-image form)."""
    client = admin_client()
    return client.table("seasons").select("id, name, is_active, car_image").order("name").execute().data


def get_active_season_name() -> str | None:
    """The one seasons row with is_active=True, if any — the site-wide
    default wherever a route used to hardcode a CURRENT_SEASON literal,
    now that the admin Seasons section's Activate button actually
    changes what the rest of the site shows by default."""
    client = admin_client()
    result = client.table("seasons").select("name").eq("is_active", True).execute()
    return result.data[0]["name"] if result.data else None


def create_season(name: str) -> dict:
    client = admin_client()
    return client.table("seasons").insert({"name": name}).execute().data[0]


def set_active_season(season_id: str) -> None:
    """Exactly one season is active at a time — flips every other
    season's flag off before flipping the target's on."""
    client = admin_client()
    client.table("seasons").update({"is_active": False}).neq("id", season_id).execute()
    client.table("seasons").update({"is_active": True}).eq("id", season_id).execute()


def set_season_car_image(season_id: str, car_image: str | None) -> None:
    """/static/img/<car_image> — the car model raced that season, shown
    on the Formula Tour landing page's Your Season card. None clears it
    (the card just omits the photo)."""
    client = admin_client()
    client.table("seasons").update({"car_image": car_image}).eq("id", season_id).execute()


def compute_draft_countdown(scheduled_at: datetime, now: datetime) -> dict:
    """Pure: days/hours/minutes remaining until scheduled_at, clamped at
    zero once it's passed — the header banner shows "starting any
    moment" rather than a negative countdown while waiting for the
    owner to actually launch."""
    total_seconds = max(0, int((scheduled_at - now).total_seconds()))
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    return {"total_seconds": total_seconds, "days": days, "hours": hours, "minutes": minutes}


DRAFT_COUNTDOWN_WINDOW_DAYS = 30


def get_draft_countdown(season_id: str) -> dict | None:
    """Drives the site-wide header banner — the draft page's nav link was
    removed, so this is the only way most members reach it.

    None means show nothing: either no draft_scheduled_at set and the
    Teammate + Constructor Draft hasn't been launched yet, it's more than
    DRAFT_COUNTDOWN_WINDOW_DAYS out, or it's already finished (see
    draft_and_constructor_draft_are_both_complete). "is_live" here means
    that show — the Driver Draft order is set ahead of time by the admin
    with no ceremony, so it never shows as "live"."""
    from app.services.constructor_draft import (  # local: constructor_draft.py imports this module too
        get_constructor_draft_state,
    )

    constructor_state = get_constructor_draft_state(season_id)
    if constructor_state and constructor_state["phase"] != "not_started":
        if draft_and_constructor_draft_are_both_complete(season_id):
            return None
        return {"is_live": True}

    season = get_season(season_id)
    if not season or not season.get("draft_scheduled_at"):
        return None
    scheduled_at = datetime.fromisoformat(season["draft_scheduled_at"])
    now = datetime.now(timezone.utc)
    if (scheduled_at - now) > timedelta(days=DRAFT_COUNTDOWN_WINDOW_DAYS):
        return None
    return {
        "is_live": False,
        "scheduled_at": scheduled_at,
        **compute_draft_countdown(scheduled_at, now),
    }


def draft_and_constructor_draft_are_both_complete(season_id: str) -> bool:
    """True once every phase is done: a Driver Draft order has been
    saved, and constructor naming has finished — checked live rather
    than tracked as a flag anywhere."""
    state = get_draft_state(season_id)
    if not state or not state["draft_order"]:
        return False

    from app.services.constructor_draft import (  # local: constructor_draft.py imports this module too
        compute_naming_status,
        get_constructors_desc_by_pick_number,
    )

    return compute_naming_status(get_constructors_desc_by_pick_number(season_id))["is_complete"]


def get_draft_state(season_id: str) -> dict | None:
    client = admin_client()
    result = client.table("draft_state").select("*").eq("season_id", season_id).execute()
    return result.data[0] if result.data else None


def list_participants() -> list[dict]:
    """Everyone, active or pending — used for name *resolution* (e.g.
    on_the_clock_name for whoever's already in draft_order), since a
    participant's status can change after the draft launched with them
    in it. For "who's allowed to be drafted", use
    list_active_participants() instead."""
    client = admin_client()
    return (
        client.table("participants")
        .select("id, display_name, role")
        .order("display_name")
        .execute()
        .data
    )


def list_active_participants() -> list[dict]:
    """Approved participants only — the admin's draft-order dropdown and
    launch_draft's permutation check both use this, so a pending
    participant can never end up in draft_order in the first place."""
    client = admin_client()
    return (
        client.table("participants")
        .select("id, display_name, role")
        .eq("is_active", True)
        .order("display_name")
        .execute()
        .data
    )


def get_turn_started_at(
    draft_state: dict,
    picks: list[dict],
    intro_seconds: int = 0,
    celebration_seconds: int = 0,
) -> datetime:
    """The current turn's clock starts when the previous pick landed
    (plus any celebration delay), or when the draft was launched (plus
    any intro delay) if no picks have been made yet — reusing existing
    timestamps rather than storing a redundant 'turn started' column
    that could drift out of sync. Both delay params only matter for the
    driver draft; the constructor pairing/naming phases reuse this
    function via the same {"launched_at": ...} shape and never pass
    them, so they're unaffected."""
    if not picks:
        launched_at = datetime.fromisoformat(draft_state["launched_at"])
        return launched_at + timedelta(seconds=intro_seconds)
    return datetime.fromisoformat(picks[-1]["picked_at"]) + timedelta(seconds=celebration_seconds)


def compute_seconds_remaining(turn_started_at: datetime, now: datetime) -> float:
    elapsed = (now - turn_started_at).total_seconds()
    return max(0.0, PICK_TIMER_SECONDS - elapsed)


def is_pick_expired(turn_started_at: datetime, now: datetime) -> bool:
    return compute_seconds_remaining(turn_started_at, now) <= 0


def save_draft_order(
    season_id: str,
    ordered_participant_ids: list[str],
    saved_by: str,
    total_rounds: int = 2,
) -> dict:
    """Sets (or replaces) the Driver Draft order — this alone is enough
    for constructor_draft.launch_pairing_draft to consider the Driver
    Draft complete. Re-saving (e.g. the owner changes their mind on
    order) just overwrites the same row."""
    valid_ids = {p["id"] for p in list_active_participants()}
    validate_draft_order(ordered_participant_ids, valid_ids)

    client = admin_client()
    payload = {
        "season_id": season_id,
        "draft_order": ordered_participant_ids,
        "total_rounds": total_rounds,
        "launched_by": saved_by,
    }

    existing = get_draft_state(season_id)
    if existing:
        result = client.table("draft_state").update(payload).eq("id", existing["id"]).execute()
    else:
        result = client.table("draft_state").insert(payload).execute()
    return result.data[0]


def get_driver_draft_summary(season_id: str | None) -> dict:
    """Read-only phase snapshot for the admin hub and the constructor
    draft's launch gate (constructor_draft.launch_pairing_draft) — the
    Driver Draft is "complete" the moment an order has been saved, since
    there's no live picking left to wait on."""
    if not season_id:
        return {"phase": "no_season"}
    state = get_draft_state(season_id)
    if not state or not state["draft_order"]:
        return {"phase": "not_started"}
    return {"phase": "complete"}


def build_draft_board_context(season_id: str, viewer_participant_id: str | None) -> dict:
    """The Driver Draft order, once the admin has saved one — no live
    board/timer state to compute, since picking itself has no ceremony
    anymore (see module docstring)."""
    if viewer_participant_id:
        record_heartbeat(viewer_participant_id)

    state = get_draft_state(season_id)
    draft_order = state["draft_order"] if state else []
    names = {p["id"]: p["display_name"] for p in list_participants()}
    ordered_participants = [
        {"participant_id": pid, "display_name": names.get(pid)} for pid in draft_order
    ]

    return {
        "is_complete": bool(draft_order),
        "draft_order": ordered_participants,
    }
