from urllib.parse import urlsplit

from django.conf import settings
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse
from django.middleware.csrf import rotate_token
from django.shortcuts import redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.demo import demo_available, is_demo_user
from apps.accounts.forms import LoginForm, ResetPasswordForm, SignupForm
from apps.accounts.principals import AnonymousSupabaseUser
from apps.accounts.profile_services import ensure_profile
from apps.accounts.services.gotrue import AuthServiceError, AuthTokens, GoTrueClient, parse_tokens
from apps.accounts.services.tokens import (
    AUTH_SESSION_KEY,
    _principal,
    install_tokens,
    logout_session,
)

SAFE_NEXT_NAMES = {
    "auth-session",
    "change-password",
    "app-dashboard",
    "app-templates",
    "app-scheduler",
    "app-manage-schedules",
    "app-scheduler-settings",
    "app-aivoiceautofill",
    "app-filledtemplates",
    "app-activitylog",
}


def _template(
    request: HttpRequest, template: str, context: dict[str, object], status: int = 200
) -> HttpResponse:
    response = render(request, template, context, status=status)
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "same-origin"
    return response


def _redirect(request: HttpRequest, destination: str) -> HttpResponse:
    response = redirect(destination)
    if request.headers.get("HX-Request") == "true":
        response.status_code = 200
        response["HX-Redirect"] = response["Location"]
        del response["Location"]
    return response


def _safe_next(request: HttpRequest, candidate: str | None) -> str:
    fallback = reverse("app-dashboard")
    if not candidate or "\\" in candidate or candidate.startswith("//"):
        return fallback
    if not url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return fallback
    try:
        route = resolve(urlsplit(candidate).path)
    except Resolver404:
        return fallback
    return candidate if route.url_name in SAFE_NEXT_NAMES else fallback


def _set_authenticated_session(
    request: HttpRequest, tokens: AuthTokens, *, remember_me: bool
) -> None:
    install_tokens(request, tokens, remember_me=remember_me)
    rotate_token(request)


def _error_text(error: AuthServiceError) -> str:
    return {
        "invalid": "Those details could not be accepted. Check them and try again.",
        "rate_limited": "Too many attempts. Please wait and try again.",
    }.get(error.kind, "Authentication is temporarily unavailable. Please try again.")


def _error_status(error: AuthServiceError) -> int:
    return {"invalid": 400, "rate_limited": 429}.get(error.kind, 503)


@never_cache
@require_http_methods(["GET", "POST"])
def login(request: HttpRequest) -> HttpResponse:
    next_path = _safe_next(
        request, request.POST.get("next") if request.method == "POST" else request.GET.get("next")
    )
    if request.method == "GET" and getattr(request.user, "is_authenticated", False):
        return _redirect(request, reverse("app-dashboard"))
    form = LoginForm(request.POST if request.method == "POST" else None)
    context: dict[str, object] = {"form": form, "next": next_path}
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                tokens = GoTrueClient().sign_in(
                    form.cleaned_data["email"], form.cleaned_data["password"]
                )
            except AuthServiceError as error:
                context["error"] = _error_text(error)
                status = _error_status(error)
            else:
                _set_authenticated_session(
                    request, tokens, remember_me=form.cleaned_data["remember_me"]
                )
                return _redirect(request, next_path)
    return _template(request, "accounts/login.html", context, status)


@never_cache
@require_http_methods(["GET", "POST"])
def demo(request: HttpRequest) -> HttpResponse:
    """Explain the shared demo account, then sign in to it when the visitor agrees."""
    next_path = _safe_next(
        request, request.POST.get("next") if request.method == "POST" else request.GET.get("next")
    )
    if getattr(request.user, "is_authenticated", False):
        return _redirect(request, next_path)
    if not demo_available():
        return _redirect(request, reverse("login"))
    context: dict[str, object] = {"next": next_path}
    status = 200
    if request.method == "POST":
        try:
            tokens = GoTrueClient().sign_in(
                settings.DEMO_LOGIN_EMAIL, settings.DEMO_LOGIN_PASSWORD
            )
        except AuthServiceError as error:
            # The visitor typed nothing, so a rejected login is a setup problem, not theirs.
            context["error"] = (
                _error_text(error)
                if error.kind == "rate_limited"
                else "The demo is unavailable right now. Try again shortly or create an account."
            )
            status = 429 if error.kind == "rate_limited" else 503
        else:
            _set_authenticated_session(request, tokens, remember_me=False)
            return _redirect(request, next_path)
    return _template(request, "accounts/demo.html", context, status)


