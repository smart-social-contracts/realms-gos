#!/usr/bin/env python3
"""Join the browser videos of a GitHub Actions run into one video, each test under its name and result.

    scripts/run_video.py https://github.com/smart-social-contracts/realms-gos/actions/runs/51982110695
    scripts/run_video.py <run url> --failed        # only the tests that failed

It downloads only the reports and the videos of the run's artifacts, writes ~/Videos/<repo>-run-<id>.mp4 (or --out)
with one chapter per test, and opens it. A page that stands still shows for STILL seconds at most. It needs ffmpeg and
a logged-in `gh`.
"""
import argparse
import base64
import http.client
import io
import json
import re
import subprocess
import sys
import tempfile
import textwrap
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

WIDTH, HEIGHT, BAR, FPS, STILL = 1280, 900, 60, 25, 1.5
GREEN, RED = "0x1a7f37", "0xb42318"
ENCODE = ["-r", str(FPS), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
          "-video_track_timescale", "12800", "-threads", "2"]


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


class RemoteZip(io.RawIOBase):
    """An artifact's zip, read in parts where GitHub stores it."""

    def __init__(self, path: str, size: int):
        self.path, self.size, self.at, self.url = path, size, 0, ""

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, offset, whence=io.SEEK_SET):
        self.at = offset + (0, self.at, self.size)[whence]
        return self.at

    def locate(self) -> str:
        api = http.client.HTTPSConnection("api.github.com", timeout=60)
        api.request("GET", "/" + self.path, headers={"Authorization": f"Bearer {gh('auth', 'token').strip()}",
                                                     "User-Agent": "run-video"})
        reply = api.getresponse()
        if reply.status != 302:
            sys.exit(f"GitHub does not give the artifact {self.path}: {reply.status} {reply.reason}")
        return reply.headers["Location"]

    def readinto(self, buffer):
        last = min(self.at + len(buffer), self.size) - 1
        if last < self.at:
            return 0
        for attempt in range(3):
            try:
                self.url = self.url or self.locate()
                asked = urllib.request.Request(self.url, headers={"Range": f"bytes={self.at}-{last}"})
                with urllib.request.urlopen(asked, timeout=60) as reply:
                    data = reply.read()
                break
            except (OSError, http.client.HTTPException):
                self.url = ""
                if attempt == 2:
                    raise
        buffer[:len(data)] = data
        self.at += len(data)
        return len(data)


def open_artifact(artifact: dict, repo: str) -> zipfile.ZipFile:
    remote = RemoteZip(f"repos/{repo}/actions/artifacts/{artifact['id']}/zip", artifact["size_in_bytes"])
    return zipfile.ZipFile(io.BufferedReader(remote, 1 << 20))


def report_tests(html: str) -> list:
    """The tests a Playwright HTML report holds, in the order they ran."""
    data = re.search(r"data:application/zip;base64,([A-Za-z0-9+/=]+)", html)
    if not data:
        return []
    tests = []
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(data[1]))) as report:
        for name in report.namelist():
            for test in json.loads(report.read(name)).get("tests", []) if name != "report.json" else []:
                results = test["results"]
                errors = [e["message"] if isinstance(e, dict) else e for r in results for e in r.get("errors", [])]
                tests.append({
                    "title": " › ".join([*test["path"], test["title"]]),
                    "start": min((r["startTime"] for r in results), default=""),
                    "passed": test["outcome"] in ("expected", "flaky"),
                    "failed": test["outcome"] == "unexpected",
                    "error": re.sub(r"\x1b\[[0-9;]*m", "", errors[0]).strip().split("\n")[0] if errors else "",
                    "videos": [a["path"] for r in results for a in r["attachments"]
                               if a["contentType"] == "video/webm" and a.get("path")]})
    return sorted(tests, key=lambda t: t["start"])


def ffmpeg(*args) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, stdin=subprocess.DEVNULL)


def text(at: Path, content: str, size: int, x: int, y: str) -> str:
    at.write_text(content)
    return f"drawtext=textfile={at}:expansion=none:fontcolor=white:fontsize={size}:line_spacing=12:x={x}:y={y}"


def card(work: Path, name: str, color: str, title: str, detail: str) -> Path:
    out = work / f"{name}.mp4"
    lines = [text(work / f"{name}.title", textwrap.fill(title, 52), 40, 80, "h/3"),
             text(work / f"{name}.detail", textwrap.fill(detail, 84), 25, 80, "h*0.62")]
    ffmpeg("-f", "lavfi", "-i", f"color={color}:s={WIDTH}x{HEIGHT + BAR}:r={FPS}:d=2.5", "-vf", ",".join(lines),
           *ENCODE, out)
    return out


def clip(work: Path, name: str, color: str, label: str, video: Path) -> Path:
    out = work / f"{name}.mp4"
    bar = text(work / f"{name}.label", textwrap.shorten(label, 100, placeholder="…"), 22, 20, f"h-{BAR // 2}-th/2")
    ffmpeg("-i", video, "-vf",
           f"mpdecimate=hi=64*40,setpts='if(eq(N,0),0,PREV_OUTPTS+min(PTS-PREV_INPTS,{STILL}/TB))',"
           f"tpad=stop_mode=clone:stop_duration={STILL},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:flags=lanczos,"
           f"pad={WIDTH}:{HEIGHT + BAR}:(ow-iw)/2:0:{color},setsar=1,{bar}", *ENCODE, out)
    return out


