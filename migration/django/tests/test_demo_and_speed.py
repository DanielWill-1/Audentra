"""The demo sign-in, and the shortcuts that keep pages fast on a distant database."""

import re
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pytest
from apps.accounts.principals import SupabaseUser
from apps.accounts.services import verified_cache
from apps.accounts.services.gotrue import AuthServiceError
from apps.accounts.services.tokens import AUTH_SESSION_KEY, _principal
from apps.accounts.sessions import SessionStore
from apps.ai.services import AIProviderError
from apps.db import rls
from apps.templates_app import selectors as template_selectors
from django.conf import settings
from django.db import DatabaseError
from django.test import Client, override_settings

from tests.test_accounts import SUBJECT, make_session, tokens

DEMO_EMAIL = "demo@voiceform.local"
IDENTITY = (SUBJECT, "synthetic@example.test", {"first_name": "Test"})
demo_on = override_settings(DEMO_LOGIN_PASSWORD="synthetic-demo-password")


def signed_in_as(email: str) -> Any:
    user = _principal(SUBJECT, email, {})
    return patch("apps.accounts.middleware.authenticate_session", return_value=user)


@demo_on
def test_demo_page_explains_the_shared_account_before_signing_in() -> None:
    with patch("apps.accounts.views.GoTrueClient") as auth:
        page = Client().get("/demo")
    assert page.status_code == 200
    assert b"every visitor shares" in page.content
    auth.assert_not_called()  # a link or prefetch must never sign anyone in
    assert b"Try the demo" in Client().get("/login/").content


@demo_on
@pytest.mark.django_db
def test_demo_button_signs_in_and_keeps_a_safe_destination() -> None:
    client = Client()
    with patch("apps.accounts.views.GoTrueClient") as auth:
        auth.return_value.sign_in.return_value = tokens()
        response = client.post("/demo/", {"next": "/AIVoiceAutoFill"})
        outside = Client().post("/demo/", {"next": "https://evil.example/"})
    auth.return_value.sign_in.assert_called_with(DEMO_EMAIL, "synthetic-demo-password")
    assert response["Location"] == "/AIVoiceAutoFill"
    assert outside["Location"] == "/dashboard"
    key = client.cookies[settings.SESSION_COOKIE_NAME].value
    assert SessionStore(session_key=key)[AUTH_SESSION_KEY]["subject"] == SUBJECT


@demo_on
def test_demo_sign_in_needs_csrf_and_never_replaces_a_signed_in_account() -> None:
    with patch("apps.accounts.views.GoTrueClient") as auth:
        assert Client(enforce_csrf_checks=True).post("/demo/").status_code == 403
        with signed_in_as("synthetic@example.test"):
            assert Client().post("/demo/")["Location"] == "/dashboard"
        auth.assert_not_called()


@demo_on
def test_broken_demo_login_does_not_blame_the_visitor() -> None:
    with patch("apps.accounts.views.GoTrueClient") as auth:
        auth.return_value.sign_in.side_effect = AuthServiceError("no", kind="invalid")
        response = Client().post("/demo/")
    assert response.status_code == 503
    assert b"The demo is unavailable right now" in response.content


def test_demo_is_hidden_when_no_password_is_configured() -> None:
    assert Client().get("/demo")["Location"] == "/login"
    assert b"Try the demo" not in Client().get("/login/").content


def test_shared_demo_password_cannot_be_changed() -> None:
    values = {"password": "a-new-password", "confirm_password": "a-new-password"}
    with signed_in_as(DEMO_EMAIL.upper()), patch("apps.accounts.views.GoTrueClient") as auth:
        assert Client().post("/change-password/", values).status_code == 403
        auth.assert_not_called()
    with signed_in_as("synthetic@example.test"):
        assert Client().get("/change-password/").status_code == 200


@pytest.mark.django_db
def test_verified_login_is_remembered_briefly_and_forgotten_on_sign_out() -> None:
    client = Client()
    make_session(client)
    verified_cache._entries.clear()
    with (
        override_settings(AUTH_VERIFY_CACHE_SECONDS=60),
        patch("apps.accounts.services.verified_cache.monotonic", return_value=100.0) as clock,
        patch("apps.accounts.services.tokens.GoTrueClient") as auth,
    ):
        get_user = auth.return_value.get_user
        get_user.return_value = IDENTITY
        client.get("/login/")
        client.get("/login/")
        assert get_user.call_count == 1
        clock.return_value = 161.0
        client.get("/login/")
        assert get_user.call_count == 2
        client.post("/logout/")
        assert not verified_cache._entries


