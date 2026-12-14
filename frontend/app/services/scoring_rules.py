"""
Scoring rules — the position -> points mapping used by Sim Racing
scoring (app/services/iracing_ingest.py). Lives in `scoring_rules`
(versioned, so historical `sim_points_awarded` rows stay reproducible
even after the scale changes) rather than being hardcoded —
`seed_scoring_rules` writes it, `get_active_points_table` reads it back.

Split out of the old fantasy_scoring.py (now removed along with the rest
of the Fantasy Championship) since this part — the generic scoring_rules
table reader/writer — was never fantasy-specific; it's keyed by
`rule_type` and Sim Racing ('sim_racing') is the only rule_type left.
"""

from __future__ import annotations

from app.db.supabase_client import admin_client

NASCAR_RULE_VERSION = "nascar-v2-scaled"
DEFAULT_RULE_TYPE = "sim_racing"
DEFAULT_GRID_SIZE = 22
DEFAULT_WIN_BONUS = 2


def nascar_points_table(
    grid_size: int = DEFAULT_GRID_SIZE, win_bonus: int = DEFAULT_WIN_BONUS
) -> dict[int, float]:
    """1st = grid_size; 2nd = grid_size - win_bonus; every position after
    that drops by 1, floored at 1 point (every classified finisher scores,
    same NASCAR-inspired shape as before but proportional to the actual
    grid size instead of NASCAR's own ~40-car numbers)."""
    table = {1: float(grid_size)}
    second_place = grid_size - win_bonus
    for position in range(2, grid_size + 1):
        table[position] = max(1.0, float(second_place - (position - 2)))
    return table


class ScoringRulesNotSeededError(Exception):
    pass


class MultipleActiveScoringRuleVersionsError(Exception):
    pass


def build_scoring_rule_rows(
    season_id: str,
    *,
    rule_type: str = DEFAULT_RULE_TYPE,
    version: str = NASCAR_RULE_VERSION,
    grid_size: int = DEFAULT_GRID_SIZE,
    win_bonus: int = DEFAULT_WIN_BONUS,
) -> list[dict]:
    """One row per position, shaped for a `scoring_rules` insert/upsert."""
    return [
        {
            "season_id": season_id,
            "rule_type": rule_type,
            "version": version,
            "position": position,
            "points": points,
            "is_active": True,
        }
        for position, points in nascar_points_table(grid_size, win_bonus).items()
    ]


def points_for_position(position: int | None, points_table: dict[int, float]) -> float:
    if position is None:
        return 0.0
    return points_table.get(position, 0.0)


def _points_table_from_rule_rows(rows: list[dict]) -> tuple[dict[int, float], str]:
    if not rows:
        raise ScoringRulesNotSeededError("No active scoring rules for this season.")
    versions = {row["version"] for row in rows}
    if len(versions) > 1:
        raise MultipleActiveScoringRuleVersionsError(
            f"Multiple active scoring rule versions found: {sorted(versions)}"
        )
    table = {row["position"]: float(row["points"]) for row in rows}
    return table, versions.pop()


def seed_scoring_rules(
    season_id: str,
    *,
    version: str = NASCAR_RULE_VERSION,
    grid_size: int = DEFAULT_GRID_SIZE,
    win_bonus: int = DEFAULT_WIN_BONUS,
    rule_type: str = DEFAULT_RULE_TYPE,
    dry_run: bool = False,
) -> list[dict]:
    """Upserts the position->points table for `version`, deletes any rows
    beyond `grid_size` left over from a previous seed of this *same*
    version with a larger grid (upsert alone never removes rows outside
    what it's given), then deactivates every other version for this
    (season, rule_type) so exactly one is ever active. Re-running with the
    same version and grid_size is a safe no-op; a rules change is a new
    version string + an explicit re-score — past sim_points_awarded rows
    keep whatever scoring_rule_version they were calculated under,
    untouched here."""
    rows = build_scoring_rule_rows(
        season_id, rule_type=rule_type, version=version, grid_size=grid_size, win_bonus=win_bonus
    )
    if dry_run:
        return rows

    client = admin_client()
    client.table("scoring_rules").upsert(
        rows, on_conflict="season_id,rule_type,version,position"
    ).execute()
    client.table("scoring_rules").delete().eq("season_id", season_id).eq(
        "rule_type", rule_type
    ).eq("version", version).gt("position", grid_size).execute()
    client.table("scoring_rules").update({"is_active": False}).eq(
        "season_id", season_id
    ).eq("rule_type", rule_type).neq("version", version).execute()
    return rows


def get_active_points_table(
    season_id: str, *, rule_type: str = DEFAULT_RULE_TYPE
) -> tuple[dict[int, float], str]:
    client = admin_client()
    rows = (
        client.table("scoring_rules")
        .select("position, points, version")
        .eq("season_id", season_id)
        .eq("rule_type", rule_type)
        .eq("is_active", True)
        .execute()
        .data
    )
    return _points_table_from_rule_rows(rows)
