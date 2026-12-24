"""Sign in with Google: OpenID Connect, authorization code flow with PKCE, all on the server.

The browser only ever sees a random session cookie. Google's tokens are used once, to learn who
signed in, and are not stored.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from core.config import get_settings

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - an address, not a secret
_ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class SignInFailed(Exception):
    """The answer from Google cannot be trusted or used. The text is for the log."""


@dataclass(frozen=True)
class Flow:
    """What must come back unchanged from Google; kept in a short-lived cookie meanwhile."""

    state: str
    nonce: str
    verifier: str

    @staticmethod
    def new() -> Flow:
        return Flow(*(secrets.token_urlsafe(32) for _ in range(3)))


@dataclass(frozen=True)
class Identity:
    subject: str  # Google's stable id for the account; addresses can change
    email: str
    name: str
    picture: str
    hosted_domain: str  # set by Google only for accounts managed by that organisation


def redirect_uri() -> str:
    return get_settings().public_url.rstrip("/") + "/api/auth/google/callback"


def authorize_url(flow: Flow) -> str:
    digest = hashlib.sha256(flow.verifier.encode()).digest()
    query = {
        "client_id": get_settings().google_client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTHORIZE_URL}?{urllib.parse.urlencode(query)}"


def identify(code: str, flow: Flow) -> Identity:
    """Exchange the one-time `code` and return who signed in."""
    settings = get_settings()
    answer = _post(
        TOKEN_URL,
        {
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret.get_secret_value(),
            "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code",
            "code_verifier": flow.verifier,
        },
    )
    # The token comes straight from Google over TLS, which stands in for checking its signature
    # (OpenID Connect Core 3.1.3.7, item 6). Everything it claims is still checked.
    return _identity(_claims(str(answer.get("id_token", ""))), flow.nonce)


def _post(url: str, form: dict[str, str]) -> dict[str, Any]:
    request = urllib.request.Request(  # noqa: S310 - fixed https address
        url, urllib.parse.urlencode(form).encode(), {"Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            answer = json.loads(response.read(1_000_000))
    except urllib.error.HTTPError as exc:
        raise SignInFailed(f"token endpoint answered {exc.code}") from exc
    except (OSError, ValueError) as exc:
        raise SignInFailed(f"token endpoint: {type(exc).__name__}") from exc
    if not isinstance(answer, dict):
        raise SignInFailed("unexpected token answer")
    return answer


def _claims(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise SignInFailed("no id token")
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except ValueError as exc:
        raise SignInFailed("unreadable id token") from exc
    if not isinstance(claims, dict):
        raise SignInFailed("unreadable id token")
    return claims


def _identity(claims: dict[str, Any], nonce: str) -> Identity:
    if claims.get("iss") not in _ISSUERS:
        raise SignInFailed("wrong issuer")
    if claims.get("aud") != get_settings().google_client_id:
        raise SignInFailed("token is for another application")
    expires = claims.get("exp")
    if not isinstance(expires, int | float) or expires < time.time() - 60:
        raise SignInFailed("token has expired")
    if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
        raise SignInFailed("wrong nonce")
    subject, email = str(claims.get("sub", "")), str(claims.get("email", "")).strip().lower()
    if not subject or "@" not in email or claims.get("email_verified") is not True:
        raise SignInFailed("no verified address")
    picture = str(claims.get("picture", ""))
    return Identity(
        subject=subject[:255],
        email=email[:320],
        name=str(claims.get("name") or email.split("@")[0])[:200],
        picture=picture[:1000] if picture.startswith("https://") else "",
        hosted_domain=str(claims.get("hd", "")).lower()[:255],
    )
