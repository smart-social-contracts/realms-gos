"""scripts/release_video.py: what the release video shows, how long, and where its code words go."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import release_video as rv  # noqa: E402

RESULT = {"run": "2026-12-27-staging-7", "versions": [{"repo": "org/realms", "tag": "v1.2.0-rc3", "commit": "ab" * 20}]}
WORDS = [("alpha", 0.1), ("bravo", 0.5), ("carol", 0.9)]
STUB = """import json, sys
assert sys.argv[1] == "words" and json.load(open(sys.argv[2]))["run"]
print(json.dumps([{"word": w, "at": a} for w, a in %r]))
"""


def span(start, end, speed=1, **more):
    return {"video": "recordings/01.webm", "text": "A caption", "from": start, "to": end, "speed": speed, **more}


def scene(name, status="pass", spans=(), **more):
    return {"name": name, "status": status, "spans": list(spans), "started": "2026-12-27T10:00:00Z", **more}


def seconds(clips):
    return rv.length(clips) / rv.FPS


def texts(clip):
    return [t.text for t in clip.texts]


def shown(clips):
    """Each word's first and last frame in the video, and the clips it is on."""
    at, seen = 0, {}
    for clip in clips:
        for text, first, last in clip.words:
            seen.setdefault(text, []).append((at + first, at + last, clip))
        at += clip.frames
    return [(parts[0][0], parts[-1][1], [clip for *_, clip in parts]) for _, parts in sorted(seen.items())]


def test_the_video_opens_with_the_versions_and_ends_with_each_check():
    reason = "the vote did not run"
    scenes = [
        scene("Portal", spans=[span(0, 20), span(20, 80, 12)]),
        scene("Voting", "fail", [span(0, 20), span(20, 23, failed=True)], reason=reason),
        scene("Ledger", "fail", reason="refused"),
        scene("Money", "not run", reason="not given: payer_key", started=None),
    ]
    title, read, wait, _, red, card, skipped, end = rv.plan({"scenes": scenes}, RESULT)
    assert texts(title) == ["Staging run 2026-12-27-staging-7", "Filmed on 2026-12-27", "org/realms  v1.2.0-rc3  (abababab)"]
    assert [seconds([c]) for c in (title, read, wait, red, card, end)] == [10, 20, 5, 3, 5, 20]
    assert texts(read) == ["Portal", "A caption"] and texts(wait) == ["Portal (12.0 times faster)", "A caption"]
    assert red.background == rv.RED and texts(red) == [f"FAILED: Voting: {reason}", "A caption"]
    assert card.background == rv.RED and texts(card) == ["Ledger", "FAILED", "refused"]
    assert skipped.background == rv.GREY and texts(skipped) == ["Money", "NOT RUN", "not given: payer_key"]
    assert texts(end)[:7] == ["Each check", "PASSED", "Portal", "", "FAILED", "Voting", reason]


def test_more_than_ten_minutes_is_refused():
    with pytest.raises(SystemExit, match="would last 630 s, more than the 600 s"):
        rv.plan({"scenes": [scene("Long", spans=[span(0, 600)])]}, RESULT)


def test_each_word_shows_five_seconds_in_its_third_at_normal_speed():
    spans = [part for i in range(12) for part in (span(i * 100, i * 100 + 8), span(i * 100 + 8, i * 100 + 98, 18))]
    clips = rv.show_words(WORDS, rv.plan({"scenes": [scene("Portal", spans=spans)]}, RESULT))
    third = rv.length(clips) / 3
    for i, (first, last, on) in enumerate(shown(clips)):
        assert last - first + 1 == rv.WORD
        assert i * third <= first and last < (i + 1) * third
        assert all(clip.normal for clip in on)


def test_a_word_can_run_over_two_clips():
    spans = [span(i * 3, i * 3 + 3) for i in range(30)]
    clips = rv.show_words(WORDS, rv.plan({"scenes": [scene("Portal", spans=spans)]}, RESULT))
    assert [(last - first + 1, len(on)) for first, last, on in shown(clips)][1] in [(rv.WORD, 2), (rv.WORD, 3)]


