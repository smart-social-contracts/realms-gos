"""scripts/release_video.py: what the release video shows, how long, and where its code words go."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import release_video as rv  # noqa: E402

RESULT = {"run": "2026-12-27-staging-7", "versions": [{"repo": "org/realms-gos", "tag": "v1.2.0-rc3", "commit": "ab" * 20}]}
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
    title, read, wait, _, red, card, skipped, end = rv.plan(scenes, RESULT)
    assert texts(title) == ["Staging run 2026-12-27-staging-7", "Filmed on 2026-12-27", "org/realms-gos v1.2.0-rc3 (abababab)"]
    assert [seconds([c]) for c in (title, read, wait, red, card, end)] == [10, 20, 5, 3, 5, 20]
    assert texts(read) == ["Portal", "A caption"] and texts(wait) == ["Portal (a wait of 1 min 0 s, 12.0 times faster)", "A caption"]
    assert red.background == rv.RED and texts(red) == [f"FAILED: Voting: {reason}", "A caption"]
    assert card.background == rv.RED and texts(card) == ["Ledger", "FAILED", "refused"]
    assert skipped.background == rv.GREY and texts(skipped) == ["Money", "NOT RUN", "not given: payer_key"]
    assert texts(end)[:6] == ["Each check", "PASSED", "Portal", "FAILED", "Voting", reason]


def test_the_latest_take_shows_in_the_agreed_order_and_no_take_is_hidden():
    order = ["Portal", "Voting", "Money", "Upgraded"]

    def take(name, hour, status="pass", **more):
        return scene(name, status, [span(0, 3)], **more) | {"started": f"2026-12-27T{hour}:00:00Z"}

    first = [take("Voting", 10, "fail", reason="no answer " * 30), take("Money", 10)]
    second = [take("Voting", 12, "fail", reason="refused"), scene("Money", "not run", reason="not given", started=None)]
    third = [take("Voting", 14), take("Upgraded", 14)]
    sittings = [(Path(name), {"order": order, "scenes": s}) for name, s in (("c", third), ("a", first), ("b", second))]
    scenes = rv.merge(sittings)
    assert [(s["name"], s["status"], str(s.get("folder"))) for s in scenes] == [
        ("Portal", "not run", "None"), ("Voting", "pass", "c"), ("Money", "pass", "a"), ("Upgraded", "pass", "c"),
    ]
    clips = rv.plan(scenes, RESULT)
    assert "NOT RUN" in texts(clips[1]) and "no sitting filmed it" in texts(clips[1])
    assert "Voting (take 3)" in texts(clips[2])
    said = next(text for text in texts(clips[-1]) if text.startswith("Filmed again"))
    assert said.startswith("Filmed again. Before: FAILED (no answer") and said.endswith("FAILED (refused)")
    assert len(said) < 120
    assert sum(text.startswith("Filmed again") for text in texts(clips[-1])) == 1


def test_more_than_ten_minutes_is_refused():
    with pytest.raises(SystemExit, match="would last 630 s, more than the 600 s"):
        rv.plan([scene("Long", spans=[span(0, 600)])], RESULT)


def test_each_word_shows_five_seconds_in_its_third_at_normal_speed():
    spans = [part for i in range(12) for part in (span(i * 100, i * 100 + 8), span(i * 100 + 8, i * 100 + 98, 18))]
    clips = rv.show_words(WORDS, rv.plan([scene("Portal", spans=spans)], RESULT))
    third = rv.length(clips) / 3
    for i, (first, last, on) in enumerate(shown(clips)):
        assert last - first + 1 == rv.WORD
        assert i * third <= first and last < (i + 1) * third
        assert all(clip.normal for clip in on)


def test_a_word_can_run_over_two_clips():
    spans = [span(i * 3, i * 3 + 3) for i in range(30)]
    clips = rv.show_words(WORDS, rv.plan([scene("Portal", spans=spans)], RESULT))
    assert [(last - first + 1, len(on)) for first, last, on in shown(clips)][1] in [(rv.WORD, 2), (rv.WORD, 3)]


@pytest.mark.parametrize("source", [5.5, 90])
def test_a_third_that_is_all_sped_up_is_slowed_down(source):
    spans = [span(0, 9), *(span(9 + i * source, 9 + (i + 1) * source, source / 5) for i in range(20)), span(900, 909)]
    clips = rv.plan([scene("Portal", spans=spans)], RESULT)
    assert all(rv.starts(clips, third) for third in range(3))
    filmed = [clip.span for clip in clips if clip.span]
    assert [s["from"] for s in filmed[1:-1]] == [s["to"] for s in filmed[:-2]], "nothing is cut out"
    assert len(shown(rv.show_words(WORDS, clips))) == 3


def test_a_video_without_room_for_a_word_is_refused():
    clips = rv.plan([scene("Portal", spans=[span(0, 3)])], RESULT)
    with pytest.raises(SystemExit, match="no moment for a code word in third 1"):
        rv.show_words(WORDS, clips)


@pytest.mark.parametrize("answer", ["print('alpha bravo')", "print('[{\"word\": \"alpha\"}]')", "raise SystemExit('alpha')"])
def test_an_error_says_no_word(tmp_path, answer):
    (tmp_path / "stub.py").write_text(answer)
    with pytest.raises(SystemExit, match="gave no three code words") as refused:
        rv.code_words(tmp_path / "stub.py", tmp_path / "result.json")
    assert "alpha" not in str(refused.value)


FILES = {"result": "result.json", "staging-pass": "stub.py", "video": "release.mp4"}
MISSING = [f"Scene {i}" for i in range(7)]


def run_main(tmp_path, scenes):
    journey = {"place": "staging", "seen": {"the realms": "v1.2.0-rc3"}, "order": ["Portal", "Voting", *MISSING]}
    (tmp_path / "journey.json").write_text(json.dumps({**journey, "scenes": scenes}))
    (tmp_path / "result.json").write_text(json.dumps(RESULT))
    (tmp_path / "stub.py").write_text(STUB % WORDS)
    named = [f"--{name}={tmp_path / file}" for name, file in FILES.items()]
    rv.main([str(tmp_path), *named])


LASTED = {"recordings/01.webm": 9}
SCENES = [
    scene("Portal", spans=[span(0, 3), span(3, 9, 2)], lengths=LASTED),
    scene("Voting", "fail", [span(0, 8, failed=True)], reason="No", lengths=LASTED),
]


def sitting(name, status="pass", place="staging", **seen):
    seen = {what.replace("_", " "): version for what, version in seen.items()}
    return Path(name), {"place": place, "seen": seen, "scenes": [scene("Portal", status)]}


def test_only_versions_that_a_scene_checked_and_the_result_names_are_vouched_for():
    other = {"repo": "org/registry", "tag": "v0.2.0-rc1", "commit": "cd" * 20}
    result = {**RESULT, "versions": [*RESULT["versions"], other]}
    seen = rv.versions_seen([sitting("a", the_realms="1.2.0-rc3", portal="abababab"), sitting("b", "fail")], result)
    assert seen == {"org/realms-gos"}
    title = rv.plan([scene("Portal")], result, "staging", seen)[0]
    assert texts(title)[2:] == [
        "org/realms-gos v1.2.0-rc3 (abababab)", "org/registry v0.2.0-rc1 (cdcdcdcd): not seen in this video",
    ]
    twins = {**RESULT, "versions": [*RESULT["versions"], {**other, "tag": "v1.2.0-rc3"}]}
    assert rv.versions_seen([sitting("a", portal="1.2.0-rc3")], twins) == set()
    for given in ({"the_realms": "1.2.0-rc2"}, {"the_realms": "0.2.0-rc1"}, {"portal": "ababab"}, {"portal": "efefefef"}):
        with pytest.raises(SystemExit, match="which the result does not name"):
            rv.versions_seen([sitting("a", **given)], result)
    with pytest.raises(SystemExit, match="b filmed abababab on portal, an earlier sitting 1.2.0-rc3"):
        rv.versions_seen([sitting("a", portal="1.2.0-rc3"), sitting("b", portal="abababab")], result)
    with pytest.raises(SystemExit, match="b has scenes that passed, but none checked a version"):
        rv.versions_seen([sitting("a", portal="1.2.0-rc3"), sitting("b")], result)


def test_a_local_trial_says_so_and_never_mixes_with_staging():
    assert rv.one_place([sitting("a"), sitting("b")]) == "staging"
    assert texts(rv.plan([scene("Portal")], RESULT, "local")[0])[0] == "A trial on a local platform, not on staging"
    for places in (("staging", "local"), (None, None), ("production",)):
        with pytest.raises(SystemExit, match="not all filmed in one place"):
            rv.one_place([sitting("a", place=place) for place in places])


def test_a_caption_says_what_was_left_out_before_it():
    clip = rv.plan([scene("Portal", spans=[span(12, 15, skipped=12.2)])], RESULT)[1]
    assert texts(clip)[0] == "Portal (starts 12 s into the visit)"


def test_a_recording_that_lost_time_is_refused(monkeypatch):
    monkeypatch.setattr(rv, "duration", lambda video: {"01": 9.0, "02": 0.0}[video.stem])

    def kept(status, clocked, video="recordings/01.webm"):
        filmed = scene("Portal", status, [span(0, 3) | {"video": video}], lengths={video: clocked}, folder=Path("a"))
        return len(rv.within_recordings(filmed)["spans"])

    assert kept("pass", 9.5) == kept("fail", 20) == 1
    assert kept("fail", 3, "recordings/02.webm") == 0
    for status, clocked in (("pass", 20), ("pass", 5), ("fail", 5)):
        with pytest.raises(SystemExit, match="lasts 9.0 s, but its visit .* film it again"):
            kept(status, clocked)


def test_sittings_without_a_scene_make_no_video(tmp_path):
    with pytest.raises(SystemExit, match="no scene ran"):
        run_main(tmp_path, [scene("Portal", "not run", reason="not given: network_url", started=None)])


def test_a_video_shorter_than_planned_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(rv, "duration", lambda video: 9.0)
    monkeypatch.setattr(rv, "ffmpeg", lambda *args: Path(args[-1]).write_bytes(b"video"))
    with pytest.raises(SystemExit, match="lasts 9.0 s instead of the 79.0 s planned"):
        run_main(tmp_path, SCENES)
    assert not (tmp_path / "release.mp4").exists()


def test_the_words_reach_ffmpeg_in_files_only(tmp_path, monkeypatch, capsys):
    calls, boxed, real = [], [], subprocess.run

    def run(args, **options):
        if args[0] == sys.executable:
            return real(args, **options)
        calls.append(args)
        if args[0] == "ffprobe":
            return subprocess.CompletedProcess(args, 0, "9.0\n" if args[-1].endswith(".webm") else "78.6\n")
        filters = args[args.index("-vf") + 1] if "-vf" in args else ""
        boxed.extend(Path(f.split("textfile=")[1].split(":")[0]).read_text() for f in filters.split(",") if ":box=1" in f)
        Path(args[-1]).write_bytes(b"video")

    monkeypatch.setattr(subprocess, "run", run)
    run_main(tmp_path, SCENES)
    assert set(boxed) == {f"Code word {i} of 3: {word}" for i, (word, _) in enumerate(WORDS, 1)}
    assert any("drawbox" in " ".join(args) for args in calls)
    out = capsys.readouterr().out
    assert "length 1 min 19 s" in out and "video_sha256 " in out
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
