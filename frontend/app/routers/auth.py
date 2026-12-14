from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from supabase_auth.errors import AuthApiError

from app.services.auth import (
    derive_display_name,
    send_password_reset,
    set_new_password,
    sign_in_with_email,
    sign_up_with_email,
    verify_recovery_token,
)
from app.services.participants import (
    MAX_ACTIVE_PARTICIPANTS,
    LeagueFullError,
    count_active_participants,
    get_or_create_participant,
    get_participant_by_auth_user_id,
)

router = APIRouter(prefix="/auth")
templates = Jinja2Templates(directory="app/templates")


def _log_in_session(
    request: Request, *, user, access_token: str, refresh_token: str, expires_at, avatar_url: str | None = None
) -> None:
    """Shared by every path that ends with a valid access/refresh token
    pair for a real user — login, signup, and the reset-password
    confirmation. Mirrors a participant row onto the session cookie the
    same way CurrentUserMiddleware expects (see AUTH_SESSION_KEYS)."""
    participant = get_participant_by_auth_user_id(user.id)

    request.session["auth_user_id"] = user.id
    request.session["access_token"] = access_token
    request.session["refresh_token"] = refresh_token
    request.session["expires_at"] = expires_at
    request.session["avatar_url"] = avatar_url

    if participant:
        request.session["participant_id"] = participant["id"]
        request.session["role"] = participant["role"]
        request.session["is_active"] = participant["is_active"]
        request.session["display_name"] = participant["display_name"]
    else:
        for key in ("participant_id", "role", "is_active"):
            request.session.pop(key, None)
        request.session["display_name"] = derive_display_name(user.user_metadata)


@router.get("/login")
def login_page(request: Request):
    if request.state.current_user:
        return RedirectResponse("/")
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/login")
def login_submit(request: Request, email: str = Form(...), password: str = Form(...)):
    try:
        session = sign_in_with_email(email.strip(), password)
    except AuthApiError as exc:
        return templates.TemplateResponse(
            request, "login.html", {"error": exc.message}, status_code=400
        )

    _log_in_session(
        request,
        user=session.user,
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        expires_at=session.expires_at,
    )
    return RedirectResponse("/", status_code=303)


@router.get("/signup")
def signup_page(request: Request):
    if request.state.current_user:
        return RedirectResponse("/")
    full = count_active_participants() >= MAX_ACTIVE_PARTICIPANTS
    return templates.TemplateResponse(request, "signup.html", {"error": None, "sent": False, "full": full})


@router.post("/signup")
def signup_submit(
    request: Request,
    display_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
):
    display_name = display_name.strip()
    email = email.strip()

    if count_active_participants() >= MAX_ACTIVE_PARTICIPANTS:
        return templates.TemplateResponse(request, "signup.html", {"error": None, "sent": False, "full": True})

    if password != confirm_password:
        return templates.TemplateResponse(
            request, "signup.html", {"error": "Passwords don't match.", "sent": False, "full": False}, status_code=400
        )

    try:
        session = sign_up_with_email(email, password)
    except AuthApiError as exc:
        return templates.TemplateResponse(
            request, "signup.html", {"error": exc.message, "sent": False, "full": False}, status_code=400
        )

    if session is None:
        # "Confirm email" is on for this Supabase project — the user
        # exists but there's no session yet, so there's no auth_user_id
        # to attach a participants row to. They'll land here again (or
        # at /auth/login) after clicking the confirmation link, at which
        # point sign-in creates the session and /auth/join creates the
        # participant row.
        return templates.TemplateResponse(request, "signup.html", {"error": None, "sent": True, "full": False})

    try:
        get_or_create_participant(session.user.id, display_name, email=email)
    except LeagueFullError as exc:
        # Rare race: the cap filled between the page-load check above and
        # this submit. The Supabase user still exists (sign_up_with_email
        # already created it) — fine, they just can't join the roster.
        return templates.TemplateResponse(request, "signup.html", {"error": str(exc), "sent": False, "full": True})

    _log_in_session(
        request,
        user=session.user,
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        expires_at=session.expires_at,
    )

    return RedirectResponse("/", status_code=303)


@router.get("/forgot-password")
def forgot_password_page(request: Request):
    return templates.TemplateResponse(request, "forgot_password.html", {"sent": False})


@router.post("/forgot-password")
def forgot_password_submit(request: Request, email: str = Form(...)):
    redirect_to = str(request.url_for("auth_reset_password"))
    try:
        send_password_reset(email.strip(), redirect_to)
    except AuthApiError:
        pass  # Don't reveal whether the address has an account either way.
    return templates.TemplateResponse(request, "forgot_password.html", {"sent": True})


@router.get("/reset-password", name="auth_reset_password")
def reset_password_page(request: Request, token_hash: str | None = None):
    if token_hash:
        try:
            session = verify_recovery_token(token_hash)
        except AuthApiError:
            session = None
        if session:
            request.session["reset_access_token"] = session.access_token
            request.session["reset_refresh_token"] = session.refresh_token
            request.session["reset_expires_at"] = session.expires_at

    if not request.session.get("reset_access_token"):
        return templates.TemplateResponse(
            request,
            "reset_password.html",
            {"error": "This reset link is invalid or has expired — request a new one.", "ready": False},
        )

    return templates.TemplateResponse(request, "reset_password.html", {"error": None, "ready": True})


@router.post("/reset-password")
def reset_password_submit(
    request: Request, password: str = Form(...), confirm_password: str = Form(...)
):
    access_token = request.session.get("reset_access_token")
    refresh_token = request.session.get("reset_refresh_token")
    if not access_token or not refresh_token:
        return templates.TemplateResponse(
            request,
            "reset_password.html",
            {"error": "This reset link is invalid or has expired — request a new one.", "ready": False},
        )

    if password != confirm_password:
        return templates.TemplateResponse(
            request, "reset_password.html", {"error": "Passwords don't match.", "ready": True}, status_code=400
        )

    try:
        session = set_new_password(access_token, refresh_token, password)
    except AuthApiError as exc:
        return templates.TemplateResponse(
            request, "reset_password.html", {"error": exc.message, "ready": True}, status_code=400
        )

    request.session.pop("reset_access_token", None)
    request.session.pop("reset_refresh_token", None)
    request.session.pop("reset_expires_at", None)

    _log_in_session(
        request,
        user=session.user,
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        expires_at=session.expires_at,
    )

    return RedirectResponse("/", status_code=303)


@router.post("/join")
def join(request: Request):
    """Claims a participants row for a visitor who's already authenticated
    but hasn't registered yet — happens when "Confirm email" is on: the
    account exists and they've since confirmed/logged in, but /auth/signup
    never got to create their participant row (see sign_up_with_email's
    session=None case)."""
    if not request.state.current_user:
        return RedirectResponse("/auth/login")
    if request.state.current_user.get("participant_id"):
        return RedirectResponse("/", status_code=303)  # already registered, no-op

    auth_user_id = request.session.get("auth_user_id")
    if not auth_user_id:
        return RedirectResponse("/auth/login")

    try:
        participant = get_or_create_participant(auth_user_id, request.state.current_user["display_name"])
    except LeagueFullError:
        request.session["join_error"] = f"The league is full ({MAX_ACTIVE_PARTICIPANTS} members) — sorry!"
        return RedirectResponse("/", status_code=303)

    request.session["participant_id"] = participant["id"]
    request.session["role"] = participant["role"]
    request.session["is_active"] = participant["is_active"]
    request.session["display_name"] = participant["display_name"]

    return RedirectResponse("/", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
