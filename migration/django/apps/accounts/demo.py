"""The shared account behind the "Try the demo" button."""

from typing import Any

from django.conf import settings
from django.http import HttpRequest


def demo_available() -> bool:
    return bool(settings.DEMO_LOGIN_PASSWORD)


def is_demo_user(user: Any) -> bool:
    email = getattr(user, "email", None)
    return isinstance(email, str) and email.casefold() == settings.DEMO_LOGIN_EMAIL.casefold()


def template_context(request: HttpRequest) -> dict[str, Any]:
    return {
        "demo_available": demo_available(),
        "is_demo_user": is_demo_user(getattr(request, "user", None)),
    }
