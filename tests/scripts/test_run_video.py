"""scripts/run_video.py: which tests and videos it takes from a run, and what it gives ffmpeg. No network, no ffmpeg."""
import base64
import importlib.util
import io
import json
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location("run_video", Path(__file__).parents[2] / "scripts" / "run_video.py")
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)

URL = "https://github.com/smart-social-contracts/realms-gos/actions/runs/7?pr=1"


def zipped(files: dict) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return data.getvalue()


def a_test(title, start, outcome, videos=(), errors=()):
    return {"title": title, "path": ["people"], "outcome": outcome, "results": [{
        "startTime": start, "errors": list(errors), "attachments": [
            {"contentType": "image/png", "path": "data/shot.png"},
            *({"contentType": "video/webm", "path": v} for v in videos)]}]}


def report(*tests) -> str:
    packed = zipped({"report.json": '{"files": []}', "a.json": json.dumps({"tests": tests})})
    return f"<script>data:application/zip;base64,{base64.b64encode(packed).decode()}</script>"


ARTIFACT = zipped({
    "playwright-report/standalone/index.html": report(
        a_test("second", "2026-02", "unexpected", ["data/b.webm", "data/c.webm"],
               [{"message": "\x1b[31mError: no button\x1b[0m\nat line 1"}]),
        a_test("first", "2026-01", "expected", ["data/a.webm"]),
        a_test("skipped", "2026-03", "skipped"), a_test("no page", "2026-04", "unexpected")),
    "playwright-report/standalone/data/a.webm": b"A", "playwright-report/standalone/data/b.webm": b"B",
    "playwright-report/standalone/data/c.webm": b"C", "other/index.html": "no report"})


def an_artifact(number, name, created, expired=False):
    return {"id": number, "name": name, "created_at": created, "expired": expired, "size_in_bytes": len(ARTIFACT)}


@pytest.fixture
def github(monkeypatch):
    """A run with an artifact, the one of its first attempt, and one expired. Returns what ran and the parts downloaded."""
    seen = SimpleNamespace(commands=[], ranges=[], fail=[], lookups_fail=[], status=302, opened=[],
                           conclusion="failure", artifacts=[
                               an_artifact(1, "ui", "2026-02"), an_artifact(3, "ui", "2026-01"),
                               an_artifact(2, "old", "2026-01", expired=True)])

    def run(command, **_):
        seen.commands.append([str(c) for c in command])
        out = ""
        if command[0] == "ffprobe":
            out = "2.0\n"
        elif command[:3] == ["gh", "auth", "token"]:
            out = "secret\n"
        elif command[0] == "gh" and "artifacts" in command[-1]:
            out = json.dumps([{"artifacts": seen.artifacts}])
        elif command[0] == "gh":
            out = json.dumps({"name": "PR", "status": "completed", "conclusion": seen.conclusion, "display_title": "A change", "head_branch": "b",
                              "created_at": "2026-12-26T10:00:00Z"})
        elif command[0] == "ffmpeg" and "concat" in command:
            work = Path(command[command.index("-safe") + 3]).parent
            seen.chapters, seen.clips = (work / "chapters").read_text(), (work / "clips").read_text()
            seen.texts = {p.name: p.read_text() for p in work.iterdir() if p.suffix in (".title", ".detail", ".label")}
        return SimpleNamespace(stdout=out)

    class Api:
        def __init__(self, host, timeout):
            assert host == "api.github.com"

        def request(self, method, path, headers):
            assert path.endswith("/actions/artifacts/1/zip") and headers["Authorization"] == "Bearer secret"

        def getresponse(self):
            if seen.lookups_fail:
                raise seen.lookups_fail.pop()
            return SimpleNamespace(status=seen.status, reason="Gone", headers={"Location": "https://blob/zip"})

    def urlopen(asked, timeout):
        assert "Authorization" not in asked.headers
        if seen.fail:
            raise seen.fail.pop()
        first, last = map(int, asked.headers["Range"].removeprefix("bytes=").split("-"))
        seen.ranges.append((first, last))
        return io.BytesIO(ARTIFACT[first:last + 1])

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_: seen.opened.append(command))
    monkeypatch.setattr(rv.http.client, "HTTPSConnection", Api)
    monkeypatch.setattr(rv.urllib.request, "urlopen", urlopen)
    return seen


