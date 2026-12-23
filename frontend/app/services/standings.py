"""
League standings — Drivers' and Constructors' Championships, both
derived from sim_points_awarded rather than a materialized view (see
/docs/architecture.md on avoiding premature optimization here). Reads
go through admin_client(): participants/sim_points_awarded have RLS
enabled with no read policies, so public_client() would silently return
empty results here regardless of data — same reasoning every other
service module already uses admin_client() for.

NOTE: Constructors' Championship weighting (direct addition vs.
normalized/percentage-based) is still an open question — this currently
does direct addition as a placeholder.

HALF-SEASON BEST-9-OF-12 (league decision, in effect for the current
half-season only — see HALF_SEASON_SIM_ROUNDS below): every Sim Racing
total on the site — Drivers' and Constructors' — counts only each
participant's best HALF_SEASON_BEST_N results within that round window,
live-recomputed every week rather than settled once at the end.
"""

import math
from collections import defaultdict

from app.db.supabase_client import admin_client
from app.services.constructor_draft import get_pairs
from app.services.draft import get_season_id
from app.services.f1_schedule import get_sim_session_details_by_round, list_seasons_with_sim_results

STANDINGS_TABS = {"sim", "constructors"}

TAB_LABELS = {
    "sim": "Drivers' Championship",
    "constructors": "Constructors' Championship",
}

TAB_EMPTY_COPY = {
    "sim": "No Sim Racing points scored yet — check back once iRacing events start.",
    "constructors": "Teams haven't been paired yet — check back once the Constructor draft happens.",
}

# Seasons the league wrapped up early by admin decision (not by racing
# every round on the calendar) — their final leader still gets credited
# with the championship in the career stats below, same as any other
# concluded season. 2026 ended after round 11 of 23.
MANUALLY_CONCLUDED_SEASONS = {"2026"}

# The 12 sim rounds making up this currently-running half-season. Round
# 12 was this league's actual first sim race (the league started mid-
# season on the F1 calendar — rounds 1-11 were never raced), running
# through round 23. League decision: each participant's half-season Sim
# Racing total counts only their best HALF_SEASON_BEST_N results within
# this window, so a scheduling conflict costs at most HALF_SEASON_SIM_
# ROUNDS minus BEST_N races (currently 3) before it stops affecting
# their total at all. Not yet defined: what rule (if any) applies to a
# second half beyond round 23 — revisit this window once that's decided.
HALF_SEASON_SIM_ROUNDS = range(12, 24)
HALF_SEASON_BEST_N = 9


def _best_n_total(
    points_by_round: dict[int, float], raced_rounds: set[int], *, exclude_round: int | None = None
) -> tuple[float, set[int]]:
    """The sum of the best HALF_SEASON_BEST_N of raced_rounds that fall
    within HALF_SEASON_SIM_ROUNDS (excluding exclude_round if given —
    used to reconstruct "the total as of last round" for this-round-
    gained/rank-change, since a newly-raced round can knock a
    previously-counted one out of the top N rather than simply adding
    on top of the old total). A round outside the half-season window
    never counts at all, not even as one of the "dropped" ones. Fewer
    than HALF_SEASON_BEST_N raced rounds just all count in full — the
    drop only ever removes the worst of whatever's beyond that.

    Returns (total, dropped_rounds) — dropped_rounds is every raced,
    in-window round (other than exclude_round) that didn't make the
    cut, purely for display (e.g. struck through in the breakdown table
    so it's clear why a round doesn't count)."""
    candidates = [r for r in raced_rounds if r in HALF_SEASON_SIM_ROUNDS and r != exclude_round]
    ranked = sorted(candidates, key=lambda r: points_by_round.get(r, 0), reverse=True)
    kept = set(ranked[:HALF_SEASON_BEST_N])
    dropped = set(ranked[HALF_SEASON_BEST_N:])
    total = round(sum(points_by_round.get(r, 0) for r in kept), 1)
    return total, dropped


def _get_participants(client) -> dict[str, dict]:
    participants = client.table("participants").select("id, display_name, role, car_number").execute()
    return {p["id"]: p for p in participants.data}


def _rows_from_totals(totals: dict[str, float], participants: dict[str, dict]) -> list[dict]:
    unknown = {"display_name": "Unknown", "role": "member", "car_number": None}
    standings = [
        {
            "participant_id": pid,
            "display_name": participants.get(pid, unknown)["display_name"],
            "role": participants.get(pid, unknown)["role"],
            "car_number": participants.get(pid, unknown).get("car_number"),
            "points": round(points, 1),
        }
        for pid, points in totals.items()
    ]
    standings.sort(key=lambda row: row["points"], reverse=True)
    return standings


def get_sim_only_standings(season_id: str | None = None) -> list[dict]:
    """Drivers' Championship — each participant's half-season best-9-of-12
    Sim Racing total (see HALF_SEASON_SIM_ROUNDS), not a plain full-season
    sum. Every participant gets a row here even at 0 points (unlike the
    other 3 tabs, which only show whoever's actually scored) — someone
    who hasn't raced a round yet this season should still show up on the
    roster rather than looking like they don't exist."""
    client = admin_client()
    participants = _get_participants(client)
    breakdown, _ = get_sim_breakdown_by_participant(season_id)
    totals = {pid: 0.0 for pid in participants}
    totals.update({pid: entry["total"] for pid, entry in breakdown.items()})
    return _rows_from_totals(totals, participants)


CHAMPIONSHIP_STATUS_LABELS = {
    "clinched": "Championship clinched",
    "possible": "Still possible",
    "eliminated": "Eliminated",
}

CHAMPIONSHIP_STATUS_DETAILS = {
    "clinched": "No other driver can catch up even in their own best possible case — "
    "the championship is mathematically secured.",
    "possible": "This driver has not been mathematically eliminated. Ties and other drivers' "
    "results may affect the outcome.",
    "eliminated": "This driver can no longer catch the points leader, even in this driver's own "
    "best possible case.",
}

# Same three labels/states as the Drivers' table, just worded for a team
# rather than an individual driver — see _attach_constructor_championship_status.
CHAMPIONSHIP_STATUS_DETAILS_CONSTRUCTORS = {
    "clinched": "No other team can catch up even in their own best possible case — "
    "the championship is mathematically secured.",
    "possible": "This team has not been mathematically eliminated. Ties and other teams' "
    "results may affect the outcome.",
    "eliminated": "This team can no longer catch the points leader, even in this team's own "
    "best possible case.",
}


