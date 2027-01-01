"""What tubectx does on YouTube. Each function works on one channel."""

from __future__ import annotations

import http.client
import mimetypes
import random
import re
import sys
import time
from datetime import datetime, timezone

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from tubectx.auth import expired
from tubectx.config import Config
from tubectx.errors import TubectxError, from_http
from tubectx.video import Video, digest, parse_time

NETWORK_ERRORS = (OSError, httplib2.HttpLib2Error, http.client.HTTPException, TransportError)
EXPECTED = (TubectxError, HttpError, RefreshError, *NETWORK_ERRORS)
# videos.update resets these when they are left out, so every status change sends them back.
KEEP = ("embeddable", "license", "publicStatsViewable")
STEPS = ("metadata", "captions", "playlists", "thumbnail")
CHUNK = 16 * 1024 * 1024
POLL_SECONDS = 15


def say(text: str) -> None:
    """Progress goes to stderr; stdout is only for the result."""
    print(text, file=sys.stderr, flush=True)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def url(video_id: str) -> str:
    return f"https://youtu.be/{video_id}"


def explain(error: Exception, context: str) -> TubectxError:
    """Turn any expected failure into a TubectxError."""
    if isinstance(error, TubectxError):
        return error
    if isinstance(error, HttpError):
        return from_http(error, context)
    if isinstance(error, RefreshError):
        return expired(context, Config().get(context), error)
    return TubectxError("network", f"Lost the connection to YouTube: {error}", "Run the command again.")


def video_id_from(text: str) -> str:
    """Take an ID or a link. A link is the way to name an ID that starts with a dash."""
    found = re.search(r"(?:youtu\.be/|[?&]v=|/shorts/|/video/)([\w-]{11})(?![\w-])", text)
    return found[1] if found else text


def send(request) -> dict:
    """Run a resumable upload, carrying on from the last piece after a network or server error."""
    tries = 0
    while True:
        try:
            progress, response = request.next_chunk()
            tries = 0
            if response:
                return response
            if progress:
                say(f"  {progress.progress():.0%}")
        except (HttpError, *NETWORK_ERRORS) as e:
            if isinstance(e, HttpError) and e.resp.status not in (500, 502, 503, 504):
                raise
            tries += 1
            if tries > 5:
                raise
            say(f"  connection problem, trying again ({tries} of 5)")
            time.sleep(2**tries + random.random())


def recent(youtube, channel: dict, limit: int = 50) -> list[dict]:
    """The channel's newest uploads, private ones included."""
    playlist = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    items, page = [], None
    while len(items) < limit:
        try:
            got = youtube.playlistItems().list(
                part="snippet,status", playlistId=playlist, maxResults=min(50, limit - len(items)), pageToken=page
            ).execute()
        except HttpError as e:
            if e.resp.status == 404:  # a channel with no uploads yet
                return []
            raise
        items += got.get("items", [])
        page = got.get("nextPageToken")
        if not page:
            break
    return [{
        "videoId": i["snippet"]["resourceId"]["videoId"],
        "url": url(i["snippet"]["resourceId"]["videoId"]),
        "title": i["snippet"]["title"],
        "uploadedAt": i["snippet"]["publishedAt"],
        "privacy": i.get("status", {}).get("privacyStatus"),
    } for i in items]


def fetch(youtube, channel: dict, video_id: str, parts: str) -> dict:
    """Read one video, and make sure it is on this channel."""
    wanted = ",".join(dict.fromkeys(["snippet", *parts.split(",")]))
    items = youtube.videos().list(part=wanted, id=video_id).execute().get("items", [])
    if not items:
        raise TubectxError("not_found", f"YouTube can't find the video {video_id}")
    if items[0]["snippet"]["channelId"] != channel["id"]:
        raise TubectxError("wrong_channel", f"{url(video_id)} is not on {channel['snippet']['title']}")
    return items[0]


def metadata(v: dict) -> dict:
    return {k: v[k] for k in ("title", "description", "tags", "category", "language", "localizations") if k in v}