@pytest.mark.django_db
def test_rejected_login_is_not_remembered() -> None:
    client = Client()
    make_session(client)
    verified_cache._entries.clear()
    with (
        override_settings(AUTH_VERIFY_CACHE_SECONDS=60),
        patch("apps.accounts.services.tokens.GoTrueClient") as auth,
    ):
        auth.return_value.get_user.side_effect = AuthServiceError("no", kind="invalid")
        assert client.get("/login/").status_code == 200
    assert not verified_cache._entries


def test_shared_reads_open_one_transaction_and_recover_after_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log: list[str] = []

    @contextmanager
    def transaction(user: SupabaseUser) -> Iterator[None]:
        token = rls._active_user.set(user.id)
        log.append("begin")
        try:
            yield
            log.append("commit")
        except BaseException:
            log.append("rollback")
            raise
        finally:
            rls._active_user.reset(token)

    monkeypatch.setattr(rls, "_rls_transaction", transaction)
    user = _principal(SUBJECT, None, {})
    with rls.shared_rls_reads(user):
        assert log == []
        for _ in range(3):
            with rls.rls_context(user), rls.rls_context(user):
                assert rls.require_rls_context() == user.id
        assert log == ["begin"]
        with pytest.raises(DatabaseError), rls.rls_context(user):
            raise DatabaseError
        with rls.rls_context(user):
            pass
        other = _principal(str(UUID(int=2)), None, {})
        with pytest.raises(rls.RlsContextError), rls.rls_context(other):
            pass
    assert log == ["begin", "rollback", "begin", "commit"]
    with pytest.raises(rls.RlsContextError):
        rls.require_rls_context()


def test_failed_ai_reply_keeps_the_draft_without_javascript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    template = {
        "id": UUID(int=5),
        "name": "Intake",
        "category": "healthcare",
        "form_data": {"fields": [{"id": "name", "label": "Name", "type": "text"}]},
    }
    monkeypatch.setattr(template_selectors, "get_template", lambda *_a, **_k: template)
    values = {
        "action": "extract",
        "template_id": str(UUID(int=5)),
        "submission_key": str(UUID(int=6)),
        "conversation_json": "[]",
        "form_data": '{"name": "Draft Ana"}',
        "message": "hello",
    }
    with (
        signed_in_as("synthetic@example.test"),
        override_settings(USE_MOCK_AI=True),
        patch("apps.application.views.ai_services.extract", side_effect=AIProviderError("down")),
    ):
        failed = Client().post("/AIVoiceAutoFill", values)
        empty = Client().post("/AIVoiceAutoFill", {**values, "message": ""})
    assert b'value="Draft Ana"' in failed.content
    assert b'value="Draft Ana"' in empty.content


def test_templates_from_other_accounts_hide_controls_that_would_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def row(number: int, owner: str) -> dict[str, Any]:
        return {
            "id": UUID(int=number),
            "name": f"Template {number}",
            "category": "hr",
            "form_data": {"fields": []},
            "visibility": "visible",
            "created_by": UUID(owner),
            "shared_with": [],
            "reviews": [],
        }

    def page(template: dict[str, Any]) -> str:
        monkeypatch.setattr(template_selectors, "list_templates", lambda *_a, **_k: [template])
        with signed_in_as("synthetic@example.test"):
            return Client().get("/templates").content.decode()

    for name in ("list_received_shares", "list_sent_shares", "list_review_queue"):
        monkeypatch.setattr(template_selectors, name, lambda *_a, **_k: [])
    mine, other = page(row(7, SUBJECT)), page(row(8, str(UUID(int=99))))
    assert 'value="delete"' in mine and 'value="update"' in mine
    assert "From another account" in other and 'value="duplicate"' in other
    assert 'value="delete"' not in other and 'value="update"' not in other


def test_render_installs_the_same_packages_as_the_lock_file() -> None:
    """Render uses requirements-render.txt; a stale copy only fails after deploying."""
    root = settings.BASE_DIR
    locked = {
        package["name"]: package
        for package in tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))["package"]
    }
    text = (root / "requirements-render.txt").read_text(encoding="utf-8")
    exported = dict(re.findall(r"^([a-z0-9-]+)==([^ ;]+)", text, re.MULTILINE))
    assert "psycopg-pool" in exported
    assert {name: locked[name]["version"] for name in exported} == exported
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    for requirement in project["dependencies"]:
        assert re.split(r"[\[<>=]", requirement)[0].lower() in exported
