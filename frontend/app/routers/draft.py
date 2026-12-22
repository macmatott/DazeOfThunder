from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from postgrest.exceptions import APIError

from app.services.constructor_draft import (
    DraftError as ConstructorDraftError,
    build_combined_draft_context,
    launch_naming_draft,
    launch_pairing_draft,
    make_naming_pick,
    make_pairing_pick,
)
from app.services.draft import get_active_season_name, get_season_id

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _build_page_context(request: Request, *, launch_error: str | None = None) -> dict:
    season_id = get_season_id(get_active_season_name())
    participant_id = request.state.current_user["participant_id"]
    return {
        **build_combined_draft_context(season_id, participant_id),  # board, phase, pairing, naming
        "is_owner": request.state.current_user.get("is_owner", False),
        "launch_error": launch_error,
    }


@router.get("/formula-tour/draft")
def draft_page(request: Request):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")

    return templates.TemplateResponse(request, "draft.html", _build_page_context(request))


@router.get("/formula-tour/constructor-draft")
def constructor_draft_redirect():
    # Retired as a standalone page — the Constructor Draft is now the
    # second half of the combined /formula-tour/draft flow.
    return RedirectResponse("/formula-tour/draft", status_code=301)


@router.post("/formula-tour/draft/launch-pairing")
def launch_pairing(request: Request):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_owner"):
        return RedirectResponse("/formula-tour/draft")

    season_id = get_season_id(get_active_season_name())
    participant_id = request.state.current_user["participant_id"]

    try:
        launch_pairing_draft(season_id, participant_id)
    except ValueError as exc:
        return templates.TemplateResponse(
            request, "draft.html", _build_page_context(request, launch_error=str(exc))
        )

    return RedirectResponse("/formula-tour/draft", status_code=303)


@router.post("/formula-tour/draft/launch-naming")
def launch_naming(request: Request):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if not request.state.current_user.get("is_owner"):
        return RedirectResponse("/formula-tour/draft")

    season_id = get_season_id(get_active_season_name())
    participant_id = request.state.current_user["participant_id"]

    try:
        launch_naming_draft(season_id, participant_id)
    except ValueError as exc:
        return templates.TemplateResponse(
            request, "draft.html", _build_page_context(request, launch_error=str(exc))
        )

    return RedirectResponse("/formula-tour/draft", status_code=303)


@router.post("/formula-tour/draft/pick-teammate")
def pick_teammate(request: Request, partner_participant_id: str = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")

    season_id = get_season_id(get_active_season_name())
    participant_id = request.state.current_user["participant_id"]

    try:
        make_pairing_pick(season_id, participant_id, partner_participant_id)
    except (ConstructorDraftError, APIError):
        pass

    return templates.TemplateResponse(request, "_draft_content.html", _build_page_context(request))


@router.post("/formula-tour/draft/pick-name")
def pick_name(request: Request, name: str = Form(...)):
    if not request.state.current_user:
        return RedirectResponse("/auth/login")

    season_id = get_season_id(get_active_season_name())
    participant_id = request.state.current_user["participant_id"]

    try:
        make_naming_pick(season_id, participant_id, name)
    except (ConstructorDraftError, APIError):
        pass

    return templates.TemplateResponse(request, "_draft_content.html", _build_page_context(request))
