"""
Track metadata (iracing_tracks) — is_paid/turns/lap_distance_mi, each
keyed by track name (expected to match f1_schedule.py's iracing_track
column, split to its base name — see _split_track_name — before
lookup). Reads go through public_client() (iracing_tracks has a public
read policy, same as seasons); writes use admin_client() since the
admin hub's Race & Track Data section is the only place this table is
edited from.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.db.supabase_client import admin_client, public_client


def list_tracks() -> list[dict]:
    """Every track, alphabetical — for the admin Track Data table."""
    return public_client().table("iracing_tracks").select("*").order("name").execute().data


def get_track(name: str) -> dict | None:
    result = public_client().table("iracing_tracks").select("*").eq("name", name).execute()
    return result.data[0] if result.data else None


def upsert_track(
    name: str, *, is_paid: bool, turns: int | None, lap_distance_mi: float | None
) -> dict:
    """Creates a new track row or edits an existing one, keyed by name
    (the table's own primary key) — so re-submitting the admin form for
    a track that already exists corrects it in place."""
    result = (
        admin_client()
        .table("iracing_tracks")
        .upsert(
            {
                "name": name,
                "is_paid": is_paid,
                "turns": turns,
                "lap_distance_mi": lap_distance_mi,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        .execute()
    )
    return result.data[0]
