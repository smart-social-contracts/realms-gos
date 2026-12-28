#!/usr/bin/env python3
"""Make the release video from the sittings of a filmed journey (docs/development/testing.md)."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

LIMIT = 600
FPS = 25
WORD = 5 * FPS
SLOWED = 6
DRIFT = 1
WIDTH, TOP, PAGE, BAR = 1280, 44, 800, 80
LOW = TOP + PAGE
HEIGHT = LOW + BAR
NAVY, RED, GREY, WHITE, PALE = "0x0f172a", "0xb91c1c", "0x475569", "white", "0xcbd5e1"
STATUS = {"pass": ("PASSED", "0x4ade80"), "fail": ("FAILED", "0xf87171"), "not run": ("NOT RUN", PALE)}


class Text(NamedTuple):
    text: str
    size: int
    x: int
    y: int
    colour: str = WHITE


class Clip(NamedTuple):
    frames: int
    background: str
    texts: list
    scene: dict = {}
    span: dict = {}
    words: list = []
    urls: list = []

    @property
    def normal(self):
        return bool(self.scene) and self.span.get("speed", 1) == 1


def shorten(text, width):
    text = " ".join(text.split())
    return text if len(text) <= width else text[:width - 1].rstrip() + "…"


def clock(seconds):
    return f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"


def card(seconds, background, title, rows, scene={}):
    return Clip(seconds * FPS, background, [Text(title, 44, 60, 60), *rows], scene)


def addresses(scene, span):
    """What the browser's address bar says in a span, as (address, first frame, last frame)."""
    turns = [turn for turn in scene.get("urls", {}).get(span["video"], []) if turn["at"] < span["to"]]
    starts = [max(0, round((turn["at"] - span["from"]) / span["speed"] * FPS)) for turn in turns]
    ends = [*starts[1:], LIMIT * FPS]
    return [(shorten(turn["url"], 120), first, end - 1) for turn, first, end in zip(turns, starts, ends) if first < end]


def filmed(scene, span):
    small, background = scene["name"], NAVY
    if scene.get("earlier"):
        small += f" (take {len(scene['earlier']) + 1})"
    if span.get("skipped"):
        small += f" (starts {clock(round(span['skipped']))} into the visit)"
    if span["speed"] > 1:
        small += f" (a wait of {clock(round(span['to'] - span['from']))}, {span['speed']:.1f} times faster)"
    if span.get("failed"):
        small, background = f"FAILED: {small}: {scene['reason']}", RED
    texts = [Text(shorten(small, 125), 17, 20, LOW + 12, PALE), Text(shorten(span["text"], 85), 26, 20, LOW + 40)]
    frames = max(1, round((span["to"] - span["from"]) / span["speed"] * FPS))
    return Clip(frames, background, texts, scene, span, urls=addresses(scene, span))


def merge(sittings):
    scenes = []
    for name in dict.fromkeys(name for _, journey in sittings for name in journey["order"]):
        takes = [{**s, "folder": folder} for folder, journey in sittings for s in journey["scenes"] if s["name"] == name]
        takes.sort(key=lambda take: take.get("started") or "")
        last = takes[-1] if takes else {"name": name, "status": "not run", "reason": "no sitting filmed it", "spans": []}
        scenes.append({**last, "earlier": [take for take in takes[:-1] if take.get("started")]})
    return scenes


def ended(takes):
    told = [STATUS[t["status"]][0] + (f" ({shorten(t['reason'], 80 // len(takes))})" if t.get("reason") else "") for t in takes]
    return f"Filmed again. Before: {', '.join(told)}" if told else ""


