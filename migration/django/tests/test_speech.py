import base64
from collections.abc import Iterator
from unittest.mock import patch
from uuid import UUID

import httpx
import pytest
from apps.accounts.principals import SupabaseUser
from apps.api.consent import CLOUD_AI_CONSENT_POLICY_VERSION
from apps.speech.backends import groq, mock
from apps.speech.services import (
    AudioInputError,
    TextInputError,
    clean_tts_text,
    synthesize_speech,
    transcribe_audio,
    validate_multipart_audio,
)
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from tests.reference_contracts import (
    mounted_tts_request,
    mounted_tts_success,
)

ORIGIN = "http://127.0.0.1:8000"
HOST = "127.0.0.1:8000"
MARKER = "retired-p3-marker"


@pytest.fixture(autouse=True)
def clear_boundary_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from apps.api.throttling import clear_rate_limits

    clear_rate_limits()
    monkeypatch.setattr(
        "apps.api.middleware.authenticate_session",
        lambda _request: SupabaseUser(
            id=UUID("00000000-0000-4000-8000-000000000001"),
            email="synthetic@example.test",
            user_metadata={},
        ),
    )
    with override_settings(
        P3_SERVICES_ENABLED=False,
        SPEECH_BACKEND="mock",
        TTS_BACKEND="mock",
        USE_MOCK_AI=True,
    ):
        yield


def service_client() -> Client:
    return Client(
        HTTP_HOST=HOST,
        HTTP_ORIGIN=ORIGIN,
        HTTP_X_CLOUD_AI_CONSENT=CLOUD_AI_CONSENT_POLICY_VERSION,
    )


def test_multipart_audio_byte_cap() -> None:
    with override_settings(P3_MAX_AUDIO_BYTES=3):
        upload = SimpleUploadedFile("audio.webm", b"abcd", content_type="audio/webm")
        with pytest.raises(AudioInputError, match="too large"):
            validate_multipart_audio(upload, "audio/webm")


def test_multipart_empty_audio_is_rejected() -> None:
    upload = SimpleUploadedFile("audio.webm", b"", content_type="audio/webm")
    with pytest.raises(AudioInputError, match="empty"):
        validate_multipart_audio(upload, "audio/webm")


def test_mock_transcription_is_deterministic_and_empty_provider_result_falls_back() -> None:
    assert transcribe_audio(b"abc", "audio/webm", use_mock=True).startswith("This is a mock")
    assert transcribe_audio(b"abc", "audio/webm", backend=lambda _audio, _mime: "") == (
        "Transcription failed"
    )


@pytest.mark.parametrize(
    ("mime_type", "filename", "sent_mime"),
    [
        ("audio/wav", "recording.wav", "audio/wav"),
        ("audio/webm;codecs=opus", "recording.webm", "audio/webm"),
        ("audio/ogg;codecs=opus", "recording.ogg", "audio/ogg"),
        ("audio/mp4", "recording.mp4", "audio/mp4"),
    ],
)
def test_groq_stt_sends_normalized_recording(
    mime_type: str, filename: str, sent_mime: str
) -> None:
    response = httpx.Response(200, json={"text": " hello "})
    with patch("apps.speech.backends.groq._post", return_value=response) as post:
        assert groq.transcribe(b"abc", mime_type) == "hello"
    assert post.call_args.kwargs["files"] == {"file": (filename, b"abc", sent_mime)}


def test_groq_stt_rejects_unknown_audio_before_provider_access() -> None:
    with (
        patch("apps.speech.backends.groq._post") as post,
        pytest.raises(groq.SpeechProviderError, match="Unsupported audio format"),
    ):
        groq.transcribe(b"abc", "audio/unknown")
    post.assert_not_called()


def test_tts_ascii_filter_and_terminal_punctuation() -> None:
    assert clean_tts_text("  Héllo—   world\u00a0!") == "Hllo world !"
    assert clean_tts_text("Already finished?") == "Already finished?"
    assert clean_tts_text("plain text") == "plain text."
    assert clean_tts_text("!!!") == "!!!"
    with pytest.raises(TextInputError, match="5000"):
        clean_tts_text("a" * 5001)
    assert clean_tts_text("😀" * 2499 + "aa") == "aa."
    with pytest.raises(TextInputError, match="5000"):
        clean_tts_text("😀" * 2500 + "a")
    with pytest.raises(TextInputError, match="required"):
        clean_tts_text("")


