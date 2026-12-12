"""Retrying a saved form must match the original JSON types and source template."""

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from apps.accounts.principals import SupabaseUser
from apps.voice import filled_services
from django.db import IntegrityError

USER = SupabaseUser(
    id=UUID("11111111-1111-4111-8111-111111111111"),
    email="synthetic@example.test",
    user_metadata={},
)
TEMPLATE_A = UUID("33333333-3333-4333-8333-333333333333")
TEMPLATE_B = UUID("44444444-4444-4444-8444-444444444444")
KEY = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


def retry(
    stored: Any,
    submitted: Any,
    *,
    race: bool,
    stored_template: UUID | None = TEMPLATE_A,
    template_id: UUID | None = TEMPLATE_A,
    template_name: str = "Intake",
) -> Any:
    """Run a retry through the ordinary branch, or the concurrent-insert branch when race."""
    existing = SimpleNamespace(
        template_id=stored_template, template_name="Intake", form_data=stored
    )
    filled, templates = MagicMock(), MagicMock()
    rows = filled.objects.using.return_value
    rows.filter.return_value.first.side_effect = [None, existing] if race else [existing]
    rows.create.side_effect = IntegrityError("synthetic duplicate")
    templates.objects.using.return_value.filter.return_value.first.return_value = SimpleNamespace(
        name="Intake"
    )
    with (
        patch.object(filled_services, "FilledTemplate", filled),
        patch.object(filled_services, "Template", templates),
        patch.object(filled_services, "rls_context", lambda _user: nullcontext()),
        patch.object(filled_services, "require_rls_context"),
        patch.object(filled_services.transaction, "atomic", lambda **_kwargs: nullcontext()),
        patch.object(filled_services, "_filled_data", lambda row: row),
    ):
        result = filled_services.save_filled(
            USER,
            submitted,
            template_id=template_id,
            template_name=template_name,
            submission_key=KEY,
        )
    assert result is existing
    return result


@pytest.mark.parametrize("race", [False, True])
@pytest.mark.parametrize(
    ("stored", "submitted"),
    [
        ({"a": False}, {"a": 0}),
        ({"a": 1}, {"a": True}),
        ({"a": {"b": [True]}}, {"a": {"b": [1]}}),
        ({"a": [1]}, {"a": [1, 2]}),
        ({"a": None}, {}),
    ],
)
def test_retry_with_changed_json_is_a_conflict(stored: Any, submitted: Any, race: bool) -> None:
    with pytest.raises(ValueError, match="already saved with different values"):
        retry(stored, submitted, race=race)


@pytest.mark.parametrize("race", [False, True])
def test_identical_retry_returns_the_saved_record(race: bool) -> None:
    stored = {"a": False, "b": {"c": [1, None, ""], "d": 0}}
    retry(stored, {"b": {"d": 0, "c": [1, None, ""]}, "a": False}, race=race)
    retry(stored, stored, race=race, stored_template=None, template_id=None)


@pytest.mark.parametrize("race", [False, True])
@pytest.mark.parametrize("stored_template", [None, TEMPLATE_A])
def test_retry_naming_an_unproven_template_is_a_conflict(
    stored_template: UUID | None, race: bool
) -> None:
    with pytest.raises(ValueError, match="already saved with different values"):
        retry(
            {"a": 1}, {"a": 1}, race=race, stored_template=stored_template, template_id=TEMPLATE_B
        )
