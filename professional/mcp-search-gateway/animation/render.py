#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright", "tqdm"]
# ///
"""Render this project's HTML animations to MP4, WebM and a poster PNG.

Each animation exposes ``window.__seek(t)`` and ``window.__duration``. The
script loads it with ``?render=1`` (controls hidden), steps time at 30 fps,
screenshots every frame into a temporary directory outside the repository and
encodes with ffmpeg. Set ``FRAMES_DIR`` to choose where frames go.

    uv run professional/mcp-search-gateway/animation/render.py              # both
    uv run professional/mcp-search-gateway/animation/render.py internals    # one
    uv run professional/mcp-search-gateway/animation/render.py overview --stills 3,9,15
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import Browser, Page, Playwright, sync_playwright
from tqdm import tqdm

SLUG = "mcp-search-gateway"
FPS = 30
WIDTH, HEIGHT = 1280, 720
POSTER_AT = 0.4
# Settled frames (seconds) where on-screen numbers match the quoted finals.
POSTER_TIME = {"internals": 18.0}
REPO = Path(__file__).resolve().parents[3]
ANIMATIONS = REPO / "assets" / "animations" / SLUG
MEDIA = REPO / "assets" / "media" / SLUG
FFMPEG = os.environ.get("FFMPEG") or "/opt/homebrew/bin/ffmpeg"
PLAYWRIGHT_CACHE = Path.home() / "Library" / "Caches" / "ms-playwright"


def launch(pw: Playwright) -> Browser:
    """Prefer Playwright's matching Chromium; otherwise reuse any cached one. Never downloads."""
    bundled = Path(pw.chromium.executable_path)
    if bundled.exists():
        return pw.chromium.launch()
    candidates = sorted(
        PLAYWRIGHT_CACHE.glob("chromium-*/chrome-mac*/*.app/Contents/MacOS/*")
    )
    candidates += sorted(PLAYWRIGHT_CACHE.glob("chromium-*/chrome-linux*/chrome"))
    if not candidates:
        raise SystemExit(
            "No cached Chromium found under ~/Library/Caches/ms-playwright."
        )
    return pw.chromium.launch(executable_path=str(candidates[-1]))


def open_page(browser: Browser, name: str) -> Page:
    page = browser.new_page(
        viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1
    )
    page.goto((ANIMATIONS / f"{name}.html").as_uri() + "?render=1")
    page.wait_for_function("typeof window.__seek === 'function'")
    return page


def capture(page: Page, times: list[float], out_dir: Path, label: str) -> list[Path]:
    frames = []
    for i, t in enumerate(tqdm(times, desc=label, unit="frame")):
        page.evaluate("t => window.__seek(t)", t)
        path = out_dir / f"{i:05d}.png"
        page.screenshot(path=str(path))
        frames.append(path)
    return frames


def encode(frames_dir: Path, name: str) -> None:
    source = [
        FFMPEG,
        "-y",
        "-loglevel",
        "error",
        "-framerate",
        str(FPS),
        "-i",
        str(frames_dir / "%05d.png"),
        "-an",
    ]
    h264 = [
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
    ]
    vp9 = [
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
    ]
    subprocess.run([*source, *h264, str(MEDIA / f"{name}.mp4")], check=True)
    subprocess.run([*source, *vp9, str(MEDIA / f"{name}.webm")], check=True)


def frames_root() -> Path:
    root = Path(os.environ.get("FRAMES_DIR") or tempfile.gettempdir())
    root.mkdir(parents=True, exist_ok=True)
    return root


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*", default=["overview", "internals"])
    parser.add_argument(
        "--stills", help="comma-separated seconds: write preview PNGs only"
    )
    args = parser.parse_args()
    MEDIA.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = launch(pw)
        for name in args.names:
            page = open_page(browser, name)
            with tempfile.TemporaryDirectory(
                prefix=f"{SLUG}-{name}-", dir=frames_root()
            ) as tmp:
                tmp_dir = Path(tmp)
                if args.stills:
                    times = [float(s) for s in args.stills.split(",")]
                    for t, frame in zip(
                        times, capture(page, times, tmp_dir, name), strict=True
                    ):
                        dest = frames_root() / f"{SLUG}-{name}-{t:05.1f}.png"
                        shutil.copy(frame, dest)
                        print(dest)
                else:
                    seconds = float(page.evaluate("window.__duration"))
                    count = math.ceil(seconds * FPS)
                    frames = capture(
                        page, [i / FPS for i in range(count)], tmp_dir, name
                    )
                    shutil.copy(frames[min(count - 1, int(POSTER_TIME[name] * FPS)) if name in POSTER_TIME else int(count * POSTER_AT)], MEDIA / f"{name}.png")
                    encode(tmp_dir, name)
                    print(f"{name}: {count} frames, {seconds:.1f}s -> {MEDIA}")
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
