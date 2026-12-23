import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from postgrest.exceptions import APIError

from app.services.constructor_draft import get_pairs
from app.services.draft import (
    CONSTRUCTOR_LOGOS,
    LEAGUE_TIMEZONE,
    car_image_url_for_team,
    color_for_team,
    compute_draft_countdown,
    get_active_season_name,
    get_season,
    get_season_id,
    logo_url_for_team,
    secondary_color_for_team,
    short_team_name,
)
from app.services.f1_schedule import (
    compute_season_award_tallies,
    compute_track_records,
    get_season_timeline,
    get_sim_session_details_by_round,
    get_upcoming_races,
    list_seasons_with_sim_results,
    track_short_name,
)
from app.services.league_stats import (
    compute_award_breakdown,
    compute_league_performance_stats,
    compute_league_rankings,
    compute_participation_stats,
    compute_podium_counts,
    compute_racing_quality_stats,
)
from app.services.participants import (
    CAR_NUMBER_COUNT,
    CAR_NUMBER_RESERVED,
    get_car_number_board,
    get_participant,
    parse_iracing_cust_id,
    participant_photo_url,
    update_participant,
)
from app.services.race_rsvps import (
    InvalidRsvpStatusError,
    get_race_rsvp_summary,
    set_race_rsvp,
)
from app.services.scoring_rules import (
    MultipleActiveScoringRuleVersionsError,
    ScoringRulesNotSeededError,
    get_active_points_table,
)
from app.services.standings import (
    get_constructor_standings,
    get_constructor_standings_through_round,
    get_constructor_standings_timeline,
    get_participant_career_sim_stats,
    get_participant_race_history,
    get_participant_sim_stats,
    get_sim_only_standings,
    get_sim_standings_through_round,
    get_sim_standings_timeline,
    get_team_career_sim_stats,
    get_team_sim_stats,
)
from app.services.team_events import list_upcoming_events

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
templates.env.filters["short_team_name"] = short_team_name

def _current_season() -> int:
    """Whatever season the admin Seasons section has flagged active —
    the site-wide default wherever no season was explicitly chosen."""
    return int(get_active_season_name())


@router.get("/")
async def dashboard(request: Request):
    current_season = _current_season()
    season_id = get_season_id(str(current_season))

    # Each of these is its own independent Supabase round trip, and none
    # of them depend on each other's result — sequentially, that's several
    # network calls
    # back to back on every homepage load, which is exactly why it used
    # to take 6-10 seconds. Firing them concurrently instead means the
    # page waits on however long the *slowest* one takes, not the sum
    # of all of them. asyncio.to_thread since these are all plain
    # synchronous calls (sync Supabase/httpx clients), same pattern
    # CurrentUserMiddleware already uses for the same reason.
    (
        sim_standings,
        constructor_standings,
        upcoming_races,
        upcoming_team_events,
    ) = await asyncio.gather(
        asyncio.to_thread(get_sim_only_standings, season_id),
        asyncio.to_thread(get_constructor_standings, season_id),
        asyncio.to_thread(get_upcoming_races, current_season),
        asyncio.to_thread(list_upcoming_events),
    )
    next_race = upcoming_races[0] if upcoming_races else None
    next_team_event = upcoming_team_events[0] if upcoming_team_events else None

    now = datetime.now(timezone.utc)
    next_race_countdown = compute_draft_countdown(next_race["sim_datetime"], now) if next_race else None
    # Once next_race's sim race has actually happened, the countdown
    # clamps to 0 same as any other expired countdown — but "Starting
    # any moment" reads wrong at that point if we already have real
    # results for it (round's done, not about to start), so the card
    # swaps in "Sim Race Complete" instead. See stat_card_countdown's
    # soon_label param.
    next_race_results_uploaded = False
    if next_race and season_id:
        sim_details_by_round = await asyncio.to_thread(get_sim_session_details_by_round, season_id)
        next_race_results_uploaded = next_race["round_number"] in sim_details_by_round

    # The real F1 race — separate from the sim race above (same round,
    # same day, just earlier in the day: the sim race runs that same
    # Sunday evening, after the real race). Jolpica
    # gives every round a real start time, past and future, so this is
    # actual data, not an assumed one like the team event's 6 PM.
    # Converted to the league's own Eastern timezone (same as the sim
    # race and team event targets) rather than left in Jolpica's raw
    # UTC — the countdown math itself doesn't change (a duration is the
    # same regardless of which timezone the two ends are expressed in),
    # but this keeps all three targets consistently Eastern-anchored.
    next_f1_countdown = None
    next_f1_countdown_target = None
    if next_race:
        f1_race_datetime_et = next_race["race_datetime"].astimezone(LEAGUE_TIMEZONE)
        next_f1_countdown = compute_draft_countdown(f1_race_datetime_et, now)
        next_f1_countdown_target = f1_race_datetime_et.isoformat()

    # list_upcoming_events already attaches countdown/countdown_target to
    # every event (see team_events.py::event_countdown_target) — the
    # same 6 PM ET convention the /schedule page's own next-event card
    # uses, computed in one place instead of each caller picking its own
    # assumed start hour.
    next_team_event_countdown = next_team_event["countdown"] if next_team_event else None
    next_team_event_countdown_target = next_team_event["countdown_target"] if next_team_event else None

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "sim_racing_leader": sim_standings[0] if sim_standings and sim_standings[0]["points"] > 0 else None,
            "constructor_leader": constructor_standings[0] if constructor_standings and constructor_standings[0]["points"] > 0 else None,
            "next_race": next_race,
            "next_race_countdown": next_race_countdown,
            "next_race_results_uploaded": next_race_results_uploaded,
            "next_f1_countdown": next_f1_countdown,
            "next_f1_countdown_target": next_f1_countdown_target,
            "next_team_event": next_team_event,
            "next_team_event_countdown": next_team_event_countdown,
            "next_team_event_countdown_target": next_team_event_countdown_target,
        },
    )


