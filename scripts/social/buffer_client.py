"""Buffer GraphQL client for queue checks, media uploads, and scheduled posts.

Current Buffer API (verified against developers.buffer.com, December 2026):
- GraphQL endpoint: POST https://api.buffer.com
- Auth: Authorization: Bearer <token>
- There is no public createAsset GraphQL mutation.
- Local files upload through Buffer's tus service at https://uploads.buffer.com/uploads
  (the MCP helper returns a 30-minute presigned PUT URL for the same service).
- Readiness is checked with the GraphQL `assets` query until status is `ready`.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import time
import urllib.error
import urllib.request
from pathlib import Path

API_URL = "https://api.buffer.com"
UPLOAD_URL = "https://uploads.buffer.com/uploads"
QUEUE_LIMIT = 10
QUEUE_STATUSES = ("scheduled", "sending")

MAIN_ORG_ID = "6b27bad7b89ed7777c82ab01"
X_CHANNEL_ID = "6b27ccb701be4a856c86e0db"
PINTEREST_CHANNEL_ID = "6b27cd7501be4a856c86e78d"
PINTEREST_BOARD_SERVICE_ID = "232709574435124035"
TIKTOK_CHANNEL_ID = "6b27d04401be4a856c86fd87"

IG_ORG_ID = "6b27d888bb2dff02dfb89df6"
IG_CHANNEL_ID = "6b27d92d01be4a856c8791e1"

POSTS_QUERY = """
query QueuePosts($input: PostsInput!, $first: Int, $after: String) {
  posts(input: $input, first: $first, after: $after) {
    edges { node { id status channelId dueAt } }
    pageInfo { hasNextPage endCursor }
  }
}
"""

ASSETS_QUERY = """
query GetAssets($input: AssetsInput!) {
  assets(input: $input) {
    edges { node { id status type } }
  }
}
"""

CREATE_POST_MUTATION = """
mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id status dueAt } }
    ... on MutationError { message }
    ... on LimitReachedError { message }
    ... on InvalidInputError { message }
    ... on UnauthorizedError { message }
    ... on NotFoundError { message }
    ... on UnexpectedError { message }
    ... on RestProxyError { message }
  }
}
"""


class BufferError(Exception):
    pass


class BufferClient:
    def __init__(
        self,
        token: str,
        *,
        opener=None,
        sleeper=None,
        api_url: str = API_URL,
        upload_url: str = UPLOAD_URL,
    ):
        if not token:
            raise BufferError("Buffer API token is empty")
        self.token = token
        self.opener = opener or urllib.request.urlopen
        self.sleeper = sleeper or time.sleep
        self.api_url = api_url
        self.upload_url = upload_url

    def _headers(self, extra: dict | None = None) -> dict:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "rbxcodes-social-pipeline/1.0 (+https://rbxcodes.online)",
        }
        if extra:
            headers.update(extra)
        return headers

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
        request = urllib.request.Request(
            self.api_url,
            data=payload,
            headers=self._headers({"Content-Type": "application/json"}),
            method="POST",
        )
        try:
            with self.opener(request, timeout=45) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise BufferError(f"Buffer GraphQL HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise BufferError(f"Buffer GraphQL request failed: {type(exc).__name__}") from None
        if body.get("errors"):
            message = body["errors"][0].get("message") or "GraphQL error"
            raise BufferError(message)
        return body.get("data") or {}

    def scheduled_queue(self, organization_id: str, channel_id: str) -> list[dict]:
        posts: list[dict] = []
        cursor = None
        while True:
            data = self.graphql(
                POSTS_QUERY,
                {
                    "first": 50,
                    "after": cursor,
                    "input": {
                        "organizationId": organization_id,
                        "filter": {
                            "channelIds": [channel_id],
                            "status": list(QUEUE_STATUSES),
                        },
                    },
                },
            )
            connection = data.get("posts") or {}
            for edge in connection.get("edges") or []:
                node = edge.get("node") or {}
                if node.get("channelId") in {None, channel_id}:
                    posts.append(node)
            page = connection.get("pageInfo") or {}
            if not page.get("hasNextPage"):
                break
            cursor = page.get("endCursor")
            if not cursor:
                break
        return posts

    def queue_count(self, organization_id: str, channel_id: str) -> int:
        return len(self.scheduled_queue(organization_id, channel_id))

    def free_slots(self, organization_id: str, channel_id: str, limit: int = QUEUE_LIMIT) -> int:
        return max(0, limit - self.queue_count(organization_id, channel_id))

    def wait_until_ready(
        self,
        organization_id: str,
        asset_id: str,
        *,
        attempts: int = 8,
        initial_wait: float = 0.0,
    ) -> dict:
        wait = 5.0
        if initial_wait:
            self.sleeper(initial_wait)
        last = {"id": asset_id, "status": "processing"}
        for attempt in range(attempts):
            data = self.graphql(
                ASSETS_QUERY,
                {"input": {"organizationId": organization_id, "ids": [asset_id]}},
            )
            edges = ((data.get("assets") or {}).get("edges")) or []
            node = (edges[0].get("node") if edges else None) or {}
            if node:
                last = node
            status = str(last.get("status") or "")
            if status == "ready":
                return last
            if status == "failed":
                raise BufferError(f"Asset {asset_id} failed processing")
            if attempt < attempts - 1:
                self.sleeper(min(wait, 60.0))
                wait *= 2
        raise BufferError(f"Asset {asset_id} was not ready in time")

    def upload_file(self, path: str | Path, organization_id: str) -> dict:
        file_path = Path(path)
        payload = file_path.read_bytes()
        filename = file_path.name
        metadata = ",".join(
            [
                "filename " + base64.b64encode(filename.encode("utf-8")).decode("ascii"),
                "organizationId " + base64.b64encode(organization_id.encode("utf-8")).decode("ascii"),
            ]
        )
        request = urllib.request.Request(
            self.upload_url,
            data=payload,
            headers=self._headers(
                {
                    "Tus-Resumable": "1.0.0",
                    "Upload-Length": str(len(payload)),
                    "Upload-Metadata": metadata,
                    "Content-Type": "application/offset+octet-stream",
                }
            ),
            method="POST",
        )
        try:
            with self.opener(request, timeout=120) as response:
                raw = response.read().decode("utf-8")
                asset = json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raise BufferError(f"Buffer upload HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise BufferError(f"Buffer upload failed: {type(exc).__name__}") from None
        asset_id = asset.get("id")
        if not asset_id:
            raise BufferError("Buffer upload did not return an asset id")
        if asset.get("status") != "ready":
            asset = self.wait_until_ready(organization_id, asset_id, initial_wait=5.0)
        mime = asset.get("mimeType") or mimetypes.guess_type(filename)[0] or ""
        asset.setdefault("mimeType", mime)
        return asset

    def create_post(
        self,
        *,
        channel_id: str,
        text: str,
        assets: list[dict] | None = None,
        metadata: dict | None = None,
        mode: str = "addToQueue",
    ) -> dict:
        payload = {
            "channelId": channel_id,
            "text": text,
            "schedulingType": "automatic",
            "mode": mode,
            "assets": assets or [],
        }
        if metadata:
            payload["metadata"] = metadata
        data = self.graphql(CREATE_POST_MUTATION, {"input": payload})
        result = data.get("createPost") or {}
        if result.get("message") and not result.get("post"):
            raise BufferError(result["message"])
        post = result.get("post")
        if not post:
            raise BufferError("createPost returned no post")
        return post


def image_asset(asset_id: str) -> dict:
    return {"image": {"id": asset_id}}


def video_asset(asset_id: str) -> dict:
    return {"video": {"id": asset_id}}


def x_thread_metadata(root_text: str, reply_text: str, assets: list[dict] | None = None) -> dict:
    """Buffer GraphQL TwitterPostMetadataInput for a 2-post thread (root + link self-reply)."""
    return {
        "twitter": {
            "thread": [
                {"text": root_text, "assets": list(assets or [])},
                {"text": reply_text, "assets": []},
            ]
        }
    }


def metadata_for(
    kind: str,
    game: dict | None = None,
    *,
    title: str | None = None,
    url: str | None = None,
    root_text: str | None = None,
    reply_text: str | None = None,
    assets: list[dict] | None = None,
) -> dict:
    if kind == "x":
        if root_text and reply_text:
            return x_thread_metadata(root_text, reply_text, assets=assets)
        return {}
    if kind == "pinterest":
        game = game or {}
        return {
            "pinterest": {
                "boardServiceId": PINTEREST_BOARD_SERVICE_ID,
                "title": title or f"{game.get('name', 'Roblox')} Codes",
                "url": url or game.get("url") or "https://rbxcodes.online",
            }
        }
    if kind == "tiktok":
        return {"tiktok": {"title": title or (game or {}).get("name") or "Roblox Codes"}}
    if kind == "instagram_reel":
        return {"instagram": {"type": "reel", "shouldShareToFeed": True}}
    if kind == "instagram_feed":
        return {"instagram": {"type": "post", "shouldShareToFeed": True}}
    raise BufferError(f"Unknown channel kind: {kind}")
