"""Export the built-in scenes to PNG sprite folders.

The daemon plays these folders like any user-made animation. They are grayscale
masks (``meta.json`` has ``"accent": true``), so the accent color from
``DISPLAY_ACCENT`` still applies at runtime.

Run:
    python -m display.export_sprites
    python -m display.export_sprites --dir /tmp/sprites --only idle
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from . import scenes
from .animations import FRAME_H, FRAME_W, default_root

# state -> (frame count, loop duration in seconds, animate microphone level)
SHOTS: dict[str, tuple[int, float, bool]] = {
    "idle": (16, 4.0, False),
    "listening": (8, 1.6, True),
    "thinking": (8, 2.0, False),
    "speaking": (8, 1.2, True),
    "error": (6, 1.2, False),
    "alarm": (8, 1.6, False),
    "music": (8, 2.4, True),
}


def _mask(frame: bytes) -> bytes:
    """RGB frame -> 8-bit mask, using the brightest channel per pixel."""
    out = bytearray(FRAME_W * FRAME_H)
    for i in range(FRAME_W * FRAME_H):
        r, g, b = frame[i * 3], frame[i * 3 + 1], frame[i * 3 + 2]
        out[i] = max(r, g, b)
    return bytes(out)


def _level(index: int, count: int) -> float:
    # A smooth, repeating level curve so loops look continuous.
    return 0.25 + 0.6 * abs(math.sin(index / count * math.pi * 2))


def export_state(state: str, directory: Path, frames: int, duration: float, animated_level: bool) -> Path:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("display.export_sprites needs Pillow: pip install pillow") from exc

    target = directory / f"{state}_animation"
    target.mkdir(parents=True, exist_ok=True)
    for old in target.glob("*.png"):
        old.unlink()

    fps = frames / duration
    for index in range(frames):
        t = index * duration / frames
        level = _level(index, frames) if animated_level else 0.0
        frame = scenes.render_frame(state=state, t=t, level=level, timer_seconds=0)
        mask = _mask(frame)
        Image.frombytes("L", (FRAME_W, FRAME_H), mask).save(target / f"{index + 1}.png")

    (target / "meta.json").write_text(
        json.dumps({"fps": round(fps, 2), "accent": True}, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export built-in scenes to PNG sprite folders.")
    parser.add_argument("--dir", default=str(default_root()), help="sprites directory")
    parser.add_argument("--only", action="append", choices=sorted(SHOTS), help="export one state")
    args = parser.parse_args(argv)

    directory = Path(args.dir)
    names = args.only or list(SHOTS)
    for state in names:
        frames, duration, animated_level = SHOTS[state]
        target = export_state(state, directory, frames, duration, animated_level)
        print(f"{state}: {frames} frames at {frames / duration:.1f} fps -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