@router.get("/formula-tour")
def formula_tour_landing(request: Request):
    # The nav's Formula Tour box is a dropdown-only trigger now, but old
    # links/bookmarks to the bare URL should still land somewhere real.
    return RedirectResponse("/formula-tour/how-it-works")


@router.get("/formula-tour/how-it-works")
def formula_tour_how_it_works(request: Request):
    return templates.TemplateResponse(request, "ft_how_it_works.html", {})


@router.get("/signups")
def signups(request: Request):
    # Placeholder — linked from the nav's Racing dropdown, content TBD.
    return templates.TemplateResponse(request, "signups.html", {})


@router.get("/stats")
def stats(request: Request):
    return templates.TemplateResponse(
        request,
        "stats.html",
        {
            "league_performance": compute_league_performance_stats(),
            "participation": compute_participation_stats(),
            "podium_counts": compute_podium_counts(),
            "award_breakdown": compute_award_breakdown(),
            "racing_quality": compute_racing_quality_stats(),
            "league_rankings": compute_league_rankings(),
        },
    )


@router.get("/series/formula-tour")
def ft_landing(request: Request, season: int | None = None):
    seasons, selected_season = _resolve_active_season(season)
    races = get_season_timeline(int(selected_season))
    next_sim_race = next((r for r in races if r["is_next_sim_race"]), None)
    now = datetime.now(timezone.utc)
    sim_countdown = compute_draft_countdown(next_sim_race["sim_datetime"], now) if next_sim_race else None
    sim_race_complete = bool(next_sim_race and next_sim_race.get("sim_session_detail"))
    viewer_participant_id = (request.state.current_user or {}).get("participant_id")
    next_race_rsvp = (
        get_race_rsvp_summary(int(selected_season), next_sim_race["round_number"], viewer_participant_id)
        if next_sim_race
        else None
    )

    # "After this round" standings (same tables/macros as the results
    # page's championship boxes) for every completed round of whichever
    # season is selected, so the landing page's "Change Round" picker
    # can switch between them instantly with no per-click round trip —
    # unlike the old standalone Standings page/tab, this also isn't
    # locked to the active season, so browsing a past season's landing
    # page shows that season's own history rather than today's.
    completed_rounds = sorted(
        r["round_number"] for r in races if r["sim_session_detail"] and r["sim_session_detail"]["results"]
    )
    latest_round = completed_rounds[-1] if completed_rounds else None
    race_by_round = {r["round_number"]: r for r in races}
    standings_season_id = get_season_id(str(selected_season))
    drivers_timeline = get_sim_standings_timeline(standings_season_id, completed_rounds)
    constructors_timeline = get_constructor_standings_timeline(standings_season_id, completed_rounds)

    # Points by Round chart (Drivers' box only) — pivots the timeline we
    # already computed above (each round's cumulative "points" total per
    # driver) into one running-total series per driver, plus three raw
    # (non-cumulative) per-round series pulled straight from that round's
    # own race results — start position, finish position, and incidents
    # — for the chart's Points/Start/Finish/Incidents metric toggle.
    # Ordered by final-standings position (not insertion order) so the
    # chart's "Top 10" filter has an unambiguous meaning: the first 10
    # entries in this list are the current top 10, regardless of which
    # round the "Change Round" picker has selected.
    drivers_points_chart = []
    if latest_round is not None:
        points_by_round_and_participant = {
            rn: {row["participant_id"]: row["points"] for row in drivers_timeline[rn]} for rn in completed_rounds
        }
        results_by_round_and_participant = {
            rn: {r["participant_id"]: r for r in race_by_round[rn]["sim_session_detail"]["results"]}
            for rn in completed_rounds
        }
        for row in drivers_timeline[latest_round]:
            pid = row["participant_id"]
            drivers_points_chart.append(
                {
                    "display_name": row["display_name"],
                    "car_number": row.get("car_number"),
                    "points": [points_by_round_and_participant[rn][pid] for rn in completed_rounds],
                    "start": [
                        results_by_round_and_participant[rn].get(pid, {}).get("start_position")
                        for rn in completed_rounds
                    ],
                    "finish": [
                        results_by_round_and_participant[rn].get(pid, {}).get("position")
                        for rn in completed_rounds
                    ],
                    "incidents": [
                        results_by_round_and_participant[rn].get(pid, {}).get("incidents")
                        for rn in completed_rounds
                    ],
                }
            )

    # "Your Season" card — the signed-in viewer's own season-to-date
    # record, iRacing-member-site-style. Always full season-to-date
    # (not tied to the round picker above), and only shown once the
    # viewer has actually raced at least one round this season — stays
    # hidden entirely for a season with no results yet (e.g. 2027 before
    # it starts) rather than showing an all-zero card.
    your_season = None
    if viewer_participant_id and latest_round is not None:
        sim_stats = get_participant_sim_stats(viewer_participant_id, standings_season_id)
        standings_row = next(
            (row for row in drivers_timeline[latest_round] if row["participant_id"] == viewer_participant_id),
            None,
        )
        if sim_stats["races_entered"] and standings_row:
            season_row = get_season(standings_season_id)
            track_parts = (race_by_round[latest_round].get("iracing_track") or "TBD").split(" — ")
            race_history = get_participant_race_history(viewer_participant_id, standings_season_id)
            for r in race_history:
                r["track"] = track_short_name(r["track"]) or r["track"]
            constructor_row = next(
                (
                    row
                    for row in constructors_timeline.get(latest_round, [])
                    if row["display_name"] == standings_row["team_name"]
                ),
                None,
            )
            your_season = {
                "display_name": standings_row["display_name"],
                "car_number": standings_row["car_number"],
                "team_name": standings_row["team_name"],
                "team_logo_url": standings_row["team_logo_url"],
                "team_position": constructor_row["position"] if constructor_row else None,
                "position": standings_row["position"],
                "rank_change": standings_row["rank_change"],
                "incidents_per_race": round(sim_stats["incidents"] / sim_stats["races_entered"], 1),
                "best_start": sim_stats["best_grid"],
                "best_finish": sim_stats["best_finish"],
                "car_image": season_row["car_image"] if season_row else None,
                "race_history": race_history,
                "latest_round_track": track_parts[0],
            }

    # Points by Round chart (Constructors' box) — same cumulative-total
    # idea as the Drivers' chart above, just one series (season_total)
    # and no metric/driver-filter toggle, since there's nothing else to
    # switch between and only a handful of teams.
    constructors_points_chart = []
    if latest_round is not None:
        season_total_by_round_and_team = {
            rn: {row["id"]: row["season_total"] for row in constructors_timeline[rn]} for rn in completed_rounds
        }
        for row in constructors_timeline[latest_round]:
            team_id = row["id"]
            constructors_points_chart.append(
                {
                    "display_name": row["display_name"],
                    "logo_url": row.get("logo_url"),
                    "color": row.get("color"),
                    "points": [season_total_by_round_and_team[rn][team_id] for rn in completed_rounds],
                }
            )

    return templates.TemplateResponse(
        request,
        "ft_landing.html",
        {
            "seasons": seasons,
            "season": selected_season,
            "races": races,
            "next_sim_race": next_sim_race,
            "sim_countdown": sim_countdown,
            "sim_race_complete": sim_race_complete,
            "now": now,
            "can_rsvp": bool(viewer_participant_id),
            "next_race_rsvp": next_race_rsvp,
            "completed_rounds": completed_rounds,
            "latest_round": latest_round,
            "race_by_round": race_by_round,
            "total_rounds": len(races),
            "drivers_timeline": drivers_timeline,
            "constructors_timeline": constructors_timeline,
            "drivers_points_chart": drivers_points_chart,
            "constructors_points_chart": constructors_points_chart,
            "your_season": your_season,
        },
    )