def declared_status(v: dict) -> dict:
    return {
        "selfDeclaredMadeForKids": v["madeForKids"],
        "containsSyntheticMedia": v["aiContent"],
        **{k: v[k] for k in KEEP if k in v},
    }


def upload(youtube, channel: dict, video: Video, v: dict, context: str, allow_duplicate: bool) -> dict:
    """Upload as private. The ID is saved straight away, so a later failure can't cause a second upload."""
    if not allow_duplicate:
        same = [r for r in recent(youtube, channel) if r["title"].strip() == v["title"].strip()]
        if same:
            raise TubectxError(
                "possible_duplicate", f"{channel['snippet']['title']} already has a video with this title: "
                + ", ".join(r["url"] for r in same),
                f"If it is the same video: tubectx link {video.path} {same[0]['url']} --context {context}. "
                "If it really is another video, upload with --allow-duplicate.", videos=same)
    body = {
        "snippet": {
            "title": v["title"], "description": v["description"], "tags": v.get("tags", []),
            "categoryId": str(v.get("category", "22")),  # 22 = People & Blogs, YouTube's own default
        },
        # Always sent: YouTube makes an upload public when privacyStatus is left out.
        "status": {"privacyStatus": "private", **declared_status(v)},
        "paidProductPlacementDetails": {"hasPaidProductPlacement": v["paidPromotion"]},
    }
    if v.get("language"):
        body["snippet"]["defaultLanguage"] = body["snippet"]["defaultAudioLanguage"] = v["language"]
    if v.get("localizations"):
        body["localizations"] = v["localizations"]
    say(f"Uploading to {channel['snippet']['title']} as private: {v['title']}")
    response = send(youtube.videos().insert(
        part=",".join(body), body=body, notifySubscribers=v.get("notifySubscribers", False),
        media_body=MediaFileUpload(str(video.file(v["video"])), mimetype=mimetypes.guess_type(v["video"])[0]
                                   or "application/octet-stream", chunksize=CHUNK, resumable=True),
    ))
    video.save_record(channel["id"], context=context, videoId=response["id"], uploadedAt=now(),
                      metadata=digest(metadata(v)))
    say(f"Uploaded: {url(response['id'])}")
    return {"videoId": response["id"], "url": url(response["id"]), "privacy": response["status"]["privacyStatus"]}


# --- keeping a video the same as its file -----------------------------------------------------------


def pending(video: Video, v: dict, record: dict, only: list[str], force: bool) -> dict:
    """Which steps have something YouTube doesn't have yet, judged from the saved record."""
    todo = {}
    if force or record.get("metadata") != digest(metadata(v)):
        todo["metadata"] = metadata(v)
    done = record.get("captions", {})
    files = {lang: name for lang, name in v.get("captions", {}).items()
             if force or done.get(lang, {}).get("file") != digest(video.file(name))}
    if files:
        todo["captions"] = files
    lists = [p for p in v.get("playlists", []) if force or p not in record.get("playlists", [])]
    if lists:
        todo["playlists"] = lists
    if v.get("thumbnail") and (force or record.get("thumbnail") != digest(video.file(v["thumbnail"]))):
        todo["thumbnail"] = v["thumbnail"]
    return {k: x for k, x in todo.items() if k in only}


def put_metadata(youtube, channel, video, v, video_id, _, wait) -> None:
    live = fetch(youtube, channel, video_id, "snippet,localizations")
    # Left-out snippet fields are cleared or reset, so start from what is there now.
    fields = ("title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage")
    snippet = {k: live["snippet"][k] for k in fields if k in live["snippet"]}
    snippet.update({k: v[k] for k in ("title", "description", "tags") if k in v})
    if "category" in v:
        snippet["categoryId"] = str(v["category"])
    if v.get("language"):
        snippet["defaultLanguage"] = snippet["defaultAudioLanguage"] = v["language"]
    body = {"id": video_id, "snippet": snippet}
    if v.get("localizations"):
        # A new set replaces the old one, so keep languages that were added in YouTube Studio.
        body["localizations"] = {**live.get("localizations", {}), **v["localizations"]}
        body["localizations"].pop(snippet["defaultLanguage"], None)
    youtube.videos().update(part=",".join(k for k in body if k != "id"), body=body).execute()
    video.save_record(channel["id"], metadata=digest(metadata(v)))


