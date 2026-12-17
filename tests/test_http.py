import json
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from rbxlib.http import HttpError, chunked, fetch_bytes  # noqa: E402


class _Response:
    def __init__(self, status, body, headers=None):
        self.status = status
        self._body = body if isinstance(body, bytes) else body.encode()
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _HTTPError(urllib.error.HTTPError):
    def __init__(self, code, body=b"", headers=None):
        super().__init__(
            url="https://example.test",
            code=code,
            msg="error",
            hdrs=headers or {},
            fp=None,
        )
        self._body = body

    def read(self):
        return self._body


class HttpTests(unittest.TestCase):
    def test_chunked_splits_universe_ids_into_batches_of_50(self):
        ids = list(range(120))
        batches = list(chunked(ids, 50))
        self.assertEqual([len(batch) for batch in batches], [50, 50, 20])
        self.assertEqual(batches[0][0], 0)
        self.assertEqual(batches[-1][-1], 119)

    def test_retries_429_then_returns_body(self):
        calls = {"n": 0}

        def opener(request, timeout=None):
            calls["n"] += 1
            if calls["n"] < 3:
                raise _HTTPError(429, headers={"Retry-After": "0"})
            return _Response(200, b'{"data":[]}')

        body = fetch_bytes(
            "https://example.test/games",
            opener=opener,
            sleep=lambda _seconds: None,
            max_retries=4,
            timeout=1,
        )
        self.assertEqual(json.loads(body), {"data": []})
        self.assertEqual(calls["n"], 3)

    def test_does_not_retry_client_errors(self):
        calls = {"n": 0}

        def opener(request, timeout=None):
            calls["n"] += 1
            raise _HTTPError(404, b"missing")

        with self.assertRaises(HttpError) as caught:
            fetch_bytes(
                "https://example.test/missing",
                opener=opener,
                sleep=lambda _seconds: None,
                max_retries=4,
                timeout=1,
            )
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(calls["n"], 1)

    def test_retries_timeouts_then_raises(self):
        calls = {"n": 0}

        def opener(request, timeout=None):
            calls["n"] += 1
            raise TimeoutError("slow")

        with self.assertRaises(HttpError):
            fetch_bytes(
                "https://example.test/slow",
                opener=opener,
                sleep=lambda _seconds: None,
                max_retries=3,
                timeout=1,
            )
        self.assertEqual(calls["n"], 3)


if __name__ == "__main__":
    unittest.main()