def plan(scenes, result, place="staging", seen=None):
    days = " and ".join(sorted({s["started"][:10] for s in scenes if s.get("started")}))
    tested = [
        f"{v['repo']} {v['tag']} ({v['commit'][:8]})" + ("" if seen is None or v["repo"] in seen else ": not seen in this video")
        for v in result["versions"]
    ]
    line = min(40, 640 // len(tested))
    versions = [Text(shorten(text, 85), min(24, line * 2 // 3), 60, 210 + line * i) for i, text in enumerate(tested)]
    title = f"Staging run {result['run']}" if place == "staging" else "A trial on a local platform, not on staging"
    clips = [card(10, NAVY, title, [Text(f"Filmed on {days}", 24, 60, 130, PALE), *versions])]
    rows = []
    for i, scene in enumerate(scenes):
        word, colour = STATUS[scene["status"]]
        reason = shorten(scene.get("reason") or "", 95)
        clips += [filmed(scene, span) for span in scene["spans"]]
        if scene["status"] != "pass" and not any(s.get("failed") for s in scene["spans"]):
            background = RED if scene["status"] == "fail" else GREY
            told = [Text(word, 32, 60, 140), Text(reason, 22, 60, 210)]
            clips.append(card(5, background, scene["name"], told, scene))
        y = 135 + 80 * i
        rows += [Text(word, 24, 60, y, colour), Text(scene["name"], 24, 230, y)]
        told = [(reason, PALE), (ended(scene.get("earlier", [])), STATUS["fail"][1])]
        rows += [Text(text, 16, 230, y + 30 + 20 * n, tint) for n, (text, tint) in enumerate(t for t in told if t[0])]
    clips = make_room([*clips, card(20, NAVY, "Each check", rows)])
    seconds = length(clips) / FPS
    if seconds > LIMIT:
        sys.exit(f"the video would last {seconds:.0f} s, more than the {LIMIT} s allowed")
    return clips


def bare(version):
    return version.removeprefix("v")


def one_place(sittings):
    places = {journey.get("place") for _, journey in sittings}
    if len(places) != 1 or not places <= {"staging", "local"}:
        sys.exit("these sittings were not all filmed in one place: staging, or a local platform")
    return places.pop()


def versions_seen(sittings, result):
    """The repositories whose version a scene checked; refuses any other version, and passed scenes that checked none."""
    said, repos = {}, set()
    for folder, journey in sittings:
        seen = journey.get("seen") or {}
        if not seen and any(scene["status"] == "pass" for scene in journey["scenes"]):
            sys.exit(f"{folder} has scenes that passed, but none checked a version: film it with the scene Versions")
        for what, version in seen.items():
            repo = "/realms-gos" if what == "the realms" else ""
            known = [
                v["repo"] for v in result["versions"]
                if v["repo"].endswith(repo) and (bare(version) == bare(v["tag"]) or len(version) > 6 and v["commit"].startswith(version))
            ]
            if not known:
                sys.exit(f"{folder} filmed {version} on {what}, which the result does not name")
            if said.setdefault(what, version) != version:
                sys.exit(f"{folder} filmed {version} on {what}, an earlier sitting {said[what]}")
            repos.update(known if len(known) == 1 else [])
    return repos


def duration(video):
    probe = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)]
    try:
        return float(subprocess.run(probe, capture_output=True, text=True).stdout)
    except ValueError:
        return 0.0


def within_recordings(scene):
    """The scene with its times moved from the clock to its recordings, which grow a little while a page moves."""
    lasted = {video: duration(scene["folder"] / video) for video in scene.get("lengths", {})}
    moves = {}
    for video, clocked in scene.get("lengths", {}).items():
        slack, more = DRIFT + clocked / 100, lasted[video] - clocked
        if more > slack or more < -slack and scene["status"] == "pass":
            sys.exit(f"{scene['folder'] / video} lasts {lasted[video]:.1f} s, but its visit {clocked:.1f} s: film it again")
        waits = [(s["from"], s["to"]) for s in scene["spans"] if s["video"] == video and s["speed"] > 1]
        busy = clocked - sum(to - since for since, to in waits)
        moves[video] = waits, more / busy if busy > 0 and more >= -slack else 0

    def moved(video, times):
        waits, gain = moves.get(video, ([], 0))

        def move(at):
            return at + gain * (at - sum(min(at, to) - since for since, to in waits if since < at))

        return {**times, **{key: move(times[key]) for key in ("from", "to", "at") if key in times}}

    spans = [moved(span["video"], span) for span in scene["spans"] if lasted[span["video"]]]
    urls = {video: [moved(video, turn) for turn in turns] for video, turns in scene.get("urls", {}).items()}
    return {**scene, "lasted": lasted, "spans": spans, "urls": urls}


def length(clips):
    return sum(clip.frames for clip in clips)


def starts(clips, third):
    low, high = length(clips) * third // 3, length(clips) * (third + 1) // 3
    stretches, at = [], 0
    for clip in clips:
        if clip.normal and stretches and stretches[-1][1] == at:
            stretches[-1][1] += clip.frames
        elif clip.normal:
            stretches.append([at, at + clip.frames])
        at += clip.frames
    ranges = [(max(low, start), min(high, end) - WORD) for start, end in stretches]
    return [(first, last) for first, last in ranges if first <= last]


def make_room(clips):
    for _ in range(len(clips)):
        full = next((third for third in range(3) if not starts(clips, third)), None)
        if full is None:
            break
        low, high = length(clips) * full // 3, length(clips) * (full + 1) // 3
        inside = {}
        for i, clip in enumerate(clips):
            at = length(clips[:i])
            if clip.span and not clip.normal:
                inside[i] = min(high, at + clip.frames) - max(low, at)
        i = max(inside, key=inside.get, default=None)
        if i is None or inside[i] <= 0:
            break
        span = clips[i].span
        until = min(span["to"], span["from"] + SLOWED)
        left = span["to"] - until
        parts = [{**span, "to": until, "speed": 1}]
        if left > 0:
            parts.append({**span, "from": until, "speed": max(1, left / 5)})
        clips = [*clips[:i], *(filmed(clips[i].scene, part) for part in parts), *clips[i + 1:]]
    return clips


def render(clip, out):
    given = ["-f", "lavfi", "-i", f"color=c={clip.background}:s={WIDTH}x{HEIGHT}:r={FPS}"]
    steps = []
    if clip.span:
        video, end = clip.span["video"], clip.scene["lasted"][clip.span["video"]]
        start = min(clip.span["from"], max(0, end - 0.2))
        given = ["-ss", str(start), "-to", str(clip.span["to"]), "-i", str(clip.scene["folder"] / video)]
        steps = [
            f"setpts=(PTS-STARTPTS)/{clip.span['speed']}", f"fps={FPS}", f"scale={WIDTH}:{PAGE}",
            f"pad={WIDTH}:{HEIGHT}:0:{TOP}:color={clip.background}", "tpad=stop=-1:stop_mode=clone",
            f"drawbox=h={TOP}:color={PALE}:t=fill", f"drawbox=x=10:y=6:w={WIDTH - 20}:h={TOP - 12}:color=white:t=fill",
        ]
        if clip.span.get("failed"):
            steps.append(f"drawbox=y={TOP}:h={PAGE}:color={RED}:t=10")
    looks = [(t.text, f"fontsize={t.size}:fontcolor={t.colour}:x={t.x}:y={t.y}") for t in clip.texts]
    box = f"fontsize=40:fontcolor={NAVY}:box=1:boxcolor=0xfde047:boxborderw=18:x=w-tw-50:y={LOW}-th-50"
    line = f"fontsize=18:fontcolor={NAVY}:x=24:y=({TOP}-lh)/2"
    timed = [(box, *word) for word in clip.words] + [(line, *url) for url in clip.urls]
    looks += [(text, f"{look}:enable='between(n,{first},{last})'") for look, text, first, last in timed]
    for i, (text, look) in enumerate(looks):
        words = out.with_suffix(f".{i}.txt")
        words.write_text(text)
        steps.append(f"drawtext=font=Sans:textfile={words}:expansion=none:{look}")
    encode = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p"]
    ffmpeg(*given, "-vf", ",".join(steps), "-frames:v", str(clip.frames), *encode, str(out))


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def code_words(staging_pass, result):
    asked = subprocess.run([sys.executable, str(staging_pass), "words", str(result)], capture_output=True, text=True)
    try:
        words = [(str(w["word"]), float(w["at"])) for w in json.loads(asked.stdout)]
    except (ValueError, KeyError, TypeError):
        words = []
    if len(words) != 3:
        sys.exit(f"{staging_pass} gave no three code words for {result}")
    return words


def show_words(words, clips):
    for third, (word, at) in enumerate(words):
        wanted = round(at * length(clips))
        near = [min(max(wanted, first), last) for first, last in starts(clips, third)]
        if not near:
            sys.exit(f"the video has no moment for a code word in third {third + 1}")
        start, before = min(near, key=lambda frame: abs(frame - wanted)), 0
        for i, clip in enumerate(clips):
            first, last = max(0, start - before), min(clip.frames, start + WORD - before) - 1
            if first <= last:
                shown = (f"Code word {third + 1} of 3: {word}", first, last)
                clips[i] = clip._replace(words=[*clip.words, shown])
            before += clip.frames
    return clips


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dirs", type=Path, nargs="+", metavar="DIR", help="the out folder of a sitting")
    parser.add_argument("--result", type=Path, required=True, help="result.json: the run and its versions")
    parser.add_argument("--staging-pass", type=Path, required=True, help="staging_pass.py: the code words")
    parser.add_argument("--video", type=Path, required=True)
    args = parser.parse_args(argv)
    video = args.video
    video.unlink(missing_ok=True)
    sittings = [(folder, json.loads((folder / "journey.json").read_text())) for folder in args.dirs]
    result = json.loads(args.result.read_text())
    place, seen = one_place(sittings), versions_seen(sittings, result)
    scenes = [within_recordings(scene) for scene in merge(sittings)]
    if all(scene["status"] == "not run" for scene in scenes):
        sys.exit("no scene ran in these sittings")
    clips = plan(scenes, result, place, seen)
    clips = show_words(code_words(args.staging_pass, args.result), clips)
    with tempfile.TemporaryDirectory() as made:
        parts = [Path(made) / f"{i:03}.mp4" for i in range(len(clips))]
        for clip, part in zip(clips, parts):
            render(clip, part)
        listed = Path(made) / "parts.txt"
        listed.write_text("".join(f"file '{part}'\n" for part in parts))
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(listed), "-c", "copy", "-movflags", "+faststart", str(video))
    planned, made = length(clips) / FPS, duration(video)
    if abs(planned - made) > DRIFT:
        video.unlink()
        sys.exit(f"the video lasts {made:.1f} s instead of the {planned:.1f} s planned: it was not made")
    print(f"{video}\nlength {clock(round(made))}")
    print(f"video_sha256 {hashlib.sha256(video.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
