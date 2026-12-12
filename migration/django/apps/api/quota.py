"""Daily provider limits that survive restarts, deploys and Render's idle spin-down."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone

from apps.accounts.principals import SupabaseUser

from .models import DailyUsage

SITE = "site"
LABELS = {"chat": "AI chat", "stt": "voice transcription", "tts": "spoken reply"}


class DailyQuotaExceeded(RuntimeError):
    """Carries a message that is safe to show to the user."""


def consume_daily_quota(user: SupabaseUser, kind: str) -> None:
    """Count one provider call, or raise without counting it if a limit is reached."""
    limits = settings.AI_DAILY_LIMITS.get(kind)
    if limits is None:
        return
    per_user, per_site = limits
    today = timezone.now().date()
    with transaction.atomic(using="default"):
        for subject, limit in ((str(user.id), per_user), (SITE, per_site)):
            usage, created = DailyUsage.objects.using("default").get_or_create(
                subject=subject, kind=kind, day=today
            )
            # The conditional update keeps concurrent requests from passing the limit.
            counted = (
                DailyUsage.objects.using("default")
                .filter(pk=usage.pk, count__lt=limit)
                .update(count=F("count") + 1)
            )
            if not counted:
                owner = "This demo" if subject == SITE else "This account"
                raise DailyQuotaExceeded(
                    f"{owner} has reached today's {LABELS[kind]} limit. "
                    "It resets at midnight UTC. You can still fill in the form by hand."
                )
            if created and subject == SITE:
                DailyUsage.objects.using("default").filter(
                    day__lt=today - timedelta(days=7)
                ).delete()


def quota_response(error: DailyQuotaExceeded) -> JsonResponse:
    return JsonResponse({"error": str(error), "code": "daily_limit_reached"}, status=429)