def _attach_championship_status(
    rows: list[dict], points_and_raced: dict[str, tuple[dict[int, float], set[int]]], round_number: int
) -> None:
    """Attaches a mathematical-elimination status to every row of
    get_sim_standings_through_round, in place, comparing each driver
    only against the standings leader (rows[0], already points-sorted)
    rather than scanning for "whichever rival is toughest" per row:
    "eliminated" (a non-leader whose own best possible final score can't
    reach the leader's current total), "clinched" (the leader, once no
    one else's best possible final score can reach the leader's current
    total either), or "possible" (neither proven yet).

    The best-case projection assumes every remaining half-season round
    (see HALF_SEASON_SIM_ROUNDS) awards MAX_POINTS_PER_ROUND — the single
    highest points total any driver has actually scored in one round
    this season, not each driver's own realistic pace — to whoever's
    being projected. That's a deliberately generous ceiling (it can only
    delay an elimination, never cause a wrong one), and it reuses
    _best_n_total as-is by just adding those hypothetical future rounds
    alongside the real ones, since the rule for picking which 9 of 12
    count doesn't care whether a round's points are real or hypothetical.

    A driver's own guaranteed floor is simply their current total (the
    `points` already on each row) — the best-9-of-12 rule means a future
    bad (or absent) result can only ever be dropped, never subtracted
    back out, so that total can't go down from here. That's also why the
    leader's own current total is a safe stand-in for "what everyone
    else has to catch": it can only hold steady or grow."""
    if not rows:
        return

    max_points_per_round = max(
        (points for points_by_round, _ in points_and_raced.values() for points in points_by_round.values()),
        default=0,
    )
    remaining_rounds = [r for r in HALF_SEASON_SIM_ROUNDS if r > round_number]
    drops_max = len(HALF_SEASON_SIM_ROUNDS) - HALF_SEASON_BEST_N

    best_possible_by_id = {}
    drops_by_id = {}
    for row in rows:
        participant_id = row["participant_id"]
        points_by_round, raced_rounds = points_and_raced[participant_id]
        _, dropped = _best_n_total(points_by_round, raced_rounds)
        drops_by_id[participant_id] = len(dropped)

        hypothetical_points = dict(points_by_round)
        for r in remaining_rounds:
            hypothetical_points[r] = max_points_per_round
        hypothetical_raced = raced_rounds | set(remaining_rounds)
        best_possible, _ = _best_n_total(hypothetical_points, hypothetical_raced)
        best_possible_by_id[participant_id] = best_possible

    leader_id = rows[0]["participant_id"]
    leader_points = rows[0]["points"]
    challengers_best_possible = max(
        (best_possible_by_id[row["participant_id"]] for row in rows if row["participant_id"] != leader_id),
        default=0,
    )

    for row in rows:
        participant_id = row["participant_id"]
        if participant_id == leader_id:
            status = "clinched" if leader_points > challengers_best_possible else "possible"
        elif best_possible_by_id[participant_id] < leader_points:
            status = "eliminated"
        else:
            status = "possible"

        row["status"] = status
        row["status_label"] = CHAMPIONSHIP_STATUS_LABELS[status]
        row["status_detail"] = CHAMPIONSHIP_STATUS_DETAILS[status]
        row["best_possible"] = best_possible_by_id[participant_id]
        row["rounds_remaining"] = len(remaining_rounds)
        row["drops_applied"] = drops_by_id[participant_id]
        row["drops_max"] = drops_max


def _attach_constructor_championship_status(rows: list[dict]) -> None:
    """Same mathematical-elimination idea as _attach_championship_status,
    just applied to each team's season_total instead of a driver's
    points. Each row's `best_possible` (already computed in
    _constructor_standings_for_round, by running every member's own
    best_possible driver total through the same blend used for
    season_total itself) is this team's ceiling, for the same reason a
    driver's own best_possible is one: the underlying best-9-of-12 rule
    means season_total can only hold steady or grow from here, never
    fall, so a team's current season_total is a safe floor for everyone
    else to have to catch. Assumes rows is already sorted by
    season_total descending (the caller sorts right before this runs)."""
    if not rows:
        return

    leader = rows[0]
    leader_points = leader["season_total"]
    challengers_best_possible = max((row["best_possible"] for row in rows[1:]), default=0)

    for row in rows:
        if row is leader:
            status = "clinched" if leader_points > challengers_best_possible else "possible"
        elif row["best_possible"] < leader_points:
            status = "eliminated"
        else:
            status = "possible"

        row["status"] = status
        row["status_label"] = CHAMPIONSHIP_STATUS_LABELS[status]
        row["status_detail"] = CHAMPIONSHIP_STATUS_DETAILS_CONSTRUCTORS[status]


def _sim_standings_for_round(
    round_number: int,
    participants: dict[str, dict],
    breakdown: dict[str, dict],
    rounds: list[int],
    session_details_by_round: dict[int, dict],
    team_by_participant: dict[str, dict],
) -> list[dict]:
    """The actual per-round computation behind get_sim_standings_through_round,
    factored out so get_sim_standings_timeline can reuse one fetch of
    participants/breakdown/session_details across every round it's asked
    for instead of re-fetching the same data once per round."""
    through_rounds = {r for r in rounds if r <= round_number}
    if not through_rounds:
        return []

    counts: dict[str, dict] = defaultdict(
        lambda: {"races": 0, "wins": 0, "podiums": 0, "poles": 0, "fastest_laps": 0,
                 "finishes": [], "starts": [], "last_finish": None, "raced_this_round": False}
    )
    for rnd, detail in session_details_by_round.items():
        if rnd not in through_rounds:
            continue
        for r in detail["results"]:
            participant_id = r.get("participant_id")
            if not participant_id:
                continue
            c = counts[participant_id]
            c["races"] += 1
            if rnd == round_number:
                c["raced_this_round"] = True
            if r["position"] is not None:
                c["finishes"].append(r["position"])
                if r["position"] == 1:
                    c["wins"] += 1
                if r["position"] <= 3:
                    c["podiums"] += 1
                if rnd == round_number:
                    c["last_finish"] = r["position"]
            if r["start_position"] is not None:
                c["starts"].append(r["start_position"])
                if r["start_position"] == 1:
                    c["poles"] += 1
            if r["is_fastest_lap"]:
                c["fastest_laps"] += 1

    rows = []
    points_and_raced: dict[str, tuple[dict[int, float], set[int]]] = {}
    for participant_id, p in participants.items():
        entry = breakdown.get(participant_id, {"points_by_round": {}, "positions_by_round": {}})
        raced_rounds = {r for r in through_rounds if entry["positions_by_round"].get(r)}
        points_by_round = {r: entry["points_by_round"].get(r, 0) for r in through_rounds}
        points_and_raced[participant_id] = (points_by_round, raced_rounds)
        total, _dropped = _best_n_total(points_by_round, raced_rounds)
        before_total, _ = _best_n_total(points_by_round, raced_rounds, exclude_round=round_number)
        c = counts.get(participant_id, {})
        finishes = c.get("finishes") or []
        starts = c.get("starts") or []
        team = team_by_participant.get(participant_id)
        rows.append({
            "participant_id": participant_id,
            "display_name": p["display_name"],
            "role": p["role"],
            "car_number": p.get("car_number"),
            "team_name": team["name"] if team else None,
            "team_logo_url": team["logo_url"] if team else None,
            "participated": c.get("raced_this_round", False),
            "points": total,
            "this_round_points": round(total - before_total, 1),
            "before_total": before_total,
            "last_finish": c.get("last_finish"),
            "wins": c.get("wins", 0),
            "podiums": c.get("podiums", 0),
            "races": c.get("races", 0),
            "poles": c.get("poles", 0),
            "fastest_laps": c.get("fastest_laps", 0),
            "avg_start": round(sum(starts) / len(starts), 1) if starts else None,
            "avg_finish": round(sum(finishes) / len(finishes), 1) if finishes else None,
        })

    rows.sort(key=lambda row: row["points"], reverse=True)
    before_rank = {
        key: i + 1
        for i, (key, _) in enumerate(
            sorted(((row["participant_id"], row["before_total"]) for row in rows), key=lambda kv: kv[1], reverse=True)
        )
    }
    for i, row in enumerate(rows):
        row["position"] = i + 1
        row["rank_change"] = before_rank[row["participant_id"]] - (i + 1)
        del row["before_total"]

    _attach_championship_status(rows, points_and_raced, round_number)
    return rows


