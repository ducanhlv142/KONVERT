"""Signed-in users and their sessions."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import delete, select

from core.config import get_settings
from core.db import LoginSession, User, session_scope, utcnow

# Owner ids of users contain a colon, which an anonymous browser id can never contain.
OWNER_PREFIX = "user:"


def allowed(email: str, hosted_domain: str) -> bool:
    """KONVERT_ALLOWED_EMAILS: addresses and `@domain` entries. Empty lets every Google account in.

    A domain is matched against the organisation Google states, not the text of the address:
    anyone can open a Google account with an address they had at a company at some time.
    """
    entries = [e.strip().lower() for e in get_settings().allowed_emails.split(",") if e.strip()]
    if not entries or email in entries:
        return True
    if "@gmail.com" in entries and email.endswith("@gmail.com"):
        return True
    return bool(hosted_domain) and f"@{hosted_domain}" in entries


def sign_in(subject: str, email: str, name: str, picture: str, hosted_domain: str) -> str:
    """Create or update the user and open a session. Returns the secret for the cookie."""
    token = secrets.token_urlsafe(32)
    now = utcnow()
    with session_scope() as db:
        user = db.scalar(select(User).where(User.google_sub == subject))
        if user is None:
            user = User(id=secrets.token_urlsafe(16), google_sub=subject, created_at=now)
            db.add(user)
        user.email, user.name, user.picture = email, name, picture
        user.hosted_domain, user.last_login_at = hosted_domain, now
        db.flush()
        db.add(
            LoginSession(
                token_hash=_hash(token),
                user_id=user.id,
                expires_at=now + timedelta(days=get_settings().session_days),
            )
        )
    return token


def user_for(token: str) -> User | None:
    """The user of a session cookie, if it is valid and the user is still allowed in."""
    if not token:
        return None
    with session_scope() as db:
        user = db.scalar(
            select(User)
            .join(LoginSession, LoginSession.user_id == User.id)
            .where(LoginSession.token_hash == _hash(token), LoginSession.expires_at > utcnow())
        )
    return user if user is not None and allowed(user.email, user.hosted_domain) else None


def sign_out(token: str) -> None:
    with session_scope() as db:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == _hash(token)))


def remove_expired_sessions() -> None:
    with session_scope() as db:
        db.execute(delete(LoginSession).where(LoginSession.expires_at <= utcnow()))


def _hash(token: str) -> str:
    """Only this is stored, so a copy of the database does not let anyone in."""
    return hashlib.sha256(token.encode()).hexdigest()
