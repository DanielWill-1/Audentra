"""Daily provider limits and the public access mode used on Render."""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import UUID

import pytest
from apps.accounts.principals import SupabaseUser
from apps.api.consent import CLOUD_AI_CONSENT_POLICY_VERSION
from apps.api.models import DailyUsage
from apps.api.quota import DailyQuotaExceeded, consume_daily_quota
from apps.api.throttling import clear_rate_limits
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.utils import timezone

pytestmark = pytest.mark.django_db
ANA = SupabaseUser(UUID(int=1), "ana@example.test", {})
BEN = SupabaseUser(UUID(int=2), "ben@example.test", {})
LIMITS = {"chat": (2, 3), "stt": (1, 3), "tts": (1, 3)}


@pytest.fixture(autouse=True)
def render_like_settings() -> Iterator[None]:
    clear_rate_limits()
    with override_settings(
        AI_DAILY_LIMITS=LIMITS,
        P3_SERVICES_ENABLED=True,
        P3_SERVICE_ACCESS_MODE="public",
        SPEECH_BACKEND="groq",
        TTS_BACKEND="groq",
        USE_MOCK_AI=False,
        GROQ_API_KEY="synthetic",
    ):
        yield
    clear_rate_limits()


def visitor(**options: object) -> Client:
    return Client(
        HTTP_HOST="127.0.0.1:8000",
        REMOTE_ADDR="203.0.113.19",
        HTTP_X_CLOUD_AI_CONSENT=CLOUD_AI_CONSENT_POLICY_VERSION,
        **options,  # type: ignore[arg-type]
    )


def signed_in(user: SupabaseUser | None = ANA) -> object:
    return patch("apps.api.middleware.authenticate_session", return_value=user)


def test_account_limit_then_site_limit_then_next_day() -> None:
    consume_daily_quota(ANA, "chat")
    consume_daily_quota(ANA, "chat")
    with pytest.raises(DailyQuotaExceeded, match="This account"):
        consume_daily_quota(ANA, "chat")
    consume_daily_quota(BEN, "chat")
    with pytest.raises(DailyQuotaExceeded, match="This demo"):
        consume_daily_quota(BEN, "chat")

    # Refused calls are not counted, on either counter.
    assert DailyUsage.objects.get(subject="site").count == 3
    assert DailyUsage.objects.get(subject=str(BEN.id)).count == 1

    with patch("apps.api.quota.timezone.now", return_value=timezone.now() + timedelta(days=8)):
        consume_daily_quota(BEN, "chat")
    assert DailyUsage.objects.count() == 2  # the old day's rows were removed


def test_each_service_stops_calling_the_provider_at_its_limit() -> None:
    def post(client: Client, path: str) -> int:
        if path == "/api/transcribe/":
            audio = SimpleUploadedFile("a.webm", b"abc")
            data = {"audio": audio, "mimeType": "audio/webm"}
            return client.post(path, data).status_code
        body = {"text": "Hi"} if path == "/api/tts/" else {"userInput": "Hi", "formFields": []}
        return client.post(path, body, content_type="application/json").status_code

    chat = Mock(return_value={"response": "ok", "extractedData": {}})
    with (
        signed_in(),  # type: ignore[attr-defined]
        patch("apps.speech.backends.groq.transcribe", return_value="hello") as stt,
        patch("apps.speech.backends.groq.synthesize", return_value=b"wav") as tts,
        patch("apps.ai.views.extract", chat),
    ):
        client = visitor()
        assert [post(client, "/api/transcribe/") for _ in range(2)] == [200, 429]
        assert [post(client, "/api/tts/") for _ in range(2)] == [200, 429]
        assert [post(client, "/api/ai/extract/") for _ in range(3)] == [200, 200, 429]
    assert (stt.call_count, tts.call_count, chat.call_count) == (1, 1, 2)


def test_public_mode_still_requires_a_session_and_csrf() -> None:
    with signed_in(None):  # type: ignore[attr-defined]
        assert visitor().post("/api/tts/", {}, "application/json").status_code == 401
    with signed_in():  # type: ignore[attr-defined]
        strict = visitor(enforce_csrf_checks=True)
        assert strict.post("/api/tts/", {}, "application/json").status_code == 403
    assert not DailyUsage.objects.exists()


def test_public_mode_rate_limits_each_account_not_the_shared_proxy_address() -> None:
    with override_settings(P3_RATE_LIMIT_REQUESTS=1, TTS_BACKEND="mock"):
        for user in (ANA, BEN):
            with signed_in(user):  # type: ignore[attr-defined]
                codes = [
                    visitor().post("/api/tts/", {"text": "Hi"}, "application/json").status_code
                    for _ in range(2)
                ]
            assert codes == [200, 429]


def render_settings(**extra: str) -> subprocess.CompletedProcess[str]:
    """Load the Render profile in a clean process with synthetic values."""
    names = (
        "P3_SERVICES_ENABLED",
        "P3_SERVICE_ACCESS_MODE",
        "USE_MOCK_AI",
        "SPEECH_BACKEND",
        "TTS_BACKEND",
        "AI_DAILY_LIMITS",
        "CSRF_TRUSTED_ORIGINS",
    )
    database = "postgresql://{}:x@db.example.supabase.co:5432/postgres?sslmode=require"
    environment = {
        **os.environ,
        "RENDER_EXTERNAL_HOSTNAME": "demo.onrender.com",
        "RENDER_EXTERNAL_URL": "https://demo.onrender.com",
        "DJANGO_ALLOWED_HOSTS": "",
        "DJANGO_CSRF_TRUSTED_ORIGINS": "",
        "DJANGO_SECRET_KEY": "synthetic-" * 6,
        "DJANGO_DATABASE_URL": database.format("django_app"),
        "DJANGO_SUPABASE_DATABASE_URL": database.format("django_data"),
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_synthetic",
        "P3_SERVICES_ENABLED": "true",
        "USE_MOCK_AI": "false",
        "SPEECH_BACKEND": "groq",
        "TTS_BACKEND": "groq",
        **extra,
    }
    code = (
        "import json, config.settings.render as s;"
        f"print(json.dumps({{n: getattr(s, n) for n in {names!r}}}))"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def test_render_profile_enables_limited_services_and_has_an_off_switch() -> None:
    on = json.loads(render_settings(DEMO_TTS_PER_USER="5").stdout)
    assert on["P3_SERVICE_ACCESS_MODE"] == "public"
    assert on["SPEECH_BACKEND"] == on["TTS_BACKEND"] == "groq" and on["USE_MOCK_AI"] is False
    assert on["AI_DAILY_LIMITS"] == {"chat": [30, 120], "stt": [20, 150], "tts": [5, 60]}

    off = json.loads(render_settings(P3_SERVICES_ENABLED="false").stdout)
    assert off["P3_SERVICES_ENABLED"] is False and off["USE_MOCK_AI"] is True
    assert off["SPEECH_BACKEND"] == off["TTS_BACKEND"] == "mock"

    invalid = render_settings(DEMO_CHAT_PER_SITE="-1")
    assert invalid.returncode != 0 and "DEMO_CHAT_PER_SITE" in invalid.stderr


def test_render_profile_ignores_local_csrf_origins() -> None:
    copied = render_settings(
        DJANGO_CSRF_TRUSTED_ORIGINS="http://127.0.0.1:8000, *,https://www.example.test"
    )
    assert json.loads(copied.stdout)["CSRF_TRUSTED_ORIGINS"] == [
        "https://demo.onrender.com",
        "https://www.example.test",
    ]
