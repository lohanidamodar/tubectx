"""The command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from importlib.resources import files
from pathlib import Path

from tubectx import __version__, auth
from tubectx.config import Config, check_name, write_json
from tubectx.errors import TubectxError, from_http
from tubectx.video import ANSWERS, DEFAULTS, Video, parse_time, problem_with

TEMPLATE = {
    "context": None, "video": "film.mp4", "thumbnail": "thumbnail.jpg", "title": "", "description": "",
    "tags": [], "language": "en", "category": "27", "localizations": {}, "captions": {}, "playlists": [],
    "madeForKids": None, "aiContent": None, "paidPromotion": None,
}


# --- commands on contexts and clients --------------------------------------------------------------


def client_add(a, config):
    try:
        data = json.loads(a.file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise TubectxError("usage", f"Can't read the OAuth client file: {e}") from e
    if not isinstance(data, dict) or "installed" not in data:
        raise TubectxError("usage", "This is not an OAuth client file for a desktop app",
                           'In the Google Cloud console, create an OAuth client of type "Desktop app" and '
                           "download its JSON file.")
    target = config.client_file(a.name)
    if target.exists() and not a.replace:
        raise TubectxError("usage", f'There is already a client named "{a.name}"', "Use --replace, or --name.")
    config.save()
    write_json(target, data, private=True)
    return {"client": a.name, "note": f"Saved a private copy. You can delete {a.file} now."}


def client_list(a, config):
    return {"clients": sorted(p.stem for p in (config.home / "clients").glob("*.json"))}


def summary(config, name):
    c = config.contexts[name]
    return {"context": name, "current": name == config.data["current"], "channel": c["channelTitle"],
            "channelId": c["channelId"], "client": c["client"], "signedInAt": c.get("signedInAt"),
            "defaults": c.get("defaults", {})}


def context_add(a, config):
    check_name(a.name)
    if a.name in config.contexts:
        raise TubectxError("usage", f'There is already a context named "{a.name}"',
                           f"To sign in again: tubectx login {a.name}")
    auth.login(config, a.name, a.client, a.channel_id, not a.no_browser, a.timeout)
    return summary(config, a.name)


def login(a, config):
    name = a.name or config.choose(None)[0]
    c = config.get(name)
    auth.login(config, name, a.client or c["client"], c["channelId"], not a.no_browser, a.timeout)
    return summary(config, name)


def context_list(a, config):
    return {"contexts": [summary(config, n) for n in config.contexts]}


def context_use(a, config):
    config.get(a.name)
    config.data["current"] = a.name
    config.save()
    return summary(config, a.name)


def context_set(a, config):
    defaults = config.get(a.name).setdefault("defaults", {})
    for pair in a.pairs:
        key, sep, text = pair.partition("=")
        if not sep or key not in DEFAULTS:
            raise TubectxError("usage", f'Can\'t set "{pair}"', f"Use KEY=VALUE, with one of: {', '.join(DEFAULTS)}")
        if not text:
            defaults.pop(key, None)
            continue
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        if problem := problem_with(key, value):
            raise TubectxError("usage", problem, f"Lists and true/false are JSON, e.g. {key}='[\"one\", \"two\"]'")
        defaults[key] = value
    config.save()
    return summary(config, a.name)


def context_remove(a, config):
    name = a.name
    channel = config.get(name)["channelTitle"]
    confirm(a, f'Remove the context "{name}" ({channel}) and its saved sign-in from this computer')
    config.token_file(name).unlink(missing_ok=True)
    del config.contexts[name]
    if config.data["current"] == name:
        config.data["current"] = None
    config.save()
    return {"removed": name, "note": "To also withdraw the app's access: https://myaccount.google.com/connections"}


def context_check(a, config):
    names = list(config.contexts) if a.all else config.choose(a.context)
    return each(config, names, lambda youtube, channel, name: {"signedIn": True})


# --- commands on videos ----------------------------------------------------------------------------


def each(config, names, act):
    """Run one action per channel. A failure on one channel doesn't stop the others."""
    from googleapiclient.errors import HttpError

    from tubectx.youtube import NETWORK_ERRORS

    results, first = [], None
    for name in names:
        out = {"context": name, "channel": config.contexts[name]["channelTitle"]}
        try:
            out = {**out, "ok": True, **act(*auth.connect(config, name), name)}
        except (TubectxError, HttpError, *NETWORK_ERRORS) as e:
            error = from_http(e, name) if isinstance(e, HttpError) else e
            if not isinstance(error, TubectxError):
                error = TubectxError("network", f"Lost the connection to YouTube: {e}", "Run the command again.")
            first = first or error
            out = {**out, "ok": False, "error": error.as_dict()}
        results.append(out)
    return {"ok": first is None, "results": results, "exit": first.exit_code if first else 0}