def test_every_test_with_a_video_is_in_the_order_it_ran_under_its_result(github, tmp_path, capsys):
    rv.main([URL, "--out", str(tmp_path / "new" / "v.mp4")])
    assert [line for line in github.chapters.splitlines() if line.startswith("title")] == [
        "title=Summary", "title=PASSED 1. people › first", "title=FAILED 2. people › second"]
    assert "START=2000\nEND=6000\ntitle=PASSED 1" in github.chapters
    assert [Path(line.split("'")[1]).stem for line in github.clips.splitlines()] == [
        "intro", "0-card", "0-0", "1-card", "1-0", "1-1"]
    assert " ".join(github.texts["intro.title"].split()) == (
        "PR, the whole run: failure. In this video: 1 passed, 1 failed or not finished, and 1 without a video failed")
    assert github.texts["intro.detail"].endswith("people › no page")
    assert github.texts["1-card.detail"] == "FAILED Error: no button"
    assert github.texts["1-1.label"] == "FAILED (window 2 of 2) 2. people › second"
    assert "1 passed, 1 failed" in capsys.readouterr().out
    assert github.opened == [["xdg-open", tmp_path / "new" / "v.mp4"]]


def test_a_test_that_was_cut_off_did_not_pass():
    cut, = rv.report_tests(report(a_test("cut", "2026-01", "skipped", ["data/a.webm"])))
    assert not cut["passed"] and not cut["failed"]


@pytest.mark.parametrize("conclusion, color", [("success", rv.GREEN), ("failure", rv.RED), (None, rv.RED)])
def test_the_title_has_the_color_of_the_whole_run(github, tmp_path, conclusion, color):
    github.conclusion = conclusion
    rv.main([URL, "--out", str(tmp_path / "v.mp4"), "--no-open"])
    intro = next(c for c in github.commands if c[-1].endswith("intro.mp4"))
    assert any(f"color={color}:" in part for part in intro)


def test_only_the_failed_tests_in_the_videos_folder(github, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    rv.main([URL, "--failed", "--no-open"])
    assert "first" not in github.chapters and "1. people › second" in github.chapters
    assert github.commands[-2][-1] == str(tmp_path / "Videos" / "realms-gos-run-7-failed.mp4")
    assert not github.opened


def test_a_part_that_fails_is_asked_for_again_three_times_at_most(github):
    remote = rv.RemoteZip("repos/o/r/actions/artifacts/1/zip", len(ARTIFACT))
    github.fail, github.lookups_fail = [ConnectionResetError()], [TimeoutError()]
    assert remote.read(4) == ARTIFACT[:4] and github.ranges == [(0, 3)]
    remote.seek(0, io.SEEK_END)
    assert remote.read(4) == b""
    remote.seek(-2, io.SEEK_CUR)
    github.fail = [TimeoutError()] * 3
    with pytest.raises(TimeoutError):
        remote.read(1)


@pytest.mark.parametrize("change, said", [
    ({"artifacts": []}, r"this run \(failure\) has no videos"),
    ({"artifacts": [an_artifact(1, "ui", "2026", expired=True)]}, "already deleted"),
    ({"status": 410}, "410 Gone"),
])
def test_a_run_without_videos_says_so(github, change, said):
    vars(github).update(change)
    with pytest.raises(SystemExit, match=said):
        rv.main([URL])


def test_an_address_that_is_no_run_is_refused(capsys):
    with pytest.raises(SystemExit):
        rv.main(["https://github.com/smart-social-contracts/realms-gos/pull/936"])
    assert "actions/runs/<number>" in capsys.readouterr().err
