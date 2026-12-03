#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.3", "tqdm"]
# ///
"""Render this project's HTML animations to MP4, WebM and a poster PNG.

Each animation exposes ``window.__seek(t)`` and ``window.__duration``. The
script steps through time at a fixed frame rate, screenshots each frame into a
temporary directory outside the repository, then encodes with ffmpeg.

    uv run professional/self-healing-process-pool/animation/render.py             # both
    uv run professional/self-healing-process-pool/animation/render.py overview    # one
    uv run .../render.py internals --stills 4,12,20 --out /some/dir                # preview PNGs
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

SLUG = "self-healing-process-pool"
FPS = 30
WIDTH, HEIGHT = 1280, 720
POSTER_AT = 0.4
REPO = Path(__file__).resolve().parents[3]
ANIMATIONS = REPO / "assets" / "animations" / SLUG
MEDIA = REPO / "assets" / "media" / SLUG
FFMPEG = (
    os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
)
PLAYWRIGHT_CACHE = Path.home() / "Library" / "Caches" / "ms-playwright"


def launch(pw: Playwright) -> Browser:
    """Use Playwright's own Chromium if cached, else the newest cached one. Never downloads."""
    if Path(pw.chromium.executable_path).exists():
        return pw.chromium.launch()
    candidates = sorted(
        PLAYWRIGHT_CACHE.glob("chromium-*/chrome-mac*/*.app/Contents/MacOS/*")
    )
    candidates += sorted(PLAYWRIGHT_CACHE.glob("chromium-*/chrome-linux*/chrome"))
    if not candidates:
        raise SystemExit(
            "No cached Chromium; run `uv run --with playwright playwright install chromium`."
        )
    return pw.chromium.launch(executable_path=str(candidates[-1]))


def open_page(browser: Browser, name: str):
    page = browser.new_page(
        viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1
    )
    page.goto((ANIMATIONS / f"{name}.html").as_uri() + "?render=1")
    page.wait_for_function("typeof window.__seek === 'function'")
    return page


def capture(
    browser: Browser, name: str, out_dir: Path, times: list[float]
) -> list[Path]:
    page = open_page(browser, name)
    frames = []
    for i, t in enumerate(tqdm(times, desc=name, unit="frame")):
        page.evaluate("t => window.__seek(t)", t)
        path = out_dir / f"{i:05d}.png"
        page.screenshot(path=str(path))
        frames.append(path)
    page.close()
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
    mp4 = [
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
    webm = [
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
    subprocess.run([*source, *mp4, str(MEDIA / f"{name}.mp4")], check=True)
    subprocess.run([*source, *webm, str(MEDIA / f"{name}.webm")], check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*", default=["overview", "internals"])
    parser.add_argument(
        "--stills", help="comma-separated seconds; write preview PNGs only"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(tempfile.gettempdir()),
        help="where --stills go",
    )
    parser.add_argument(
        "--tmp",
        type=Path,
        default=None,
        help="parent directory for frame scratch space",
    )
    args = parser.parse_args()
    MEDIA.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = launch(pw)
        for name in args.names:
            with tempfile.TemporaryDirectory(
                prefix=f"{SLUG}-{name}-", dir=args.tmp
            ) as tmp:
                tmp_dir = Path(tmp)
                if args.stills:
                    times = [float(s) for s in args.stills.split(",")]
                    for t, frame in zip(
                        times, capture(browser, name, tmp_dir, times), strict=True
                    ):
                        dest = args.out / f"{name}-{t:05.1f}.png"
                        shutil.copy(frame, dest)
                        print(dest)
                    continue
                page = open_page(browser, name)
                seconds = float(page.evaluate("window.__duration"))
                page.close()
                n = math.ceil(seconds * FPS)
                frames = capture(browser, name, tmp_dir, [i / FPS for i in range(n)])
                shutil.copy(frames[int(n * POSTER_AT)], MEDIA / f"{name}.png")
                encode(tmp_dir, name)
                print(f"{name}: {n} frames, {seconds:g}s -> {MEDIA}")
        browser.close()


if __name__ == "__main__":
    main()