def prepare(a, config, need_video=False, uploaded=True):
    """Check the file for every chosen channel before touching any of them."""
    video = Video(a.file)
    names = config.choose(a.context, video.contexts)
    settings, warnings = {}, []
    for name in names:
        context = config.contexts[name]
        settings[name], warned = video.check(context, need_video)
        warnings += [w for w in warned if w not in warnings]
        record = video.record(context["channelId"])
        if uploaded and not record:
            raise TubectxError("not_uploaded", f"{video.path.name} hasn't been uploaded to {context['channelTitle']}",
                               f"tubectx upload {video.path} --context {name}")
        if not uploaded and record:
            raise TubectxError(
                "already_uploaded", f"{video.path.name} is already on {context['channelTitle']}: "
                f"https://youtu.be/{record['videoId']}",
                f"To send changes: tubectx sync {video.path} --context {name}", videoId=record["videoId"])
    for w in warnings:
        print(f"Warning: {w}", file=sys.stderr)
    return video, names, settings, warnings


def plan(config, names, warnings, describe):
    return {"dryRun": True, "warnings": warnings, "results": [
        {"context": n, "channel": config.contexts[n]["channelTitle"], "ok": True, **describe(n)} for n in names]}


def confirm(a, what: str):
    if a.yes:
        return
    if a.json or not sys.stdin.isatty():
        raise TubectxError("confirmation_needed", f"This needs a yes: {what}",
                           "Ask the channel owner. After their clear yes, run the same command with --yes.")
    print(f"{what}? [y/N] ", end="", file=sys.stderr, flush=True)
    if input().strip().lower() not in ("y", "yes"):
        raise TubectxError("confirmation_needed", "Stopped. Nothing was changed.")


def init(a, config):
    if a.file.exists():
        raise TubectxError("usage", f"{a.file} already exists")
    data = {**TEMPLATE, "context": a.context[0] if a.context else config.data["current"]}
    data = {k: v for k, v in data.items() if k != "context" or v}
    write_json(a.file, data)
    return {"file": str(a.file.resolve()), "note": f"Fill it in. Ask the channel owner for {', '.join(ANSWERS)}."}


def validate(a, config):
    video = Video(a.file)
    names = config.choose(a.context, video.contexts) if config.contexts else []
    warnings = []
    for context in [config.contexts[n] for n in names] or [{}]:
        warnings = video.check(context)[1]
    return {"valid": True, "title": video.data["title"], "contexts": names, "warnings": warnings}


def upload(a, config):
    from tubectx import youtube as yt

    video, names, settings, warnings = prepare(a, config, need_video=True, uploaded=False)
    if a.dry_run:
        return plan(config, names, warnings, lambda n: {
            "wouldUpload": settings[n]["video"], "title": settings[n]["title"], "privacy": "private",
            **{k: settings[n][k] for k in ANSWERS},
            "then": [s for s in yt.pending(video, settings[n], {}, yt.STEPS, False) if s != "metadata"]})

    def act(youtube, channel, name):
        done = yt.upload(youtube, channel, video, settings[name], name, a.allow_duplicate)
        return {**done, **yt.sync(youtube, channel, video, settings[name], name, wait=a.wait)}

    return {**each(config, names, act), "warnings": warnings}


def sync(a, config):
    from tubectx import youtube as yt

    only = a.only.split(",") if a.only else list(yt.STEPS)
    if set(only) - set(yt.STEPS):
        raise TubectxError("usage", f"--only takes: {', '.join(yt.STEPS)}")
    video, names, settings, warnings = prepare(a, config)
    if a.dry_run:
        return plan(config, names, warnings, lambda n: {"wouldSet": yt.pending(
            video, settings[n], video.record(config.contexts[n]["channelId"]), only, a.force)})
    return {**each(config, names, lambda youtube, channel, name: yt.sync(
        youtube, channel, video, settings[name], name, only, a.force, a.wait)), "warnings": warnings}


def visibility(a, config):
    from tubectx import youtube as yt

    video, names, settings, warnings = prepare(a, config)
    at, privacy = None, "public"
    if a.command == "schedule":
        at, privacy = a.at or video.data.get("publishAt"), "private"
        if not at:
            raise TubectxError("usage", "There is no publishing time", 'Give --at, or "publishAt" in the video file.')
        parse_time(at)
    elif a.command == "unpublish":
        privacy = "unlisted" if a.unlisted else "private"
    what = f"Make it public at {at}" if at else f"Make it {privacy} now"
    if a.dry_run:
        return plan(config, names, warnings, lambda n: {
            "would": what, "title": settings[n]["title"],
            "videoId": video.record(config.contexts[n]["channelId"])["videoId"]})
    channels = ", ".join(config.contexts[n]["channelTitle"] for n in names)
    confirm(a, f'{what}: "{video.data["title"]}" on {channels}')
    return {**each(config, names, lambda youtube, channel, name: yt.set_visibility(
        youtube, channel, video, settings[name], privacy, at)), "warnings": warnings}


