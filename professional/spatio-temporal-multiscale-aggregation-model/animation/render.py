#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright", "tqdm"]
# ///
"""Render the project's HTML animations to MP4, WebM and a poster PNG.

Each animation exposes ``window.__seek(t)`` and ``window.__duration``. This
script steps through time at a fixed frame rate, screenshots every frame
into a temporary directory outside the repository, then encodes with ffmpeg.

    uv run professional/spatio-temporal-multiscale-aggregation-model/animation/render.py            # both
    uv run professional/spatio-temporal-multiscale-aggregation-model/animation/render.py overview   # one
    uv run .../render.py overview --stills 2,6,12                             # preview PNGs only
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import Browser, Playwright, sync_playwright
from tqdm import tqdm

SLUG = "spatio-temporal-multiscale-aggregation-model"
FPS = 30
WIDTH, HEIGHT = 1280, 720
POSTER_AT = 0.4
REPO = Path(__file__).resolve().parents[3]
ANIMATIONS = REPO / "assets" / "animations" / SLUG
MEDIA = REPO / "assets" / "media" / SLUG
# Set FFMPEG to point at a specific binary (e.g. a static build) if the one on PATH is broken.
FFMPEG = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
PLAYWRIGHT_CACHE = Path.home() / "Library" / "Caches" / "ms-playwright"


def launch(pw: Playwright) -> Browser:
    """Use Playwright's own Chromium if present, else the newest cached one. Never downloads."""
    bundled = Path(pw.chromium.executable_path)
    if bundled.exists():
        return pw.chromium.launch()
    candidates = sorted(
        PLAYWRIGHT_CACHE.glob("chromium-*/chrome-mac*/*.app/Contents/MacOS/*")
    )
    candidates += sorted(PLAYWRIGHT_CACHE.glob("chromium-*/chrome-linux*/chrome"))
    if not candidates:
        raise SystemExit(
            "No cached Chromium found; install one with `uv run --with playwright playwright install chromium`."
        )
    return pw.chromium.launch(executable_path=str(candidates[-1]))


def capture(
    browser: Browser, name: str, out_dir: Path, times: list[float]
) -> list[Path]:
    page = browser.new_page(
        viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1
    )
    page.goto((ANIMATIONS / f"{name}.html").as_uri() + "?render=1")
    page.wait_for_function("typeof window.__seek === 'function'")
    frames = []
    for i, t in enumerate(tqdm(times, desc=name, unit="frame")):
        page.evaluate("t => window.__seek(t)", t)
        path = out_dir / f"{i:05d}.png"
        page.screenshot(path=str(path))
        frames.append(path)
    page.close()
    return frames


def timing_of(browser: Browser, name: str) -> tuple[float, float]:
    """Duration, and the poster time: ``window.__poster`` if set, else 40% in."""
    page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
    page.goto((ANIMATIONS / f"{name}.html").as_uri() + "?render=1")
    seconds = float(page.evaluate("window.__duration"))
    poster = float(page.evaluate(f"window.__poster ?? {seconds * POSTER_AT}"))
    page.close()
    return seconds, poster


def encode(frames_dir: Path, name: str) -> None:
    pattern = str(frames_dir / "%05d.png")
    common = [
        FFMPEG,
        "-y",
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
            "37",  # ~34 left the 37 s internals clip just over the 1.2 MB budget
            "-b:v",
            "0",
            "-row-mt",
            "1",
            str(MEDIA / f"{name}.webm"),
        ],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*", default=["overview", "internals"])
    parser.add_argument(
        "--stills", help="comma-separated seconds; write preview PNGs only"
    )
    args = parser.parse_args()
    MEDIA.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = launch(pw)
        for name in args.names:
            with tempfile.TemporaryDirectory(prefix=f"{SLUG}-{name}-") as tmp:
                tmp_dir = Path(tmp)
                if args.stills:
                    times = [float(s) for s in args.stills.split(",")]
                    for t, frame in zip(
                        times, capture(browser, name, tmp_dir, times), strict=True
                    ):
                        dest = (
                            Path(tempfile.gettempdir()) / f"{SLUG}-{name}-{t:05.1f}.png"
                        )
                        shutil.copy(frame, dest)
                        print(dest)
                    continue
                seconds, poster = timing_of(browser, name)
                n = math.ceil(seconds * FPS)
                frames = capture(browser, name, tmp_dir, [i / FPS for i in range(n)])
                shutil.copy(frames[min(n - 1, round(poster * FPS))], MEDIA / f"{name}.png")
                encode(tmp_dir, name)
                print(f"{name}: {n} frames -> {MEDIA}")
        browser.close()


if __name__ == "__main__":
    main()
