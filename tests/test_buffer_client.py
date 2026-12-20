import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "social"))

from buffer_client import (  # noqa: E402
    IG_CHANNEL_ID,
    PINTEREST_BOARD_SERVICE_ID,
    QUEUE_LIMIT,
    BufferClient,
    BufferError,
    image_asset,
    metadata_for,
    video_asset,
)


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


class FakeOpener:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def __call__(self, request, timeout=0):
        self.calls.append(request)
        return self.handler(request)


def graphql_body(payload):
    return _Response(200, json.dumps(payload))


class BufferClientTests(unittest.TestCase):
    def test_queue_count_and_free_slots(self):
        def handler(request):
            body = json.loads(request.data.decode())
            self.assertIn("posts", body["query"])
            self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
            nodes = [{"node": {"id": str(i), "status": "scheduled", "channelId": "chan"}} for i in range(7)]
            return graphql_body({"data": {"posts": {"edges": nodes, "pageInfo": {"hasNextPage": False}}}})

        client = BufferClient("test-token", opener=FakeOpener(handler), sleeper=lambda _s: None)
        self.assertEqual(client.queue_count("org", "chan"), 7)
        self.assertEqual(client.free_slots("org", "chan"), QUEUE_LIMIT - 7)

    def test_full_queue_has_zero_free_slots(self):
        def handler(request):
            nodes = [{"node": {"id": str(i), "status": "scheduled", "channelId": "chan"}} for i in range(10)]
            return graphql_body({"data": {"posts": {"edges": nodes, "pageInfo": {"hasNextPage": False}}}})

        client = BufferClient("test-token", opener=FakeOpener(handler), sleeper=lambda _s: None)
        self.assertEqual(client.free_slots("org", "chan"), 0)

    def test_upload_waits_until_asset_ready(self):
        seen = {"uploads": 0, "polls": 0}

        def handler(request):
            url = request.full_url
            if url.endswith("/uploads"):
                seen["uploads"] += 1
                self.assertEqual(request.get_header("Tus-resumable") or request.get_header("Tus-Resumable"), "1.0.0")
                return _Response(201, json.dumps({"id": "asset1", "status": "processing", "type": "image"}))
            seen["polls"] += 1
            status = "ready" if seen["polls"] >= 2 else "processing"
            return graphql_body(
                {"data": {"assets": {"edges": [{"node": {"id": "asset1", "status": status, "type": "image"}}]}}}
            )

        opener = FakeOpener(handler)
        client = BufferClient("test-token", opener=opener, sleeper=lambda _s: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "thumb.jpg"
            path.write_bytes(b"jpeg-bytes")
            asset = client.upload_file(path, "org")
        self.assertEqual(asset["id"], "asset1")
        self.assertEqual(asset["status"], "ready")
        self.assertEqual(seen["uploads"], 1)
        self.assertGreaterEqual(seen["polls"], 2)

    def test_create_post_sends_queue_mode_and_metadata(self):
        captured = {}

        def handler(request):
            captured["body"] = json.loads(request.data.decode())
            return graphql_body({"data": {"createPost": {"post": {"id": "post1", "status": "scheduled"}}}})

        client = BufferClient("test-token", opener=FakeOpener(handler), sleeper=lambda _s: None)
        post = client.create_post(
            channel_id=IG_CHANNEL_ID,
            text="NEW Fisch codes",
            assets=[video_asset("vid1")],
            metadata=metadata_for("instagram_reel"),
        )
        self.assertEqual(post["id"], "post1")
        variables = captured["body"]["variables"]["input"]
        self.assertEqual(variables["schedulingType"], "automatic")
        self.assertEqual(variables["mode"], "addToQueue")
        self.assertEqual(variables["metadata"]["instagram"]["type"], "reel")
        self.assertTrue(variables["metadata"]["instagram"]["shouldShareToFeed"])
        self.assertEqual(variables["assets"], [{"video": {"id": "vid1"}}])

    def test_pinterest_and_feed_metadata(self):
        pin = metadata_for("pinterest", {"name": "Fisch", "url": "https://rbxcodes.online/codes/fisch"}, title="Fisch Codes")
        self.assertEqual(pin["pinterest"]["boardServiceId"], PINTEREST_BOARD_SERVICE_ID)
        feed = metadata_for("instagram_feed")
        self.assertEqual(feed["instagram"]["type"], "post")
        self.assertEqual(image_asset("img1"), {"image": {"id": "img1"}})

    def test_create_post_raises_on_mutation_error(self):
        def handler(request):
            return graphql_body({"data": {"createPost": {"message": "Queue limit reached"}}})

        client = BufferClient("test-token", opener=FakeOpener(handler), sleeper=lambda _s: None)
        with self.assertRaises(BufferError):
            client.create_post(channel_id="chan", text="hello")

    def test_http_error_does_not_include_token(self):
        def handler(request):
            raise urllib.error.HTTPError(request.full_url, 401, "nope", hdrs={}, fp=None)

        client = BufferClient("super-secret-token", opener=FakeOpener(handler), sleeper=lambda _s: None)
        with self.assertRaises(BufferError) as ctx:
            client.queue_count("org", "chan")
        self.assertNotIn("super-secret-token", str(ctx.exception))
