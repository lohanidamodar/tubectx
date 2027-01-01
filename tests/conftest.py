"""A small in-memory YouTube behind the real Google client library, so no test touches the network."""

import json
import re
from urllib.parse import parse_qs, urlparse

import httplib2
import pytest
from googleapiclient.discovery import build

from tubectx import auth, youtube
from tubectx.config import Config, write_json


class FakeYouTube:
    def __init__(self, channel_id, title):
        self.channel = {"id": channel_id, "snippet": {"title": title},
                        "contentDetails": {"relatedPlaylists": {"uploads": "UU" + channel_id}}}
        self.videos, self.captions, self.items = {}, {}, []
        self.calls = []
        self.fail = {}  # "POST captions" -> (status, reason)
        self.break_upload = 0

    def add_video(self, video_id, title, **status):
        self.videos[video_id] = {
            "id": video_id,
            "snippet": {"title": title, "description": "", "categoryId": "22", "channelId": self.channel["id"],
                        "publishedAt": "2027-01-01T00:00:00Z"},
            "status": {"privacyStatus": "private", "embeddable": True, "license": "youtube",
                       "publicStatsViewable": True, "uploadStatus": "processed", **status},
            "processingDetails": {"processingStatus": "succeeded"}, "contentDetails": {"definition": "hd"},
            "localizations": {}}
        return self.videos[video_id]

    def request(self, uri, method="GET", body=None, headers=None, **_):
        parts = urlparse(uri)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        what = re.sub(r"^/(resumable/)?(upload/)?youtube/v3/", "", parts.path)
        self.calls.append((method, what, q))
        if f"{method} {what}" in self.fail:
            status, reason = self.fail[f"{method} {what}"]
            return self.answer({"error": {"message": reason, "errors": [{"reason": reason}]}}, status)
        if what == "session":
            if self.break_upload:
                self.break_upload -= 1
                raise ConnectionResetError("lost")
            return self.answer(self.finish())
        if method != "GET" and what in ("videos", "captions", "playlistItems"):
            text = body if isinstance(body, str) else (body or b"").decode("utf-8", "replace")
            # Small media uploads arrive as multipart; the JSON part comes first.
            data = json.JSONDecoder().raw_decode(text[text.index("{"):])[0]
            return getattr(self, f"{method.lower()}_{what.lower()}")(data, q)
        if what == "thumbnails/set":
            return self.answer({})
        return self.answer({"items": getattr(self, f"list_{what.lower()}")(q)})

    def answer(self, data, status=200, **headers):
        return httplib2.Response({"status": str(status), **headers}), json.dumps(data).encode()

    def post_videos(self, data, q):
        self.waiting = data
        return self.answer({}, location="https://youtube.googleapis.com/youtube/v3/session")

    def finish(self):
        video = self.add_video(f"vid{len(self.videos) + 1}", "")
        for part, value in self.waiting.items():
            video[part] = {**video.get(part, {}), **value}
        return video

    def put_videos(self, data, q):
        video = self.videos[data["id"]]
        if "status" in data:
            old = {k: video["status"][k] for k in ("privacyStatus", "uploadStatus")}
            # As documented: left-out settings are reset.
            video["status"] = {"embeddable": False, "publicStatsViewable": False, "license": "youtube",
                               **old, **data["status"]}
        if "snippet" in data:
            keep = {k: video["snippet"][k] for k in ("channelId", "publishedAt")}
            video["snippet"] = {"description": "", "defaultAudioLanguage": "en-US", **keep, **data["snippet"]}
        if data.get("localizations"):
            video["localizations"] = data["localizations"]
        return self.answer(video)

    def post_captions(self, data, q):
        track = {"id": f"cap{len(self.captions) + 1}", "snippet": {"trackKind": "standard", **data["snippet"]}}
        self.captions[track["id"]] = track
        return self.answer(track)

    def put_captions(self, data, q):
        return self.answer(self.captions[data["id"]])

    def post_playlistitems(self, data, q):
        self.items.append(data["snippet"])
        return self.answer(data)

    def list_channels(self, q):
        return [self.channel]

    def list_videos(self, q):
        return [v for v in self.videos.values() if v["id"] == q["id"]]

    def list_captions(self, q):
        return [c for c in self.captions.values() if c["snippet"]["videoId"] == q["videoId"]]

    def list_playlistitems(self, q):
        if q["playlistId"].startswith("UU"):
            return [{"snippet": {**v["snippet"], "resourceId": {"videoId": v["id"]}}, "status": v["status"]}
                    for v in self.videos.values()]
        return [i for i in self.items
                if i["playlistId"] == q["playlistId"] and i["resourceId"]["videoId"] == q["videoId"]]

    def count(self, method, what):
        return sum(c[:2] == (method, what) for c in self.calls)


@pytest.fixture
def channels(tmp_path, monkeypatch):
    """Two linked channels, "one" (current) and "two", with working sign-ins."""
    monkeypatch.setenv("TUBECTX_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("TUBECTX_CONTEXT", raising=False)
    monkeypatch.delenv("TUBECTX_JSON", raising=False)
    monkeypatch.setattr(youtube.time, "sleep", lambda s: None)
    fakes = {"one": FakeYouTube("UC1", "Channel One"), "two": FakeYouTube("UC2", "Channel Two")}
    config = Config()
    config.data["current"] = "one"
    for name, fake in fakes.items():
        config.contexts[name] = {"channelId": fake.channel["id"], "channelTitle": fake.channel["snippet"]["title"],
                                 "client": "default", "signedInAt": "2026-12-20T00:00:00+00:00", "defaults": {}}
    config.save()
    for name in fakes:
        write_json(config.token_file(name), {
            "token": name, "refresh_token": "r", "client_id": "c", "client_secret": "s",
            "expiry": "2099-01-01T00:00:00Z"})
    monkeypatch.setattr(auth, "build_service", lambda creds: build(
        "youtube", "v3", http=fakes[creds.token], cache_discovery=False))
    return fakes


@pytest.fixture
def film(tmp_path):
    folder = tmp_path / "film"
    folder.mkdir()
    (folder / "film.mp4").write_bytes(b"video")
    (folder / "t.jpg").write_bytes(b"image")
    (folder / "ne.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nनमस्ते\n", encoding="utf-8")
    (folder / "en.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
    path = folder / "film.json"
    path.write_text(json.dumps({
        "video": "film.mp4", "thumbnail": "t.jpg", "title": "नेपालका घर", "description": "घर", "language": "ne",
        "tags": ["Nepal"], "localizations": {"en": {"title": "Houses", "description": "Houses"}},
        "captions": {"ne": "ne.srt", "en": "en.srt"}, "playlists": ["PL1"],
        "madeForKids": True, "aiContent": False, "paidPromotion": False}), encoding="utf-8")
    return path
