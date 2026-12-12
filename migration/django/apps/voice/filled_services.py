import json
from typing import Any
from uuid import UUID, uuid4

from django.db import IntegrityError, transaction

from apps.accounts.principals import SupabaseUser
from apps.db.rls import require_rls_context, rls_context
from apps.templates_app.models import Template
from apps.voice.models import FilledTemplate
from apps.voice.selectors import _filled_data

SUBMISSION_CONFLICT = (
    "This form session was already saved with different values. "
    "Your current entries are still here; start a new form to save them separately."
)


def _same_json(left: Any, right: Any) -> bool:
    """Compare JSON values without Python's False == 0 and True == 1 equivalence."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            _same_json(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(map(_same_json, left, right))
    return bool(left == right)


def _is_same_submission(
    existing: FilledTemplate,
    template_id: UUID | None,
    template_name: str,
    form_data: dict[str, Any],
) -> bool:
    # Deleting a template clears template_id on its saved forms, so a null stored ID
    # cannot prove that a retry naming a template refers to the original one.
    if existing.template_id != template_id:
        return False
    if template_id is None and existing.template_name != template_name:
        return False
    return _same_json(existing.form_data, form_data)


def save_filled(
    user: SupabaseUser,
    form_data: dict[str, Any],
    *,
    template_id: UUID | None = None,
    template_name: str = "",
    submission_key: UUID | None = None,
) -> dict[str, Any]:
    if not isinstance(form_data, dict) or len(form_data) > 200:
        raise ValueError("Form data must be an object with at most 200 fields.")
    try:
        encoded = json.dumps(form_data, ensure_ascii=False)
    except (TypeError, ValueError) as error:
        raise ValueError("Form data must contain JSON values.") from error
    if len(encoded.encode("utf-8")) > 1_000_000:
        raise ValueError("Form data is too large.")
    if not isinstance(template_name, str) or len(template_name) > 200:
        raise ValueError("Template name must be at most 200 characters.")

    if submission_key is not None and not isinstance(submission_key, UUID):
        raise ValueError("The form submission key is invalid. Start a new form session.")

    normalized_name = template_name.strip()
    with rls_context(user):
        require_rls_context()
        if submission_key is not None:
            existing = (
                FilledTemplate.objects.using("supabase")
                .filter(user_id=user.id, submission_key=submission_key)
                .first()
            )
            if existing is not None:
                if _is_same_submission(existing, template_id, normalized_name, form_data):
                    return _filled_data(existing)
                raise ValueError(SUBMISSION_CONFLICT)

        if template_id is not None:
            template = Template.objects.using("supabase").filter(id=template_id).first()
            if template is None:
                raise ValueError("Template is not available to this account.")
            template_name = template.name
        if not template_name.strip():
            raise ValueError("Template name is required when no template ID is supplied.")
        try:
            with transaction.atomic(using="supabase"):
                row = FilledTemplate.objects.using("supabase").create(
                    id=uuid4(),
                    user_id=user.id,
                    template_id=template_id,
                    template_name=template_name.strip(),
                    form_data=form_data,
                    submission_key=submission_key,
                )
        except IntegrityError as conflict:
            if submission_key is None:
                raise
            existing = (
                FilledTemplate.objects.using("supabase")
                .filter(user_id=user.id, submission_key=submission_key)
                .first()
            )
            if existing is None:
                raise
            if not _is_same_submission(existing, template_id, template_name.strip(), form_data):
                raise ValueError(SUBMISSION_CONFLICT) from conflict
            row = existing
        return _filled_data(row)


def delete_filled(user: SupabaseUser, record_id: UUID) -> bool:
    with rls_context(user):
        require_rls_context()
        deleted, _ = FilledTemplate.objects.using("supabase").filter(id=record_id).delete()
        return deleted > 0
