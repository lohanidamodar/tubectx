"""Google sign-in, one saved sign-in per context, always checked against that context's channel."""

from __future__ import annotations

import contextlib
import json
import sys
from datetime import datetime, timezone

from googleapiclient.errors import HttpError

from tubectx.config import Config, write_json
from tubectx.errors import TubectxError, from_http

# The one scope that covers uploads, thumbnails, playlists, edits and captions.
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]


def build_service(creds):
    from googleapiclient.discovery import build

    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def browser_sign_in(client_file, open_browser: bool, timeout: int):
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
    # The library prints the link to stdout, which is reserved for results.
    with contextlib.redirect_stdout(sys.stderr):
        try:
            return flow.run_local_server(
                port=0, prompt="select_account consent", open_browser=open_browser, timeout_seconds=timeout)
        except Exception as e:
            raise TubectxError("sign_in_needed", f"The sign-in was not finished: {e}",
                               "Run the command again and complete the sign-in in the browser.") from e


def my_channel(youtube) -> dict:
    items = youtube.channels().list(part="snippet,contentDetails", mine=True).execute().get("items", [])
    if len(items) != 1:
        raise TubectxError("wrong_channel", "This Google sign-in has no YouTube channel")
    return items[0]


def login(config: Config, name: str, client: str, expected: str | None, open_browser: bool, timeout: int) -> dict:
    """Sign in through the browser. Nothing is saved if the person picks another channel."""
    client_file = config.client_file(client)
    if not client_file.exists():
        raise TubectxError("usage", f'There is no OAuth client named "{client}"',
                           "Add the JSON file from the Google Cloud console with: tubectx client add FILE")
    creds = browser_sign_in(client_file, open_browser, timeout)
    try:
        channel = my_channel(build_service(creds))
    except HttpError as e:
        raise from_http(e, name) from e
    if expected and channel["id"] != expected:
        raise TubectxError(
            "wrong_channel", f"You picked {channel['snippet']['title']} ({channel['id']}), but \"{name}\" is for "
            f"{config.contexts.get(name, {}).get('channelTitle', expected)}. Nothing was saved.",
            "Run the command again and pick the right channel.")
    context = config.contexts.setdefault(name, {"defaults": {}})
    context.update(
        channelId=channel["id"], channelTitle=channel["snippet"]["title"], client=client,
        signedInAt=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    config.data["current"] = config.data["current"] or name
    config.save()
    write_json(config.token_file(name), json.loads(creds.to_json()), private=True)
    return context


def expired(name: str, context: dict, error) -> TubectxError:
    message = f'The saved sign-in for "{name}" ({context["channelTitle"]}) no longer works'
    days = None
    if context.get("signedInAt"):
        days = (datetime.now(timezone.utc) - datetime.fromisoformat(context["signedInAt"])).days
        message += f". It was made {days} days ago"
    hint = f"A person needs to run: tubectx login {name}"
    if days is not None and 7 <= days <= 30:
        hint += (". If this happens every 7 days, the Google app's publishing status is probably "
                 '"Testing". The README explains how to avoid that.')
    return TubectxError("sign_in_needed", message, hint, context=name, googleError=str(error.args[0]))


def connect(config: Config, name: str):
    """Return (youtube, channel) from the saved sign-in. Never opens a browser."""
    from google.auth.exceptions import RefreshError, TransportError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    context = config.get(name)
    token = config.token_file(name)
    if not token.exists():
        raise TubectxError("sign_in_needed", f'"{name}" is not signed in',
                           f"A person needs to run: tubectx login {name}", context=name)
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    try:
        if not creds.valid:
            creds.refresh(Request())
            write_json(token, json.loads(creds.to_json()), private=True)
        youtube = build_service(creds)
        channel = my_channel(youtube)
    except RefreshError as e:
        raise expired(name, context, e) from e
    except TransportError as e:
        raise TubectxError("network", f"Could not reach Google: {e}", "Try again when online.") from e
    if channel["id"] != context["channelId"]:
        raise TubectxError(
            "wrong_channel", f'"{name}" should be {context["channelTitle"]}, but its sign-in is for '
            f"{channel['snippet']['title']}. Nothing was changed.",
            f"A person needs to run: tubectx login {name}", context=name)
    return youtube, channel