def _fetch_sim_standings_inputs(
    season_id: str | None,
) -> tuple[dict[str, dict], dict[str, dict], list[int], dict[int, dict], dict[str, dict]] | None:
    """The data _sim_standings_for_round needs, fetched once regardless
    of how many rounds it'll be asked to compute — None if there's
    nothing to compute (no season)."""
    if not season_id:
        return None
    client = admin_client()
    participants = {
        p["id"]: p
        for p in client.table("participants")
        .select("id, display_name, role, car_number")
        .eq("is_active", True)
        .execute()
        .data
    }
    breakdown, rounds = get_sim_breakdown_by_participant(season_id)
    session_details_by_round = get_sim_session_details_by_round(season_id)
    # Each driver's team, for the Drivers' table's Team column — a driver
    # not yet paired into a constructor (get_pairs only returns formed
    # pairs) just gets no team_name/team_logo_url, same as an inactive
    # participant getting no row at all elsewhere in this module.
    team_by_participant = {}
    for pair in get_pairs(season_id):
        team_name = pair["name"] or pair["member_names"]
        for member in pair["members"]:
            team_by_participant[member["id"]] = {"name": team_name, "logo_url": pair["logo_url"]}
    return participants, breakdown, rounds, session_details_by_round, team_by_participant


def get_sim_standings_through_round(season_id: str | None, round_number: int) -> list[dict]:
    """Drivers' Championship standings as they stood immediately after
    one specific round — same half-season best-9-of-12 total as
    get_sim_only_standings (see HALF_SEASON_SIM_ROUNDS/_best_n_total),
    just recomputed using only rounds up to and including round_number
    rather than the full season-to-date. Powers the results page's
    "Drivers' Championship After This Round" box, so an older round's
    page keeps showing the table as it looked at the time rather than
    silently reflecting rounds raced since.

    Every active roster participant gets a row here, even one who didn't
    race round_number itself ("participated": False — the template greys
    these out, same reasoning as a round's own "DNS" entries). This
    specifically means absent from round_number, not "has no results
    anywhere through round_number" — someone who raced an earlier round
    but sat this one out still keeps their accumulated points/stats, just
    dimmed, since the point is flagging who was/wasn't on this round's
    grid, not whether they have a season history yet. this_round_points/
    rank_change compare against the total/rank as of the round immediately
    before round_number, same reconstruction-via-before-total reasoning as
    _attach_round_metrics (a newly-raced round can knock a previously-
    counted one out of the top 9, so it's not just last round's raw
    points subtracted back out)."""
    inputs = _fetch_sim_standings_inputs(season_id)
    if inputs is None:
        return []
    return _sim_standings_for_round(round_number, *inputs)


def get_sim_standings_timeline(season_id: str | None, round_numbers: list[int]) -> dict[int, list[dict]]:
    """{round_number: get_sim_standings_through_round(season_id, round_number)}
    for every round in round_numbers — fetches participants/breakdown/
    session-details once and reuses them for every round, rather than
    the N redundant fetches calling get_sim_standings_through_round in a
    loop would cost. Powers the landing page's "Change Round" picker,
    which needs every completed round's table ready to show instantly
    (no per-click round trip)."""
    if not round_numbers:
        return {}
    inputs = _fetch_sim_standings_inputs(season_id)
    if inputs is None:
        return {rn: [] for rn in round_numbers}
    return {rn: _sim_standings_for_round(rn, *inputs) for rn in round_numbers}


