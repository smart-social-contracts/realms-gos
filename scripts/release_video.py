#!/usr/bin/env python3
"""Make the release video: ``release_video.py DIR [DIR ...] --result RESULT --staging-pass SCRIPT --video VIDEO``.

Each DIR is the ``out`` of one sitting of the journey (src/realm_frontend/tests/release): its journey.json and its
recordings. A scene filmed twice shows its latest take, and the end card says how the earlier ones ended. RESULT is the
staging run's result.json: its name and the versions on the title card. SCRIPT is staging_pass.py of the organization's
.github repository, which derives from RESULT the three code words the viewer types before signing. They show in the
video and are never printed. Needs ffmpeg.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from textwrap import shorten
from typing import NamedTuple

LIMIT = 600
FPS = 25
WORD = 5 * FPS
SLOWED = 6
WIDTH, PAGE, BAR = 1280, 800, 80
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

    @property
    def normal(self):
        """A code word may show here: not on the title or end card, nor where the recording is sped up."""
        return bool(self.scene) and self.span.get("speed", 1) == 1


def card(seconds, background, title, rows, scene={}):
    return Clip(seconds * FPS, background, [Text(title, 44, 60, 60), *rows], scene)


def filmed(scene, span):
    small, background = scene["name"], NAVY
    if scene.get("earlier"):
        small += f" (take {len(scene['earlier']) + 1})"
    if span["speed"] > 1:
        small += f" ({span['speed']:.1f} times faster)"
    if span.get("failed"):
        small, background = f"FAILED: {small}: {scene['reason']}", RED
    texts = [Text(shorten(small, 125), 17, 20, PAGE + 12, PALE), Text(shorten(span["text"], 85), 26, 20, PAGE + 40)]
    frames = max(1, round((span["to"] - span["from"]) / span["speed"] * FPS))
    return Clip(frames, background, texts, scene, span)


def merge(sittings):
    """Each scene once, in the agreed order: its latest take, with the takes before it. ``sittings``: (folder, journey)."""
    scenes = []
    for name in dict.fromkeys(name for _, journey in sittings for name in journey["order"]):
        takes = [{**s, "folder": folder} for folder, journey in sittings for s in journey["scenes"] if s["name"] == name]
        takes.sort(key=lambda take: take.get("started") or "")
        last = takes[-1] if takes else {"name": name, "status": "not run", "reason": "no sitting filmed it", "spans": []}
        scenes.append({**last, "earlier": [take for take in takes[:-1] if take.get("started")]})
    return scenes


def ended(takes):
    """How each of ``takes`` ended, in one line that keeps every status whatever the length of the reasons."""
    told = [STATUS[t["status"]][0] + (f" ({shorten(t['reason'], 80 // len(takes))})" if t.get("reason") else "") for t in takes]
    return f"Filmed again. Before: {', '.join(told)}" if told else ""


def plan(scenes, result):
    """The clips of the video, in order, with room for a code word in each third; at most LIMIT seconds."""
    days = " and ".join(sorted({s["started"][:10] for s in scenes if s.get("started")}))
    tested = [f"{v['repo']}  {v['tag']}  ({v['commit'][:8]})" for v in result["versions"]]
    versions = [Text(text, 24, 60, 210 + 40 * i) for i, text in enumerate(tested)]
    clips = [card(10, NAVY, f"Staging run {result['run']}", [Text(f"Filmed on {days}", 24, 60, 130, PALE), *versions])]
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


def length(clips):
    return sum(clip.frames for clip in clips)


def starts(clips, third):
    """The ranges of frames, within one third of the video, where a code word can start."""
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
    """Slows down a sped-up part of each third that has no moment at normal speed for a code word."""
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
    """One clip as an mp4: a card, or a span of a recording above its caption."""
    given = ["-f", "lavfi", "-i", f"color=c={clip.background}:s={WIDTH}x{PAGE + BAR}:r={FPS}"]
    steps = []
    if clip.span:
        given = ["-ss", str(clip.span["from"]), "-to", str(clip.span["to"]), "-i", str(clip.scene["folder"] / clip.span["video"])]
        steps = [
            f"setpts=(PTS-STARTPTS)/{clip.span['speed']}", f"fps={FPS}", f"scale={WIDTH}:{PAGE}",
            f"pad={WIDTH}:{PAGE + BAR}:0:0:color={clip.background}", "tpad=stop=-1:stop_mode=clone",
        ]
        if clip.span.get("failed"):
            steps.append(f"drawbox=h={PAGE}:color={RED}:t=10")
    looks = [(t.text, f"fontsize={t.size}:fontcolor={t.colour}:x={t.x}:y={t.y}") for t in clip.texts]
    box = f"fontsize=40:fontcolor={NAVY}:box=1:boxcolor=0xfde047:boxborderw=18:x=w-tw-50:y={PAGE}-th-50"
    looks += [(text, f"{box}:enable='between(n,{first},{last})'") for text, first, last in clip.words]
    for i, (text, look) in enumerate(looks):
        words = out.with_suffix(f".{i}.txt")
        words.write_text(text)
        steps.append(f"drawtext=font=Sans:textfile={words}:expansion=none:{look}")
    encode = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p"]
    ffmpeg(*given, "-vf", ",".join(steps), "-frames:v", str(clip.frames), *encode, str(out))


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def code_words(staging_pass, result):
    """What SCRIPT derives from RESULT. An error says nothing of what the script answered."""
    asked = subprocess.run([sys.executable, str(staging_pass), "words", str(result)], capture_output=True, text=True)
    try:
        words = [(str(w["word"]), float(w["at"])) for w in json.loads(asked.stdout)]
    except (ValueError, KeyError, TypeError):
        words = []
    if len(words) != 3:
        sys.exit(f"{staging_pass} gave no three code words for {result}")
    return words


def show_words(words, clips):
    """``clips`` with each word boxed for WORD frames, above the caption and inside a failure's red frame."""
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
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dirs", type=Path, nargs="+", metavar="DIR")
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--staging-pass", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    args = parser.parse_args(argv)
    video = args.video
    video.unlink(missing_ok=True)
    scenes = merge([(folder, json.loads((folder / "journey.json").read_text())) for folder in args.dirs])
    clips = plan(scenes, json.loads(args.result.read_text()))
    clips = show_words(code_words(args.staging_pass, args.result), clips)
    with tempfile.TemporaryDirectory() as made:
        parts = [Path(made) / f"{i:03}.mp4" for i in range(len(clips))]
        for clip, part in zip(clips, parts):
            render(clip, part)
        listed = Path(made) / "parts.txt"
        listed.write_text("".join(f"file '{part}'\n" for part in parts))
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(listed), "-c", "copy", "-movflags", "+faststart", str(video))
    probe = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)]
    seconds = round(float(subprocess.run(probe, check=True, capture_output=True, text=True).stdout))
    print(f"{video}\nlength {seconds // 60} min {seconds % 60} s")
    print(f"video_sha256 {hashlib.sha256(video.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
