from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from postgrest.exceptions import APIError

from app.services.constructor_draft import get_constructor_draft_summary
from app.services.discord_webhooks import notify_sim_round
from app.services.draft import (
    create_season,
    format_draft_scheduled_at_local,
    get_active_season_name,
    get_driver_draft_summary,
    get_season,
    get_season_id,
    list_active_participants,
    list_seasons,
    parse_draft_scheduled_at,
    save_draft_order,
    set_active_season,
    set_draft_scheduled_at,
    set_season_car_image,
)
from app.services.f1_schedule import (
    create_schedule_round,
    get_schedule_round,
    get_season_timeline,
    list_schedule_rounds_for_admin,
    update_schedule_round,
)
from app.services.iracing_ingest import (
    DuplicateEventError,
    JsonParseError,
    RoundAlreadyImportedError,
    get_race_event,
    import_race_json,
    list_recent_race_events,
    update_race_event_conditions,
)
from app.services.scoring_rules import (
    DEFAULT_GRID_SIZE,
    DEFAULT_WIN_BONUS,
    MultipleActiveScoringRuleVersionsError,
    NASCAR_RULE_VERSION,
    ScoringRulesNotSeededError,
    get_active_points_table,
    seed_scoring_rules,
)
from app.services.standings import (
    get_constructor_standings,
    get_sim_only_standings,
)
from app.services.participants import (
    ROLE_DOT_MEMBER,
    ROLE_MEMBER,
    ROLE_OWNER,
    MergeParticipantsError,
    approve_participant,
    deactivate_participant,
    decline_participant,
    get_participant,
    list_all_participants,
    list_pending_participants,
    merge_participants,
    parse_iracing_cust_id,
    reactivate_participant,
    set_participant_role,
    update_participant,
)
from app.services.team_event_results import get_team_event_results, import_team_event_results
from app.services.team_events import (
    InvalidEventDateRangeError,
    InvalidImageError,
    create_team_event,
    delete_team_event,
    get_team_event,
    list_all_events,
    parse_car_classes,
    update_team_event,
    upload_event_image,
)
from app.services.tracks import get_track, list_tracks, upsert_track

router = APIRouter(prefix="/admin")
templates = Jinja2Templates(directory="app/templates")

ADMIN_TABS = ("site", "participants", "league", "schedule", "race-data", "team-events", "seasons", "scoring")
DEFAULT_ADMIN_TAB = "site"


def _build_hub_context(
    request: Request, active_tab: str = DEFAULT_ADMIN_TAB, schedule_season: str | None = None
) -> dict:
    current_season = get_active_season_name()
    season_id = get_season_id(current_season) if current_season else None
    season = get_season(season_id) if season_id else None
    scheduled_at = season.get("draft_scheduled_at") if season else None

    seasons = list_seasons()
    schedule_season = schedule_season or current_season
    schedule_season_id = next((s["id"] for s in seasons if s["name"] == schedule_season), None)

    scoring_table = []
    scoring_version = None
    if season_id:
        try:
            table, scoring_version = get_active_points_table(season_id)
            scoring_table = sorted(table.items())
        except (ScoringRulesNotSeededError, MultipleActiveScoringRuleVersionsError):
            pass

    return {
        "active_tab": active_tab,
        "season_name": current_season if season_id else None,
        "driver_draft": get_driver_draft_summary(season_id),
        "constructor_draft": get_constructor_draft_summary(season_id),
        "draft_scheduled_at_local": format_draft_scheduled_at_local(scheduled_at) if scheduled_at else None,
        "draft_participants": list_active_participants(),
        "order_error": None,
        "pending": list_pending_participants(),
        "participants": list_all_participants(),
        "season_timeline": get_season_timeline(int(current_season)) if current_season else [],
        "recent_race_events": list_recent_race_events(season_id) if season_id else [],
        "viewer_participant_id": request.state.current_user["participant_id"],
        "admin_action_error": None,
        "upload_success": None,
        "team_events": list_all_events(),
        "event_action_error": None,
        "seasons": seasons,
        "schedule_season": schedule_season,
        "schedule_rounds": list_schedule_rounds_for_admin(schedule_season_id) if schedule_season_id else [],
        "tracks": list_tracks(),
        "all_seasons": seasons,
        "season_action_error": None,
        "scoring_table": scoring_table,
        "scoring_version": scoring_version,
        "scoring_default_version": NASCAR_RULE_VERSION,
        "scoring_default_grid_size": DEFAULT_GRID_SIZE,
        "scoring_default_win_bonus": DEFAULT_WIN_BONUS,
        "scoring_action_error": None,
    }


