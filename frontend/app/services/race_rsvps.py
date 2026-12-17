"""
Race RSVPs — members mark whether they're going/not going/unsure for an
upcoming Formula Tour race, from the Schedule page's Next Race card.

Keyed on (season, round_number, participant_id) rather than FKing to
race_events, because a race_events row only exists once results are
imported (its id comes from the CSV export filename) — RSVPing only
makes sense before that happens. See team_events.py's event_rsvps for
the same upsert-on-change pattern this mirrors.

Reads/writes go through admin_client() — every caller here is a route
that already verified the requester via the signed session cookie.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.db.supabase_client import admin_client

VALID_RSVP_STATUSES = {"going", "not_going", "unsure"}

_SELECT_WITH_PARTICIPANT = "status, participant_id, participants(display_name, role, car_number)"


class InvalidRsvpStatusError(ValueError):
    pass


def set_race_rsvp(season: int, round_number: int, participant_id: str, status: str) -> dict:
    if status not in VALID_RSVP_STATUSES:
        raise InvalidRsvpStatusError(f"{status!r} isn't a valid RSVP status.")
    client = admin_client()
    result = (
        client.table("race_rsvps")
        .upsert(
            {
                "season": season,
                "round_number": round_number,
                "participant_id": participant_id,
                "status": status,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            on_conflict="season,round_number,participant_id",
        )
        .execute()
    )
    return result.data[0]


def get_race_rsvp_summary(season: int, round_number: int, viewer_participant_id: str | None = None) -> dict:
    """{"going": [...], "not_going": [...], "unsure": [...]} (participant
    dicts with display_name/role/car_number for role_badge/number-badge)
    plus viewer_status (the caller's own current pick, None if unset or
    anonymous)."""
    client = admin_client()
    rows = (
        client.table("race_rsvps")
        .select(_SELECT_WITH_PARTICIPANT)
        .eq("season", season)
        .eq("round_number", round_number)
        .execute()
        .data
    )
    grouped: dict[str, list[dict]] = {status: [] for status in VALID_RSVP_STATUSES}
    viewer_status = None
    for row in rows:
        grouped[row["status"]].append(row["participants"])
        if viewer_participant_id and row["participant_id"] == viewer_participant_id:
            viewer_status = row["status"]
    grouped["viewer_status"] = viewer_status
    return grouped
