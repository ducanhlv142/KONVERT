"""Sign in with Google, sign out, and who is signed in."""

from __future__ import annotations

import logging
import secrets
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from apps.api import google
from apps.api.security import SESSION_COOKIE, current_user, secure_cookies
from core import accounts
from core.config import get_settings
from core.errors import NotFoundError

log = logging.getLogger("konvert.auth")
router = APIRouter(prefix="/auth", tags=["auth"])

_FLOW_COOKIE = "konvert_oauth"
_FLOW_PATH = "/api/auth/google"


@router.get("/me")
def me(request: Request) -> dict[str, Any]:
    settings = get_settings()
    user = current_user(request)
    return {
        "login_available": settings.login_available,
        "login_required": settings.login_available and settings.login_required,
        "user": user and {"name": user.name, "email": user.email, "picture": user.picture},
    }


@router.get("/google/login")
def login() -> Response:
    if not get_settings().login_available:
        raise NotFoundError("Signing in is not set up on this server.")
    flow = google.Flow.new()
    response = RedirectResponse(google.authorize_url(flow), status_code=302)
    response.set_cookie(
        _FLOW_COOKIE,
        f"{flow.state}.{flow.nonce}.{flow.verifier}",
        max_age=600,
        path=_FLOW_PATH,
        httponly=True,
        samesite="lax",
        secure=secure_cookies(),
    )
    return response


@router.get("/google/callback")
def callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
    """Google sends the browser back here. Always ends on our own start page."""
    if not get_settings().login_available:
        raise NotFoundError("Signing in is not set up on this server.")
    parts = request.cookies.get(_FLOW_COOKIE, "").split(".")
    if len(parts) != 3 or not secrets.compare_digest(parts[0].encode(), state.encode()):
        log.warning("sign-in refused: the answer does not belong to this browser")
        return _back("failed")
    if error or not code:
        return _back("cancelled" if error == "access_denied" else "failed")
    try:
        who = google.identify(code, google.Flow(*parts))
    except google.SignInFailed as exc:
        log.warning("sign-in failed: %s", exc)
        return _back("failed")
    if not accounts.allowed(who.email, who.hosted_domain):
        log.info("sign-in refused: the account is not on the list")
        return _back("not_allowed")
    token = accounts.sign_in(who.subject, who.email, who.name, who.picture, who.hosted_domain)
    response = _back("")
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=get_settings().session_days * 86400,
        httponly=True,
        samesite="lax",
        secure=secure_cookies(),
    )
    return response


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    accounts.sign_out(request.cookies.get(SESSION_COOKIE, ""))
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE)
    return response


def _back(problem: str) -> Response:
    home = get_settings().public_url.rstrip("/") + "/"
    response = RedirectResponse(home + (f"?login={problem}" if problem else ""), status_code=303)
    response.delete_cookie(_FLOW_COOKIE, path=_FLOW_PATH)
    return response
