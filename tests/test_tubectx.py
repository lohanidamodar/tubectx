import json
from pathlib import Path

import pytest

from tubectx import auth, cli, config
from tubectx.config import Config, write_json
from tubectx.video import parse_time
from tubectx.youtube import video_id_from


@pytest.fixture
def run(capsys):
    def go(*args):
        code = cli.run([*map(str, args), "--json"])
        return code, json.loads(capsys.readouterr().out)
    return go


def edit(path, **changes):
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(json.dumps({k: v for k, v in data.items() if v is not None}), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_upload_is_private_and_complete(channels, film, run):
    code, out = run("upload", film)
    assert code == 0, out
    one = channels["one"]
    video = one.videos["vid1"]
    assert video["status"]["privacyStatus"] == "private"
    assert video["status"]["selfDeclaredMadeForKids"] is True
    assert video["paidProductPlacementDetails"] == {"hasPaidProductPlacement": False}
    assert video["localizations"]["en"]["title"] == "Houses"
    assert video["snippet"]["defaultAudioLanguage"] == "ne"
    assert sorted(c["snippet"]["language"] for c in one.captions.values()) == ["en", "ne"]
    assert one.items[0]["playlistId"] == "PL1"
    assert one.count("POST", "thumbnails/set") == 1
    insert = next(c for c in one.calls if c[:2] == ("POST", "videos"))
    assert insert[2]["notifySubscribers"] == "false"
    assert read(film)["uploads"]["UC1"]["videoId"] == "vid1"
    assert not channels["two"].calls


def test_second_upload_is_refused_offline(channels, film, run):
    run("upload", film)
    before = len(channels["one"].calls)
    code, out = run("upload", film)
    assert (code, out["error"]["code"]) == (7, "already_uploaded")
    assert len(channels["one"].calls) == before


def test_old_youtube_id_counts_as_uploaded(channels, film, run):
    edit(film, youtubeId="abc")
    assert run("upload", film)[1]["error"]["code"] == "already_uploaded"


def test_lost_record_is_caught_by_title_then_linked(channels, film, run):
    channels["one"].add_video("abc", "नेपालका घर")
    code, out = run("upload", film)
    assert (code, out["results"][0]["error"]["code"]) == (7, "possible_duplicate")
    assert channels["one"].count("POST", "videos") == 0
    assert run("link", film, "abc")[0] == 0
    assert read(film)["uploads"]["UC1"]["videoId"] == "abc"


def test_upload_carries_on_after_a_lost_connection(channels, film, run):
    channels["one"].break_upload = 2
    assert run("upload", film)[0] == 0
    assert len(channels["one"].videos) == 1


def test_several_channels(channels, film, run):
    edit(film, context=["one", "two"])
    code, out = run("upload", film)
    assert code == 0
    assert [r["context"] for r in out["results"]] == ["one", "two"]
    assert set(read(film)["uploads"]) == {"UC1", "UC2"}


def test_one_failing_channel_does_not_stop_the_other(channels, film, run):
    channels["one"].fail["POST videos"] = (400, "uploadLimitExceeded")
    code, out = run("upload", film, "-c", "one", "-c", "two")
    assert code == 5
    assert [r["ok"] for r in out["results"]] == [False, True]


def test_video_file_can_not_go_to_another_channel(channels, film, run):
    edit(film, context="one")
    code, out = run("upload", film, "--context", "two")
    assert (code, out["error"]["code"]) == (2, "usage")
    assert not channels["two"].calls


def test_sign_in_for_another_channel_changes_nothing(channels, film, run):
    channels["one"].channel["id"] = "UC9"
    code, out = run("upload", film)
    assert (code, out["results"][0]["error"]["code"]) == (3, "wrong_channel")
    assert channels["one"].count("POST", "videos") == 0


def test_incomplete_upload_is_finished_by_sync(channels, film, run):
    one = channels["one"]
    one.fail["POST captions"] = (403, "forbidden")
    code, out = run("upload", film)
    error = out["results"][0]["error"]
    assert (code, error["code"], error["videoId"]) == (8, "incomplete", "vid1")
    assert error["steps"]["thumbnail"] == "done"
    one.fail.clear()
    code, out = run("sync", film)
    assert code == 0
    assert out["results"][0]["steps"]["captions"] == "done"
    assert out["results"][0]["steps"]["thumbnail"] == "nothing to do"
    assert len(one.videos) == 1 and len(one.captions) == 2


def test_sync_sends_only_changes_and_keeps_studio_edits(channels, film, run):
    run("upload", film)
    one = channels["one"]
    one.videos["vid1"]["localizations"]["hi"] = {"title": "घर", "description": ""}
    (film.parent / "en.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
    edit(film, title="नयाँ")
    code, out = run("sync", film)
    steps = out["results"][0]["steps"]
    assert steps == {"metadata": "done", "captions": "done", "playlists": "nothing to do",
                     "thumbnail": "nothing to do"}
    assert one.videos["vid1"]["snippet"]["title"] == "नयाँ"
    assert one.videos["vid1"]["snippet"]["tags"] == ["Nepal"]
    assert set(one.videos["vid1"]["localizations"]) == {"en", "hi"}
    assert one.count("PUT", "captions") == 1 and len(one.captions) == 2


def test_publish_needs_a_yes_and_keeps_settings(channels, film, run):
    run("upload", film)
    code, out = run("publish", film)
    assert (code, out["error"]["code"]) == (6, "confirmation_needed")
    status = channels["one"].videos["vid1"]["status"]
    assert status["privacyStatus"] == "private"
    status["license"] = "creativeCommon"
    assert run("publish", film, "--yes")[0] == 0
    status = channels["one"].videos["vid1"]["status"]
    assert status["privacyStatus"] == "public"
    assert status["embeddable"] is True and status["publicStatsViewable"] is True
    assert status["license"] == "creativeCommon"


def test_schedule_and_cancel(channels, film, run):
    run("upload", film)
    assert run("schedule", film, "--yes")[1]["error"]["code"] == "usage"
    assert run("schedule", film, "--at", "2020-01-01T00:00:00Z", "--yes")[0] == 2
    assert run("schedule", film, "--at", "2099-01-16T19:00:00", "--yes")[0] == 4
    code, out = run("schedule", film, "--at", "2099-01-16T19:00:00+05:45", "--yes")
    assert (code, out["results"][0]["publishAt"]) == (0, "2099-01-16T13:15:00Z")
    assert run("unpublish", film, "--yes")[0] == 0
    assert "publishAt" not in channels["one"].videos["vid1"]["status"]


def test_dry_runs_never_contact_youtube(channels, film, run):
    assert run("upload", film, "--dry-run")[1]["results"][0]["then"] == ["captions", "playlists", "thumbnail"]
    edit(film, uploads={"UC1": {"videoId": "x"}})
    for command in ("sync", "publish", "unpublish"):
        assert run(command, film, "--dry-run")[0] == 0
    assert run("schedule", film, "--dry-run", "--at", "2099-01-01T00:00:00Z")[0] == 0
    assert not channels["one"].calls


def test_every_problem_is_reported_at_once(channels, film, run):
    edit(film, madeForKids=None, title="<" + "x" * 100, captions={"ne": "gone.srt"}, langauge="ne")
    code, out = run("validate", film)
    assert code == 4
    assert len(out["error"]["problems"]) == 4
    edit(film, madeForKids="yes")
    assert '"madeForKids" must be true or false' in run("validate", film)[1]["error"]["message"]


def test_context_defaults_fill_gaps_only(channels, film, run):
    assert run("context", "set", "one", "category=27", "madeForKids=false", 'tags=["a"]')[0] == 0
    edit(film, tags=None)
    run("upload", film)
    video = channels["one"].videos["vid1"]
    assert video["snippet"]["categoryId"] == "27" and video["snippet"]["tags"] == ["a"]
    assert video["status"]["selfDeclaredMadeForKids"] is True
    assert run("context", "set", "one", "title=x")[0] == 2


def test_expired_sign_in_explains_itself(channels, film, run, monkeypatch):
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials

    def refuse(self, request):
        raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(Credentials, "valid", False)
    monkeypatch.setattr(Credentials, "refresh", refuse)
    code, out = run("context", "check")
    error = out["results"][0]["error"]
    assert (code, error["code"]) == (3, "sign_in_needed")
    assert "tubectx login one" in error["hint"]


def test_linking_channels(channels, run, monkeypatch, tmp_path):
    secret = tmp_path / "client.json"
    secret.write_text('{"web": {}}')
    assert run("client", "add", secret)[0] == 2
    secret.write_text('{"installed": {}}')
    assert run("client", "add", secret)[0] == 0

    class Creds:
        token = "two"

        def to_json(self):
            return '{"token": "two", "refresh_token": "hidden"}'

    monkeypatch.setattr(auth, "browser_sign_in", lambda *a: Creds())
    before = Config().token_file("one").read_text()
    code, out = run("login", "one")
    assert (code, out["error"]["code"]) == (3, "wrong_channel")
    assert Config().token_file("one").read_text() == before
    code, out = run("context", "add", "three")
    assert code == 0 and out["channel"] == "Channel Two" and "hidden" not in json.dumps(out)
    assert Config().data["current"] == "one"
    assert run("context", "use", "three")[1]["current"] is True
    assert run("context", "remove", "three")[0] == 6
    assert run("context", "remove", "three", "--yes")[0] == 0
    assert not Config().token_file("three").exists()
    assert run("context", "add", "../x")[0] == 2


def test_reading(channels, film, run):
    run("upload", film)
    shown = run("show", film)[1]["results"][0]
    assert (shown["privacy"], shown["captions"], shown["localizations"]) == ("private", ["en", "ne"], ["en"])
    assert shown["definition"] == "hd"
    assert run("show", "vid1")[0] == 0
    assert run("show", "nope")[0] == 7
    assert run("videos")[1]["results"][0]["videos"][0]["videoId"] == "vid1"
    assert "confirmation_needed" in run("guide")[1]["guide"]


def test_plain_text_output(channels, film, capsys):
    assert cli.run(["context", "list"]) == 0
    assert "channel: Channel One" in capsys.readouterr().out
    assert cli.run(["publish", str(film)]) == 7
    assert "STOPPED:" in capsys.readouterr().err


def test_init_makes_a_file_that_still_needs_the_owner(channels, run, tmp_path):
    path = tmp_path / "new.json"
    assert run("init", path)[0] == 0
    assert read(path)["context"] == "one"
    assert run("validate", path)[0] == 4
    assert run("init", path)[0] == 2


def test_time_zones():
    assert parse_time("2027-01-16T19:00:00+05:45") == parse_time("2027-01-16T13:15:00Z")


def test_links_and_ids():
    for text in ("-bcdefghij_", "https://youtu.be/-bcdefghij_?si=x", "https://www.youtube.com/watch?v=-bcdefghij_",
                 "https://youtube.com/shorts/-bcdefghij_", "https://studio.youtube.com/video/-bcdefghij_/edit"):
        assert video_id_from(text) == "-bcdefghij_"


def test_windows_home_is_not_in_appdata(monkeypatch):
    monkeypatch.delenv("TUBECTX_HOME", raising=False)
    monkeypatch.setenv("APPDATA", "somewhere")
    monkeypatch.setattr(config.sys, "platform", "win32")
    assert config.home() == Path.home() / ".tubectx"


def test_json_flag_works_in_both_places(channels, capsys):
    for args in (["--json", "context", "list"], ["context", "list", "--json"]):
        assert cli.run(args) == 0
        assert json.loads(capsys.readouterr().out)["ok"] is True


def test_sign_in_says_when_the_api_is_off(channels, run, monkeypatch):
    write_json(Config().client_file("default"), {"installed": {}})
    monkeypatch.setattr(auth, "browser_sign_in", lambda *a: type("Creds", (), {"token": "one"}))
    channels["one"].fail["GET channels"] = (403, "accessNotConfigured")
    code, out = run("context", "add", "new")
    assert code == 1 and "YouTube Data API v3" in out["error"]["hint"]
    assert "new" not in Config().contexts


def test_sign_in_lost_during_an_upload_is_still_finished_later(channels, film, run, monkeypatch):
    from google.auth.exceptions import RefreshError

    from tubectx import youtube

    def lost(*a):
        raise RefreshError("invalid_grant")

    monkeypatch.setattr(youtube, "put_captions", lost)
    code, out = run("upload", film)
    error = out["results"][0]["error"]
    assert (code, error["code"], error["videoId"]) == (3, "sign_in_needed", "vid1")
    assert "tubectx login one" in error["hint"] and "tubectx sync" in error["hint"]