@router.get("/formula-tour/schedule")
def ft_schedule_redirect(request: Request):
    query = request.url.query
    return RedirectResponse(f"/series/formula-tour{'?' + query if query else ''}", status_code=301)


CAR_NUMBER_STATUSES = ("available", "assigned", "expiring")


def _car_number_board_context(board: list[dict]) -> dict:
    groups = [
        {"label": f"{start}-{start + 99}", "numbers": board[start : start + 100]}
        for start in range(0, CAR_NUMBER_COUNT, 100)
    ]
    counts = {"all": len(board)}
    for status in CAR_NUMBER_STATUSES:
        counts[status] = sum(1 for row in board if row["status"] == status)
    return {"groups": groups, "counts": counts}


@router.get("/formula-tour/car-numbers")
def ft_car_numbers(request: Request):
    participant_id = (request.state.current_user or {}).get("participant_id")
    board = get_car_number_board(participant_id)
    return templates.TemplateResponse(
        request,
        "ft_car_numbers.html",
        {"season": _current_season(), "error": None, **_car_number_board_context(board)},
    )


@router.post("/formula-tour/car-numbers/claim")
def ft_car_numbers_claim(request: Request, number: int = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    participant_id = request.state.current_user.get("participant_id")
    if not participant_id:
        return RedirectResponse("/")
    if not 0 <= number <= 999:
        raise HTTPException(status_code=400, detail="Car number must be between 0 and 999.")

    participant = get_participant(participant_id)
    error = None
    if number in CAR_NUMBER_RESERVED and participant.get("car_number") != number:
        board = get_car_number_board(participant_id)
        return templates.TemplateResponse(
            request,
            "ft_car_numbers.html",
            {
                "season": _current_season(),
                "error": "That number is reserved and isn't available to claim yet.",
                **_car_number_board_context(board),
            },
        )
    try:
        update_participant(
            participant_id,
            display_name=participant["display_name"],
            iracing_display_name=participant.get("iracing_display_name"),
            iracing_cust_id=participant.get("iracing_cust_id"),
            car_number=number,
            renew_car_number=True,
        )
    except APIError as exc:
        error = (
            "That number was just taken — pick another."
            if exc.code == "23505"
            else "Couldn't claim that number — please try again."
        )

    board = get_car_number_board(participant_id)
    return templates.TemplateResponse(
        request,
        "ft_car_numbers.html",
        {"season": _current_season(), "error": error, **_car_number_board_context(board)},
    )


def _points_table_or_empty(season_id: str | None, rule_type: str) -> list[tuple[int, float]]:
    if not season_id:
        return []
    try:
        table, _ = get_active_points_table(season_id, rule_type=rule_type)
    except (ScoringRulesNotSeededError, MultipleActiveScoringRuleVersionsError):
        return []
    return sorted(table.items())


@router.get("/formula-tour/scoring")
def ft_scoring(request: Request):
    current_season = _current_season()
    season_id = get_season_id(str(current_season))
    return templates.TemplateResponse(
        request,
        "ft_scoring.html",
        {"season": current_season, "sim_points": _points_table_or_empty(season_id, "sim_racing")},
    )


@router.get("/formula-tour/standings")
def ft_standings_redirect(request: Request):
    query = request.url.query
    return RedirectResponse(f"/series/formula-tour{'?' + query if query else ''}", status_code=301)


def _resolve_active_season(season: int | None) -> tuple[list[str], str]:
    """(seasons to offer in the dropdown, the one to actually show) —
    shared by the schedule and results routes so their season dropdowns/
    fallback behavior can't drift apart. Past seasons are keyed off sim
    results (not just a seasons table row), so a past season with no real
    sim results never shows up as a real, selectable option — but
    the active season is always offered and always the default even
    before it has any results yet, since the Schedule page's whole
    point is showing the calendar ahead of the season actually
    starting."""
    current_season = _current_season()
    seasons = list_seasons_with_sim_results()
    if str(current_season) not in seasons:
        seasons = sorted({*seasons, str(current_season)}, key=int, reverse=True)
    if season and str(season) in seasons:
        return seasons, str(season)
    return seasons, str(current_season)


@router.get("/formula-tour/results")
def ft_results_redirect(request: Request):
    return RedirectResponse("/series/formula-tour", status_code=301)


@router.get("/formula-tour/results/{season}/{round_number}")
def ft_result_detail_redirect(request: Request, season: int, round_number: int):
    return RedirectResponse(f"/series/formula-tour/results/{season}/{round_number}", status_code=301)


@router.get("/series/formula-tour/results/{season}/{round_number}")
def ft_result_detail(request: Request, season: int, round_number: int):
    seasons, selected_season = _resolve_active_season(season)
    timeline = get_season_timeline(int(selected_season))
    race = next((r for r in timeline if r["round_number"] == round_number), None)
    if not race:
        raise HTTPException(status_code=404)

    # Every round in the season gets a slot in the Grand Prix quick-jump,
    # whether it has results yet or not — this page's own preview branch
    # handles rounds without a sim_session_detail, so the dropdown can
    # link straight there too.
    gp_races = timeline

    race_summary = None
    standings_through_round = None
    constructor_standings_through_round = None
    race_rsvp_summary = None
    can_rsvp = False
    prior_season_race = None
    season_award_tallies = None
    all_time_award_tallies = None
    track_records = compute_track_records(race["track_name"])
    if race["sim_session_detail"] and race["sim_session_detail"]["results"]:
        race_summary = race["race_summary"]
        season_id = get_season_id(str(selected_season))
        standings_through_round = get_sim_standings_through_round(season_id, round_number)
        constructor_standings_through_round = get_constructor_standings_through_round(season_id, round_number)
        season_award_tallies = compute_season_award_tallies(int(selected_season), "season")
        all_time_award_tallies = compute_season_award_tallies(int(selected_season), "all_time")
    else:
        viewer_participant_id = (request.state.current_user or {}).get("participant_id")
        can_rsvp = bool(viewer_participant_id)
        race_rsvp_summary = get_race_rsvp_summary(int(selected_season), round_number, viewer_participant_id)

        # Same track, one season back — round numbers don't line up
        # between seasons (2026 only raced a partial calendar, and 2027's
        # rotation isn't the same tracks in the same order), so "last
        # time we raced here" has to match on the track itself, not the
        # round slot. Most 2027 tracks simply won't have a 2026 race to
        # show yet — that's expected, not a bug.
        prior_timeline = get_season_timeline(int(selected_season) - 1)
        prior_season_matches = [r for r in prior_timeline if r["track_name"] == race["track_name"]]
        prior_season_race = next(
            (r for r in prior_season_matches if r["sim_session_detail"] and r["sim_session_detail"].get("results")),
            prior_season_matches[0] if prior_season_matches else None,
        )

    return templates.TemplateResponse(
        request,
        "ft_result_detail.html",
        {
            "race": race,
            "seasons": seasons,
            "selected_season": selected_season,
            "gp_races": gp_races,
            "race_summary": race_summary,
            "standings_through_round": standings_through_round,
            "constructor_standings_through_round": constructor_standings_through_round,
            "race_rsvp_summary": race_rsvp_summary,
            "can_rsvp": can_rsvp,
            "prior_season_race": prior_season_race,
            "prior_season": int(selected_season) - 1,
            "track_records": track_records,
            "season_award_tallies": season_award_tallies,
            "all_time_award_tallies": all_time_award_tallies,
            "total_rounds": len(timeline),
        },
    )


@router.post("/series/formula-tour/{season}/{round_number}/rsvp")
def ft_race_rsvp(request: Request, season: int, round_number: int, status: str = Form(...), view: str = Form("buttons")):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    participant_id = request.state.current_user.get("participant_id")
    if not participant_id:
        return RedirectResponse("/")

    try:
        set_race_rsvp(season, round_number, participant_id, status)
    except InvalidRsvpStatusError:
        pass

    summary = get_race_rsvp_summary(season, round_number, participant_id)
    if view == "cards":
        return templates.TemplateResponse(
            request,
            "_race_rsvp_cards.html",
            {"season": season, "round_number": round_number, "summary": summary, "can_rsvp": True},
        )
    return templates.TemplateResponse(
        request,
        "_race_rsvp_widget.html",
        {"season": season, "round_number": round_number, "summary": summary},
    )


def _split_display_name(display_name: str) -> tuple[str, str]:
    """"Mac Matott" -> ("Mac", "Matott") for the Drivers page's two-line
    first-name/last-name card layout (modeled on the real F1 drivers
    page) — a name with no space becomes ("", the whole name), shown on
    one line instead, since there's nothing sensible to split there."""
    parts = display_name.rsplit(" ", 1)
    if len(parts) == 2:
        return parts[0], parts[1]
    return "", display_name


@router.get("/formula-tour/drivers")
def ft_drivers(request: Request, season: int | None = None):
    seasons, selected_season = _resolve_active_season(season)
    season_id = get_season_id(selected_season)
    teams = get_pairs(season_id) if season_id else []
    drivers = []
    for team in teams:
        for member in team["members"]:
            first_name, last_name = _split_display_name(member["display_name"])
            drivers.append(
                {
                    "id": member["id"],
                    "first_name": first_name,
                    "last_name": last_name,
                    "car_number": member["car_number"],
                    "team_name": team["name"],
                    "team_color": team["color"],
                    "team_logo_url": team["logo_url"],
                    "photo_url": participant_photo_url(member["display_name"]),
                }
            )
    return templates.TemplateResponse(
        request, "ft_drivers.html", {"drivers": drivers, "season": selected_season, "seasons": seasons}
    )


@router.get("/formula-tour/drivers/{participant_id}")
def ft_driver_detail(request: Request, participant_id: str, season: int | None = None):
    seasons, selected_season = _resolve_active_season(season)
    season_id = get_season_id(selected_season)
    teams = get_pairs(season_id) if season_id else []
    driver = None
    team = None
    for t in teams:
        for member in t["members"]:
            if member["id"] == participant_id:
                driver = member
                team = t
                break
        if driver:
            break
    if not driver:
        raise HTTPException(status_code=404)

    first_name, last_name = _split_display_name(driver["display_name"])

    # Race History table + its Points by Round chart (see ft_driver_detail.html)
    # — chart reuses championship_points_chart.js as-is, so its data has to
    # match the shape that script expects: {rounds: [...], series: [{...}]},
    # one series per driver (just one here) with parallel points/start/
    # finish/incidents arrays, same idiom as the landing page's Drivers'
    # Championship chart.
    race_history = get_participant_race_history(participant_id, season_id)
    driver_points_chart = (
        [
            {
                "display_name": driver["display_name"],
                "car_number": driver.get("car_number"),
                "points": [e["standings_points"] for e in race_history],
                "start": [e["start_position"] for e in race_history],
                "finish": [e["position"] for e in race_history],
                "incidents": [e["incidents"] for e in race_history],
            }
        ]
        if race_history
        else []
    )

    return templates.TemplateResponse(
        request,
        "ft_driver_detail.html",
        {
            "season": selected_season,
            "driver": driver,
            "first_name": first_name,
            "last_name": last_name,
            "team": team,
            "photo_url": participant_photo_url(driver["display_name"]),
            "stats": get_participant_sim_stats(participant_id, season_id),
            "career_stats": get_participant_career_sim_stats(participant_id),
            "race_history": race_history,
            "driver_points_chart": driver_points_chart,
        },
    )


@router.get("/formula-tour/teams")
def ft_teams(request: Request, season: int | None = None):
    seasons, selected_season = _resolve_active_season(season)
    season_id = get_season_id(selected_season)
    teams = get_pairs(season_id) if season_id else []
    for team in teams:
        for member in team["members"]:
            first_name, last_name = _split_display_name(member["display_name"])
            member["first_name"] = first_name
            member["last_name"] = last_name
            member["photo_url"] = participant_photo_url(member["display_name"])

    # No Constructors draft yet this season (teams rows only exist once
    # pairing happens) — fall back to the full real-world grid so the
    # page shows what teams there are to draft into, each with no
    # members, rather than a blank "come back later" state.
    draft_pending = not teams
    if draft_pending:
        teams = [
            {
                "id": None,
                "name": name,
                "logo_url": logo_url_for_team(name),
                "car_image_url": car_image_url_for_team(name),
                "color": color_for_team(name),
                "secondary_color": secondary_color_for_team(name),
                "members": [],
            }
            for name in CONSTRUCTOR_LOGOS
        ]

    return templates.TemplateResponse(
        request,
        "ft_teams.html",
        {"season": selected_season, "seasons": seasons, "teams": teams, "draft_pending": draft_pending},
    )


@router.get("/formula-tour/teams/{team_id}")
def ft_team_detail(request: Request, team_id: str, season: int | None = None):
    seasons, selected_season = _resolve_active_season(season)
    season_id = get_season_id(selected_season)
    teams = get_pairs(season_id) if season_id else []
    team = next((t for t in teams if t["id"] == team_id), None)
    if not team:
        raise HTTPException(status_code=404)

    for member in team["members"]:
        first_name, last_name = _split_display_name(member["display_name"])
        member["first_name"] = first_name
        member["last_name"] = last_name
        member["photo_url"] = participant_photo_url(member["display_name"])

    return templates.TemplateResponse(
        request,
        "ft_team_detail.html",
        {
            "season": selected_season,
            "team": team,
            "stats": get_team_sim_stats(team, season_id),
            "career_stats": get_team_career_sim_stats(team["name"]),
        },
    )


@router.get("/profile")
def profile_page(request: Request):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("participant_id"):
        return RedirectResponse("/")
    participant = get_participant(request.state.current_user["participant_id"])
    return templates.TemplateResponse(
        request, "profile.html", {"participant": participant, "saved": False, "error": None}
    )


@router.post("/profile")
def profile_update(
    request: Request,
    display_name: str = Form(...),
    iracing_display_name: str = Form(""),
    iracing_cust_id: str = Form(""),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("participant_id"):
        return RedirectResponse("/")

    participant_id = request.state.current_user["participant_id"]
    display_name = display_name.strip()
    error = None

    try:
        cust_id = parse_iracing_cust_id(iracing_cust_id)
    except ValueError:
        error = "iRacing Customer ID must be a number."
        participant = get_participant(participant_id)
        return templates.TemplateResponse(
            request, "profile.html", {"participant": participant, "saved": False, "error": error}
        )

    # Car number is read-only here now — claimed/renewed only on the Car
    # Numbers page — so this save always carries the participant's
    # existing value through untouched.
    current_car_number = get_participant(participant_id).get("car_number")

    try:
        participant = update_participant(
            participant_id,
            display_name=display_name,
            iracing_display_name=iracing_display_name.strip() or None,
            iracing_cust_id=cust_id,
            car_number=current_car_number,
        )
    except APIError as exc:
        if exc.code == "23505":
            error = "That iRacing Customer ID is already linked to another profile."
        else:
            error = "Couldn't save your profile — please try again."
        participant = get_participant(participant_id)
        return templates.TemplateResponse(
            request, "profile.html", {"participant": participant, "saved": False, "error": error}
        )

    # Update both: the session cookie (for future requests) and
    # request.state.current_user (already set by CurrentUserMiddleware
    # before this handler ran, so the nav in *this* response needs it too).
    request.session["display_name"] = participant["display_name"]
    request.state.current_user["display_name"] = participant["display_name"]
    return templates.TemplateResponse(
        request, "profile.html", {"participant": participant, "saved": True, "error": None}
    )