def put_captions(youtube, channel, video, v, video_id, files, wait) -> None:
    tracks = youtube.captions().list(part="id,snippet", videoId=video_id).execute().get("items", [])
    for lang, name in files.items():
        media = MediaFileUpload(str(video.file(name)), mimetype="application/octet-stream")
        mine = [t["id"] for t in tracks if t["snippet"]["language"].lower() == lang.lower()
                and t["snippet"].get("trackKind", "").lower() != "asr" and not t["snippet"].get("name")]
        if mine:
            track = mine[0]
            youtube.captions().update(
                part="id,snippet", body={"id": track, "snippet": {"isDraft": False}}, media_body=media).execute()
        else:
            track = youtube.captions().insert(part="snippet", media_body=media, body={"snippet": {
                "videoId": video_id, "language": lang, "name": "", "isDraft": False}}).execute()["id"]
        saved = (video.record(channel["id"]) or {}).get("captions", {})
        video.save_record(channel["id"], captions={**saved, lang: {"id": track, "file": digest(video.file(name))}})
        say(f"  captions: {lang}")


def put_playlists(youtube, channel, video, v, video_id, lists, wait) -> None:
    for playlist in lists:
        there = youtube.playlistItems().list(part="id", playlistId=playlist, videoId=video_id).execute()
        if not there.get("items"):
            youtube.playlistItems().insert(part="snippet", body={"snippet": {
                "playlistId": playlist, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}).execute()
        saved = (video.record(channel["id"]) or {}).get("playlists", [])
        video.save_record(channel["id"], playlists=[*dict.fromkeys([*saved, playlist])])


def put_thumbnail(youtube, channel, video, v, video_id, name, wait) -> None:
    # YouTube takes a Short's thumbnail only after it has finished processing the video.
    stop = time.monotonic() + wait * 60
    while True:
        live = fetch(youtube, channel, video_id, "processingDetails")
        state = live.get("processingDetails", {}).get("processingStatus")
        if state != "processing":
            break
        if time.monotonic() >= stop:
            raise TubectxError("incomplete", f"YouTube was still processing the video after {wait} minutes")
        say("  waiting for YouTube to process the video, before setting the thumbnail")
        time.sleep(POLL_SECONDS)
    if state in ("failed", "terminated"):
        raise TubectxError("error", f"YouTube's processing of the video {state}")
    image = video.file(name)
    youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(
        str(image), mimetype=mimetypes.guess_type(name)[0] or "application/octet-stream")).execute()
    video.save_record(channel["id"], thumbnail=digest(image))


def sync(youtube, channel: dict, video: Video, v: dict, context: str, only=STEPS, force=False, wait=15) -> dict:
    """Do every step that is still needed. One failing step doesn't stop the others."""
    video_id = video.record(channel["id"])["videoId"]
    todo = pending(video, v, video.record(channel["id"]), list(only), force)
    steps = dict.fromkeys(only, "nothing to do")
    act = {"metadata": put_metadata, "captions": put_captions,
           "playlists": put_playlists, "thumbnail": put_thumbnail}
    failed = None
    for step, what in todo.items():
        say(f"Setting {step}")
        try:
            act[step](youtube, channel, video, v, video_id, what, wait)
            steps[step] = "done"
        except EXPECTED as e:
            error = explain(e, context)
            steps[step] = error.as_dict()
            failed = failed or error
    out = {"videoId": video_id, "url": url(video_id), "steps": steps}
    if failed:
        # A plain "incomplete" would hide that a person must sign in, or that the quota has run out.
        code = failed.code if failed.code in ("sign_in_needed", "quota_exceeded") else "incomplete"
        names = ", ".join(k for k, s in steps.items() if isinstance(s, dict))
        raise TubectxError(
            code, f"The video is on YouTube, but this is not finished: {names}. {failed.message}",
            (f"{failed.hint} " if failed.hint else "")
            + f"Then finish with: tubectx sync {video.path} --context {context}. Don't upload it again.", **out)
    return out