@router.get("")
def hub(request: Request, tab: str = DEFAULT_ADMIN_TAB, schedule_season: str | None = None):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")
    if tab not in ADMIN_TABS:
        tab = DEFAULT_ADMIN_TAB

    return templates.TemplateResponse(
        request, "admin_hub.html", _build_hub_context(request, active_tab=tab, schedule_season=schedule_season)
    )


@router.get("/tab")
def admin_tab(request: Request, tab: str = DEFAULT_ADMIN_TAB, schedule_season: str | None = None):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")
    if tab not in ADMIN_TABS:
        tab = DEFAULT_ADMIN_TAB

    return templates.TemplateResponse(
        request, "_admin_tab.html", _build_hub_context(request, active_tab=tab, schedule_season=schedule_season)
    )


@router.post("/draft/schedule")
def schedule_draft(request: Request, scheduled_at: str = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_owner"):
        return RedirectResponse("/admin?tab=league")

    season_id = get_season_id(get_active_season_name())
    set_draft_scheduled_at(season_id, parse_draft_scheduled_at(scheduled_at))
    return RedirectResponse("/admin?tab=league", status_code=303)


@router.post("/draft/schedule/clear")
def schedule_draft_clear(request: Request):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_owner"):
        return RedirectResponse("/admin?tab=league")

    season_id = get_season_id(get_active_season_name())
    set_draft_scheduled_at(season_id, None)
    return RedirectResponse("/admin?tab=league", status_code=303)


@router.post("/draft/set-order")
def set_draft_order(request: Request, order: list[str] = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_owner"):
        return RedirectResponse("/admin?tab=league")

    season_id = get_season_id(get_active_season_name())

    try:
        save_draft_order(season_id, order, request.state.current_user["participant_id"])
    except ValueError as exc:
        context = _build_hub_context(request, active_tab="league")
        context["order_error"] = str(exc)
        return templates.TemplateResponse(request, "admin_hub.html", context)

    return RedirectResponse("/admin?tab=league", status_code=303)


@router.get("/members")
def members(request: Request):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    return templates.TemplateResponse(
        request, "admin_members.html", {"pending": list_pending_participants()}
    )


@router.post("/members/{participant_id}/approve")
def approve(request: Request, participant_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    approve_participant(participant_id)
    return RedirectResponse("/admin?tab=site", status_code=303)


@router.post("/members/{participant_id}/decline")
def decline(request: Request, participant_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    decline_participant(participant_id)
    return RedirectResponse("/admin?tab=site", status_code=303)


@router.post("/members/{participant_id}/set-role")
def set_role(request: Request, participant_id: str, role: str = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    is_owner = request.state.current_user.get("is_owner", False)
    target = get_participant(participant_id)

    if is_owner:
        # Belt-and-suspenders: the hub never renders a role-change form for
        # the Owner's own row, but reject a crafted request the same way.
        if target["role"] == ROLE_OWNER:
            context = _build_hub_context(request, active_tab="site")
            context["admin_action_error"] = "The Owner's role can't be changed."
            return templates.TemplateResponse(request, "admin_hub.html", context)
    else:
        # Admins can only toggle Member <-> Daze of Thunder Member — never
        # touch an Owner/Admin row, never grant Admin themselves.
        toggle_roles = (ROLE_MEMBER, ROLE_DOT_MEMBER)
        if target["role"] not in toggle_roles or role not in toggle_roles:
            context = _build_hub_context(request, active_tab="site")
            context["admin_action_error"] = "Only the Owner can change Admin access."
            return templates.TemplateResponse(request, "admin_hub.html", context)

    try:
        set_participant_role(participant_id, role)
    except ValueError as exc:
        context = _build_hub_context(request, active_tab="site")
        context["admin_action_error"] = str(exc)
        return templates.TemplateResponse(request, "admin_hub.html", context)

    return RedirectResponse("/admin?tab=site", status_code=303)


@router.post("/race-results/upload")
def upload_race_results(
    request: Request,
    file: UploadFile = File(...),
    ff_round_number: int = Form(...),
    supersede: bool = Form(False),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):  # Owner or Admin, both allowed
        return RedirectResponse("/")

    current_season = get_active_season_name()
    season_id = get_season_id(current_season) if current_season else None
    timeline = get_season_timeline(int(current_season)) if current_season else []
    round_name = next(
        (r["race_name"] for r in timeline if r["round_number"] == ff_round_number), None
    )

    # Standings snapshot BEFORE scoring — import_race_json scores sim
    # points as part of the import itself, so this is the only chance to
    # capture the "before" side for the Discord post's rank movement.
    sim_before = get_sim_only_standings(season_id) if season_id else []
    constructors_before = get_constructor_standings(season_id) if season_id else []

    try:
        summary = import_race_json(
            file.file.read(),
            file.filename,
            season_id=season_id,
            ff_round_number=ff_round_number,
            ff_round_name=round_name,
            imported_by=request.state.current_user["participant_id"],
            supersede=supersede,
        )
    except (JsonParseError, DuplicateEventError, RoundAlreadyImportedError) as exc:
        context = _build_hub_context(request, active_tab="race-data")
        context["admin_action_error"] = str(exc)
        return templates.TemplateResponse(request, "admin_hub.html", context)

    if season_id and summary["scored_count"]:
        notify_sim_round(
            season_id,
            summary["race_event"]["id"],
            round_name or f"Round {ff_round_number}",
            sim_before=sim_before,
            constructors_before=constructors_before,
        )

    context = _build_hub_context(request, active_tab="race-data")
    context["upload_success"] = summary
    return templates.TemplateResponse(request, "admin_hub.html", context)


@router.post("/team-events")
def create_event(
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    start_date: str = Form(...),
    end_date: str = Form(...),
    car_classes: str = Form(""),
    track_name: str = Form(""),
    external_link: str = Form(""),
    image: UploadFile | None = File(None),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    try:
        event = create_team_event(
            title=title.strip(),
            description=description.strip() or None,
            start_date=start_date,
            end_date=end_date,
            car_classes=parse_car_classes(car_classes),
            track_name=track_name.strip() or None,
            external_link=external_link.strip() or None,
            created_by=request.state.current_user["participant_id"],
        )
    except InvalidEventDateRangeError as exc:
        context = _build_hub_context(request, active_tab="team-events")
        context["event_action_error"] = str(exc)
        return templates.TemplateResponse(request, "admin_hub.html", context)

    if image and image.filename:
        try:
            upload_event_image(event["id"], image.file.read(), image.content_type)
        except InvalidImageError as exc:
            context = _build_hub_context(request, active_tab="team-events")
            context["event_action_error"] = str(exc)
            return templates.TemplateResponse(request, "admin_hub.html", context)

    return RedirectResponse("/admin?tab=team-events", status_code=303)


def _build_edit_context(event_id: str, event_action_error: str | None = None) -> dict:
    return {
        "event": get_team_event(event_id),
        "team_results": get_team_event_results(event_id),
        "event_action_error": event_action_error,
        "results_action_error": None,
    }


@router.get("/team-events/{event_id}/edit")
def edit_event_form(request: Request, event_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    event = get_team_event(event_id)
    if not event:
        return RedirectResponse("/admin?tab=team-events", status_code=303)

    return templates.TemplateResponse(
        request, "admin_team_event_edit.html", _build_edit_context(event_id)
    )


@router.post("/team-events/{event_id}/edit")
def edit_event(
    request: Request,
    event_id: str,
    title: str = Form(...),
    description: str = Form(""),
    start_date: str = Form(...),
    end_date: str = Form(...),
    car_classes: str = Form(""),
    track_name: str = Form(""),
    external_link: str = Form(""),
    image: UploadFile | None = File(None),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    try:
        update_team_event(
            event_id,
            title=title.strip(),
            description=description.strip() or None,
            start_date=start_date,
            end_date=end_date,
            car_classes=parse_car_classes(car_classes),
            track_name=track_name.strip() or None,
            external_link=external_link.strip() or None,
        )
    except InvalidEventDateRangeError as exc:
        return templates.TemplateResponse(
            request, "admin_team_event_edit.html", _build_edit_context(event_id, str(exc))
        )

    if image and image.filename:
        try:
            upload_event_image(event_id, image.file.read(), image.content_type)
        except InvalidImageError as exc:
            return templates.TemplateResponse(
                request, "admin_team_event_edit.html", _build_edit_context(event_id, str(exc))
            )

    return RedirectResponse("/admin", status_code=303)


@router.post("/team-events/{event_id}/results")
def upload_event_results(request: Request, event_id: str, file: UploadFile = File(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    try:
        import_team_event_results(
            event_id,
            file.file.read(),
            file.filename,
            imported_by=request.state.current_user["participant_id"],
        )
    except JsonParseError as exc:
        context = _build_edit_context(event_id)
        context["results_action_error"] = str(exc)
        return templates.TemplateResponse(request, "admin_team_event_edit.html", context)

    return RedirectResponse(f"/admin/team-events/{event_id}/edit", status_code=303)


@router.post("/team-events/{event_id}/delete")
def delete_event(request: Request, event_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    delete_team_event(event_id)
    return RedirectResponse("/admin?tab=team-events", status_code=303)


def _parse_optional_int(raw: str) -> int | None:
    raw = raw.strip()
    return int(raw) if raw else None


def _parse_optional_float(raw: str) -> float | None:
    raw = raw.strip()
    return float(raw) if raw else None


def _build_schedule_round_edit_context(
    round_id: str | None, season_name: str | None, round_action_error: str | None = None
) -> dict:
    round_row = get_schedule_round(round_id) if round_id else None
    seasons = list_seasons()
    if round_row:
        season = get_season(round_row["season_id"])
        season_name = season["name"] if season else season_name

    next_round_number = None
    if not round_row and season_name:
        season_id = next((s["id"] for s in seasons if s["name"] == season_name), None)
        existing = list_schedule_rounds_for_admin(season_id) if season_id else []
        next_round_number = max((r["round_number"] for r in existing), default=0) + 1

    return {
        "round": round_row,
        "season_name": season_name,
        "seasons": seasons,
        "next_round_number": next_round_number,
        "round_action_error": round_action_error,
    }


@router.get("/schedule/new")
def new_schedule_round_form(request: Request, season: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    return templates.TemplateResponse(
        request, "admin_schedule_round_edit.html", _build_schedule_round_edit_context(None, season)
    )


@router.post("/schedule/new")
def create_schedule_round_route(
    request: Request,
    season: str = Form(...),
    round_number: int = Form(...),
    race_name: str = Form(...),
    circuit_name: str = Form(...),
    locality: str = Form(...),
    country: str = Form(...),
    race_date: str = Form(...),
    race_time: str = Form("00:00:00"),
    f1_laps: str = Form(""),
    iracing_track: str = Form(""),
    sim_race_date_override: str = Form(""),
    sim_laps_override: str = Form(""),
    sim_temperature_f: str = Form(""),
    sim_conditions: str = Form(""),
    sim_humidity: str = Form(""),
    sim_wind: str = Form(""),
    sim_rain_chance: str = Form(""),
    sim_track_water: str = Form(""),
    sim_race_canceled_reason: str = Form(""),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    season_id = get_season_id(season)
    if not season_id:
        context = _build_schedule_round_edit_context(None, season, "That season doesn't exist.")
        return templates.TemplateResponse(request, "admin_schedule_round_edit.html", context)

    try:
        create_schedule_round(
            season_id,
            round_number,
            race_name=race_name.strip(),
            circuit_name=circuit_name.strip(),
            locality=locality.strip(),
            country=country.strip(),
            race_date=race_date,
            race_time=race_time or "00:00:00",
            f1_laps=_parse_optional_int(f1_laps),
            iracing_track=iracing_track.strip() or None,
            sim_race_date_override=sim_race_date_override or None,
            sim_laps_override=_parse_optional_int(sim_laps_override),
            sim_temperature_f=_parse_optional_int(sim_temperature_f),
            sim_conditions=sim_conditions.strip() or None,
            sim_humidity=sim_humidity.strip() or None,
            sim_wind=sim_wind.strip() or None,
            sim_rain_chance=sim_rain_chance.strip() or None,
            sim_track_water=sim_track_water.strip() or None,
            sim_race_canceled_reason=sim_race_canceled_reason.strip() or None,
        )
    except APIError:
        context = _build_schedule_round_edit_context(None, season, "Couldn't save that round — please try again.")
        return templates.TemplateResponse(request, "admin_schedule_round_edit.html", context)

    return RedirectResponse(f"/admin?tab=schedule&schedule_season={season}", status_code=303)


@router.get("/schedule/{round_id}/edit")
def edit_schedule_round_form(request: Request, round_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    context = _build_schedule_round_edit_context(round_id, None)
    if not context["round"]:
        return RedirectResponse("/admin?tab=schedule", status_code=303)

    return templates.TemplateResponse(request, "admin_schedule_round_edit.html", context)


@router.post("/schedule/{round_id}/edit")
def edit_schedule_round(
    request: Request,
    round_id: str,
    round_number: int = Form(...),
    race_name: str = Form(...),
    circuit_name: str = Form(...),
    locality: str = Form(...),
    country: str = Form(...),
    race_date: str = Form(...),
    race_time: str = Form("00:00:00"),
    f1_laps: str = Form(""),
    iracing_track: str = Form(""),
    sim_race_date_override: str = Form(""),
    sim_laps_override: str = Form(""),
    sim_temperature_f: str = Form(""),
    sim_conditions: str = Form(""),
    sim_humidity: str = Form(""),
    sim_wind: str = Form(""),
    sim_rain_chance: str = Form(""),
    sim_track_water: str = Form(""),
    sim_race_canceled_reason: str = Form(""),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    round_row = get_schedule_round(round_id)
    if not round_row:
        return RedirectResponse("/admin?tab=schedule", status_code=303)
    season = get_season(round_row["season_id"])
    season_name = season["name"] if season else None

    try:
        update_schedule_round(
            round_id,
            round_number,
            race_name=race_name.strip(),
            circuit_name=circuit_name.strip(),
            locality=locality.strip(),
            country=country.strip(),
            race_date=race_date,
            race_time=race_time or "00:00:00",
            f1_laps=_parse_optional_int(f1_laps),
            iracing_track=iracing_track.strip() or None,
            sim_race_date_override=sim_race_date_override or None,
            sim_laps_override=_parse_optional_int(sim_laps_override),
            sim_temperature_f=_parse_optional_int(sim_temperature_f),
            sim_conditions=sim_conditions.strip() or None,
            sim_humidity=sim_humidity.strip() or None,
            sim_wind=sim_wind.strip() or None,
            sim_rain_chance=sim_rain_chance.strip() or None,
            sim_track_water=sim_track_water.strip() or None,
            sim_race_canceled_reason=sim_race_canceled_reason.strip() or None,
        )
    except APIError as exc:
        error = (
            f"Round {round_number} already exists for this season — pick a different number."
            if exc.code == "23505"
            else "Couldn't save that round — please try again."
        )
        context = _build_schedule_round_edit_context(round_id, season_name, error)
        return templates.TemplateResponse(request, "admin_schedule_round_edit.html", context)

    return RedirectResponse(f"/admin?tab=schedule&schedule_season={season_name}", status_code=303)


@router.get("/race-events/{race_event_id}/edit")
def edit_race_event_conditions_form(request: Request, race_event_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    event = get_race_event(race_event_id)
    if not event:
        return RedirectResponse("/admin?tab=race-data", status_code=303)

    return templates.TemplateResponse(
        request, "admin_race_event_edit.html", {"event": event, "race_event_action_error": None}
    )


@router.post("/race-events/{race_event_id}/edit")
def edit_race_event_conditions(
    request: Request,
    race_event_id: str,
    sim_temperature_f: str = Form(""),
    sim_conditions: str = Form(""),
    sim_humidity: str = Form(""),
    sim_wind: str = Form(""),
    sim_rain_chance: str = Form(""),
    sim_track_water: str = Form(""),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    update_race_event_conditions(
        race_event_id,
        sim_temperature_f=_parse_optional_int(sim_temperature_f),
        sim_conditions=sim_conditions.strip() or None,
        sim_humidity=sim_humidity.strip() or None,
        sim_wind=sim_wind.strip() or None,
        sim_rain_chance=sim_rain_chance.strip() or None,
        sim_track_water=sim_track_water.strip() or None,
    )

    return RedirectResponse("/admin?tab=race-data", status_code=303)


@router.get("/tracks/new")
def new_track_form(request: Request):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    return templates.TemplateResponse(
        request, "admin_track_edit.html", {"track": None, "track_action_error": None}
    )


@router.post("/tracks/new")
def create_track(
    request: Request,
    name: str = Form(...),
    is_paid: bool = Form(False),
    turns: str = Form(""),
    lap_distance_mi: str = Form(""),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    upsert_track(
        name.strip(),
        is_paid=is_paid,
        turns=_parse_optional_int(turns),
        lap_distance_mi=_parse_optional_float(lap_distance_mi),
    )
    return RedirectResponse("/admin?tab=race-data", status_code=303)


@router.get("/tracks/{track_name}/edit")
def edit_track_form(request: Request, track_name: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    track = get_track(track_name)
    if not track:
        return RedirectResponse("/admin?tab=race-data", status_code=303)

    return templates.TemplateResponse(
        request, "admin_track_edit.html", {"track": track, "track_action_error": None}
    )


@router.post("/tracks/{track_name}/edit")
def edit_track(
    request: Request,
    track_name: str,
    is_paid: bool = Form(False),
    turns: str = Form(""),
    lap_distance_mi: str = Form(""),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    upsert_track(
        track_name,
        is_paid=is_paid,
        turns=_parse_optional_int(turns),
        lap_distance_mi=_parse_optional_float(lap_distance_mi),
    )
    return RedirectResponse("/admin?tab=race-data", status_code=303)


@router.get("/participants/{participant_id}/edit")
def edit_participant_form(request: Request, participant_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    return templates.TemplateResponse(
        request,
        "admin_participant_edit.html",
        {"participant": get_participant(participant_id), "participant_action_error": None},
    )


@router.post("/participants/{participant_id}/edit")
def edit_participant(
    request: Request,
    participant_id: str,
    display_name: str = Form(...),
    iracing_display_name: str = Form(""),
    iracing_cust_id: str = Form(""),
    car_number: str = Form(""),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    try:
        update_participant(
            participant_id,
            display_name=display_name.strip(),
            iracing_display_name=iracing_display_name.strip() or None,
            iracing_cust_id=parse_iracing_cust_id(iracing_cust_id),
            car_number=_parse_optional_int(car_number),
        )
    except APIError as exc:
        error = (
            "That iRacing Cust ID or car number is already taken by another participant."
            if exc.code == "23505"
            else "Couldn't save that participant — please try again."
        )
        return templates.TemplateResponse(
            request,
            "admin_participant_edit.html",
            {"participant": get_participant(participant_id), "participant_action_error": error},
        )

    return RedirectResponse("/admin?tab=participants", status_code=303)


@router.post("/participants/{participant_id}/deactivate")
def deactivate_participant_route(request: Request, participant_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    # Belt-and-suspenders, same as set_role's Owner guard: the
    # Participants list never renders a Deactivate button for the
    # Owner's own row, but reject a crafted request the same way.
    if get_participant(participant_id)["role"] == ROLE_OWNER:
        context = _build_hub_context(request, active_tab="participants")
        context["admin_action_error"] = "The Owner can't be deactivated."
        return templates.TemplateResponse(request, "admin_hub.html", context)

    deactivate_participant(participant_id)
    return RedirectResponse("/admin?tab=participants", status_code=303)


@router.post("/participants/{participant_id}/reactivate")
def reactivate_participant_route(request: Request, participant_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    reactivate_participant(participant_id)
    return RedirectResponse("/admin?tab=participants", status_code=303)


@router.post("/participants/{participant_id}/merge")
def merge_participant(request: Request, participant_id: str, keep_id: str = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_owner"):  # Owner-only — hard to undo
        return RedirectResponse("/")

    try:
        merge_participants(keep_id, participant_id)
    except MergeParticipantsError as exc:
        context = _build_hub_context(request, active_tab="participants")
        context["admin_action_error"] = str(exc)
        return templates.TemplateResponse(request, "admin_hub.html", context)

    return RedirectResponse("/admin?tab=participants", status_code=303)


@router.post("/seasons")
def create_season_route(request: Request, name: str = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    name = name.strip()
    error = None
    if not name.isdigit():
        # Every reader of the active season (get_upcoming_races,
        # get_season_timeline, the Discord cron checks, ...) does
        # int(season_name) — enforce that here instead of letting a
        # non-numeric name reach the DB and only blow up later.
        error = "Season name must be a year, e.g. 2028."
    elif get_season_id(name):
        error = f'A season named "{name}" already exists.'

    if error:
        context = _build_hub_context(request, active_tab="seasons")
        context["season_action_error"] = error
        return templates.TemplateResponse(request, "admin_hub.html", context)

    create_season(name)
    return RedirectResponse("/admin?tab=seasons", status_code=303)


@router.post("/seasons/{season_id}/activate")
def activate_season_route(request: Request, season_id: str):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    set_active_season(season_id)
    return RedirectResponse("/admin?tab=seasons", status_code=303)


@router.post("/seasons/{season_id}/car-image")
def set_season_car_image_route(request: Request, season_id: str, car_image: str = Form("")):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    set_season_car_image(season_id, car_image.strip() or None)
    return RedirectResponse("/admin?tab=seasons", status_code=303)


@router.post("/scoring/seed")
def seed_scoring_rules_route(
    request: Request,
    version: str = Form(...),
    grid_size: int = Form(...),
    win_bonus: int = Form(...),
):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_admin"):
        return RedirectResponse("/")

    current_season = get_active_season_name()
    season_id = get_season_id(current_season) if current_season else None
    if not season_id or grid_size < 1:
        context = _build_hub_context(request, active_tab="scoring")
        context["scoring_action_error"] = (
            "No active season to seed scoring rules for." if not season_id else "Grid size must be at least 1."
        )
        return templates.TemplateResponse(request, "admin_hub.html", context)

    seed_scoring_rules(season_id, version=version.strip(), grid_size=grid_size, win_bonus=win_bonus)
    return RedirectResponse("/admin?tab=scoring", status_code=303)
