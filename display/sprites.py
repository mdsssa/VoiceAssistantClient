"""Folder-based sprite animations for the 16x16 panel.

Drop a folder with 16x16 PNG frames into ``sprites/`` and the daemon loops it
while the matching state is active:

    sprites/
      idle_animation/
        1.png
        2.png
        10.png
      listening_anim/
        1.png
        2.png

Folder name -> state: the name is lowercased, ``_animation`` / ``_anim`` /
``_loop`` suffixes are stripped, so ``idle_animation`` and ``idle`` both drive
``idle``. Unknown names are loaded but never used.

Frames are sorted naturally (1, 2, 10), played at ``fps`` from an optional
``meta.json`` (``{"fps": 12}``), then loop. Images of other sizes are scaled to
16x16 with nearest-neighbour. PNG only, Pillow required.

The library reloads automatically when a folder or file changes; it can also be
reloaded through ``POST /api/sprites/reload``.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

FRAME_W = 16
FRAME_H = 16
FRAME_BYTES = FRAME_W * FRAME_H * 3
DEFAULT_FPS = 8.0
SUFFIXES = ("_animation", "-animation", "_anim", "-anim", "_loop", "-loop")
IMAGE_SUFFIXES = {".png"}


def state_key(folder_name: str) -> str:
    """Map a folder name to a display state: ``idle_animation`` -> ``idle``."""
    key = folder_name.strip().lower().replace(" ", "_")
    for suffix in SUFFIXES:
        if key.endswith(suffix) and len(key) > len(suffix):
            key = key[: -len(suffix)]
            break
    return key


def _natural_key(path: Path) -> tuple:
    """Sort ``2.png`` before ``10.png``."""
    parts = []
    number = ""
    for char in path.stem:
        if char.isdigit():
            number += char
        else:
            if number:
                parts.append((1, int(number)))
                number = ""
            parts.append((0, char.lower()))
    if number:
        parts.append((1, int(number)))
    return tuple(parts)


def _scale(frame: bytes, brightness: int) -> bytes:
    brightness = max(0, min(255, int(brightness)))
    if brightness == 255:
        return frame
    out = bytearray(len(frame))
    for i in range(0, len(frame), 3):
        out[i] = frame[i] * brightness // 255
        out[i + 1] = frame[i + 1] * brightness // 255
        out[i + 2] = frame[i + 2] * brightness // 255
    return bytes(out)


class SpriteAnimation:
    def __init__(self, name: str, frames: list[bytes], fps: float, directory: Path) -> None:
        self.name = name
        self.frames = frames
        self.fps = max(0.5, float(fps))
        self.directory = directory

    def frame(self, t: float, brightness: int = 255) -> bytes:
        index = int(max(0.0, t) * self.fps) % len(self.frames)
        return _scale(self.frames[index], brightness)

    def summary(self) -> dict:
        return {"frames": len(self.frames), "fps": round(self.fps, 2), "dir": str(self.directory)}


class SpriteLibrary:
    """Loads ``sprites/<state>_animation/*.png`` and serves looped frames."""

    def __init__(self, root: Path | str, default_fps: float = DEFAULT_FPS, rescan: float = 2.0) -> None:
        self.root = Path(root)
        self.default_fps = max(0.5, float(default_fps))
        self._rescan_interval = max(0.2, float(rescan))
        self._animations: dict[str, SpriteAnimation] = {}
        self._signature: tuple | None = None
        self._last_scan = 0.0
        self.error = ""
        self._pillow_error = False
        self.reload()

    # -- loading --------------------------------------------------------

    def _scan_signature(self) -> tuple:
        if not self.root.is_dir():
            return ()
        signature = []
        try:
            entries = sorted(self.root.iterdir(), key=lambda p: p.name)
        except OSError:
            return ()
        for entry in entries:
            if not entry.is_dir():
                continue
            files = self._frames_in(entry)
            if files:
                signature.append(
                    (
                        entry.name,
                        tuple((f.name, f.stat().st_mtime_ns) for f in files),
                        (entry / "meta.json").stat().st_mtime_ns
                        if (entry / "meta.json").is_file()
                        else 0,
                    )
                )
        return tuple(signature)

    @staticmethod
    def _frames_in(directory: Path) -> list[Path]:
        try:
            return sorted(
                (p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES),
                key=_natural_key,
            )
        except OSError:
            return []

    def _meta_fps(self, directory: Path) -> float:
        meta = directory / "meta.json"
        if not meta.is_file():
            return self.default_fps
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            fps = float(data.get("fps", self.default_fps))
        except (OSError, ValueError, TypeError):
            return self.default_fps
        return max(0.5, min(60.0, fps))

    def _load(self, directory: Path, files: list[Path]) -> list[bytes]:
        try:
            from PIL import Image
        except ImportError:
            if not self._pillow_error:
                print("Sprites disabled: Pillow is required for PNG frames (pip install pillow)")
                self._pillow_error = True
            return []

        frames: list[bytes] = []
        for path in files:
            try:
                image = Image.open(path)
                image.load()
                frames.append(self._to_frame(image))
            except Exception as e:  # a broken file must not kill the daemon
                print(f"Sprites: skipping {path}: {e}")
        return frames

    @staticmethod
    def _to_frame(image) -> bytes:
        from PIL import Image

        if image.mode in {"RGBA", "LA", "P"}:
            image = image.convert("RGBA")
            background = Image.new("RGBA", image.size, (0, 0, 0, 255))
            image = Image.alpha_composite(background, image)
        image = image.convert("RGB")
        if image.size != (FRAME_W, FRAME_H):
            image = image.resize((FRAME_W, FRAME_H), Image.Resampling.NEAREST)
        return image.tobytes()

    def reload(self) -> None:
        signature = self._scan_signature()
        self._last_scan = time.monotonic()
        if signature == self._signature:
            return
        self._signature = signature

        animations: dict[str, SpriteAnimation] = {}
        directories = []
        if self.root.is_dir():
            try:
                directories = sorted(
                    (p for p in self.root.iterdir() if p.is_dir()), key=lambda p: p.name
                )
            except OSError:
                directories = []
        for directory in directories:
            files = self._frames_in(directory)
            if not files:
                continue
            key = state_key(directory.name)
            if key in animations:
                print(f"Sprites: duplicate state '{key}' from {directory}, keeping the first")
                continue
            frames = self._load(directory, files)
            if not frames:
                continue
            animations[key] = SpriteAnimation(key, frames, self._meta_fps(directory), directory)

        self._animations = animations
        if animations:
            print(f"Sprites: {', '.join(f'{k} ({len(a.frames)})' for k, a in animations.items())}")

    def refresh(self) -> None:
        """Reload only when something on disk changed (cheap mtime scan)."""
        if time.monotonic() - self._last_scan >= self._rescan_interval:
            self.reload()

    # -- lookup ---------------------------------------------------------

    def frame(self, state: str, t: float, brightness: int = 255) -> bytes | None:
        self.refresh()
        animation = self._animations.get((state or "").lower())
        if animation is None:
            return None
        return animation.frame(t, brightness)

    def has(self, state: str) -> bool:
        return (state or "").lower() in self._animations

    def states(self) -> list[str]:
        return sorted(self._animations)

    def summary(self) -> dict:
        return {name: animation.summary() for name, animation in self._animations.items()}