# --- who can see it --------------------------------------------------------------------------------


def set_visibility(youtube, channel: dict, video: Video, v: dict, privacy: str, publish_at: str | None) -> dict:
    video_id = video.record(channel["id"])["videoId"]
    live = fetch(youtube, channel, video_id, "status")["status"]
    if publish_at:
        when = parse_time(publish_at)
        if when <= datetime.now(timezone.utc):
            raise TubectxError("usage", f"{publish_at} is in the past, so YouTube would publish it at once",
                               "Give a later time, or use: tubectx publish")
        if live["privacyStatus"] != "private":
            raise TubectxError("usage", f"The video is already {live['privacyStatus']}; only a private one "
                               "that was never public can be scheduled")
    if live.get("uploadStatus") in ("failed", "rejected", "deleted"):
        raise TubectxError("error", f"YouTube reports this video as {live['uploadStatus']}")
    keep = {k: live[k] for k in KEEP if k in live}
    if len(keep) != len(KEEP):
        raise TubectxError("error", "YouTube didn't return all the current settings, so nothing was changed")
    status = {**keep, **declared_status(v), "privacyStatus": privacy}
    if publish_at:
        status["publishAt"] = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    new = youtube.videos().update(part="status", body={"id": video_id, "status": status}).execute()["status"]

    if new["privacyStatus"] != privacy:
        raise TubectxError("error", f"YouTube kept the video {new['privacyStatus']} instead of {privacy}")
    if publish_at and (not new.get("publishAt") or parse_time(new["publishAt"]) != when.replace(microsecond=0)):
        raise TubectxError("error", "YouTube did not accept the publishing time",
                           "A video that has been public before can't be scheduled.")
    changes = {"scheduledFor": status.get("publishAt")}
    if privacy == "public":
        changes["publishedAt"] = now()
    video.save_record(channel["id"], **changes)
    wrong = [k for k in KEEP if new.get(k) != status[k]]
    if wrong:
        raise TubectxError("incomplete", f"The video is {privacy}, but YouTube changed: {', '.join(wrong)}",
                           "Check these settings in YouTube Studio.", url=url(video_id))
    out = {"videoId": video_id, "url": url(video_id), "privacy": privacy}
    return {**out, "publishAt": status["publishAt"]} if publish_at else out


def show(youtube, channel: dict, video_id: str) -> dict:
    live = fetch(youtube, channel, video_id, "status,processingDetails,localizations,contentDetails")
    status = live["status"]
    tracks = youtube.captions().list(part="snippet", videoId=video_id).execute().get("items", [])
    return {
        "videoId": video_id, "url": url(video_id), "title": live["snippet"]["title"],
        "privacy": status["privacyStatus"], "publishAt": status.get("publishAt"),
        "uploadStatus": status.get("uploadStatus"),
        "processing": live.get("processingDetails", {}).get("processingStatus"),
        "definition": live.get("contentDetails", {}).get("definition"),
        "madeForKids": status.get("selfDeclaredMadeForKids", status.get("madeForKids")),
        **{k: status.get(k) for k in KEEP},
        "localizations": sorted(live.get("localizations", {})),
        "captions": sorted(t["snippet"]["language"] for t in tracks
                           if t["snippet"].get("trackKind", "").lower() != "asr"),
    }


def playlists(youtube) -> list[dict]:
    items, page = [], None
    while True:
        got = youtube.playlists().list(part="snippet,status,contentDetails", mine=True, maxResults=50,
                                       pageToken=page).execute()
        items += got.get("items", [])
        page = got.get("nextPageToken")
        if not page:
            return [{"playlistId": p["id"], "title": p["snippet"]["title"],
                     "privacy": p["status"]["privacyStatus"], "videos": p["contentDetails"]["itemCount"]}
                    for p in items]
