"""Bounded TTL/LRU in-memory caches for ITA Matrix searches and static lookups."""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal

JsonObject = dict[str, Any]
SearchKind = Literal["exact", "calendar"]


def canonical_cache_key(namespace: str, payload: Any) -> str:
    """Compute a deterministic SHA-256 key for a JSON-serializable payload."""

    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return f"{namespace}:{digest}"


class TTLCache:
    """Thread-safe bounded TTL/LRU cache for static metadata lookups."""

    def __init__(self, *, max_entries: int = 512, ttl_seconds: float = 86400.0) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        if ttl_seconds < 0:
            raise ValueError("ttl_seconds cannot be negative")
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._lock = threading.RLock()
        self._entries: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def _evict_expired_locked(self, now: float) -> None:
        if self.ttl_seconds <= 0:
            self._entries.clear()
            return
        expired = [k for k, (created_at, _) in self._entries.items() if (now - created_at) > self.ttl_seconds]
        for key in expired:
            self._entries.pop(key, None)

    def get(self, key: str) -> Any | None:
        if self.ttl_seconds <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            created_at, value = item
            if (now - created_at) > self.ttl_seconds:
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)
            return deepcopy(value)

    def set(self, key: str, value: Any) -> None:
        if self.ttl_seconds <= 0:
            return
        now = time.monotonic()
        with self._lock:
            self._evict_expired_locked(now)
            if key in self._entries:
                self._entries.pop(key, None)
            while len(self._entries) >= self.max_entries:
                self._entries.popitem(last=False)
            self._entries[key] = (now, deepcopy(value))

    def size(self) -> int:
        now = time.monotonic()
        with self._lock:
            self._evict_expired_locked(now)
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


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
    metadata: JsonObject = field(default_factory=dict)
    raw: JsonObject | None = None
    dedupe_key: str | None = None
    booking_details: dict[str, JsonObject] = field(default_factory=dict)


class SearchCache:
    """Thread-safe bounded TTL/LRU cache mapping `search_id` to search context.

    Also supports short-TTL deduplication of identical search payloads so repeated
    queries return instantly unless the caller requests `force_refresh=True`.
    """

    def __init__(
        self,
        *,
        max_entries: int = 256,
        ttl_seconds: float = 1800.0,
        dedupe_ttl_seconds: float = 180.0,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        if dedupe_ttl_seconds < 0:
            raise ValueError("dedupe_ttl_seconds cannot be negative")
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self.dedupe_ttl_seconds = dedupe_ttl_seconds
        self._lock = threading.RLock()
        self._entries: OrderedDict[str, SearchCacheEntry] = OrderedDict()
        self._dedupe_index: dict[str, str] = {}

    def _remove_entry_locked(self, search_id: str) -> None:
        removed = self._entries.pop(search_id, None)
        if removed is not None and removed.dedupe_key:
            if self._dedupe_index.get(removed.dedupe_key) == search_id:
                self._dedupe_index.pop(removed.dedupe_key, None)

    def _evict_expired_locked(self, now: float) -> None:
        expired_keys = [
            key
            for key, entry in self._entries.items()
            if (now - entry.created_at) > self.ttl_seconds
        ]
        for key in expired_keys:
            self._remove_entry_locked(key)

    def store(
        self,
        *,
        kind: SearchKind,
        request: JsonObject,
        session: str | None,
        solution_set: str | None,
        options: list[JsonObject],
        metadata: JsonObject | None = None,
        raw: JsonObject | None = None,
        dedupe: bool = True,
    ) -> SearchCacheEntry:
        now = time.monotonic()
        search_id = f"s_{secrets.token_hex(6)}"
        dedupe_key = canonical_cache_key(kind, request) if (dedupe and self.dedupe_ttl_seconds > 0) else None
        entry = SearchCacheEntry(
            search_id=search_id,
            kind=kind,
            request=deepcopy(request),
            session=session,
            solution_set=solution_set,
            options=deepcopy(options),
            metadata=deepcopy(metadata or {}),
            raw=deepcopy(raw) if raw is not None else None,
            dedupe_key=dedupe_key,
            created_at=now,
        )
        with self._lock:
            self._evict_expired_locked(now)
            while len(self._entries) >= self.max_entries:
                oldest_id = next(iter(self._entries))
                self._remove_entry_locked(oldest_id)
            self._entries[search_id] = entry
            if dedupe_key is not None:
                self._dedupe_index[dedupe_key] = search_id
        return entry

    def find_recent(self, *, kind: SearchKind, request: JsonObject) -> SearchCacheEntry | None:
        """Return a recent cached search entry matching `(kind, request)` within `dedupe_ttl_seconds`."""

        if self.dedupe_ttl_seconds <= 0:
            return None
        dedupe_key = canonical_cache_key(kind, request)
        now = time.monotonic()
        with self._lock:
            search_id = self._dedupe_index.get(dedupe_key)
            if search_id is None:
                return None
            entry = self._entries.get(search_id)
            if entry is None:
                self._dedupe_index.pop(dedupe_key, None)
                return None
            age = now - entry.created_at
            if age > self.ttl_seconds:
                self._remove_entry_locked(search_id)
                return None
            if age > self.dedupe_ttl_seconds:
                return None
            self._entries.move_to_end(search_id)
            return entry

    def get(self, search_id: str) -> SearchCacheEntry | None:
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(search_id)
            if entry is None:
                return None
            if (now - entry.created_at) > self.ttl_seconds:
                self._remove_entry_locked(search_id)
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
            self._dedupe_index.clear()