def link(a, config):
    from tubectx import youtube as yt

    a.video_id = yt.video_id_from(a.video_id)
    video = Video(a.file)
    names = config.choose(a.context, video.contexts)
    if len(names) > 1:
        raise TubectxError("usage", "Link one channel at a time", "Pass --context NAME.")
    old = video.record(config.contexts[names[0]]["channelId"])
    if old and old["videoId"] != a.video_id:
        raise TubectxError("already_uploaded", f"This file is already linked to https://youtu.be/{old['videoId']}")

    def act(youtube, channel, name):
        live = yt.fetch(youtube, channel, a.video_id, "status")
        video.save_record(channel["id"], context=name, videoId=a.video_id, uploadedAt=live["snippet"]["publishedAt"])
        return {"videoId": a.video_id, "url": yt.url(a.video_id), "title": live["snippet"]["title"],
                "privacy": live["status"]["privacyStatus"]}

    return each(config, names, act)


def show(a, config):
    from tubectx import youtube as yt

    if not a.target.endswith(".json"):
        return each(config, config.choose(a.context), lambda y, c, n: yt.show(y, c, yt.video_id_from(a.target)))
    video = Video(Path(a.target))
    names = config.choose(a.context, video.contexts)

    def act(youtube, channel, name):
        record = video.record(channel["id"])
        if not record:
            raise TubectxError("not_uploaded", f"{video.path.name} hasn't been uploaded to this channel")
        return yt.show(youtube, channel, record["videoId"])

    return each(config, names, act)


def videos(a, config):
    from tubectx import youtube as yt

    return each(config, config.choose(a.context), lambda y, c, n: {"videos": yt.recent(y, c, a.limit)})


def playlists(a, config):
    from tubectx import youtube as yt

    return each(config, config.choose(a.context), lambda y, c, n: {"playlists": yt.playlists(y)})


def guide(a, config):
    return {"guide": files("tubectx").joinpath("guide.md").read_text(encoding="utf-8")}


# --- input and output ------------------------------------------------------------------------------


def text(value, indent=0) -> str:
    """Plain, readable output for people."""
    pad = "  " * indent
    if isinstance(value, dict):
        lines = []
        for k, v in value.items():
            if v in (None, [], {}):
                continue
            nested = isinstance(v, (dict, list))
            lines.append(f"{pad}{k}:\n{text(v, indent + 1)}" if nested else f"{pad}{k}: {text(v)}")
        return "\n".join(lines)
    if isinstance(value, list):
        return "\n\n".join(text(v, indent) for v in value) if value and isinstance(value[0], dict) else "\n".join(
            f"{pad}- {v}" for v in value)
    return pad + ({True: "yes", False: "no"}[value] if isinstance(value, bool) else str(value))


def parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="print one JSON object on stdout (or set TUBECTX_JSON=1)")
    channel = argparse.ArgumentParser(add_help=False)
    channel.add_argument("-c", "--context", action="append", metavar="NAME",
                         help="the channel to use; repeat it for several channels")
    yes = argparse.ArgumentParser(add_help=False)
    yes.add_argument("--yes", action="store_true", help="the channel owner has already said yes")
    dry = argparse.ArgumentParser(add_help=False)
    dry.add_argument("--dry-run", action="store_true", help="show what would happen, without contacting YouTube")
    wait = argparse.ArgumentParser(add_help=False)
    wait.add_argument("--wait", type=float, default=15, metavar="MINUTES",
                      help="how long to wait for processing before the thumbnail (default: 15)")
    browser = argparse.ArgumentParser(add_help=False)
    browser.add_argument("--no-browser", action="store_true", help="print the sign-in link instead of opening it")
    browser.add_argument("--timeout", type=int, default=300, metavar="SECONDS", help="default: 300")

    p = argparse.ArgumentParser(prog="tubectx", parents=[shared], description=(
        "Upload to several YouTube channels, with a context for each. Agents: start with `tubectx guide`."))
    p.add_argument("--version", action="version", version=f"tubectx {__version__}")
    top = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(group, name, run, help, *parents):
        s = group.add_parser(name, help=help, description=help, parents=[shared, *parents])
        s.set_defaults(run=run)
        return s

    ctx = top.add_parser("context", aliases=["ctx"], help="link channels and switch between them")
    ctx = ctx.add_subparsers(dest="sub", required=True, metavar="COMMAND")
    s = add(ctx, "add", context_add, "link a channel: a person signs in through the browser", browser)
    s.add_argument("name")
    s.add_argument("--client", default="default", help="which OAuth client to use")
    s.add_argument("--channel-id", help="stop if the person picks any other channel")
    add(ctx, "list", context_list, "show the linked channels")
    add(ctx, "use", context_use, "make one the current channel").add_argument("name")
    s = add(ctx, "set", context_set, "set defaults for a channel's videos, e.g. language=ne; KEY= clears one")
    s.add_argument("name")
    s.add_argument("pairs", nargs="+", metavar="KEY=VALUE")
    s = add(ctx, "check", context_check, "check that the saved sign-in still works", channel)
    s.add_argument("--all", action="store_true", help="check every channel")
    add(ctx, "remove", context_remove, "forget a channel and its sign-in", yes).add_argument("name")

    cli = top.add_parser("client", help="manage Google OAuth client files")
    cli = cli.add_subparsers(dest="sub", required=True, metavar="COMMAND")
    s = add(cli, "add", client_add, "save a private copy of an OAuth client file")
    s.add_argument("file", type=Path)
    s.add_argument("--name", default="default")
    s.add_argument("--replace", action="store_true")
    add(cli, "list", client_list, "show the saved clients")

    s = add(top, "login", login, "sign in again to a linked channel", browser)
    s.add_argument("name", nargs="?")
    s.add_argument("--client", help="switch to another OAuth client")

    add(top, "init", init, "write an empty video file to fill in", channel).add_argument("file", type=Path)
    add(top, "validate", validate, "check a video file, offline", channel).add_argument("file", type=Path)
    s = add(top, "upload", upload, "upload as private, then set captions, playlists and thumbnail",
            channel, dry, wait)
    s.add_argument("file", type=Path)
    s.add_argument("--allow-duplicate", action="store_true", help="upload even if the channel has this title")
    s = add(top, "sync", sync, "send what changed in the video file, or finish an incomplete upload",
            channel, dry, wait)
    s.add_argument("file", type=Path)
    s.add_argument("--only", metavar="STEPS", help="any of metadata,captions,playlists,thumbnail")
    s.add_argument("--force", action="store_true", help="send everything again, even if unchanged")
    add(top, "publish", visibility, "make the video public now", channel, dry, yes).add_argument("file", type=Path)
    s = add(top, "schedule", visibility, "make the video public at a later time", channel, dry, yes)
    s.add_argument("file", type=Path)
    s.add_argument("--at", metavar="TIME", help='e.g. 2027-01-16T19:00:00+05:45 (default: "publishAt" in the file)')
    s = add(top, "unpublish", visibility, "make the video private again, or cancel its schedule", channel, dry, yes)
    s.add_argument("file", type=Path)
    s.add_argument("--unlisted", action="store_true", help="unlisted instead of private")

    s = add(top, "link", link, "connect a video file to a video that is already on YouTube", channel)
    s.add_argument("file", type=Path)
    s.add_argument("video_id", help="its ID or link")
    add(top, "show", show, "show a video as YouTube has it now", channel).add_argument(
        "target", help="a video file, or a YouTube video ID or link")
    s = add(top, "videos", videos, "list the newest uploads, private ones included", channel)
    s.add_argument("--limit", type=int, default=20)
    add(top, "playlists", playlists, "list the channel's playlists and their IDs", channel)
    add(top, "guide", guide, "print the guide for AI agents")
    return p


def run(argv=None) -> int:
    a = parser().parse_args(argv)
    a.json = getattr(a, "json", False) or os.environ.get("TUBECTX_JSON") == "1"
    try:
        result = a.run(a, Config())
        code = result.pop("exit", 0)
    except TubectxError as e:
        result, code = {"ok": False, "error": e.as_dict()}, e.exit_code
    except KeyboardInterrupt:
        result, code = {"ok": False, "error": {"code": "stopped", "message": "Stopped"}}, 130
    if a.json:
        print(json.dumps({"ok": code == 0, **result}, indent=2, ensure_ascii=False))
    elif "guide" in result:
        print(result["guide"])
    elif "error" in result:
        e = result["error"]
        print(f"STOPPED: {e['message']}" + (f"\n{e['hint']}" if e.get("hint") else ""), file=sys.stderr)
    else:
        print(text({k: v for k, v in result.items() if k != "ok"}) or "Nothing to show")
    return code


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(run())
