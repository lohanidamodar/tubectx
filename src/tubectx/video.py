"""The video file: one JSON file that describes a video and records where it was uploaded."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from tubectx.config import write_json
from tubectx.errors import TubectxError

MB = 1024 * 1024
# Questions YouTube asks the channel owner. They never get a built-in answer.
ANSWERS = ("madeForKids", "aiContent", "paidPromotion")
FIELDS = {
    "video": str, "thumbnail": str, "title": str, "description": str, "tags": list, "category": (str, int),
    "language": str, "localizations": dict, "captions": dict, "playlists": list, "context": (str, list),
    "publishAt": str, "license": str, "embeddable": bool, "publicStatsViewable": bool,
    "notifySubscribers": bool, **dict.fromkeys(ANSWERS, bool),
}
RECORDS = ("uploads", "youtubeId", "uploadedAt", "publishedAt", "scheduledAt")
# What a context may fill in when the video file leaves it out.
DEFAULTS = ("tags", "category", "language", "playlists", "license", "embeddable", "publicStatsViewable",
            "notifySubscribers", *ANSWERS)


def problem_with(key: str, value) -> str | None:
    kind = FIELDS[key]
    if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
        names = {str: "text", list: "a list", dict: "an object", bool: "true or false"}
        kinds = kind if isinstance(kind, tuple) else (kind,)
        return f'"{key}" must be {" or ".join(names.get(k, "a number") for k in kinds)}'
    if isinstance(value, list) and not all(isinstance(x, str) for x in value):
        return f'"{key}" must be a list of text'
    if key == "license" and value not in ("youtube", "creativeCommon"):
        return '"license" must be "youtube" or "creativeCommon"'
    return None


def parse_time(text: str) -> datetime:
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as e:
        raise TubectxError("invalid_file", f'"{text}" is not a time', "Use e.g. 2027-01-16T19:00:00+05:45") from e
    if when.tzinfo is None:
        raise TubectxError("invalid_file", f'"{text}" has no time zone', "Use e.g. 2027-01-16T19:00:00+05:45")
    return when.astimezone(timezone.utc)


def digest(data) -> str:
    raw = data.read_bytes() if isinstance(data, Path) else json.dumps(data, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


class Video:
    def __init__(self, path: Path):
        self.path = path.resolve()
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            raise TubectxError("invalid_file", f"There is no file {self.path}") from None
        except ValueError as e:
            raise TubectxError("invalid_file", f"{self.path.name} is not valid JSON: {e}") from e
        if not isinstance(self.data, dict):
            raise TubectxError("invalid_file", f"{self.path.name} must hold one JSON object")
        if not isinstance(self.data.get("context", ""), (str, list)):
            raise TubectxError("invalid_file", problem_with("context", self.data["context"]))

    @property
    def contexts(self) -> list[str] | None:
        named = self.data.get("context")
        return [named] if isinstance(named, str) else named or None

    def file(self, name: str) -> Path:
        return self.path.parent / name

    def settings(self, context: dict) -> dict:
        """The video file's fields, with the context's defaults filled in."""
        return {**context.get("defaults", {}), **{k: v for k, v in self.data.items() if k in FIELDS}}

    def check(self, context: dict, need_video: bool = True) -> tuple[dict, list[str]]:
        """Return (settings, warnings), or stop with every problem at once."""
        v = self.settings(context)
        bad = [p for k, x in v.items() if (p := problem_with(k, x))]
        if bad:
            self.stop(bad)
        warnings = [f'"{k}" is not a field tubectx knows, so it is ignored'
                    for k in self.data if k not in FIELDS and k not in RECORDS]

        for key in ("video", "title", "description"):
            if not v.get(key, "").strip():
                bad.append(f'"{key}" is missing')
        for key in ANSWERS:
            if key not in v:
                bad.append(f'"{key}" is missing. Only the channel owner can answer it: true or false')
        texts = {"": v, **v.get("localizations", {})}
        for lang, text in texts.items():
            where = f" ({lang})" if lang else ""
            parts = ("title", "description")
            if not isinstance(text, dict) or not all(isinstance(text.get(k, ""), str) for k in parts):
                bad.append(f"localizations{where} needs a title and a description")
                continue
            title, description = text.get("title", ""), text.get("description", "")
            if lang and not title.strip():
                bad.append(f"the title{where} is missing")
            if len(title) > 100:
                bad.append(f"the title{where} is {len(title)} characters; YouTube allows 100")
            if len(description) > 5000:
                bad.append(f"the description{where} is {len(description)} characters; YouTube allows 5000")
            elif len(description.encode()) > 5000:
                warnings.append(f"the description{where} is over 5000 bytes; YouTube may refuse it")
            if any(c in title + description for c in "<>"):
                bad.append(f"YouTube refuses < and > in the title and description{where}")
        if v.get("localizations") and not v.get("language"):
            bad.append('"localizations" needs "language", the language of the main title')
        tags = v.get("tags", [])
        if sum(len(t) + 2 * (" " in t) for t in tags) + max(len(tags) - 1, 0) > 500:
            bad.append("the tags are over YouTube's 500 characters in total")

        if need_video and v.get("video") and not self.file(v["video"]).is_file():
            bad.append(f"video file not found: {self.file(v['video'])}")
        if v.get("thumbnail"):
            image = self.file(v["thumbnail"])
            if not image.is_file():
                bad.append(f"thumbnail file not found: {image}")
            elif image.stat().st_size > 50 * MB:
                bad.append("the thumbnail is over YouTube's 50 MB")
        for lang, name in v.get("captions", {}).items():
            bad += self.check_caption(lang, name)
        if v.get("publishAt"):
            try:
                parse_time(v["publishAt"])
            except TubectxError as e:
                bad.append(f'"publishAt": {e.message}')
        if bad:
            self.stop(bad)
        return v, warnings

    def check_caption(self, lang: str, name) -> list[str]:
        if not isinstance(name, str):
            return [f'captions "{lang}" must be a file name']
        path = self.file(name)
        if not path.is_file():
            return [f"caption file not found: {path}"]
        if path.stat().st_size > 20 * MB:
            return [f"caption file {name} is over YouTube's 20 MB"]
        if path.suffix.lower() in (".srt", ".vtt"):
            try:
                if "-->" not in path.read_text(encoding="utf-8-sig"):
                    return [f"caption file {name} has no timings"]
            except UnicodeDecodeError:
                return [f"caption file {name} is not UTF-8"]
        return []

    def stop(self, problems: list[str]):
        raise TubectxError("invalid_file", f"{self.path.name}: " + "; ".join(problems), problems=problems)

    def record(self, channel_id: str) -> dict | None:
        """Where this video is on one channel. A bare "youtubeId" comes from older single-channel scripts."""
        found = self.data.get("uploads", {}).get(channel_id)
        if not found and self.data.get("youtubeId"):
            return {"videoId": self.data["youtubeId"]}
        return found

    def save_record(self, channel_id: str, **changes) -> dict:
        """Read the file again first, so edits made during a long upload are kept."""
        fresh = json.loads(self.path.read_text(encoding="utf-8-sig"))
        entry = fresh.setdefault("uploads", {}).setdefault(channel_id, dict(self.record(channel_id) or {}))
        entry.update(changes)
        write_json(self.path, fresh)
        self.data = fresh
        return entry