def seconds(video: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                                check=True, capture_output=True, text=True).stdout)


def join(work: Path, chapters: list, out: Path) -> None:
    """Join the ``(name, [clips])`` chapters."""
    meta, start = [";FFMETADATA1"], 0
    for name, clips in chapters:
        end = start + round(1000 * sum(map(seconds, clips)))
        title = re.sub(r"([=;#\\\n])", r"\\\1", name)
        meta += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={start}", f"END={end}", f"title={title}"]
        start = end
    (work / "chapters").write_text("\n".join(meta) + "\n")
    (work / "clips").write_text("".join(f"file '{c}'\n" for _, clips in chapters for c in clips))
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg("-f", "concat", "-safe", "0", "-i", work / "clips", "-i", work / "chapters", "-map", "0:v",
           "-map_chapters", "1", "-c", "copy", "-movflags", "+faststart", out)


def collect(repo: str, run: str, work: Path, only_failed: bool) -> list:
    """The run's tests that have a video, with their videos downloaded to ``work``, and those that failed without one."""
    found, unseen = [], []
    pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/actions/runs/{run}/artifacts?per_page=100"))
    # A run that was run again keeps the artifacts of each attempt: the newest of each name.
    every = sorted((a for page in pages for a in page["artifacts"]), key=lambda a: a["created_at"])
    artifacts = list({a["name"]: a for a in every}.values())
    if artifacts and all(a["expired"] for a in artifacts):
        sys.exit("GitHub has already deleted this run's videos")
    for artifact in artifacts:
        if artifact["expired"]:
            continue
        with open_artifact(artifact, repo) as packed:
            for index in (n for n in packed.namelist() if n.endswith("index.html") and "report" in n):
                ran = report_tests(packed.read(index).decode())
                unseen += [t["title"] for t in ran if t["failed"] and not t["videos"]]
                tests = [t for t in ran if t["videos"] and not (only_failed and t["passed"])]
                if tests:
                    print(f"{artifact['name']}: {len(tests)} tests with a video", flush=True)
                for test in tests:
                    files = []
                    for path in test["videos"]:
                        files.append(work / f"{len(found)}-{len(files)}.webm")
                        files[-1].write_bytes(packed.read(index.removesuffix("index.html") + path))
                    found.append({**test, "files": files})
    return found, unseen


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", help="the run's address on GitHub")
    parser.add_argument("--failed", action="store_true", help="only the tests that failed")
    parser.add_argument("--out", type=Path, help="the video to write")
    parser.add_argument("--no-open", action="store_true", help="do not open the video")
    opts = parser.parse_args(argv)
    address = re.search(r"github\.com/([\w.-]+/([\w.-]+))/actions/runs/(\d+)", opts.url)
    if not address:
        parser.error("give the address of a run: https://github.com/<owner>/<repo>/actions/runs/<number>")
    repo, name, run = address.groups()
    out = (opts.out or Path.home() / "Videos" / f"{name}-run-{run}{'-failed' * opts.failed}.mp4").absolute()

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(3) as pool:
        work = Path(folder)
        tests, unseen = collect(repo, run, work, opts.failed)
        about = json.loads(gh("api", f"repos/{repo}/actions/runs/{run}"))
        result = about["conclusion"] or about["status"]
        if not tests:
            sys.exit(f"this run ({result}) has no videos{' of failed tests' * opts.failed}")
        failed = sum(not t["passed"] for t in tests)
        summary = f"{len(tests) - failed} passed, {failed} failed or not finished"
        if unseen:
            summary += f", and {len(unseen)} without a video failed"
        what = f"{about['display_title']} · {about['head_branch']} · {about['created_at'][:10]}"
        intro = pool.submit(card, work, "intro", GREEN if result == "success" else RED,
                            f"{about['name']}, the whole run: {result}. In this video: {summary}",
                            " · ".join([what, *unseen])[:600])
        jobs = [("Summary", [intro])]
        for i, test in enumerate(tests):
            color, mark = (GREEN, "PASSED") if test["passed"] else (RED, "FAILED" if test["failed"] else "NOT FINISHED")
            title = f"{i + 1}. {test['title']}"
            clips = [pool.submit(card, work, f"{i}-card", color, title, f"{mark} {test['error']}")]
            for j, video in enumerate(test["files"]):
                window = f" (window {j + 1} of {len(test['files'])})" if len(test["files"]) > 1 else ""
                clips.append(pool.submit(clip, work, f"{i}-{j}", color, f"{mark}{window}  {title}", video))
            jobs.append((f"{mark} {title}", clips))
        join(work, [(title, [c.result() for c in clips]) for title, clips in jobs], out)
    print(f"{summary}, {seconds(out) / 60:.1f} minutes: {out}")
    if not opts.no_open:
        subprocess.Popen(["xdg-open", out], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
