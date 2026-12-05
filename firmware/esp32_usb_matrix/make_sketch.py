"""Generate an Arduino IDE sketch from ``src/main.cpp``.

The Arduino IDE only compiles ``<folder>/<folder>.ino``, while the repo keeps the
source in ``src/main.cpp``. This script copies it into a ready-to-open sketch so
there is still one source of truth:

    python3 firmware/esp32_usb_matrix/make_sketch.py
    open firmware/esp32_usb_matrix/arduino/kera_matrix/kera_matrix.ino

Re-run it after editing ``src/main.cpp``; the generated folder is git-ignored.
"""

from __future__ import annotations

import argparse
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "src" / "main.cpp"

HEADER = """\
// Generated from firmware/esp32_usb_matrix/src/main.cpp by make_sketch.py.
// Edit the source file and re-run the script instead of editing this copy.
//
// Arduino IDE: Tools -> Board -> ESP32 Dev Module, then Upload.
// The panel settings (LED_PIN, PANEL_BRIGHTNESS, ...) are in the config block below.

"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create an Arduino IDE sketch from src/main.cpp.")
    parser.add_argument("--out", default=str(HERE / "arduino"), help="output directory")
    parser.add_argument("--name", default="kera_matrix", help="sketch name (folder and .ino)")
    args = parser.parse_args(argv)

    if not SOURCE.is_file():
        raise SystemExit(f"missing source: {SOURCE}")

    folder = Path(args.out) / args.name
    folder.mkdir(parents=True, exist_ok=True)
    sketch = folder / f"{args.name}.ino"
    sketch.write_text(HEADER + SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"wrote {sketch}")
    print("Open it in Arduino IDE, pick 'ESP32 Dev Module' and the USB port, then Upload.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