def test_tts_js_falsy_defaults_and_legacy_metadata() -> None:
    received: dict[str, object] = {}

    def synthesize(text: str, voice: dict[str, object], options: dict[str, object]) -> bytes:
        received.update(text=text, voice=voice, options=options)
        return b"synthetic-mp3-fixture"

    result = synthesize_speech(
        "Hello",
        {"name": "", "languageCode": "en-GB"},
        {"audioEncoding": "", "speakingRate": 0, "pitch": 0},
        backend=synthesize,
    )
    expected = mounted_tts_request(
        "Hello.",
        {"name": "", "languageCode": "en-GB"},
        {"audioEncoding": "", "speakingRate": 0, "pitch": 0},
    )
    expected_voice = expected["voice"]
    expected_audio = expected["audioConfig"]
    assert isinstance(expected_voice, dict)
    assert isinstance(expected_audio, dict)
    assert received["text"] == expected["input"]["text"]
    assert received["voice"] == {
        "language_code": expected_voice["languageCode"],
        "name": expected_voice["name"],
        "ssml_gender": expected_voice["ssmlGender"],
    }
    assert received["options"] == {
        "audio_encoding": expected_audio["audioEncoding"],
        "speaking_rate": expected_audio["speakingRate"],
        "pitch": expected_audio["pitch"],
        "volume_gain_db": expected_audio["volumeGainDb"],
        "effects_profile_id": expected_audio["effectsProfileId"],
    }
    assert result == mounted_tts_success(
        b"synthetic-mp3-fixture", "Hello.", "en-US-Neural2-D", "MP3"
    )


def test_default_mock_audio_is_an_mp3_fixture_for_the_browser() -> None:
    assert mock.MOCK_AUDIO.startswith(b"ID3")
    response = synthesize_speech("Test playback", use_mock=True)
    assert base64.b64decode(response["audioContent"]) == mock.MOCK_AUDIO


@pytest.mark.parametrize(
    ("provider_status", "expected_status"), [(400, 400), (429, 429), (401, 401), (503, 502)]
)
def test_groq_tts_errors_keep_http_status_without_provider_text(
    provider_status: int, expected_status: int
) -> None:
    rejected = httpx.Response(provider_status, text="synthetic provider failure")
    with (
        override_settings(
            P3_SERVICES_ENABLED=True, TTS_BACKEND="groq", GROQ_API_KEY="synthetic"
        ),
        patch("apps.speech.backends.groq.httpx.Client.post", return_value=rejected),
    ):
        response = service_client().post(
            "/api/tts/", {"text": "Hello"}, content_type="application/json"
        )

    assert response.status_code == expected_status
    assert "synthetic provider failure" not in response.content.decode()


def test_service_endpoints_accept_multipart_audio_and_slash_forms() -> None:
    with override_settings(P3_SERVICES_ENABLED=True):
        for route in ("/api/transcribe", "/api/transcribe/"):
            response = service_client().post(
                route,
                {
                    "audio": SimpleUploadedFile("sample.webm", b"abc"),
                    "mimeType": "audio/webm",
                },
            )
            assert response.status_code == 200
            assert response.json()["transcript"].startswith("This is a mock")

        for route in ("/api/tts", "/api/tts/"):
            response = service_client().post(
                route, {"text": "Hello"}, content_type="application/json"
            )
            assert response.status_code == 200
            assert response.json()["metadata"]["voice"] == "en-US-Neural2-D"

        for route in ("/api/ai/extract", "/api/ai/extract/"):
            response = service_client().post(
                route,
                {
                    "userInput": "Hello",
                    "formFields": [{"id": "name", "label": "Name", "type": "text"}],
                    "currentFormData": {},
                    "conversation": [],
                },
                content_type="application/json",
            )
            assert response.status_code == 200
            assert response.json()["extractedData"] == {"name": "John Doe"}


