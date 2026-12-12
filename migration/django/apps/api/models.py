from django.db import models


class DailyUsage(models.Model):
    """Provider calls per UTC day, for one account or for the whole site."""

    subject = models.CharField(max_length=36)
    kind = models.CharField(max_length=16)
    day = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subject", "kind", "day"], name="api_daily_usage_once_per_day"
            )
        ]