def _constructor_standings_for_round(
    round_number: int,
    pairs: list[dict],
    sim_breakdown: dict[str, dict],
    driver_rows_through: dict[str, dict],
) -> list[dict]:
    """The actual per-round computation behind
    get_constructor_standings_through_round, factored out so
    get_constructor_standings_timeline can reuse one fetch of pairs/
    sim_breakdown/driver_rows_through across every round instead of
    re-fetching (and re-deriving driver standings) once per round."""
    rows = []
    for pair in pairs:
        member_ids = [m["id"] for m in pair["members"]]

        race_scorers = []
        for pid in member_ids:
            entry = sim_breakdown.get(pid)
            positions = entry["positions_by_round"].get(round_number) if entry else None
            if not positions:
                continue
            race_scorers.append(
                {
                    "participant_id": pid,
                    "points": entry["points_by_round"].get(round_number, 0),
                    "position": positions[0],
                }
            )
        race_score = round(constructor_round_points([m["points"] for m in race_scorers]), 1)
        top_race_scorer_id = (
            max(race_scorers, key=lambda m: m["points"])["participant_id"] if len(race_scorers) > 1 else None
        )
        race_scorer_by_id = {m["participant_id"]: m for m in race_scorers}

        season_total = round(
            constructor_round_points([driver_rows_through.get(pid, {}).get("points", 0) for pid in member_ids]), 1
        )
        # Ceiling for the championship-status check below: each member's
        # own best_possible final score (set by _attach_championship_status
        # on driver_rows_through) run through the same blend used for
        # season_total itself — i.e. "if every member hit their own best
        # possible case, what would this team's season_total be".
        best_possible = round(
            constructor_round_points(
                [driver_rows_through.get(pid, {}).get("best_possible", 0) for pid in member_ids]
            ),
            1,
        )
        drops_applied = sum(driver_rows_through.get(pid, {}).get("drops_applied", 0) for pid in member_ids)
        drops_max = sum(driver_rows_through.get(pid, {}).get("drops_max", 0) for pid in member_ids)
        rounds_remaining = next(
            (driver_rows_through[pid]["rounds_remaining"] for pid in member_ids if pid in driver_rows_through),
            0,
        )

        members = []
        for member in pair["members"]:
            pid = member["id"]
            scorer = race_scorer_by_id.get(pid)
            members.append(
                {
                    "display_name": member["display_name"],
                    "car_number": member.get("car_number"),
                    "participated": scorer is not None,
                    "race_position": scorer["position"] if scorer else None,
                    "race_points": scorer["points"] if scorer else None,
                    "is_averaged": len(race_scorers) > 2 and pid != top_race_scorer_id,
                    "season_points": driver_rows_through.get(pid, {}).get("points", 0),
                }
            )

        rows.append(
            {
                "id": pair["id"],
                "display_name": pair["name"] or pair["member_names"],
                "logo_url": pair["logo_url"],
                "color": pair.get("color"),
                "race_score": race_score,
                "season_total": season_total,
                "best_possible": best_possible,
                "drops_applied": drops_applied,
                "drops_max": drops_max,
                "rounds_remaining": rounds_remaining,
                "members": members,
            }
        )

    rows.sort(key=lambda row: row["season_total"], reverse=True)
    for i, row in enumerate(rows):
        row["position"] = i + 1
    _attach_constructor_championship_status(rows)
    return rows


def get_constructor_standings_through_round(season_id: str | None, round_number: int) -> list[dict]:
    """Constructors' Championship standings as they stood immediately
    after one specific round — the results page's "Constructors'
    Championship After This Round" box, same "frozen at the time"
    reasoning as get_sim_standings_through_round.

    Two different totals per pair, both via constructor_round_points
    (top scorer's in full, the rest averaged in — see its docstring):
    `race_score` blends each member's raw points for round_number only
    (the literal single-race blend, like discord_webhooks.py's recap),
    while `season_total` blends each member's own half-season best-9
    total as of round_number (see get_sim_standings_through_round) —
    matching get_constructor_standings but frozen at round_number
    instead of the full season-to-date. A member absent from
    round_number itself is left out of the race_score blend entirely
    (mirrors compute_constructor_round_details, not shown at 0), but
    still contributes their own season_total since that's unaffected by
    this one round."""
    if not season_id:
        return []
    pairs = get_pairs(season_id)
    if not pairs:
        return []

    sim_breakdown, _ = get_sim_breakdown_by_participant(season_id)
    driver_rows_through = {
        row["participant_id"]: row for row in get_sim_standings_through_round(season_id, round_number)
    }
    return _constructor_standings_for_round(round_number, pairs, sim_breakdown, driver_rows_through)


def get_constructor_standings_timeline(season_id: str | None, round_numbers: list[int]) -> dict[int, list[dict]]:
    """{round_number: get_constructor_standings_through_round(season_id, round_number)}
    for every round in round_numbers — same one-fetch-reused-across-every-
    round reasoning as get_sim_standings_timeline, built on top of it
    rather than calling get_sim_standings_through_round in its own loop."""
    if not round_numbers:
        return {}
    if not season_id:
        return {rn: [] for rn in round_numbers}
    pairs = get_pairs(season_id)
    if not pairs:
        return {rn: [] for rn in round_numbers}

    sim_breakdown, _ = get_sim_breakdown_by_participant(season_id)
    drivers_timeline = get_sim_standings_timeline(season_id, round_numbers)
    return {
        rn: _constructor_standings_for_round(
            rn, pairs, sim_breakdown, {row["participant_id"]: row for row in drivers_timeline[rn]}
        )
        for rn in round_numbers
    }


def _ordinal(n: int) -> str:
    """1 -> "1st", 2 -> "2nd", 11 -> "11th", 22 -> "22nd", etc."""
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _participant_season_sim_counts(participant_id: str, season_id: str) -> dict:
    """Raw per-round counts for one participant in one season — races
    entered, wins, podiums, poles (start_position 1), top 5s, fastest
    laps, incidents (iRacing's own incident-point total, summed across
    every race — not a DNF count), plus that season's best finish/grid.
    Shared by get_participant_sim_stats (just the current season) and
    get_participant_career_sim_stats (summed across every season with
    real results)."""
    counts = {
        "races_entered": 0,
        "wins": 0,
        "podiums": 0,
        "poles": 0,
        "top5s": 0,
        "fastest_laps": 0,
        "incidents": 0,
        "best_finish": None,
        "best_grid": None,
    }
    for detail in get_sim_session_details_by_round(season_id).values():
        row = next((r for r in detail["results"] if r["participant_id"] == participant_id), None)
        if not row:
            continue
        counts["races_entered"] += 1
        if row["position"] is not None:
            if counts["best_finish"] is None or row["position"] < counts["best_finish"]:
                counts["best_finish"] = row["position"]
            if row["position"] == 1:
                counts["wins"] += 1
            if row["position"] <= 3:
                counts["podiums"] += 1
            if row["position"] <= 5:
                counts["top5s"] += 1
        if row["start_position"] is not None:
            if counts["best_grid"] is None or row["start_position"] < counts["best_grid"]:
                counts["best_grid"] = row["start_position"]
            if row["start_position"] == 1:
                counts["poles"] += 1
        if row["is_fastest_lap"]:
            counts["fastest_laps"] += 1
        counts["incidents"] += row["incidents"] or 0
    return counts


