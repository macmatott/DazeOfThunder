"""
Participant profile — display name + iRacing identity, editable at
/profile once signed in. Reads/writes go through admin_client() (RLS on
participants is fully locked down, no policies yet) — every call here is
scoped by a participant_id/auth_user_id that the caller already verified
against our own signed session cookie, never from unverified input.
"""

from __future__ import annotations

from app.db.supabase_client import admin_client
from app.services.driver_photos import slugify_name

ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_DOT_MEMBER = "dot_member"
ROLE_MEMBER = "member"

# Owner is excluded — it's a permanent singleton, never settable through the UI.
ASSIGNABLE_ROLES = {ROLE_ADMIN, ROLE_DOT_MEMBER, ROLE_MEMBER}

# The 2027 roster is capped at 22 — public signup replaces the old
# "11 friends on Discord" invite-only model, so something has to stop it
# growing unbounded. Counts only approved (is_active) members: a pending
# signup hasn't taken a roster spot yet, so it doesn't count against the
# cap, and once 22 are active the signup form itself turns away new
# sign-ups rather than piling up an unbounded pending queue behind it.
MAX_ACTIVE_PARTICIPANTS = 22


class LeagueFullError(Exception):
    pass


def participant_photo_url(display_name: str) -> str:
    """/static/img/drivers/league/<slug>.png — a separate directory from
    driver_photos.py's real-F1 headshots (same slug convention, reused
    via slugify_name) so the two photo sets can't collide/get confused
    with each other. Rendered as a CSS background-image wherever it's
    used, same reasoning as driver_photo_url: a missing file just shows
    the empty placeholder underneath instead of a broken-image icon, so
    the Drivers page looks fine while photos are still being collected."""
    return f"/static/img/drivers/league/{slugify_name(display_name)}.png"


def parse_iracing_cust_id(raw: str) -> int | None:
    raw = raw.strip()
    if not raw:
        return None
    return int(raw)


def parse_car_number(raw: str) -> int | None:
    raw = raw.strip()
    if not raw:
        return None
    return int(raw)


def get_participant(participant_id: str) -> dict:
    client = admin_client()
    result = client.table("participants").select("*").eq("id", participant_id).execute()
    return result.data[0]


def get_participant_by_auth_user_id(auth_user_id: str) -> dict | None:
    client = admin_client()
    result = (
        client.table("participants")
        .select("*")
        .eq("auth_user_id", auth_user_id)
        .execute()
    )
    return result.data[0] if result.data else None


def count_active_participants() -> int:
    client = admin_client()
    result = (
        client.table("participants")
        .select("id", count="exact")
        .eq("is_active", True)
        .execute()
    )
    return result.count


def get_or_create_participant(
    auth_user_id: str, default_display_name: str, email: str | None = None
) -> dict:
    existing = get_participant_by_auth_user_id(auth_user_id)
    if existing:
        return existing

    if count_active_participants() >= MAX_ACTIVE_PARTICIPANTS:
        raise LeagueFullError(f"The league is full ({MAX_ACTIVE_PARTICIPANTS} members).")

    client = admin_client()
    # New sign-ups land pending (is_active=False) until an admin approves
    # them — anyone with an account can sign in, but that shouldn't
    # instantly make them a full league participant.
    created = (
        client.table("participants")
        .insert(
            {
                "auth_user_id": auth_user_id,
                "display_name": default_display_name,
                "email": email,
                "is_active": False,
            }
        )
        .execute()
    )
    return created.data[0]


def list_pending_participants() -> list[dict]:
    """Signed-up participants awaiting admin approval (is_active=False)."""
    client = admin_client()
    result = (
        client.table("participants")
        .select("id, display_name, email, role, created_at")
        .eq("is_active", False)
        .order("created_at")
        .execute()
    )
    return result.data


def approve_participant(participant_id: str) -> dict:
    client = admin_client()
    updated = (
        client.table("participants")
        .update({"is_active": True})
        .eq("id", participant_id)
        .execute()
    )
    return updated.data[0]


def decline_participant(participant_id: str) -> None:
    """Rejects a pending signup — deletes the participants row outright
    rather than some soft "declined" status, since public signup means
    spam/duplicate/unwanted requests that aren't worth keeping around.
    Leaves the underlying auth.users row alone; if they're a real person
    who got declined by mistake, they can just sign up again."""
    client = admin_client()
    client.table("participants").delete().eq("id", participant_id).execute()


def list_all_participants() -> list[dict]:
    """Everyone, for the admin role-management table."""
    client = admin_client()
    return (
        client.table("participants")
        .select("id, display_name, role, is_active")
        .order("display_name")
        .execute()
        .data
    )


def set_participant_role(participant_id: str, role: str) -> dict:
    if role not in ASSIGNABLE_ROLES:
        raise ValueError(f"{role!r} isn't a role you can assign.")
    client = admin_client()
    updated = (
        client.table("participants")
        .update({"role": role})
        .eq("id", participant_id)
        .execute()
    )
    return updated.data[0]


def list_iracing_cust_id_lookup() -> dict[int, str]:
    """{iracing_cust_id: participant_id} for every participant with a
    linked iRacing account — used to match CSV import rows by Cust ID."""
    client = admin_client()
    rows = (
        client.table("participants")
        .select("id, iracing_cust_id")
        .not_.is_("iracing_cust_id", "null")
        .execute()
        .data
    )
    return {row["iracing_cust_id"]: row["id"] for row in rows}


def update_participant(
    participant_id: str,
    *,
    display_name: str,
    iracing_display_name: str | None,
    iracing_cust_id: int | None,
    car_number: int | None,
) -> dict:
    client = admin_client()
    updated = (
        client.table("participants")
        .update(
            {
                "display_name": display_name,
                "iracing_display_name": iracing_display_name,
                "iracing_cust_id": iracing_cust_id,
                "car_number": car_number,
            }
        )
        .eq("id", participant_id)
        .execute()
    )
    return updated.data[0]
