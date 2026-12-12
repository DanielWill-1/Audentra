"""Transaction-scoped access to Supabase tables using the verified Auth principal."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import connections, transaction
from django.db.backends.signals import connection_created

from apps.accounts.principals import SupabaseUser

SUPABASE_ALIAS = "supabase"
_active_user: ContextVar[UUID | None] = ContextVar("supabase_rls_user", default=None)
_fixed_metadata_sql: ContextVar[str | None] = ContextVar("supabase_metadata_sql", default=None)
_shared_reads: ContextVar[_SharedReads | None] = ContextVar("supabase_shared_reads", default=None)
_OPEN_CONTEXT_SQL = (
    "SELECT set_config('request.jwt.claim.sub', %s, true),"
    " set_config('request.jwt.claims', %s, true),"
    " set_config('role', 'authenticated', true),"
    " set_config('search_path', 'public, auth', true)"
)


class RlsContextError(RuntimeError):
    """Raised when Supabase data access has no verified, scoped identity."""


def _transaction_control(sql: str) -> bool:
    statement = sql.strip().rstrip(";").upper()
    return bool(
        statement in {"BEGIN", "COMMIT", "ROLLBACK"}
        or re.fullmatch(
            r"(?:SAVEPOINT|RELEASE SAVEPOINT|ROLLBACK TO SAVEPOINT) [A-Z0-9_\"]+", statement
        )
        or statement.startswith("SET TRANSACTION ")
    )


def _query_guard(
    execute: Callable[..., Any], sql: str, params: Any, many: bool, context: dict[str, Any]
) -> Any:
    connection = context["connection"]
    if connection.alias == SUPABASE_ALIAS:
        if (
            _active_user.get() is None
            and sql != _fixed_metadata_sql.get()
            and not _transaction_control(sql)
        ):
            raise RlsContextError("Supabase query requires a verified RLS context.")
    return execute(sql, params, many, context)


def install_query_guard() -> None:
    """Guard every PostgreSQL data connection.

    Django keeps one connection object per thread, so the guard is attached as each
    thread connects rather than once for the thread that starts the process.
    """
    config = settings.DATABASES.get(SUPABASE_ALIAS, {})
    if config.get("ENGINE") != "django.db.backends.postgresql":
        return
    connection_created.connect(_guard_connection, dispatch_uid="supabase-query-guard")


def _guard_connection(connection: Any, **_kwargs: Any) -> None:
    if connection.alias == SUPABASE_ALIAS and _query_guard not in connection.execute_wrappers:
        connection.execute_wrappers.append(_query_guard)


def require_rls_context(*, using: str = SUPABASE_ALIAS) -> UUID:
    if using != SUPABASE_ALIAS:
        raise RlsContextError("RLS-scoped application queries must use the Supabase alias.")
    user_id = _active_user.get()
    if user_id is None:
        raise RlsContextError("Supabase query requires a verified RLS context.")
    return user_id


@contextmanager
def _rls_transaction(user: SupabaseUser) -> Iterator[None]:
    token = _active_user.set(user.id)
    try:
        with transaction.atomic(using=SUPABASE_ALIAS):
            with connections[SUPABASE_ALIAS].cursor() as cursor:
                # One statement, because every statement is a network round trip.
                cursor.execute(
                    _OPEN_CONTEXT_SQL,
                    [str(user.id), json.dumps({"sub": str(user.id), "role": "authenticated"})],
                )
            yield
    finally:
        _active_user.reset(token)


class _SharedReads:
    """One RLS transaction, opened on first use and reused by later reads."""

    def __init__(self, user: SupabaseUser) -> None:
        self.user = user
        self._transaction: AbstractContextManager[None] | None = None

    def open(self) -> None:
        if self._transaction is None:
            opened = _rls_transaction(self.user)
            opened.__enter__()
            self._transaction = opened

    def close(self, *error: Any) -> None:
        opened, self._transaction = self._transaction, None
        if opened is not None:
            opened.__exit__(*(error or (None, None, None)))


@contextmanager
def shared_rls_reads(user: SupabaseUser) -> Iterator[None]:
    """Let the reads that build one page share a transaction.

    A failed read rolls its transaction back, and the next read starts a new one, so one
    broken section cannot break the rest. Do not use this around independent writes.
    """
    if _shared_reads.get() is not None or _active_user.get() is not None:
        raise RlsContextError("Shared reads cannot start inside another RLS context.")
    shared = _SharedReads(user)
    token = _shared_reads.set(shared)
    try:
        yield
    except BaseException:
        shared.close(*sys.exc_info())
        raise
    else:
        shared.close()
    finally:
        _shared_reads.reset(token)


@contextmanager
def rls_context(user: SupabaseUser, *, using: str = SUPABASE_ALIAS) -> Iterator[None]:
    """Run scoped ORM/raw queries in one transaction and on one connection."""
    if using != SUPABASE_ALIAS:
        raise RlsContextError("RLS contexts are supported only on the Supabase alias.")
    if not isinstance(user, SupabaseUser) or not user.is_authenticated or not user.is_verified:
        raise RlsContextError("A server-verified Supabase user is required.")

    current = _active_user.get()
    if current is not None and current != user.id:
        raise RlsContextError("Cannot switch users inside an active RLS transaction.")

    shared = _shared_reads.get()
    if shared is not None:
        if shared.user.id != user.id:
            raise RlsContextError("Cannot switch users inside an active RLS transaction.")
        shared.open()
        try:
            yield
        except BaseException:
            shared.close(*sys.exc_info())
            raise
    elif current is not None:
        with transaction.atomic(using=using):
            yield
    else:
        with _rls_transaction(user):
            yield


@contextmanager
def _allow_fixed_metadata_query(sql: str) -> Iterator[None]:
    """Allow one exact, fixed catalog query used only by the database health check."""
    token = _fixed_metadata_sql.set(sql)
    try:
        yield
    finally:
        _fixed_metadata_sql.reset(token)
