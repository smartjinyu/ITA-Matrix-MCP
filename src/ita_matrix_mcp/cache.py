"""Bounded TTL/LRU in-memory cache for ITA Matrix search sessions."""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal

JsonObject = dict[str, Any]
SearchKind = Literal["exact", "calendar"]


@dataclass
class SearchCacheEntry:
    """Cached state from an ITA Matrix search for stateless follow-up tool calls."""

    search_id: str
    kind: SearchKind
    request: JsonObject
    session: str | None
    solution_set: str | None
    options: list[JsonObject]
    created_at: float
    booking_details: dict[str, JsonObject] = field(default_factory=dict)


class SearchCache:
    """Thread-safe bounded TTL/LRU cache mapping `search_id` to search context."""

    def __init__(self, *, max_entries: int = 256, ttl_seconds: float = 1800.0) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._lock = threading.RLock()
        self._entries: OrderedDict[str, SearchCacheEntry] = OrderedDict()

    def _evict_expired_locked(self, now: float) -> None:
        expired_keys = [
            key
            for key, entry in self._entries.items()
            if (now - entry.created_at) > self.ttl_seconds
        ]
        for key in expired_keys:
            self._entries.pop(key, None)

    def store(
        self,
        *,
        kind: SearchKind,
        request: JsonObject,
        session: str | None,
        solution_set: str | None,
        options: list[JsonObject],
    ) -> SearchCacheEntry:
        now = time.monotonic()
        search_id = f"s_{secrets.token_hex(6)}"
        entry = SearchCacheEntry(
            search_id=search_id,
            kind=kind,
            request=deepcopy(request),
            session=session,
            solution_set=solution_set,
            options=deepcopy(options),
            created_at=now,
        )
        with self._lock:
            self._evict_expired_locked(now)
            while len(self._entries) >= self.max_entries:
                self._entries.popitem(last=False)
            self._entries[search_id] = entry
        return entry

    def get(self, search_id: str) -> SearchCacheEntry | None:
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(search_id)
            if entry is None:
                return None
            if (now - entry.created_at) > self.ttl_seconds:
                self._entries.pop(search_id, None)
                return None
            self._entries.move_to_end(search_id)
            return entry

    def store_booking_details(self, search_id: str, solution_id: str, booking_details: JsonObject) -> None:
        with self._lock:
            entry = self._entries.get(search_id)
            if entry is not None:
                entry.booking_details[solution_id] = deepcopy(booking_details)

    def size(self) -> int:
        now = time.monotonic()
        with self._lock:
            self._evict_expired_locked(now)
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