def test_cloud_speech_endpoints_require_explicit_consent() -> None:
    client = service_client()
    client.defaults.pop("HTTP_X_CLOUD_AI_CONSENT")
    with override_settings(
        P3_SERVICES_ENABLED=True,
        SPEECH_BACKEND="groq",
        TTS_BACKEND="groq",
    ):
        transcribe_response = client.post(
            "/api/transcribe/",
            {
                "audio": SimpleUploadedFile("sample.webm", b"abc"),
                "mimeType": "audio/webm",
            },
        )
        tts_response = client.post(
            "/api/tts/", {"text": "Hello"}, content_type="application/json"
        )

    assert transcribe_response.status_code == 428
    assert transcribe_response.json()["code"] == "cloud_ai_consent_required"
    assert tts_response.status_code == 428
    assert tts_response.json()["code"] == "cloud_ai_consent_required"


def test_service_boundary_rejects_retired_marker_and_invalid_host() -> None:
    with override_settings(P3_SERVICES_ENABLED=True):
        retired_marker = Client(HTTP_HOST=HOST, HTTP_X_INTERNAL_API_TOKEN=MARKER)
        assert retired_marker.post(
            "/api/tts/", {"text": "hi"}, content_type="application/json"
        ).status_code == 400

        bad_host = Client(HTTP_HOST="attacker.invalid")
        assert (
            bad_host.post("/api/tts/", {"text": "hi"}, content_type="application/json").status_code
            == 400
        )

        remote = Client(
            HTTP_HOST=HOST,
            REMOTE_ADDR="192.0.2.10",
            HTTP_X_FORWARDED_FOR="127.0.0.1",
        )
        assert (
            remote.post("/api/tts/", {"text": "hi"}, content_type="application/json").status_code
            == 403
        )


def test_service_options_are_not_a_cross_origin_preflight_and_rate_limit() -> None:
    with override_settings(P3_SERVICES_ENABLED=True):
        response = Client(HTTP_HOST=HOST).options(
            "/api/tts/",
            HTTP_ORIGIN=ORIGIN,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS=(
                "content-type, x-internal-api-token, x-cloud-ai-consent, authorization"
            ),
        )
        assert response.status_code == 405
        assert "Access-Control-Allow-Origin" not in response

    with override_settings(P3_SERVICES_ENABLED=True, P3_RATE_LIMIT_REQUESTS=0):
        limited = service_client().post(
            "/api/tts/", {"text": "hi"}, content_type="application/json"
        )
        assert limited.status_code == 429
        assert limited["Retry-After"] == "60"


def test_disabled_services_and_oversized_request_are_rejected() -> None:
    disabled = service_client().post("/api/tts/", {"text": "hi"}, content_type="application/json")
    assert disabled.status_code == 404
    with override_settings(P3_SERVICES_ENABLED=True, P3_MAX_REQUEST_BYTES=10):
        oversized = service_client().post(
            "/api/tts/",
            b"{}",
            content_type="application/json",
            CONTENT_LENGTH="11",
        )
        assert oversized.status_code == 413


def test_malformed_json_and_api_errors_are_sanitized() -> None:
    with override_settings(P3_SERVICES_ENABLED=True):
        malformed = service_client().post("/api/tts/", b"{bad", content_type="application/json")
        assert malformed.status_code == 400
        invalid_audio = service_client().post(
            "/api/transcribe/",
            {"audio": "no-comma", "mimeType": "audio/webm"},
            content_type="application/json",
        )
        assert invalid_audio.status_code == 415


def test_p3_logs_contract_kind_without_audio_payload() -> None:
    with override_settings(P3_SERVICES_ENABLED=True), patch("apps.speech.views.logger.info") as log:
        response = service_client().post(
            "/api/transcribe/",
            {
                "audio": SimpleUploadedFile("sample.webm", b"abc"),
                "mimeType": "audio/webm",
            },
        )
    assert response.status_code == 200
    assert log.call_args.args == ("p3_service_request endpoint=transcribe input=%s", "multipart")
    assert "abc" not in str(log.call_args)
