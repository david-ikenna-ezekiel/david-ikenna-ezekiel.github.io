"""Public metadata only, using the supported YouTube Data API v3."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen


BASE_URL = "https://www.googleapis.com/youtube/v3/"
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
DURATION = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?\Z")


def api_get(resource, api_key, **params):
    request = Request(
        BASE_URL + resource + "?" + urlencode(params),
        headers={"X-Goog-Api-Key": api_key, "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        # Do not include response bodies or credential-bearing request details in logs.
        code = exc.code
        exc.close()
        raise RuntimeError(f"YouTube Data API {resource} returned HTTP {code}") from None
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError(f"YouTube Data API {resource} request failed") from None


def duration_seconds(label):
    match = DURATION.fullmatch(label or "")
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = (int(n or 0) for n in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def import_public_uploads(channel_url, api_key, summarize):
    parsed = urlparse(channel_url)
    handle = parsed.path.strip("/").split("/")[0]
    if parsed.scheme != "https" or parsed.hostname not in {"youtube.com", "www.youtube.com"} or not handle.startswith("@"):
        raise ValueError("YouTube API mode requires an HTTPS YouTube channel handle URL")
    channels = api_get("channels", api_key, part="snippet,contentDetails", forHandle=handle)
    items = channels.get("items") or []
    if len(items) != 1:
        raise RuntimeError("YouTube Data API did not resolve exactly one channel")
    channel = items[0]
    channel_id = channel["id"]
    uploads = channel["contentDetails"]["relatedPlaylists"]["uploads"]

    ids, seen, tokens = [], set(), set()
    token = ""
    while True:
        params = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50}
        if token:
            params["pageToken"] = token
        page = api_get("playlistItems", api_key, **params)
        for item in page["items"]:
            identifier = item.get("contentDetails", {}).get("videoId")
            if identifier and VIDEO_ID.fullmatch(identifier) and identifier not in seen:
                seen.add(identifier)
                ids.append(identifier)
        token = page.get("nextPageToken")
        if not token:
            break
        if token in tokens:
            raise RuntimeError("YouTube Data API returned a repeated playlist token")
        tokens.add(token)
    if not ids:
        raise RuntimeError("YouTube Data API returned no uploads; catalogue unchanged")

    videos = []
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        result = api_get("videos", api_key, part="snippet,contentDetails,statistics,status", id=",".join(batch))
        details = {v["id"]: v for v in result["items"] if v["id"] in batch}
        for identifier in batch:
            item = details.get(identifier)
            if not item:
                # A private, deleted or inaccessible video may not be returned.
                continue
            snippet = item["snippet"]
            if (snippet["channelId"] != channel_id
                    or item["status"]["privacyStatus"] != "public"
                    or snippet.get("liveBroadcastContent") in {"upcoming", "live"}):
                continue
            title = snippet["title"].strip()
            if not title:
                raise RuntimeError("YouTube Data API returned an empty title")
            description = snippet.get("description", "")
            views = item.get("statistics", {}).get("viewCount")
            videos.append({
                "position": len(videos),
                "video_id": identifier,
                "title": title,
                "url": f"https://www.youtube.com/watch?v={identifier}",
                "summary": summarize(description),
                "description": description,
                "published_at": snippet["publishedAt"],
                "age_label": None,
                "view_count": int(views) if views is not None else None,
                "duration_seconds": duration_seconds(item.get("contentDetails", {}).get("duration")),
                "tag_label": None,
            })
    if not videos:
        raise RuntimeError("YouTube Data API returned no public published videos; catalogue unchanged")
    videos.sort(key=lambda v: datetime.fromisoformat(v["published_at"].replace("Z", "+00:00")), reverse=True)
    for index, video in enumerate(videos):
        video["position"] = index
    home = f"https://www.youtube.com/{handle}"
    return {
        "channel_name": channel["snippet"]["title"],
        "channel_url": home,
        "source_url": channel_url,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_mode": "youtube-data-api",
        "videos": videos,
    }
