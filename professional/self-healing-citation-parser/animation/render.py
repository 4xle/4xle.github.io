#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright", "imageio-ffmpeg", "tqdm"]
# ///
"""Render the self-healing-citation-parser animations to mp4, webm and a poster PNG.

Each animation page exposes ``window.__duration`` and a deterministic
``window.__seek(t)``. This script loads the page with ``?render=1`` (controls
hidden), steps the clock at a fixed frame rate, screenshots every frame into a
temporary directory outside the repository, then encodes with ffmpeg.

Usage:
    uv run render.py [--frames-dir DIR] [--only overview|internals]
"""

import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright
from tqdm import tqdm

FPS = 30
WIDTH, HEIGHT = 1280, 720
POSTER_AT = 0.92
NAMES = ("overview", "internals")

REPO = Path(__file__).resolve().parents[3]
ANIMATIONS = REPO / "assets" / "animations" / "self-healing-citation-parser"
MEDIA = REPO / "assets" / "media" / "self-healing-citation-parser"


def find_ffmpeg() -> str:
    """Prefer a working system ffmpeg; fall back to the static imageio build."""
    system = shutil.which("ffmpeg")
    if system is not None:
        probe = subprocess.run(
            [system, "-hide_banner", "-version"], capture_output=True
        )
        if probe.returncode == 0:
            return system
    return imageio_ffmpeg.get_ffmpeg_exe()


def capture(page, name: str, frames_dir: Path) -> float:
    url = (ANIMATIONS / f"{name}.html").as_uri() + "?render=1"
    page.goto(url)
    page.wait_for_function("typeof window.__seek === 'function'")
    duration = float(page.evaluate("window.__duration"))
    total = round(duration * FPS)
    for i in tqdm(range(total), desc=name, unit="frame"):
        page.evaluate("t => window.__seek(t)", i / FPS)
        page.screenshot(path=str(frames_dir / f"{i:05d}.png"))
    poster_frame = frames_dir / f"{round(total * POSTER_AT):05d}.png"
    shutil.copyfile(poster_frame, MEDIA / f"{name}.png")
    return duration


def encode(ffmpeg: str, frames_dir: Path, name: str) -> None:
    pattern = str(frames_dir / "%05d.png")
    common = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-framerate",
        str(FPS),
        "-i",
        pattern,
        "-an",
    ]
    subprocess.run(
        [
            *common,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "23",
            "-preset",
            "slow",
            "-movflags",
            "+faststart",
            str(MEDIA / f"{name}.mp4"),
        ],
        check=True,
    )
    subprocess.run(
        [
            *common,
            "-c:v",
            "libvpx-vp9",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "34",
            "-b:v",
            "0",
            "-row-mt",
            "1",
            str(MEDIA / f"{name}.webm"),
        ],
        check=True,
    )


def describe(ffmpeg: str, path: Path) -> str:
    """Report codec and duration using ffmpeg itself (ffprobe may be absent)."""
    info = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True
    )
    duration = re.search(r"Duration: (\S+),", info.stderr)
    codec = re.search(r"Video: (\w+)", info.stderr)
    return (
        f"{path.name}: {path.stat().st_size / 1024:.0f} KiB, "
        f"{duration.group(1) if duration else '?'}, {codec.group(1) if codec else '?'}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames-dir", type=Path, default=None)
    parser.add_argument("--only", choices=NAMES, default=None)
    args = parser.parse_args()

    MEDIA.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_ffmpeg()
    root = args.frames_dir or Path(tempfile.mkdtemp(prefix="citation-frames-"))
    names = (args.only,) if args.only else NAMES

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(
            viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1
        )
        for name in names:
            frames_dir = root / name
            if frames_dir.exists():
                shutil.rmtree(frames_dir)
            frames_dir.mkdir(parents=True)
            capture(page, name, frames_dir)
            encode(ffmpeg, frames_dir, name)
        browser.close()

    for name in names:
        for ext in ("mp4", "webm"):
            print(describe(ffmpeg, MEDIA / f"{name}.{ext}"))


if __name__ == "__main__":
    main()
