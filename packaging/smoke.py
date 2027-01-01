"""Check a built program: python packaging/smoke.py COMMAND...

Uses a made-up sign-in, so Google refuses it. Getting that refusal proves that the Google libraries,
the API description and the certificates are all inside the program.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    (home / "tokens").mkdir()
    (home / "config.json").write_text(json.dumps({"current": "x", "contexts": {"x": {
        "channelId": "UC", "channelTitle": "X", "client": "default", "defaults": {}}}}))
    (home / "tokens" / "x.json").write_text(json.dumps({
        "token": "no", "refresh_token": "no", "client_id": "no", "client_secret": "no",
        "expiry": "2099-01-01T00:00:00Z"}))
    env = {**os.environ, "TUBECTX_HOME": folder}

    def run(*args):
        done = subprocess.run([*sys.argv[1:], *args], env=env, capture_output=True, encoding="utf-8")
        print(f"$ {' '.join(args)}\n{done.stdout[:800]}{done.stderr[:2000]}")
        return done

    assert run("--version").stdout.startswith("tubectx ")
    assert "confirmation_needed" in run("guide").stdout
    check = run("context", "check", "--json")
    assert check.returncode == 3, check.returncode
    assert json.loads(check.stdout)["results"][0]["error"]["code"] == "sign_in_needed"
print("The program works")
