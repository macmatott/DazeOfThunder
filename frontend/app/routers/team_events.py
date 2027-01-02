from datetime import date

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from app.services.team_event_results import compute_team_event_track_records
from app.services.team_events import (
    InvalidRsvpStatusError,
    get_event_car_classes,
    get_event_with_rsvps,
    get_prior_year_event,
    get_track_facts,
    list_event_years,
    list_events_for_year,
    list_past_events,
    list_upcoming_events,
    set_rsvp,
)

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/schedule")
def schedule_page(request: Request, year: int | None = None):
    viewer_participant_id = None
    if request.state.current_user:
        viewer_participant_id = request.state.current_user.get("participant_id")
    years = list_event_years()
    selected_year = year if year in years else date.today().year
    events = list_upcoming_events(viewer_participant_id, selected_year)
    past_events = list_past_events(viewer_participant_id, selected_year)
    # list_upcoming_events already marks the soonest event (within the
    # selected year) is_next=True and attaches its countdown/
    # countdown_target — see team_events.py::event_countdown_target —
    # for the hero's own "Next Event" card, same pattern as the Formula
    # Tour hero's "Next Race" one.
    next_event = next((e for e in events if e.get("is_next")), None)
    return templates.TemplateResponse(
        request,
        "schedule.html",
        {
            "events": events,
            "past_events": past_events,
            "can_rsvp": bool(viewer_participant_id),
            "next_event": next_event,
            "years": years,
            "selected_year": selected_year,
            "completed_year_events": len(past_events),
            "total_year_events": len(events) + len(past_events),
        },
    )


@router.get("/schedule/{event_id}")
def event_detail(request: Request, event_id: str):
    viewer_participant_id = None
    if request.state.current_user:
        viewer_participant_id = request.state.current_user.get("participant_id")
    event = get_event_with_rsvps(event_id, viewer_participant_id)
    if not event:
        raise HTTPException(status_code=404)

    prior_event = get_prior_year_event(event["title"], event["start_date"], event_id)
    event_year = date.fromisoformat(event["start_date"]).year
    return templates.TemplateResponse(
        request,
        "team_event_detail.html",
        {
            "event": event,
            "can_rsvp": bool(viewer_participant_id),
            "track_facts": get_track_facts(event["track_name"]),
            "car_classes": get_event_car_classes(event["car_classes"]),
            "prior_event": prior_event,
            "track_records": compute_team_event_track_records(event["track_name"]),
            "years": list_event_years(),
            "event_year": event_year,
            "year_events": list_events_for_year(event_year),
        },
    )


@router.post("/schedule/{event_id}/rsvp")
def rsvp(request: Request, event_id: str, status: str = Form(...), view: str = Form("buttons")):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    participant_id = request.state.current_user.get("participant_id")
    if not participant_id:
        return RedirectResponse("/")

    try:
        set_rsvp(event_id, participant_id, status)
    except InvalidRsvpStatusError:
        pass

    event = get_event_with_rsvps(event_id, participant_id)
    if view == "cards":
        return templates.TemplateResponse(
            request, "_event_rsvp_cards.html", {"event": event, "can_rsvp": True}
        )
    return templates.TemplateResponse(request, "_event_rsvp_widget.html", {"event": event})
