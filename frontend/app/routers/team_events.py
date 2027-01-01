from datetime import date

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from app.services.team_events import (
    InvalidRsvpStatusError,
    get_event_with_rsvps,
    list_event_years,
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


@router.post("/schedule/{event_id}/rsvp")
def rsvp(request: Request, event_id: str, status: str = Form(...)):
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
    return templates.TemplateResponse(
        request, "_team_event_card.html", {"event": event, "can_rsvp": True}
    )