@never_cache
@require_http_methods(["GET", "POST"])
def signup(request: HttpRequest) -> HttpResponse:
    if request.method == "GET" and getattr(request.user, "is_authenticated", False):
        return _redirect(request, reverse("app-dashboard"))
    form = SignupForm(request.POST if request.method == "POST" else None)
    context: dict[str, object] = {"form": form}
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            metadata = {name: values[name] for name in ("first_name", "last_name")}
            try:
                result = GoTrueClient().sign_up(values["email"], values["password"], metadata)
                if isinstance(result, dict) and result.get("access_token"):
                    tokens = parse_tokens(result)
                    ensure_profile(_principal(tokens.subject, tokens.email, tokens.user_metadata))
                    _set_authenticated_session(request, tokens, remember_me=False)
                    return _redirect(request, reverse("app-dashboard"))
            except AuthServiceError as error:
                context["error"] = _error_text(error)
                status = _error_status(error)
            except DatabaseError:
                context["error"] = (
                    "Your account was created, but profile setup is temporarily unavailable. "
                    "Please sign in again shortly."
                )
                status = 503
            else:
                return _template(
                    request,
                    "accounts/message.html",
                    {
                        "title": "Confirmation required",
                        "message": (
                            "This project requires email confirmation. Email signup must be "
                            "configured before this account can sign in."
                        ),
                    },
                    503,
                )
    return _template(request, "accounts/signup.html", context, status)


@never_cache
@require_http_methods(["GET", "POST"])
def forgot_password(request: HttpRequest) -> HttpResponse:
    # Disabled signup confirmation does not enable recovery delivery. Do not send email.
    return _template(
        request,
        "accounts/message.html",
        {
            "title": "Email recovery unavailable",
            "show_signup": True,
            "message": (
                "This demo site does not send email, so it cannot reset a forgotten password. "
                "You can create a new account or use the demo instead."
            ),
        },
    )


@never_cache
@require_GET
def reset_password(request: HttpRequest) -> HttpResponse:
    # Recovery tokens are deliberately not consumed, rendered, or sent to the legacy site.
    response = _template(
        request,
        "accounts/message.html",
        {
            "title": "Reset link unavailable",
            "show_signup": False,
            "message": (
                "This demo site does not send password reset links. If you can still sign in, "
                "you can change your password from Settings."
            ),
        },
        404,
    )
    response["Referrer-Policy"] = "no-referrer"
    return response


@never_cache
@require_http_methods(["GET", "POST"])
def change_password(request: HttpRequest) -> HttpResponse:
    if request.META.get("P4_AUTH_UNAVAILABLE", False):
        return _template(
            request,
            "accounts/message.html",
            {"title": "Session unavailable", "message": "Please try again shortly."},
            503,
        )
    if not getattr(request.user, "is_authenticated", False):
        return _redirect(request, f"{reverse('login')}?next={reverse('change-password')}")
    if is_demo_user(request.user):
        return _template(
            request,
            "accounts/message.html",
            {
                "title": "The demo password is fixed",
                "message": (
                    "Everyone shares this demo account, so its password cannot be changed. "
                    "Create your own account to choose a password."
                ),
            },
            403,
        )
    form = ResetPasswordForm(request.POST if request.method == "POST" else None)
    context: dict[str, object] = {"form": form}
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            data = request.session[AUTH_SESSION_KEY]
            try:
                GoTrueClient().update_password(
                    form.cleaned_data["password"], data["access_token"], data["refresh_token"]
                )
            except AuthServiceError as error:
                context["error"] = _error_text(error)
                status = _error_status(error)
            else:
                logout_session(request)
                rotate_token(request)
                return _redirect(request, "login")
    return _template(request, "accounts/change_password.html", context, status)


@never_cache
@require_POST
def logout(request: HttpRequest) -> HttpResponse:
    remote_failed = logout_session(request)
    rotate_token(request)
    if remote_failed:
        return _template(
            request,
            "accounts/message.html",
            {
                "title": "Signed out locally",
                "message": (
                    "Your local session was cleared. The authentication service could not "
                    "confirm remote sign-out; please try again when it is available."
                ),
            },
            503,
        )
    return _redirect(request, "login")


@never_cache
@require_GET
def session_proof(request: HttpRequest) -> HttpResponse:
    if request.META.get("P4_AUTH_UNAVAILABLE", False):
        return _template(
            request,
            "accounts/message.html",
            {
                "title": "Session unavailable",
                "message": ("Authentication is temporarily unavailable. Try again shortly."),
            },
            503,
        )
    user = getattr(request, "user", AnonymousSupabaseUser())
    if not getattr(user, "is_authenticated", False):
        return _redirect(request, f"{reverse('login')}?next={reverse('auth-session')}")
    return _template(request, "accounts/session.html", {"user": user})