def get_participant_sim_stats(participant_id: str, season_id: str | None) -> dict:
    """This season's Sim Racing record for one participant — position/
    points from the Drivers' Championship standings (best-9-of-12, same
    as the standings page), plus this season's race-by-race counts.
    season_position is already ordinal-formatted ("1st", "2nd", ...);
    both are None if the season has no sim data at all. The counts are
    always real numbers, just 0 for someone who hasn't raced yet."""
    season_position = None
    season_points = None
    for i, row in enumerate(get_sim_only_standings(season_id)):
        if row["participant_id"] == participant_id:
            season_position = _ordinal(i + 1)
            season_points = row["points"]
            break

    counts = _participant_season_sim_counts(participant_id, season_id) if season_id else None
    counts = counts or {
        "races_entered": 0, "wins": 0, "podiums": 0, "poles": 0, "top5s": 0, "fastest_laps": 0,
        "incidents": 0, "best_finish": None, "best_grid": None,
    }

    return {
        "season_position": season_position,
        "season_points": season_points,
        "races_entered": counts["races_entered"],
        "wins": counts["wins"],
        "podiums": counts["podiums"],
        "poles": counts["poles"],
        "top5s": counts["top5s"],
        "fastest_laps": counts["fastest_laps"],
        "incidents": counts["incidents"],
        "best_finish": counts["best_finish"],
        "best_grid": counts["best_grid"],
    }


def get_participant_race_history(participant_id: str, season_id: str | None) -> list[dict]:
    """One season's round-by-round Sim Racing record for one participant,
    oldest round first — powers the Driver detail page's race history
    table and points-by-round chart. Rounds the participant didn't enter
    are omitted entirely rather than shown as a blank row. `points` is
    that round's raw site-scoring award (sim_points_awarded); `standings_points`
    is the cumulative best-9-of-12 blended total through that round —
    identical to what the Drivers' Championship table would show for
    this round via its own "Change Round" picker (get_sim_standings_timeline).
    These two numbers diverge once the half-season drop rule starts
    discarding a result, which is expected, not a bug."""
    if not season_id:
        return []

    session_details = get_sim_session_details_by_round(season_id)
    entries = []
    for round_number, detail in session_details.items():
        row = next((r for r in detail["results"] if r["participant_id"] == participant_id), None)
        if not row:
            continue
        entries.append(
            {
                "round_number": round_number,
                "track": detail["track"],
                "position": row["position"],
                "start_position": row["start_position"],
                "status": row["status"],
                "incidents": row["incidents"],
                "is_fastest_lap": row["is_fastest_lap"],
                "points": row["awarded_points"],
            }
        )
    entries.sort(key=lambda e: e["round_number"])

    round_numbers = [e["round_number"] for e in entries]
    timeline = get_sim_standings_timeline(season_id, round_numbers)
    for e in entries:
        standing_row = next(
            (r for r in timeline.get(e["round_number"], []) if r["participant_id"] == participant_id),
            None,
        )
        e["standings_points"] = standing_row["points"] if standing_row else None

    return entries


def get_participant_career_sim_stats(participant_id: str) -> dict:
    """All-time Sim Racing record for one participant, summed across
    every season with real sim results (see list_seasons_with_sim_results)
    — not scoped to the current season the way get_participant_sim_stats
    is. Only one season exists today, so this mostly mirrors that
    season's numbers for now; it'll genuinely diverge once a second
    season's results exist. "championships" counts seasons this
    participant led the Drivers' Championship (get_sim_only_standings)
    outright at the *final* standings — our equivalent of the real
    page's World Championships. There's no per-season "concluded" flag
    in the database, so this treats every season except the newest (by
    year) as finished — the newest is always the one currently being
    raced, so crowning its current leader here would claim a title
    before the season's actually over — except for MANUALLY_CONCLUDED_SEASONS,
    which the league ended early by admin decision rather than by racing
    out the calendar."""
    seasons_with_sim = list_seasons_with_sim_results()
    latest_season = max(seasons_with_sim, key=int) if seasons_with_sim else None

    races_entered = wins = podiums = poles = fastest_laps = incidents = championships = 0
    career_points = 0.0
    best_finish = None
    best_grid = None

    for season_name in seasons_with_sim:
        season_id = get_season_id(season_name)
        if not season_id:
            continue

        standings = get_sim_only_standings(season_id)
        for i, row in enumerate(standings):
            if row["participant_id"] == participant_id:
                career_points += row["points"]
                if i == 0 and (season_name != latest_season or season_name in MANUALLY_CONCLUDED_SEASONS):
                    championships += 1
                break

        counts = _participant_season_sim_counts(participant_id, season_id)
        races_entered += counts["races_entered"]
        wins += counts["wins"]
        podiums += counts["podiums"]
        poles += counts["poles"]
        fastest_laps += counts["fastest_laps"]
        incidents += counts["incidents"]
        if counts["best_finish"] is not None and (best_finish is None or counts["best_finish"] < best_finish):
            best_finish = counts["best_finish"]
        if counts["best_grid"] is not None and (best_grid is None or counts["best_grid"] < best_grid):
            best_grid = counts["best_grid"]

    return {
        "races_entered": races_entered,
        "career_points": round(career_points, 1),
        "best_finish": best_finish,
        "podiums": podiums,
        "best_grid": best_grid,
        "poles": poles,
        "wins": wins,
        "championships": championships,
        "incidents": incidents,
    }


def get_team_sim_stats(pair: dict, season_id: str | None) -> dict:
    """This season's Sim Racing record for one constructor pair —
    position/points from the Constructors' standings (get_constructor_standings,
    the same blended half-season best-9-of-12 score the Constructors'
    Championship tab shows), plus this season's raw race-by-race counts
    summed across every one of the team's members. Mirrors
    get_participant_sim_stats field-for-field so the Team detail page
    can reuse the same stats-grid markup as the Driver detail page."""
    season_position = None
    season_points = None
    if season_id:
        for i, row in enumerate(get_constructor_standings(season_id)):
            if row["id"] == pair["id"]:
                season_position = _ordinal(i + 1)
                season_points = row["points"]
                break

    races_entered = wins = podiums = poles = top5s = fastest_laps = incidents = 0
    if season_id:
        for member in pair["members"]:
            counts = _participant_season_sim_counts(member["id"], season_id)
            races_entered += counts["races_entered"]
            wins += counts["wins"]
            podiums += counts["podiums"]
            poles += counts["poles"]
            top5s += counts["top5s"]
            fastest_laps += counts["fastest_laps"]
            incidents += counts["incidents"]

    return {
        "season_position": season_position,
        "season_points": season_points,
        "races_entered": races_entered,
        "wins": wins,
        "podiums": podiums,
        "poles": poles,
        "top5s": top5s,
        "fastest_laps": fastest_laps,
        "incidents": incidents,
    }


