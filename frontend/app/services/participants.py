"""
Participant profile — display name + iRacing identity, editable at
/profile once signed in. Reads/writes go through admin_client() (RLS on
participants is fully locked down, no policies yet) — every call here is
scoped by a participant_id/auth_user_id that the caller already verified
against our own signed session cookie, never from unverified input.
"""

from __future__ import annotations

from datetime import datetime, timezone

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


def get_or_create_participant(auth_user_id: str, default_display_name: str) -> dict:
    existing = get_participant_by_auth_user_id(auth_user_id)
    if existing:
        return existing

    if count_active_participants() >= MAX_ACTIVE_PARTICIPANTS:
        raise LeagueFullError(f"The league is full ({MAX_ACTIVE_PARTICIPANTS} members).")

    client = admin_client()
    # New sign-ups land pending (is_active=False) until an admin approves
    # them — anyone with a Discord account can sign in, but that shouldn't
    # instantly make them a full league participant.
    created = (
        client.table("participants")
        .insert(
            {
                "auth_user_id": auth_user_id,
                "display_name": default_display_name,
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
    renew_car_number: bool = False,
) -> dict:
    client = admin_client()

    # Only re-stamp car_number_assigned_at when the number actually
    # changes — profile_update calls this on every save (even ones that
    # don't touch the car number), and re-stamping unconditionally would
    # make the Car Numbers page's "New" badge never expire for anyone who
    # edits their profile regularly. The Car Numbers page's claim route
    # passes renew_car_number=True instead: clicking Claim is an explicit
    # "this is mine for the season" action even when re-claiming a number
    # you already hold, and must bump the timestamp for that to actually
    # read as a renewal rather than a no-op.
    current = get_participant(participant_id)
    if renew_car_number or car_number != current.get("car_number"):
        assigned_at = datetime.now(timezone.utc).isoformat() if car_number is not None else None
    else:
        assigned_at = current.get("car_number_assigned_at")

    updated = (
        client.table("participants")
        .update(
            {
                "display_name": display_name,
                "iracing_display_name": iracing_display_name,
                "iracing_cust_id": iracing_cust_id,
                "car_number": car_number,
                "car_number_assigned_at": assigned_at,
            }
        )
        .eq("id", participant_id)
        .execute()
    )
    return updated.data[0]


# Car numbers run 0-999; the "New" badge fades after this many days.
CAR_NUMBER_COUNT = 1000
CAR_NUMBER_NEW_BADGE_DAYS = 14

# Held back for the prior season's Drivers' Champion, if they opt in to
# using it — not claimable by anyone else. The opt-in flow itself isn't
# built yet, so for now this just blocks the number; once a champion
# actually claims it, get_car_number_board shows their real holder status
# instead (see the `number not in holders` check below), not this.
CAR_NUMBER_RESERVED = {1}


def _car_number_status(assigned_at_raw: str | None, *, now: datetime) -> str:
    """available / assigned / expiring for a number some active
    participant currently holds (the caller already knows that — see
    get_car_number_board's is_active/car_number-not-null filter), or
    "available" if it lapsed past year-end with no renewal and should be
    treated as freed. See the Car Numbers page's "Number expiry" info
    card: a number flags Expiring once December starts, then fully
    releases back to Available at year-end if the holder never renews
    (re-claiming bumps car_number_assigned_at, which is what "renewing"
    means here — no separate renew flow).

    A missing assigned_at means the number was claimed before this
    column existed (the old free-text /profile field) — there's no
    renewal date on record for it, so once December starts it's treated
    the same as any other stale claim (Expiring); outside December it's
    just a plain Assigned, since there's nothing to warn about yet.

    A recent claim/renewal is checked before the December/Expiring rule
    so that renewing during December (which is the entire point of the
    December warning) actually clears it instead of still showing
    Expiring immediately after someone renews — but a recent claim is
    still just "assigned", not its own status: see _car_number_is_new
    for the purely cosmetic "New" pill, which doesn't change counts,
    filtering, or tile color — those all treat New the same as any other
    Assigned number."""
    if not assigned_at_raw:
        return "expiring" if now.month == 12 else "assigned"
    assigned_at = datetime.fromisoformat(assigned_at_raw)
    if assigned_at.tzinfo is None:
        assigned_at = assigned_at.replace(tzinfo=timezone.utc)
    if assigned_at.year < now.year:
        return "available"
    if (now - assigned_at).days < CAR_NUMBER_NEW_BADGE_DAYS:
        return "assigned"
    if now.month == 12:
        return "expiring"
    return "assigned"


def _car_number_is_new(assigned_at_raw: str | None, *, now: datetime) -> bool:
    """Whether to show the cosmetic "New" pill alongside an Assigned
    tile — purely decorative, doesn't affect status/color/counts."""
    if not assigned_at_raw:
        return False
    assigned_at = datetime.fromisoformat(assigned_at_raw)
    if assigned_at.tzinfo is None:
        assigned_at = assigned_at.replace(tzinfo=timezone.utc)
    return assigned_at.year == now.year and (now - assigned_at).days < CAR_NUMBER_NEW_BADGE_DAYS


def get_car_number_board(viewer_participant_id: str | None = None) -> list[dict]:
    """Every number 0-999 with its claim status, for the Car Numbers page.
    Expiry is computed lazily here from car_number_assigned_at rather than
    a cron job. A lapsed claim is also actually cleared here (not just
    hidden from the board) — the uniqueness constraint enforces whatever
    is really stored in participants.car_number, regardless of what this
    function displays, so a lapsed row left in place would still block
    anyone else from claiming that number even though the page says
    Available."""
    client = admin_client()
    rows = (
        client.table("participants")
        .select("id, display_name, car_number, car_number_assigned_at")
        .eq("is_active", True)
        .not_.is_("car_number", "null")
        .execute()
        .data
    )

    now = datetime.now(timezone.utc)
    holders: dict[int, dict] = {}
    for row in rows:
        assigned_at_raw = row.get("car_number_assigned_at")
        status = _car_number_status(assigned_at_raw, now=now)
        if status == "available":
            client.table("participants").update(
                {"car_number": None, "car_number_assigned_at": None}
            ).eq("id", row["id"]).execute()
            continue
        holders[row["car_number"]] = {
            "status": status,
            "is_new": _car_number_is_new(assigned_at_raw, now=now),
            "display_name": row["display_name"],
            "car_number_assigned_at": assigned_at_raw,
            "is_mine": row["id"] == viewer_participant_id,
        }

    board = []
    for number in range(CAR_NUMBER_COUNT):
        holder = holders.get(number)
        if holder:
            status = holder["status"]
        elif number in CAR_NUMBER_RESERVED:
            status = "reserved"
        else:
            status = "available"
        board.append(
            {
                "number": number,
                "status": status,
                "is_new": holder["is_new"] if holder else False,
                "display_name": holder["display_name"] if holder else None,
                "car_number_assigned_at": holder["car_number_assigned_at"] if holder else None,
                "is_mine": holder["is_mine"] if holder else False,
            }
        )
    return board
