"""League-wide statistics for the Stats page (stats.html) — unlike every
other stats/standings module in this app, these aggregate across every
season of Formula Tour at once rather than one season/round at a time,
since the whole point of this page is "how has the league performed
across its whole history," not a per-season breakdown.
"""

from __future__ import annotations

from collections import defaultdict

from app.db.supabase_client import admin_client
from app.services.f1_schedule import (
    _format_lap_seconds,
    _parse_lap_time_seconds,
    compute_season_award_tallies,
)
from app.services.participants import list_all_participants


def _parse_interval_seconds(raw: str | None) -> float | None:
    """"-1:06.791" -> 66.791, "-00.000" (the leader) -> 0.0, "-2 L" (lapped
    — no time-gap equivalent) -> None. See _format_interval in
    iracing_ingest.py for how this raw string is produced on import."""
    if not raw:
        return None
    text = raw.lstrip("-")
    if text.endswith(" L"):
        return None
    return _parse_lap_time_seconds(text)


def _avg(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def compute_league_performance_stats() -> dict:
    """One set of league-wide numbers spanning every non-superseded race
    this league has ever imported, across every season — each race
    contributes one data point to each metric (e.g. one P1-P2 gap, one
    qualifying spread), and the metric shown is the average of those
    per-race data points. A metric a given race can't answer (too few
    classified finishers for a Top-10 Spread, nobody set a qualifying
    time, etc.) just doesn't contribute a data point for that race,
    rather than being counted as zero."""
    client = admin_client()
    season_ids = [s["id"] for s in client.table("seasons").select("id").execute().data]
    if not season_ids:
        return _empty_stats()

    events = (
        client.table("race_events")
        .select("id")
        .in_("season_id", season_ids)
        .eq("is_superseded", False)
        .execute()
        .data
    )
    event_ids = [e["id"] for e in events]
    total_races = len(event_ids)
    if not event_ids:
        return _empty_stats()

    results = (
        client.table("race_results")
        .select(
            "race_event_id, iracing_cust_id, is_ai, finish_position, start_position, "
            "interval, incidents, laps_led, qualify_time"
        )
        .in_("race_event_id", event_ids)
        .execute()
        .data
    )

    by_race: dict[str, list[dict]] = defaultdict(list)
    for row in results:
        by_race[row["race_event_id"]].append(row)

    drivers = len({row["iracing_cust_id"] for row in results if not row["is_ai"]})

    grid_sizes = []
    incident_free_shares = []
    incidents_per_driver = []
    p1_p2_gaps = []
    positions_gained_totals = []
    top10_spreads = []
    qualifying_gaps = []
    lap_leader_counts = []

    for race_rows in by_race.values():
        grid_sizes.append(len(race_rows))

        incidents = [r["incidents"] for r in race_rows if r["incidents"] is not None]
        if incidents:
            incident_free_shares.append(100 * sum(1 for i in incidents if i == 0) / len(incidents))
            incidents_per_driver.append(sum(incidents) / len(incidents))

        gains = [
            r["start_position"] - r["finish_position"]
            for r in race_rows
            if r["start_position"] is not None and r["finish_position"] is not None
        ]
        if gains:
            positions_gained_totals.append(sum(g for g in gains if g > 0))

        by_finish = {r["finish_position"]: r for r in race_rows if r["finish_position"] is not None}
        p2_gap = _parse_interval_seconds(by_finish[2]["interval"]) if 2 in by_finish else None
        if p2_gap is not None:
            p1_p2_gaps.append(p2_gap)

        # "Top 10" scaled down to whatever this race's own field size
        # supports (P10, or the last classified finisher in a smaller
        # field) — most races in this league's history have well under
        # 10 classified finishers.
        if by_finish:
            last_top10_pos = min(10, max(by_finish))
            if last_top10_pos >= 2:
                spread = _parse_interval_seconds(by_finish[last_top10_pos]["interval"])
                if spread is not None:
                    top10_spreads.append(spread)

        quali_times = [t for t in (_parse_lap_time_seconds(r["qualify_time"]) for r in race_rows) if t is not None]
        if len(quali_times) >= 2:
            qualifying_gaps.append(max(quali_times) - min(quali_times))

        lap_leader_counts.append(sum(1 for r in race_rows if r["laps_led"]))

    return {
        "drivers": drivers,
        "total_races": total_races,
        "avg_grid_size": _avg(grid_sizes),
        "incident_free_share": _avg(incident_free_shares),
        "incidents_per_driver": _avg(incidents_per_driver),
        "avg_p1_p2_gap": _format_lap_seconds(_avg(p1_p2_gaps)),
        "avg_positions_gained": _avg(positions_gained_totals),
        "top10_spread": _format_lap_seconds(_avg(top10_spreads)),
        "qualifying_gap": _format_lap_seconds(_avg(qualifying_gaps)),
        "avg_lap_leaders": _avg(lap_leader_counts),
    }


def compute_participation_stats() -> dict:
    """Two views of who has actually shown up to race, across every
    season: a chronological per-race unique-driver count (Unique
    Participation) and a career races-attended leaderboard (Participation
    Rank). AI entries are excluded from both — this is about real
    drivers' turnout, not field-filler count."""
    client = admin_client()
    seasons = client.table("seasons").select("id, name").execute().data
    season_name_by_id = {s["id"]: s["name"] for s in seasons}
    season_ids = list(season_name_by_id)
    empty = {"unique_participation": {"labels": [], "values": []}, "participation_rank": []}
    if not season_ids:
        return empty

    events = (
        client.table("race_events")
        .select("id, season_id, start_time, ff_round_number")
        .in_("season_id", season_ids)
        .eq("is_superseded", False)
        .order("start_time")
        .execute()
        .data
    )
    event_ids = [e["id"] for e in events]
    if not event_ids:
        return empty

    results = (
        client.table("race_results")
        .select("race_event_id, iracing_cust_id")
        .in_("race_event_id", event_ids)
        .eq("is_ai", False)
        .execute()
        .data
    )

    drivers_by_race: dict[str, set[int]] = defaultdict(set)
    race_count_by_cust_id: dict[int, int] = defaultdict(int)
    for row in results:
        drivers_by_race[row["race_event_id"]].add(row["iracing_cust_id"])
        race_count_by_cust_id[row["iracing_cust_id"]] += 1

    labels = []
    values = []
    for event in events:
        drivers = drivers_by_race.get(event["id"])
        if not drivers:
            continue
        season_name = season_name_by_id.get(event["season_id"], "")
        round_label = f"R{event['ff_round_number']}" if event["ff_round_number"] else "R?"
        labels.append(f"{season_name} {round_label}".strip())
        values.append(len(drivers))

    cust_id_to_name = {
        p["iracing_cust_id"]: p["display_name"]
        for p in list_all_participants()
        if p["iracing_cust_id"] is not None
    }
    participation_rank = sorted(
        (
            {"display_name": cust_id_to_name.get(cust_id, "Unknown"), "races": count}
            for cust_id, count in race_count_by_cust_id.items()
        ),
        key=lambda row: row["races"],
        reverse=True,
    )

    return {
        "unique_participation": {"labels": labels, "values": values},
        "participation_rank": participation_rank,
    }


def compute_racing_quality_stats() -> dict:
    """Per-race trends across the league's full history, for the Racing
    Quality section's two line charts: each race's average incident
    count per driver, and that race's P1-P2 finish gap — the same two
    per-race data points compute_league_performance_stats averages into
    one overall number, charted here race-by-race instead. Either
    series can skip a race its own metric has no answer for (same "just
    doesn't contribute a data point" rule as the league-performance
    averages), so the two series don't necessarily share every label."""
    client = admin_client()
    seasons = client.table("seasons").select("id, name").execute().data
    season_name_by_id = {s["id"]: s["name"] for s in seasons}
    season_ids = list(season_name_by_id)
    empty = {"incidents_per_driver": {"labels": [], "values": []}, "p1_p2_gap": {"labels": [], "values": []}}
    if not season_ids:
        return empty

    events = (
        client.table("race_events")
        .select("id, season_id, start_time, ff_round_number")
        .in_("season_id", season_ids)
        .eq("is_superseded", False)
        .order("start_time")
        .execute()
        .data
    )
    event_ids = [e["id"] for e in events]
    if not event_ids:
        return empty

    results = (
        client.table("race_results")
        .select("race_event_id, finish_position, incidents, interval")
        .in_("race_event_id", event_ids)
        .eq("is_ai", False)
        .execute()
        .data
    )

    by_race: dict[str, list[dict]] = defaultdict(list)
    for row in results:
        by_race[row["race_event_id"]].append(row)

    incident_labels, incident_values = [], []
    gap_labels, gap_values = [], []
    for event in events:
        race_rows = by_race.get(event["id"])
        if not race_rows:
            continue
        season_name = season_name_by_id.get(event["season_id"], "")
        round_label = f"R{event['ff_round_number']}" if event["ff_round_number"] else "R?"
        label = f"{season_name} {round_label}".strip()

        incidents = [r["incidents"] for r in race_rows if r["incidents"] is not None]
        if incidents:
            incident_labels.append(label)
            incident_values.append(round(sum(incidents) / len(incidents), 2))

        by_finish = {r["finish_position"]: r for r in race_rows if r["finish_position"] is not None}
        p2_gap = _parse_interval_seconds(by_finish[2]["interval"]) if 2 in by_finish else None
        if p2_gap is not None:
            gap_labels.append(label)
            gap_values.append(round(p2_gap, 3))

    return {
        "incidents_per_driver": {"labels": incident_labels, "values": incident_values},
        "p1_p2_gap": {"labels": gap_labels, "values": gap_values},
    }


def compute_podium_counts() -> list[dict]:
    """How many P1-P3 finishes each driver has across every season —
    sorted descending for the Results and Achievements section's Podium
    Count bar chart."""
    client = admin_client()
    season_ids = [s["id"] for s in client.table("seasons").select("id").execute().data]
    if not season_ids:
        return []

    events = (
        client.table("race_events")
        .select("id")
        .in_("season_id", season_ids)
        .eq("is_superseded", False)
        .execute()
        .data
    )
    event_ids = [e["id"] for e in events]
    if not event_ids:
        return []

    results = (
        client.table("race_results")
        .select("iracing_cust_id")
        .in_("race_event_id", event_ids)
        .eq("is_ai", False)
        .lte("finish_position", 3)
        .execute()
        .data
    )

    podium_counts: dict[int, int] = defaultdict(int)
    for row in results:
        podium_counts[row["iracing_cust_id"]] += 1

    cust_id_to_name = {
        p["iracing_cust_id"]: p["display_name"]
        for p in list_all_participants()
        if p["iracing_cust_id"] is not None
    }
    return sorted(
        (
            {"display_name": cust_id_to_name.get(cust_id, "Unknown"), "podiums": count}
            for cust_id, count in podium_counts.items()
        ),
        key=lambda row: row["podiums"],
        reverse=True,
    )


def compute_award_breakdown() -> list[dict]:
    """League-wide award tallies for the Results and Achievements
    section's Award Breakdown widget — compute_season_award_tallies's
    own "all_time" scope already scans every season with results, so
    the season argument it takes is ignored here."""
    return compute_season_award_tallies(0, "all_time")


def compute_league_rankings() -> list[dict]:
    """One row per driver who has ever raced in the league, every season
    combined — for the League Rankings section's sortable table. Poles
    and Fastest Laps reuse compute_award_breakdown's own per-category
    tallies (joined by display name) rather than re-deriving "who had
    the fastest lap" here too, so the two sections' numbers can't drift
    apart from two independently-written definitions of the same thing.
    Sorted by wins descending (the table's own default sort) for the
    no-JS/pre-render case — league_rankings_table.js re-sorts client-side
    from there."""
    client = admin_client()
    season_ids = [s["id"] for s in client.table("seasons").select("id").execute().data]
    if not season_ids:
        return []

    events = (
        client.table("race_events")
        .select("id")
        .in_("season_id", season_ids)
        .eq("is_superseded", False)
        .execute()
        .data
    )
    event_ids = [e["id"] for e in events]
    if not event_ids:
        return []

    results = (
        client.table("race_results")
        .select("iracing_cust_id, finish_position, incidents, laps_led, status")
        .in_("race_event_id", event_ids)
        .eq("is_ai", False)
        .execute()
        .data
    )

    by_cust_id: dict[int, list[dict]] = defaultdict(list)
    for row in results:
        by_cust_id[row["iracing_cust_id"]].append(row)

    participants_by_cust_id = {
        p["iracing_cust_id"]: p for p in list_all_participants() if p["iracing_cust_id"] is not None
    }

    poles_by_name: dict[str, int] = {}
    fastest_laps_by_name: dict[str, int] = {}
    for entry in compute_award_breakdown():
        if entry["category"] == "pole_position":
            poles_by_name = {row["driver_name"]: row["count"] for row in entry["rankings"]}
        elif entry["category"] == "fastest_lap":
            fastest_laps_by_name = {row["driver_name"]: row["count"] for row in entry["rankings"]}

    rankings = []
    for cust_id, rows in by_cust_id.items():
        participant = participants_by_cust_id.get(cust_id)
        display_name = participant["display_name"] if participant else "Unknown"
        starts = len(rows)
        finishes = [r["finish_position"] for r in rows if r["finish_position"] is not None]
        incidents = [r["incidents"] for r in rows if r["incidents"] is not None]
        wins = sum(1 for p in finishes if p == 1)
        rankings.append(
            {
                "display_name": display_name,
                "car_number": participant["car_number"] if participant else None,
                "participant_id": participant["id"] if participant else None,
                "starts": starts,
                "wins": wins,
                "top5": sum(1 for p in finishes if p <= 5),
                "top10": sum(1 for p in finishes if p <= 10),
                "win_pct": round(100 * wins / starts, 1) if starts else 0.0,
                "avg_finish": round(sum(finishes) / len(finishes), 2) if finishes else None,
                "poles": poles_by_name.get(display_name, 0),
                "avg_inc": round(sum(incidents) / len(incidents), 2) if incidents else None,
                "laps_led": sum(r["laps_led"] for r in rows),
                "fastest_laps": fastest_laps_by_name.get(display_name, 0),
                "dnfs": sum(1 for r in rows if r["status"] != "Running"),
            }
        )

    rankings.sort(key=lambda row: row["wins"], reverse=True)
    return rankings


def _empty_stats() -> dict:
    return {
        "drivers": 0,
        "total_races": 0,
        "avg_grid_size": None,
        "incident_free_share": None,
        "incidents_per_driver": None,
        "avg_p1_p2_gap": None,
        "avg_positions_gained": None,
        "top10_spread": None,
        "qualifying_gap": None,
        "avg_lap_leaders": None,
    }