@pytest.mark.parametrize("source", [5.5, 90])
def test_a_third_that_is_all_sped_up_is_slowed_down(source):
    spans = [span(0, 9), *(span(9 + i * source, 9 + (i + 1) * source, source / 5) for i in range(20)), span(900, 909)]
    clips = rv.plan({"scenes": [scene("Portal", spans=spans)]}, RESULT)
    assert all(rv.starts(clips, third) for third in range(3))
    filmed = [clip.span for clip in clips if clip.span]
    assert [s["from"] for s in filmed[1:-1]] == [s["to"] for s in filmed[:-2]], "nothing is cut out"
    assert len(shown(rv.show_words(WORDS, clips))) == 3


def test_a_video_without_room_for_a_word_is_refused():
    clips = rv.plan({"scenes": [scene("Portal", spans=[span(0, 3)])]}, RESULT)
    with pytest.raises(SystemExit, match="no moment for a code word in third 1"):
        rv.show_words(WORDS, clips)


@pytest.mark.parametrize("answer", ["print('alpha bravo')", "print('[{\"word\": \"alpha\"}]')", "raise SystemExit('alpha')"])
def test_an_error_says_no_word(tmp_path, answer):
    (tmp_path / "stub.py").write_text(answer)
    with pytest.raises(SystemExit, match="gave no three code words") as refused:
        rv.code_words(tmp_path / "stub.py", tmp_path / "result.json")
    assert "alpha" not in str(refused.value)


def run_main(tmp_path, scenes):
    (tmp_path / "journey.json").write_text(json.dumps({"scenes": scenes}))
    (tmp_path / "result.json").write_text(json.dumps(RESULT))
    (tmp_path / "stub.py").write_text(STUB % WORDS)
    rv.main([str(tmp_path), "--result", str(tmp_path / "result.json"), "--staging-pass", str(tmp_path / "stub.py")])


SCENES = [
    scene("Portal", spans=[span(0, 3), span(3, 9, 2)]),
    scene("Voting", "fail", [span(0, 8, failed=True)], reason="No"),
    *[scene("Money", "not run", reason="not given: payer_key")] * 7,
]


def test_the_words_reach_ffmpeg_in_files_only(tmp_path, monkeypatch, capsys):
    calls, boxed, real = [], [], subprocess.run

    def run(args, **options):
        if args[0] == sys.executable:
            return real(args, **options)
        calls.append(args)
        if args[0] == "ffprobe":
            return subprocess.CompletedProcess(args, 0, "61.6\n")
        filters = args[args.index("-vf") + 1] if "-vf" in args else ""
        boxed.extend(Path(f.split("textfile=")[1].split(":")[0]).read_text() for f in filters.split(",") if ":box=1" in f)
        Path(args[-1]).write_bytes(b"video")

    monkeypatch.setattr(subprocess, "run", run)
    run_main(tmp_path, SCENES)
    assert set(boxed) == {f"Code word {i} of 3: {word}" for i, (word, _) in enumerate(WORDS, 1)}
    assert any("drawbox" in " ".join(args) for args in calls)
    out = capsys.readouterr().out
    assert "length 1 min 2 s" in out and "video_sha256 " in out
    assert not any(word in out + str(calls) for word, _ in WORDS)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_ffmpeg_makes_the_video(tmp_path, capsys):
    (tmp_path / "recordings").mkdir()
    source = ["-f", "lavfi", "-i", "testsrc=s=1280x800:r=25:d=9", "-c:v", "libvpx", "-deadline", "realtime"]
    subprocess.run(["ffmpeg", "-v", "error", *source, str(tmp_path / "recordings/01.webm")], check=True)
    run_main(tmp_path, SCENES)
    assert "length 1 min 19 s" in capsys.readouterr().out
    probe = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "csv=p=0"]
    assert subprocess.check_output([*probe, str(tmp_path / "release.mp4")], text=True).split() == ["video,1280,880"]
