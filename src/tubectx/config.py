"""Contexts, OAuth clients and saved sign-ins, kept in one private folder outside any project."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from tubectx.errors import TubectxError

NAME = re.compile(r"[a-z0-9][a-z0-9._-]*")


def home() -> Path:
    if os.environ.get("TUBECTX_HOME"):
        return Path(os.environ["TUBECTX_HOME"]).expanduser()
    if sys.platform == "win32":
        # Not AppData: Windows gives some packaged apps (terminals and AI agents among them) a private copy
        # of it, so a sign-in made there would be invisible everywhere else.
        return Path.home() / ".tubectx"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "tubectx"


def write_json(path: Path, data: dict, private: bool = False) -> None:
    """Replace the file in one step, so a crash can't leave half a file behind."""
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o666)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(temp, path)


def check_name(name: str) -> str:
    if not NAME.fullmatch(name):
        raise TubectxError("usage", f'"{name}" can\'t be used as a name',
                           "Use lowercase letters, digits, dots, dashes and underscores.")
    return name


class Config:
    def __init__(self):
        self.home = home()
        self.path = self.home / "config.json"
        self.data = {"current": None, "contexts": {}}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text(encoding="utf-8")))
            except ValueError as e:
                raise TubectxError("error", f"{self.path} is not valid JSON: {e}") from e

    @property
    def contexts(self) -> dict:
        return self.data["contexts"]

    def save(self) -> None:
        for folder in (self.home, self.home / "clients", self.home / "tokens"):
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(self.path, self.data, private=True)

    def client_file(self, name: str) -> Path:
        return self.home / "clients" / f"{check_name(name)}.json"

    def token_file(self, context: str) -> Path:
        return self.home / "tokens" / f"{check_name(context)}.json"

    def get(self, name: str) -> dict:
        if name not in self.contexts:
            known = ", ".join(self.contexts) or "none yet"
            raise TubectxError("usage", f'There is no context named "{name}". Known contexts: {known}',
                               "Link a channel with: tubectx context add NAME")
        return self.contexts[name]

    def choose(self, asked: list[str] | None, from_file: list[str] | None = None) -> list[str]:
        """--context, then the video file's own "context", then TUBECTX_CONTEXT, then the current one.

        A video file that names its channels can't be sent anywhere else, even with --context.
        """
        if asked and from_file:
            other = [c for c in asked if c not in from_file]
            if other:
                raise TubectxError(
                    "usage", f"This video file is only for {', '.join(from_file)}, not {', '.join(other)}",
                    'Change "context" in the video file if that is really what you want.')
        env = os.environ.get("TUBECTX_CONTEXT")
        names = asked or from_file or ([env] if env else None) or [self.data["current"]]
        if names == [None]:
            raise TubectxError("usage", "No channel is chosen",
                               "Link one with: tubectx context add NAME, or pass --context NAME")
        names = list(dict.fromkeys(names))
        for name in names:
            self.get(name)
        return names