def get_team_career_sim_stats(team_name: str) -> dict:
    """All-time Sim Racing record for a real-F1 team slot (e.g. "Red Bull
    Racing"), summed across every league season where some constructor
    pair carried that name — keyed by name rather than by roster, the
    same way the team's logo/colors are (see CONSTRUCTOR_LOGOS), since a
    season's draft can pair different people under the same team name.
    "championships" counts every *concluded* season (every season except
    the newest, by year, plus MANUALLY_CONCLUDED_SEASONS — see
    get_participant_career_sim_stats for why) this team name topped the
    Constructors' standings outright."""
    seasons_with_sim = list_seasons_with_sim_results()
    latest_season = max(seasons_with_sim, key=int) if seasons_with_sim else None

    races_entered = wins = podiums = poles = fastest_laps = incidents = championships = 0
    career_points = 0.0
    best_finish = None
    best_grid = None

    for season_name in seasons_with_sim:
        season_id = get_season_id(season_name)
        if not season_id:
            continue

        pair = next((p for p in get_pairs(season_id) if p["name"] == team_name), None)
        if not pair:
            continue

        for i, row in enumerate(get_constructor_standings(season_id)):
            if row["id"] == pair["id"]:
                career_points += row["points"]
                if i == 0 and (season_name != latest_season or season_name in MANUALLY_CONCLUDED_SEASONS):
                    championships += 1
                break

        for member in pair["members"]:
            counts = _participant_season_sim_counts(member["id"], season_id)
            races_entered += counts["races_entered"]
            wins += counts["wins"]
            podiums += counts["podiums"]
            poles += counts["poles"]
            fastest_laps += counts["fastest_laps"]
            incidents += counts["incidents"]
            if counts["best_finish"] is not None and (best_finish is None or counts["best_finish"] < best_finish):
                best_finish = counts["best_finish"]
            if counts["best_grid"] is not None and (best_grid is None or counts["best_grid"] < best_grid):
                best_grid = counts["best_grid"]

    return {
        "races_entered": races_entered,
        "career_points": round(career_points, 1),
        "best_finish": best_finish,
        "podiums": podiums,
        "best_grid": best_grid,
        "poles": poles,
        "wins": wins,
        "championships": championships,
        "incidents": incidents,
    }


def _get_sim_results_by_round(
    client, season_id: str
) -> tuple[dict[str, dict[int, float]], dict[str, dict[int, int]], list[int]]:
    """(points_by_participant, positions_by_participant, rounds), each
    participant-keyed dict mapping ff_round_number -> that round's value.
    Shared by get_sim_breakdown_by_participant and
    get_constructor_breakdown_by_team below — both need the same raw
    per-round sim results, just grouped differently afterward."""
    events = (
        client.table("race_events")
        .select("id, ff_round_number")
        .eq("season_id", season_id)
        .eq("is_superseded", False)
        .execute()
        .data
    )
    round_by_event = {e["id"]: e["ff_round_number"] for e in events if e["ff_round_number"] is not None}
    rounds = sorted(set(round_by_event.values()))
    if not rounds:
        return {}, {}, []

    points_rows = (
        client.table("sim_points_awarded").select("participant_id, points, race_event_id").execute().data
    )
    position_rows = (
        client.table("race_results")
        .select("participant_id, finish_position, race_event_id")
        .execute()
        .data
    )

    points_by_participant: dict[str, dict[int, float]] = defaultdict(dict)
    for row in points_rows:
        rnd = round_by_event.get(row["race_event_id"])
        if rnd is not None:
            points_by_participant[row["participant_id"]][rnd] = row["points"]

    positions_by_participant: dict[str, dict[int, int]] = defaultdict(dict)
    for row in position_rows:
        participant_id = row["participant_id"]
        rnd = round_by_event.get(row["race_event_id"])
        if participant_id and rnd is not None:
            positions_by_participant[participant_id][rnd] = row["finish_position"]

    return points_by_participant, positions_by_participant, rounds


def get_sim_breakdown_by_participant(season_id: str | None) -> tuple[dict[str, dict], list[int]]:
    """Per-round sim points/finish position for every participant's own
    results — feeds the Drivers' Championship standings page's per-
    member dropdown, the same interaction as the Fantasy tab's per-
    driver breakdown table but with a single "driver" row (themselves),
    since Drivers' scores each racer on their own sim results, not a
    drafted pair.

    `total` is each participant's half-season best-9-of-12 total (see
    HALF_SEASON_SIM_ROUNDS/_best_n_total), not a plain sum of
    points_by_round — `dropped_rounds` flags which raced rounds didn't
    make their best 9, for display. `before_total` is the same best-9
    total recomputed as of the round before the latest one, so
    _attach_round_metrics can work out this round's gain/rank-change
    correctly even though a new round can knock a previously-counted
    one out of the top 9 rather than simply adding on top.

    Returns ({participant_id: {"points_by_round": {round_number:
    points}, "positions_by_round": {round_number: [finish_position]},
    "dropped_rounds", "before_total", "total"}}, rounds) — `rounds` is
    every ff_round_number with a scored (non-superseded) race_event this
    season, ascending."""
    if not season_id:
        return {}, []
    client = admin_client()
    points_by_participant, positions_by_participant, rounds = _get_sim_results_by_round(client, season_id)
    if not rounds:
        return {}, []

    latest_round = max(rounds)
    breakdown: dict[str, dict] = {}
    for participant_id in set(points_by_participant) | set(positions_by_participant):
        points_by_round = {
            rnd: points_by_participant.get(participant_id, {}).get(rnd, 0) for rnd in rounds
        }
        positions_by_round = {
            rnd: (
                [positions_by_participant[participant_id][rnd]]
                if rnd in positions_by_participant.get(participant_id, {})
                else []
            )
            for rnd in rounds
        }
        raced_rounds = {r for r, positions in positions_by_round.items() if positions}
        total, dropped_rounds = _best_n_total(points_by_round, raced_rounds)
        before_total, _ = _best_n_total(points_by_round, raced_rounds, exclude_round=latest_round)
        breakdown[participant_id] = {
            "points_by_round": points_by_round,
            "positions_by_round": positions_by_round,
            "dropped_rounds": dropped_rounds,
            "before_total": before_total,
            "total": total,
        }

    return breakdown, rounds


