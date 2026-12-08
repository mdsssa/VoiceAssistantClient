"""Bring-up tool for the real 16x16 panel (no Flask daemon needed).

Sends test frames straight to the ESP32 over USB serial, so wiring, orientation,
color order, and the serpentine setting can be checked before the assistant is
involved.

Run:
    python -m display.panel_test --port /dev/ttyUSB0
    python -m display.panel_test --port /dev/serial/by-id/usb-... --pattern all
    python -m display.panel_test --dry-run --pattern corners

The ESP32 must run ``firmware/esp32_usb_matrix``. Frames use the same protocol as
``display/serial_link.py``:

    A5 5A | type 0x01 | length (2 bytes, little endian) | 768 RGB bytes | crc8
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from .serial_link import FRAME_BYTES, SerialLink, encode_frame

WIDTH = 16
HEIGHT = 16

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
WHITE = (255, 255, 255)
DIM = (40, 40, 40)


def _frame() -> bytearray:
    return bytearray(FRAME_BYTES)


def _put(frame: bytearray, x: int, y: int, color: tuple[int, int, int]) -> None:
    if 0 <= x < WIDTH and 0 <= y < HEIGHT:
        i = (y * WIDTH + x) * 3
        frame[i : i + 3] = bytes(color)


def _fill(frame: bytearray, color: tuple[int, int, int]) -> None:
    frame[:] = bytes(color) * (WIDTH * HEIGHT)


def corners() -> bytearray:
    """Corner pixels: red TL, green TR, blue BL, white BR, dim center."""
    frame = _frame()
    _put(frame, 0, 0, RED)
    _put(frame, WIDTH - 1, 0, GREEN)
    _put(frame, 0, HEIGHT - 1, BLUE)
    _put(frame, WIDTH - 1, HEIGHT - 1, WHITE)
    _put(frame, 7, 7, DIM)
    _put(frame, 8, 8, DIM)
    return frame


def lines() -> bytearray:
    """Vertical lines at x=2 and x=13 plus a top line.

    With a wrong SERPENTINE setting the odd rows are mirrored and the vertical
    lines turn into a zigzag.
    """
    frame = _frame()
    for y in range(HEIGHT):
        _put(frame, 2, y, WHITE)
        _put(frame, 13, y, WHITE)
    for x in range(WIDTH):
        _put(frame, x, 0, RED)
    return frame


def arrow() -> bytearray:
    """Up-pointing arrow; asymmetric so rotation/mirroring is obvious."""
    frame = _frame()
    for row in range(6):
        for x in range(8 - row, 8 + row + 1):
            _put(frame, x, 4 + row, GREEN)
    for y in range(10, 15):
        _put(frame, 7, y, GREEN)
        _put(frame, 8, y, GREEN)
    _put(frame, 0, 15, RED)
    return frame


def bars() -> bytearray:
    """Four color bars: red, green, blue, white."""
    frame = _frame()
    for x in range(WIDTH):
        if x < 4:
            color = RED
        elif x < 8:
            color = GREEN
        elif x < 12:
            color = BLUE
        else:
            color = WHITE
        for y in range(HEIGHT):
            _put(frame, x, y, color)
    return frame


def gradient() -> bytearray:
    frame = _frame()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            _put(frame, x, y, (x * 17, y * 17, 60))
    return frame


def checker() -> bytearray:
    frame = _frame()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            _put(frame, x, y, RED if (x + y) % 2 == 0 else BLUE)
    return frame


def face() -> bytearray:
    """The real idle scene, so the accent color can be judged on hardware."""
    from . import scenes

    return bytearray(scenes.render_frame(state="idle", t=0.6))


PATTERNS = {
    "corners": corners,
    "lines": lines,
    "arrow": arrow,
    "bars": bars,
    "gradient": gradient,
    "checker": checker,
    "face": face,
}

SOLID_CYCLE = [("red", RED), ("green", GREEN), ("blue", BLUE), ("white", WHITE), ("off", (0, 0, 0))]


def build(pattern: str, tick: int) -> bytes:
    if pattern == "solid":
        name, color = SOLID_CYCLE[tick % len(SOLID_CYCLE)]
        frame = _frame()
        _fill(frame, color)
        return bytes(frame)
    if pattern == "all":
        return build(list(PATTERNS)[tick % len(PATTERNS)], tick)
    return bytes(PATTERNS[pattern]())


def _print_ports(stream=sys.stdout) -> None:
    try:
        from serial.tools import list_ports
    except ImportError:
        return
    ports = list(list_ports.comports())
    if not ports:
        print("no serial ports found - is the ESP32 plugged in?", file=stream)
        return
    print("available ports:", file=stream)
    for port in ports:
        print(f"  {port.device}  {port.description}", file=stream)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send test frames to the 16x16 panel.")
    parser.add_argument("--port", default=os.environ.get("SERIAL_PORT", ""), help="serial device")
    parser.add_argument("--baud", type=int, default=int(os.environ.get("SERIAL_BAUD", "921600")))
    parser.add_argument("--pattern", default="corners", choices=[*PATTERNS, "solid", "all"])
    parser.add_argument("--seconds", type=float, default=0, help="0 = run until Ctrl+C")
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--dry-run", action="store_true", help="build frames without opening the port")
    parser.add_argument("--list", action="store_true", help="list patterns and exit")
    parser.add_argument("--list-ports", action="store_true", help="list serial ports and exit")
    parser.add_argument("--animation", help="play a folder animation instead of a pattern (e.g. idle)")
    parser.add_argument("--timer", type=float, default=0, help="run the sand countdown for N seconds")
    parser.add_argument(
        "--sprites-dir",
        default="",
        help="sprites directory (default: display/sprites)",
    )
    parser.add_argument("--list-animations", action="store_true", help="list loaded animations and exit")
    args = parser.parse_args(argv)

    if args.list:
        print("patterns:", ", ".join([*PATTERNS, "solid", "all"]))
        return 0

    if args.list_ports:
        _print_ports()
        return 0

    library = None
    if args.animation or args.list_animations:
        from .animations import SpriteLibrary

        library = SpriteLibrary(args.sprites_dir or None)
        if args.list_animations:
            states = library.states()
            print("animations:", ", ".join(states) if states else "none")
            for name, info in library.summary().items():
                print(f"  {name}: {info['frames']} frames, {info['fps']} fps")
            return 0
        if not library.has(args.animation):
            loaded = ", ".join(library.states()) or "none"
            print(f"no animation '{args.animation}' in {library.root} (loaded: {loaded})", file=sys.stderr)
            return 2

    if not args.port and not args.dry_run:
        parser.error("--port is required (or set SERIAL_PORT)")

    if not args.dry_run and not os.path.exists(args.port):
        print(f"serial port not found: {args.port}", file=sys.stderr)
        _print_ports(sys.stderr)
        return 2

    link = None if args.dry_run else SerialLink(args.port, args.baud)
    period = 1.0 / max(1.0, args.fps)
    started = time.monotonic()
    sent = 0

    if args.timer > 0 and library is None:
        print(f"sand timer {args.timer:g}s target={args.port or 'dry-run'} baud={args.baud}")
        print("expect: falling sand, the pile fills the square, full at zero")
    elif library is not None:
        info = library.summary()[args.animation]
        print(
            f"animation={args.animation} ({info['frames']} frames, {info['fps']} fps) "
            f"target={args.port or 'dry-run'} baud={args.baud}"
        )
        print(f"expect: the {args.animation} folder played on the panel")
    else:
        print(f"pattern={args.pattern} target={args.port or 'dry-run'} baud={args.baud}")
    if library is not None or args.timer > 0:
        pass
    elif args.pattern == "corners":
        print("expect: red top-left, green top-right, blue bottom-left, white bottom-right")
    elif args.pattern == "lines":
        print("expect: straight vertical lines at x=2 and x=13 (zigzag = wrong SERPENTINE)")
    elif args.pattern == "arrow":
        print("expect: arrow points up, red pixel bottom-left")
    elif args.pattern == "bars":
        print("expect: red | green | blue | white, left to right")
    elif args.pattern == "solid":
        print("expect: red, green, blue, white, off, one per second")

    try:
        while True:
            elapsed = time.monotonic() - started
            if library is not None:
                frame = library.frame(args.animation, elapsed, 255)
            elif args.timer > 0:
                from . import scenes

                remaining = max(0.0, args.timer - elapsed)
                frame = scenes.render_frame(
                    state="idle",
                    t=elapsed,
                    timer_seconds=remaining,
                    timer_total=args.timer,
                )
            else:
                tick = int(elapsed) if args.pattern in {"solid", "all"} else 0
                frame = build(args.pattern, tick)
            if link is None:
                packet = encode_frame(frame)
                if len(packet) != FRAME_BYTES + 6:
                    raise SystemExit(f"bad packet length: {len(packet)}")
            else:
                try:
                    link.send(frame)
                except Exception as e:
                    print(f"cannot open {args.port}: {e}", file=sys.stderr)
                    print(
                        "close the Arduino Serial Monitor and any other program using the port; "
                        "on Linux add the user to the 'dialout' group.",
                        file=sys.stderr,
                    )
                    _print_ports(sys.stderr)
                    link.close()
                    return 2
            sent += 1
            if args.timer > 0 and elapsed >= args.timer:
                break
            if args.seconds and elapsed >= args.seconds:
                break
            time.sleep(period)
    except KeyboardInterrupt:
        print()
    finally:
        if link is not None:
            link.close()

    print(f"sent {sent} frames")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
