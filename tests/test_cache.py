import time
import unittest

from ita_matrix_mcp.cache import SearchCache, TTLCache


class SearchCacheTests(unittest.TestCase):
    def test_store_get_and_booking_details(self) -> None:
        cache = SearchCache(max_entries=4, ttl_seconds=60.0)
        entry = cache.store(
            kind="exact",
            request={"name": "specificDatesSlice"},
            session="sess-1",
            solution_set="set-1",
            options=[{"id": "sol-1", "displayTotal": "USD350.00"}],
        )

        self.assertTrue(entry.search_id.startswith("s_"))
        fetched = cache.get(entry.search_id)
        self.assertIsNotNone(fetched)
        assert fetched is not None
        self.assertEqual(fetched.session, "sess-1")
        self.assertEqual(cache.size(), 1)

        cache.store_booking_details(entry.search_id, "sol-1", {"id": "sol-1", "tickets": []})
        self.assertIn("sol-1", fetched.booking_details)

    def test_lru_eviction_respects_max_entries(self) -> None:
        cache = SearchCache(max_entries=2, ttl_seconds=60.0)
        first = cache.store(kind="exact", request={}, session="s1", solution_set="set1", options=[])
        second = cache.store(kind="exact", request={}, session="s2", solution_set="set2", options=[])
        # Touch first so second becomes least recently used.
        self.assertIsNotNone(cache.get(first.search_id))
        third = cache.store(kind="exact", request={}, session="s3", solution_set="set3", options=[])

        self.assertIsNotNone(cache.get(first.search_id))
        self.assertIsNone(cache.get(second.search_id))
        self.assertIsNotNone(cache.get(third.search_id))
        self.assertEqual(cache.size(), 2)

    def test_ttl_expiration(self) -> None:
        cache = SearchCache(max_entries=4, ttl_seconds=0.05)
        entry = cache.store(kind="calendar", request={}, session="s1", solution_set=None, options=[])
        time.sleep(0.08)
        self.assertIsNone(cache.get(entry.search_id))
        self.assertEqual(cache.size(), 0)

    def test_search_dedupe_expires_independently_of_session_ttl(self) -> None:
        cache = SearchCache(max_entries=4, ttl_seconds=60.0, dedupe_ttl_seconds=0.05)
        req = {"name": "specificDatesSlice", "inputs": {"slices": [{"origins": ["LAX"]}]}}
        entry = cache.store(kind="exact", request=req, session="s1", solution_set="set1", options=[])

        found = cache.find_recent(kind="exact", request=req)
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(found.search_id, entry.search_id)

        time.sleep(0.08)
        # Dedupe window expired, but session follow-up entry is still valid.
        self.assertIsNone(cache.find_recent(kind="exact", request=req))
        self.assertIsNotNone(cache.get(entry.search_id))

    def test_ttl_cache_basic_eviction_and_disable(self) -> None:
        static = TTLCache(max_entries=2, ttl_seconds=60.0)
        static.set("k1", {"code": "LAX"})
        static.set("k2", {"code": "JFK"})
        self.assertEqual(static.get("k1"), {"code": "LAX"})
        static.set("k3", {"code": "SFO"})
        self.assertIsNone(static.get("k2"))
        self.assertEqual(static.get("k3"), {"code": "SFO"})

        disabled = TTLCache(max_entries=2, ttl_seconds=0.0)
        disabled.set("k1", {"code": "LAX"})
        self.assertIsNone(disabled.get("k1"))


if __name__ == "__main__":
    unittest.main()