def get_constructor_breakdown_by_team(season_id: str | None) -> tuple[dict[str, list[dict]], list[int]]:
    """Per-round sim points/finish position for every constructor team's
    own members — feeds the Constructors' standings page's per-team
    dropdown, the same interaction as Fantasy/Drivers' but with one
    "driver" row per team member.

    Each member's own `total`/`before_total`/`dropped_rounds` are their
    individual half-season best-9-of-12 figures (see
    get_sim_breakdown_by_participant) — identical to what they'd see on
    their own Drivers' Championship row. A team's actual standings total
    (see get_constructor_standings/constructor_round_points) blends
    those totals once — top scorer's in full, the rest averaged — not a
    per-round blend anymore, so `total_is_averaged` flags a non-top
    member on this league's one 3-person team at the whole-total level
    (a 2-person team's "everyone but the top scorer" is just the other
    member, unchanged, so marking it would be noise). `rank` is each
    member's 0-indexed position sorted by total descending (0 = top
    scorer), unconditional on team size — used to pick a team's
    primary/secondary/tertiary livery color per member's bar on the
    Team Breakdown chart; ties keep pair["constructor_members"]'s own
    (alphabetical) order."""
    if not season_id:
        return {}, []
    sim_breakdown, rounds = get_sim_breakdown_by_participant(season_id)
    if not rounds:
        return {}, []

    empty_entry = {
        "points_by_round": {rnd: 0 for rnd in rounds},
        "positions_by_round": {rnd: [] for rnd in rounds},
        "dropped_rounds": set(),
        "before_total": 0,
        "total": 0,
    }

    pairs = get_pairs(season_id)
    breakdown: dict[str, list[dict]] = {}
    for pair in pairs:
        member_ids = [m["participant_id"] for m in pair["constructor_members"]]
        member_totals = {pid: sim_breakdown.get(pid, empty_entry)["total"] for pid in member_ids}
        top_pid = max(member_totals, key=member_totals.get) if member_totals else None
        ranked_ids = sorted(member_ids, key=lambda pid: member_totals[pid], reverse=True)
        rank_by_pid = {pid: i for i, pid in enumerate(ranked_ids)}

        members_breakdown = []
        for member in pair["constructor_members"]:
            pid = member["participant_id"]
            entry = sim_breakdown.get(pid, empty_entry)
            members_breakdown.append(
                {
                    **entry,
                    "full_name": member["participants"]["display_name"],
                    "car_number": member["participants"].get("car_number"),
                    "photo_url": None,
                    "logo_url": None,
                    "total_is_averaged": len(member_ids) > 2 and pid != top_pid,
                    "rank": rank_by_pid[pid],
                }
            )
        breakdown[pair["id"]] = members_breakdown

    return breakdown, rounds


def round_half_up(value: float) -> int:
    """Standard round-to-nearest, ties rounding up (unlike Python's
    built-in round(), which rounds ties to even) — e.g. 13.5 -> 14, not
    12.5's usual "round to even" surprise. Only ever applied to
    non-negative point totals here."""
    return math.floor(value + 0.5)


def constructor_round_points(scores: list[float]) -> float:
    """Blends a team's score from its members' scores: the top scorer's
    counts in full, plus the average of everyone else's, rounded to the
    nearest whole point (see round_half_up). For a 2-person team this is
    just a plain sum — averaging one remaining score with itself is that
    score. For this league's one 3-person team, it means no member's
    result is ever fully discarded the way an earlier "best 2 of 3" rule
    allowed; a weak score from either non-top scorer still pulls the
    total down somewhat, just softened by averaging rather than dropped
    outright.

    Despite the name, this isn't only used per-round anymore: standings.
    get_constructor_standings reuses it once on each member's final
    half-season best-9-of-12 total (see HALF_SEASON_SIM_ROUNDS) rather
    than per individual round — the formula's the same either way, it
    doesn't care what the numbers represent. discord_webhooks.py's
    single-race Discord recap still calls it the original, literal
    per-round way."""
    if not scores:
        return 0.0
    ranked = sorted(scores, reverse=True)
    top, rest = ranked[0], ranked[1:]
    if not rest:
        return top
    return top + round_half_up(sum(rest) / len(rest))


def get_constructor_standings(season_id: str | None) -> list[dict]:
    """Constructors' Championship — each formed pair's combined
    half-season best-9-of-12 Sim Racing total (see HALF_SEASON_SIM_ROUNDS):
    each member's own best-9 total, blended via constructor_round_points
    (top scorer's in full, the rest averaged in). One row per pair; a
    pair shows once formed even at 0 points. Empty only before the
    constructor draft has paired anyone."""
    if not season_id:
        return []
    sim_breakdown, _ = get_sim_breakdown_by_participant(season_id)
    pairs = get_pairs(season_id)

    standings = [
        {
            "id": pair["id"],
            "display_name": pair["name"] or pair["member_names"],
            "role": None,
            "points": round(
                constructor_round_points(
                    [
                        sim_breakdown.get(m["participant_id"], {}).get("total", 0)
                        for m in pair["constructor_members"]
                    ]
                ),
                1,
            ),
            "logo_url": pair["logo_url"],
            "color": pair.get("color"),
            "secondary_color": pair.get("secondary_color"),
            "tertiary_color": pair.get("tertiary_color"),
        }
        for pair in pairs
    ]
    standings.sort(key=lambda row: row["points"], reverse=True)
    return standings


def _entry_before_total(driver: dict, latest_round: int | None) -> float:
    """A driver_breakdown entry's total as of the round before
    latest_round — used by _attach_round_metrics to work out this
    round's point gain without a separate history/snapshot table.

    A sim-derived entry (a Drivers' Championship row, the Overall tab's
    "Sim Racing" sub-entry, a Constructors' team member) carries an
    explicit before_total already (see get_sim_breakdown_by_participant)
    — the half-season best-9-of-12 rule means a newly-raced round can
    knock a previously-counted one out of the top 9 rather than simply
    adding on top of the old total, so a plain subtraction would be
    wrong for those. Anything else (a drafted Fantasy F1 driver,
    unaffected by that rule) falls back to a plain subtraction."""
    if "before_total" in driver:
        return driver["before_total"]
    if latest_round is None:
        return driver["total"]
    return driver["total"] - driver["points_by_round"].get(latest_round, 0)


def _entry_cumulative_at(driver: dict, upto_round: int) -> float:
    """A driver_breakdown entry's total using only rounds up to and
    including upto_round — same idea as _entry_before_total, generalized
    to any round boundary rather than just "the round before latest".
    Feeds the points-progression chart, so a sim-derived entry replays
    the half-season best-9-of-12 rule (see _best_n_total) at each round
    rather than a naive running sum — otherwise the chart would show a
    number the live standings never actually showed at that point."""
    points_by_round = driver["points_by_round"]
    if "before_total" in driver:  # sim-derived entry — best-9-of-12 aware
        raced_rounds = {r for r, positions in driver["positions_by_round"].items() if positions}
        candidates = {r for r in raced_rounds if r <= upto_round}
        return _best_n_total(points_by_round, candidates)[0]
    return round(sum(v for r, v in points_by_round.items() if r <= upto_round), 1)


