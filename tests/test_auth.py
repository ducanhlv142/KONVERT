"""Sign in with Google. Google itself is replaced; everything on our side is real."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, inspect, select

from apps.api import google
from apps.api.security import COOKIE, SESSION_COOKIE
from core import accounts
from core.config import get_settings
from core.db import Base, Job, LoginSession, User, session_scope, utcnow
from tests.conftest import upload

CLIENT_ID = "test-client.apps.googleusercontent.com"


@pytest.fixture
def signin(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", CLIENT_ID)
    monkeypatch.setattr(s, "google_client_secret", SecretStr("test-secret"))
    monkeypatch.setattr(s, "public_url", "http://testserver")
    yield
    with session_scope() as db:
        for row in [*db.scalars(select(LoginSession)), *db.scalars(select(User))]:
            db.delete(row)


def id_token(**claims: Any) -> str:
    body = {
        "iss": "https://accounts.google.com", "aud": CLIENT_ID, "exp": time.time() + 3600,
        "sub": "1001", "email": "An@Example.com", "email_verified": True,
        "name": "Nguyễn Văn Ấn", "picture": "https://lh3.googleusercontent.com/a/x",
    } | claims  # fmt: skip
    encoded = base64.urlsafe_b64encode(json.dumps(body).encode()).rstrip(b"=").decode()
    return f"header.{encoded}.signature"


def sign_in(client: Any, monkeypatch: pytest.MonkeyPatch, **claims: Any) -> Any:
    """The whole round trip in one browser; returns the final redirect."""
    asked = client.get("/api/auth/google/login", follow_redirects=False)
    assert asked.status_code == 302
    query = {k: v[0] for k, v in parse_qs(urlsplit(asked.headers["location"]).query).items()}

    def answer(url: str, form: dict[str, str]) -> dict[str, Any]:
        assert url == "https://oauth2.googleapis.com/token" and form["code"] == "one-time"
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == query["code_challenge"]
        return {"id_token": id_token(**({"nonce": query["nonce"]} | claims))}

    monkeypatch.setattr(google, "_post", answer)
    return client.get(
        "/api/auth/google/callback",
        params={"code": "one-time", "state": query["state"]},
        follow_redirects=False,
    )


def test_without_google_everything_works_anonymously(client) -> None:  # type: ignore[no-untyped-def]
    assert client.get("/api/auth/me").json() == {
        "login_available": False, "login_required": False, "user": None,
    }  # fmt: skip
    assert client.get("/api/auth/google/login").status_code == 404
    assert client.get("/api/jobs").status_code == 200


def test_authorize_address(client, signin) -> None:  # type: ignore[no-untyped-def]
    r = client.get("/api/auth/google/login", follow_redirects=False)
    url = urlsplit(r.headers["location"])
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert (url.scheme, url.netloc) == ("https", "accounts.google.com")
    assert query["redirect_uri"] == "http://testserver/api/auth/google/callback"
    assert query["response_type"] == "code" and query["code_challenge_method"] == "S256"
    assert "test-secret" not in r.headers["location"]
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_nothing_works_before_signing_in(client, signin) -> None:  # type: ignore[no-untyped-def]
    for call in (
        client.get("/api/jobs"),
        client.post("/api/uploads", json={"filename": "a.txt", "size": 3}),
        client.post("/api/jobs", json={"operation_id": "x", "file_ids": ["y"]}),
        client.get("/api/files/" + "a" * 22),
        client.get("/api/files/" + "a" * 22 + "/preview"),
        client.get("/api/jobs/" + "a" * 22 + "/download"),
        client.get("/api/jobs/" + "a" * 22 + "/events"),
    ):
        assert call.status_code == 401, call.request.url
    assert client.get("/api/health").status_code != 401
    assert client.get("/api/operations").status_code == 200  # the start page lists the tools


def test_sign_in_use_and_sign_out(client, signin, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    r = sign_in(client, monkeypatch)
    assert r.status_code == 303 and r.headers["location"] == "http://testserver/"
    me = client.get("/api/auth/me").json()
    assert me["user"] == {
        "name": "Nguyễn Văn Ấn", "email": "an@example.com",
        "picture": "https://lh3.googleusercontent.com/a/x",
    }  # fmt: skip
    info = upload(client, b"mine")
    assert client.get(f"/api/files/{info['file_id']}").status_code == 200
    token = client.cookies[SESSION_COOKIE]
    with session_scope() as db:
        assert token not in [s.token_hash for s in db.scalars(select(LoginSession))]
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set(SESSION_COOKIE, token)  # an old copy of the cookie is worthless
    assert client.get(f"/api/files/{info['file_id']}").status_code == 401


def test_users_do_not_see_each_other_but_a_second_browser_does(  # type: ignore[no-untyped-def]
    client, signin, monkeypatch
) -> None:
    from fastapi.testclient import TestClient

    from apps.api.main import app

    sign_in(client, monkeypatch)
    info = upload(client, b"mine")
    with TestClient(app) as other, TestClient(app) as second_browser:
        sign_in(other, monkeypatch, sub="2002", email="binh@example.com")
        assert other.get(f"/api/files/{info['file_id']}").status_code == 404
        sign_in(second_browser, monkeypatch, email="new-address@example.com")  # same account
        assert second_browser.get(f"/api/files/{info['file_id']}").status_code == 200
    with session_scope() as db:
        assert len(db.scalars(select(User)).all()) == 2


def test_a_browser_id_cannot_pose_as_a_user(client, signin, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, monkeypatch)
    info = upload(client, b"mine")
    with session_scope() as db:
        owner = accounts.OWNER_PREFIX + db.scalars(select(User)).one().id
    monkeypatch.setattr(get_settings(), "login_required", False)
    client.cookies.clear()
    client.cookies.set(COOKIE, owner)
    assert client.get(f"/api/files/{info['file_id']}").status_code == 404


def test_optional_sign_in_leaves_anonymous_use(client, signin, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "login_required", False)
    assert client.get("/api/auth/me").json()["login_required"] is False
    assert client.get(f"/api/files/{upload(client, b'x')['file_id']}").status_code == 200


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "another-app"},
        {"iss": "https://evil.example"},
        {"exp": time.time() - 3600},
        {"exp": None},
        {"nonce": "replayed"},
        {"email_verified": False},
        {"email": ""},
        {"sub": ""},
    ],
)
def test_bad_identity_is_refused(client, signin, monkeypatch, claims) -> None:  # type: ignore[no-untyped-def]
    r = sign_in(client, monkeypatch, **claims)
    assert r.headers["location"] == "http://testserver/?login=failed"
    assert client.get("/api/auth/me").json()["user"] is None


def test_answer_must_belong_to_this_browser(client, signin, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def never(*_a: object) -> dict[str, Any]:
        raise AssertionError("the code must not be used")

    monkeypatch.setattr(google, "_post", never)
    go = "/api/auth/google/callback?code=stolen&state="
    failed = "http://testserver/?login=failed"
    assert client.get(go + "x", follow_redirects=False).headers["location"] == failed
    client.get("/api/auth/google/login", follow_redirects=False)
    assert client.get(go + "wrong", follow_redirects=False).headers["location"] == failed
    assert client.get(go, follow_redirects=False).headers["location"] == failed


def test_cancelling_at_google_is_not_an_error(client, signin) -> None:  # type: ignore[no-untyped-def]
    asked = client.get("/api/auth/google/login", follow_redirects=False)
    state = parse_qs(urlsplit(asked.headers["location"]).query)["state"][0]
    r = client.get(
        f"/api/auth/google/callback?error=access_denied&state={state}", follow_redirects=False
    )
    assert r.headers["location"].endswith("/?login=cancelled")


@pytest.mark.parametrize(
    ("rule", "email", "domain", "ok"),
    [
        ("", "anyone@gmail.com", "", True),
        ("an@example.com", "an@example.com", "", True),
        ("an@example.com", "binh@example.com", "", False),
        (" @Kuvko.vn , an@example.com", "x@kuvko.vn", "kuvko.vn", True),
        ("@kuvko.vn", "former-employee@kuvko.vn", "", False),  # not managed by the company
        ("@kuvko.vn", "x@evil-kuvko.vn", "evil-kuvko.vn", False),
        ("@gmail.com", "an@gmail.com", "", True),
    ],
)
def test_who_may_sign_in(monkeypatch, rule: str, email: str, domain: str, ok: bool) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "allowed_emails", rule)
    assert accounts.allowed(email, domain) is ok


def test_list_applies_at_sign_in_and_afterwards(client, signin, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "allowed_emails", "someone@else.com")
    r = sign_in(client, monkeypatch)
    assert r.headers["location"].endswith("/?login=not_allowed")
    with session_scope() as db:
        assert db.scalars(select(User)).all() == []  # nothing is kept about refused people
    monkeypatch.setattr(get_settings(), "allowed_emails", "an@example.com")
    sign_in(client, monkeypatch)
    assert client.get("/api/jobs").status_code == 200
    monkeypatch.setattr(get_settings(), "allowed_emails", "someone@else.com")
    assert client.get("/api/jobs").status_code == 401


def test_sessions_expire_and_are_removed(client, signin, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, monkeypatch)
    with session_scope() as db:
        db.scalars(select(LoginSession)).one().expires_at = utcnow() - timedelta(seconds=1)
    assert client.get("/api/jobs").status_code == 401
    accounts.remove_expired_sessions()
    with session_scope() as db:
        assert db.scalars(select(LoginSession)).all() == []


def test_cookies_are_secure_behind_https(client, signin, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "public_url", "https://konvert.example")
    r = client.get("/api/auth/google/login", follow_redirects=False)
    assert "secure" in r.headers["set-cookie"].lower()


def test_token_request_over_http() -> None:
    """The real request, against a small local server in Google's place."""
    seen: dict[str, Any] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            seen["form"] = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            ok = self.path == "/ok"
            body = b'{"id_token": "a.b.c"}' if ok else b'{"error": "invalid_grant"}'
            self.send_response(200 if ok else 400)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert google._post(base + "/ok", {"code": "ấ&="}) == {"id_token": "a.b.c"}
        assert seen["form"] == {"code": ["ấ&="]}
        with pytest.raises(google.SignInFailed, match="400"):
            google._post(base + "/bad", {})
    finally:
        server.shutdown()
        server.server_close()
    with pytest.raises(google.SignInFailed):
        google._post(base + "/gone", {})


def test_migrations_build_the_same_tables(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from alembic import command
    from alembic.config import Config

    from core import db as database

    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    monkeypatch.setattr(get_settings(), "database_url", url)
    database.reset_db_caches()
    try:
        command.upgrade(Config("alembic.ini"), "head")
        made = inspect(create_engine(url))
        for table in Base.metadata.sorted_tables:
            columns = {c["name"]: c["nullable"] for c in made.get_columns(table.name)}
            assert columns == {c.name: c.nullable for c in table.columns}, table.name
            indexed = {tuple(i["column_names"]) for i in made.get_indexes(table.name)}
            assert indexed == {tuple(c.name for c in i.columns) for i in table.indexes}
        command.downgrade(Config("alembic.ini"), "0001")
    finally:
        database.get_engine().dispose()
        database.reset_db_caches()
    assert Job.__tablename__ == "jobs"
