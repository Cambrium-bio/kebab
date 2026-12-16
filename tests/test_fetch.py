import email.message
import io
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from kebap import fetch


def _http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://commons.wikimedia.org/w/api.php", code, "err", headers, io.BytesIO())


def _candidate(name: str) -> fetch.Candidate:
    return fetch.Candidate(
        title=name,
        download_url=f"https://upload.wikimedia.org/{name}",
        page_url="",
        license="CC0",
    )


class RetryTests(unittest.TestCase):
    def test_retries_after_429_then_succeeds(self):
        opener = mock.Mock()
        opener.open.side_effect = [_http_error(429, "3"), "response"]
        sleeps = []
        with mock.patch("builtins.print"):
            result = fetch._open("https://commons.wikimedia.org/x", opener, sleep=sleeps.append)
        self.assertEqual(result, "response")
        self.assertEqual(sleeps, [3.0])

    def test_gives_up_after_max_attempts(self):
        opener = mock.Mock()
        opener.open.side_effect = _http_error(429)
        sleeps = []
        with mock.patch("builtins.print"), self.assertRaises(fetch.RateLimited):
            fetch._open("https://commons.wikimedia.org/x", opener, sleep=sleeps.append)
        self.assertEqual(opener.open.call_count, fetch.MAX_ATTEMPTS)
        self.assertEqual(len(sleeps), fetch.MAX_ATTEMPTS - 1)

    def test_caps_long_retry_after(self):
        self.assertEqual(fetch._retry_delay(_http_error(429, "3600"), 1), fetch.MAX_WAIT_SECONDS)

    def test_does_not_retry_other_errors(self):
        opener = mock.Mock()
        opener.open.side_effect = _http_error(404)
        with self.assertRaises(fetch.KebapError) as ctx:
            fetch._open("https://commons.wikimedia.org/x", opener, sleep=lambda _: None)
        self.assertNotIsInstance(ctx.exception, fetch.RateLimited)
        self.assertEqual(opener.open.call_count, 1)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self._tmp.name) / "search-cache.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _write_cache(self, names, age_seconds):
        payload = {
            "saved_at": time.time() - age_seconds,
            "candidates": [fetch.asdict(_candidate(n)) for n in names],
        }
        self.cache.write_text(json.dumps(payload), encoding="utf-8")

    def test_fresh_cache_skips_the_api(self):
        self._write_cache(["a.jpg"], age_seconds=60)
        with mock.patch.object(fetch, "_search_all") as search:
            picked = fetch.pick_random(self.cache)
        search.assert_not_called()
        self.assertEqual(picked.title, "a.jpg")

    def test_stale_cache_is_refreshed_and_saved(self):
        self._write_cache(["old.jpg"], age_seconds=fetch.CACHE_MAX_AGE_SECONDS + 1)
        with mock.patch.object(fetch, "_search_all", return_value=[_candidate("new.jpg")]):
            picked = fetch.pick_random(self.cache)
        self.assertEqual(picked.title, "new.jpg")
        saved = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(saved["candidates"][0]["title"], "new.jpg")

    def test_stale_cache_used_when_rate_limited(self):
        self._write_cache(["old.jpg"], age_seconds=fetch.CACHE_MAX_AGE_SECONDS + 1)
        with mock.patch.object(fetch, "_search_all", side_effect=fetch.RateLimited("busy")), \
                mock.patch("builtins.print"):
            picked = fetch.pick_random(self.cache)
        self.assertEqual(picked.title, "old.jpg")

    def test_rate_limited_without_cache_raises(self):
        with mock.patch.object(fetch, "_search_all", side_effect=fetch.RateLimited("busy")):
            with self.assertRaises(fetch.RateLimited):
                fetch.pick_random(self.cache)

    def test_corrupt_cache_is_ignored(self):
        self.cache.write_text("not json", encoding="utf-8")
        with mock.patch.object(fetch, "_search_all", return_value=[_candidate("new.jpg")]):
            self.assertEqual(fetch.pick_random(self.cache).title, "new.jpg")


class UserAgentTests(unittest.TestCase):
    def test_includes_contact_when_set(self):
        with mock.patch.dict("os.environ", {fetch.CONTACT_ENV: "https://example.org/me"}):
            self.assertIn("https://example.org/me", fetch.user_agent())

    def test_works_without_contact(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertTrue(fetch.user_agent().startswith("kebap/"))


if __name__ == "__main__":
    unittest.main()