def get_points_progression(rows: list[dict], rounds: list[int]) -> list[dict]:
    """Cumulative points per row at each round in `rounds` — feeds the
    Championship points-progression line chart on the Drivers',
    Fantasy, and Overall tabs (Constructors' gets its own chart; see
    the standings-charts.js side). Each row's value at a given round is
    the sum of its driver_breakdown entries' own cumulative totals at
    that round (see _entry_cumulative_at), so the chart's last point
    always matches the number the standings row is currently showing.

    Returns [{"label": display_name, "car_number": ..., "participant_id":
    ..., "points": [one value per round in `rounds`, in order]}, ...] —
    `participant_id` lets the page correlate a line back to that row's
    own dropdown (see standings-charts.js's focus-on-expand behavior)."""
    return [
        {
            "label": row["display_name"],
            "car_number": row.get("car_number"),
            "participant_id": row.get("participant_id"),
            "points": [
                round(sum(_entry_cumulative_at(driver, r) for driver in row["driver_breakdown"]), 1)
                for r in rounds
            ],
        }
        for row in rows
    ]


def _attach_round_metrics(rows: list[dict], rounds: list[int], key_field: str = "participant_id") -> None:
    """Attaches this_round_points, gap_to_leader, and rank_change to
    every row, in place — shared by all 4 tabs' dropdowns. Each row's
    total as of the round before latest_round is reconstructed by
    summing (or, for Constructors' rows, blending — see
    constructor_round_points) every driver_breakdown entry's own
    before-total (see _entry_before_total), rather than subtracting the
    latest round's raw points back out directly — the two aren't always
    the same once the half-season best-9-of-12 rule is involved.

    before_totals/rank_change/gap_to_leader deliberately keep blending
    every rostered member regardless of whether they raced latest_round
    — that reflects the team's real prior standings, no-show member
    included. this_round_points is corrected afterward for Constructors'
    rows only (see _attach_fair_constructor_round_credit) since it's a
    different question ("what did the team earn this round") that a
    no-show should stay out of entirely, not drag down as a scored 0."""
    if not rows:
        return
    latest_round = max(rounds) if rounds else None
    leader_points = rows[0]["points"]
    before_totals = {}
    for row in rows:
        entry_befores = [_entry_before_total(driver, latest_round) for driver in row["driver_breakdown"]]
        before_total = constructor_round_points(entry_befores) if key_field == "id" else sum(entry_befores)
        before_totals[row[key_field]] = before_total
        row["this_round_points"] = round(row["points"] - before_total, 1)

    if key_field == "id":
        _attach_fair_constructor_round_credit(rows, latest_round)

    before_rank = {
        key: i + 1
        for i, (key, _) in enumerate(sorted(before_totals.items(), key=lambda kv: kv[1], reverse=True))
    }
    for i, row in enumerate(rows):
        row["gap_to_leader"] = round(leader_points - row["points"], 1)
        row["rank_change"] = before_rank[row[key_field]] - (i + 1)


def _attach_fair_constructor_round_credit(rows: list[dict], latest_round: int | None) -> None:
    """Overwrites this_round_points for Constructors' rows so a member
    who has no result at all for latest_round (a no-show — an empty
    positions_by_round entry, not just a bad finish) is excluded from
    that round's blend entirely, rather than folded in as a scored 0.

    The plain before/after blend above double-counts a no-show's
    unchanged total on both sides of the subtraction, which softens the
    round's credit even for teammates who did race — e.g. one member
    sitting a round out shouldn't dilute what the other member(s)
    actually earned, the way averaging in a genuinely weak (but real)
    result is supposed to. Re-blending using only the members who
    raced latest_round gives every present member's result full credit,
    same as it would for a 2-person team missing nobody.

    Only this display metric changes — rank_change/gap_to_leader still
    come from the real, full-roster blend above, since those describe
    the team's actual standing, not one round's credit."""
    if latest_round is None:
        return
    for row in rows:
        raced = [d for d in row["driver_breakdown"] if d["positions_by_round"].get(latest_round)]
        if not raced:
            continue
        current = constructor_round_points([d["total"] for d in raced])
        before = constructor_round_points([_entry_before_total(d, latest_round) for d in raced])
        row["this_round_points"] = round(current - before, 1)


def get_standings_rows(tab: str, season_id: str | None) -> tuple[list[dict], list[dict]]:
    """Returns (rows, progression) — `progression` feeds the Drivers'
    tab's points-progression line chart (see get_points_progression);
    Constructors' gets [] here since its chart (a per-team member
    breakdown, not a progression) is built straight from `rows`'
    driver_breakdown in the template instead."""
    if tab == "sim":
        rows = get_sim_only_standings(season_id)
        if season_id and rows:
            # Per-round dropdown on the Drivers' tab, same interaction as
            # the Fantasy tab's — one "driver" row (themselves) instead
            # of two drafted drivers, since a sim racer scores on their
            # own results.
            breakdown_by_participant, rounds = get_sim_breakdown_by_participant(season_id)
            for row in rows:
                # Falls back to an all-zero entry for a participant who
                # hasn't raced a round yet this season (get_sim_only_
                # standings still gives them a 0-point row) — otherwise
                # their dropdown would show as empty instead of "0 every
                # round", and their own name wouldn't appear in it.
                entry = breakdown_by_participant.get(row["participant_id"]) or {
                    "points_by_round": {rnd: 0 for rnd in rounds},
                    "positions_by_round": {rnd: [] for rnd in rounds},
                    "dropped_rounds": set(),
                    "before_total": 0,
                    "total": 0,
                }
                row["driver_breakdown"] = [
                    {**entry, "full_name": row["display_name"], "photo_url": None, "logo_url": None}
                ]
                row["breakdown_rounds"] = rounds
                row["sprint_rounds"] = set()
            _attach_round_metrics(rows, rounds)
            return rows, get_points_progression(rows, rounds)
        return rows, []
    if tab == "constructors":
        rows = get_constructor_standings(season_id)
        if season_id and rows:
            # Per-round dropdown on the Constructors' tab — one "driver"
            # row per team member, same interaction as Fantasy/Drivers'.
            breakdown_by_team, rounds = get_constructor_breakdown_by_team(season_id)
            for row in rows:
                row["driver_breakdown"] = breakdown_by_team.get(row["id"], [])
                row["breakdown_rounds"] = rounds
                row["sprint_rounds"] = set()
            _attach_round_metrics(rows, rounds, key_field="id")
        return rows, []
    return [], []
