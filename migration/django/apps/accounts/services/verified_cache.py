"""Remember for a few seconds that Supabase Auth accepted an access token.

Signing out here takes effect at once. A session ended elsewhere, such as in the Supabase
dashboard, can keep working until its entry expires.
"""

from collections import OrderedDict
from hashlib import sha256
from threading import Lock
from time import monotonic
from typing import Any

from django.conf import settings

Identity = tuple[str, str | None, dict[str, Any]]

_MAX_ENTRIES = 500
_entries: OrderedDict[str, tuple[float, Identity]] = OrderedDict()
_lock = Lock()


def _key(access_token: str) -> str:
    return sha256(access_token.encode()).hexdigest()


def recall(access_token: str) -> Identity | None:
    if settings.AUTH_VERIFY_CACHE_SECONDS <= 0:
        return None
    key = _key(access_token)
    with _lock:
        entry = _entries.get(key)
        if entry is None:
            return None
        if entry[0] <= monotonic():
            del _entries[key]
            return None
        return entry[1]


def remember(access_token: str, identity: Identity) -> None:
    seconds = settings.AUTH_VERIFY_CACHE_SECONDS
    if seconds <= 0:
        return
    with _lock:
        _entries[_key(access_token)] = (monotonic() + seconds, identity)
        while len(_entries) > _MAX_ENTRIES:
            _entries.popitem(last=False)


def forget(access_token: str) -> None:
    with _lock:
        _entries.pop(_key(access_token), None)
