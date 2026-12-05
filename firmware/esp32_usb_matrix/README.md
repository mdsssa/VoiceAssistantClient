# ESP32 USB matrix firmware

Minimal firmware for an ESP32 driving a 16x16 WS2812B panel. The panel receives
RGB888 frames over USB serial from `display/server.py` or `display/panel_test.py`.

## Panel config

All settings are at the top of [`src/main.cpp`](src/main.cpp) and can be
overridden with `-D` build flags, so the file does not have to be edited:

| Define | Default | Meaning |
|---|---|---|
| `LED_PIN` | 16 | ESP32 data pin |
| `WIDTH` / `HEIGHT` | 16 / 16 | Panel size |
| `NUM_LEDS` | 256 | `WIDTH * HEIGHT` |
| `PANEL_BRIGHTNESS` | 40 | Global cap, 0-255 |
| `PANEL_MAX_MA` | 2000 | FastLED power limit for the 5 V rail |
| `SERPENTINE` | 1 | 1 = snake wiring, 0 = row by row |
| `BAUD` | 921600 | Must match `SERIAL_BAUD` on the host |

```bash
# brighter panel on a stronger supply
PLATFORMIO_BUILD_FLAGS="-DPANEL_BRIGHTNESS=90 -DPANEL_MAX_MA=5000" pio run -t upload

# non-serpentine panel, different data pin
PLATFORMIO_BUILD_FLAGS="-DSERPENTINE=0 -DLED_PIN=18" pio run -t upload
```

The brightness and current defines are prefixed with `PANEL_` on purpose:
FastLED declares `ClearFlags::BRIGHTNESS`, so a plain `-DBRIGHTNESS=...` would
break the library headers.

At `PANEL_BRIGHTNESS 40` a fully white frame still needs about 2.4 A, so FastLED's
`PANEL_MAX_MA 2000` limiter scales it down a little. Both limits are safety nets: the
real supply and wiring still have to handle the panel.

## Wiring

```text
mini-PC USB  ---- ESP32 (data + ESP32 power)
5V PSU  +  ---- fuse ---- panel 5V (inject at both ends)
5V PSU  -  ---- panel GND ---- ESP32 GND
ESP32 GPIO16 -- 330R -- 74AHCT125 -- panel DIN
```

The panel must have its own 5 V supply. A USB port cannot power 256 LEDs at a
useful brightness. USB powers the ESP32 and carries data; the panel and the
ESP32 share ground.

If the panel is wired as a snake, keep `SERPENTINE 1`; if it is wired row by row,
build with `-DSERPENTINE=0`. Color order is GRB; if red and green are swapped,
change `GRB` to `RGB` in `FastLED.addLeds<...>`.

## Build

PlatformIO:

```bash
cd firmware/esp32_usb_matrix
pio run -t upload
pio device monitor -b 921600
```

Arduino IDE:

1. Install the **FastLED** library (Tools -> Manage Libraries -> FastLED).
2. Generate a ready sketch and open it:
   ```bash
   python3 firmware/esp32_usb_matrix/make_sketch.py
   open firmware/esp32_usb_matrix/arduino/kera_matrix/kera_matrix.ino
   ```
   Alternatively create a new sketch and paste `src/main.cpp` into it.
3. Tools -> Board -> **ESP32 Dev Module**, Tools -> Port -> the USB port, then Upload.
   If uploading fails at 921600, set Tools -> Upload Speed to **115200**.
4. Close the Serial Monitor before sending frames: it holds the port.

## Bring-up check

Before running the full assistant, send test frames directly:

```bash
SERIAL_PORT=/dev/serial/by-id/usb-... python -m display.panel_test --pattern all
```

`corners` checks orientation and color order, `lines` checks the serpentine
setting, `bars` checks the color order, `face` shows the real idle scene.

## Protocol

```text
A5 5A | type 0x01 | length (2 bytes, little endian) | 768 RGB bytes | crc8(payload)
```

- Row-major, 16x16, RGB888; 768 bytes per frame.
- CRC-8 polynomial `0x07`, initial value `0`.
- 30 fps over 921600 baud is about 23 KB/s, well within the link budget.
- If no valid frame arrives for 3 seconds, the panel blanks.
- On boot the firmware flashes red, green, and blue to verify power and wiring.
