# 16x16 LED display

Kera renders a 16x16 RGB frame in Python on the mini-PC and sends it to an ESP32.
There are two transports:

| Transport | Firmware | Link | When to use |
|---|---|---|---|
| **USB serial** | `firmware/esp32_usb_matrix` | USB cable, 921600 baud | One cable to the ESP32; no Wi-Fi |
| **WLED / DDP** | WLED | Wi-Fi, UDP 4048 | No custom firmware; WLED web UI |

Both can be active at the same time. The browser preview shows the same frames
regardless of the transport, so scenes can be designed without hardware.

The built-in look is monochrome: one configurable accent color on black, set with
`DISPLAY_ACCENT` or the color picker in the preview. Sprite folders are shown as
drawn and keep their own colors.

## Architecture

```text
assistant (main/wakeword/timer/telegram)
        |
        |  fire-and-forget HTTP events
        v
display.server  (mini-PC, port 8090)
        |
        |  renderer -> 16x16 RGB888 frame
        |
        +--> browser preview (SSE, /events)
        |
        +--> USB serial --> ESP32 --> 16x16 WS2812B panel
        |
        +--> WLED DDP (UDP 4048) --> ESP32 + WLED --> panel
```

## Sprite animations

Animations are PNG frame folders in [`display/sprites/`](../display/sprites/). The
repo ships a generated set for most states, so the panel has art out of the box:

```text
display/sprites/
  idle_animation/
    1.png
    2.png
    meta.json        # {"fps": 4.0}
  listening_animation/
  thinking_animation/
  speaking_animation/
  error_animation/
  alarm_animation/
  music_animation/
```

The folder name maps to a state after lowercasing and stripping `_animation`,
`_anim`, or `_loop`, so `idle_animation`, `idle_anim`, and `idle` all drive the
`idle` state. Frames are sorted naturally (`2.png` before `10.png`), scaled to
16x16 with nearest-neighbour, and looped at 8 fps by default or the folder's
`meta.json` value. Transparent PNGs are composited on black.

Frames are shown as drawn. The shipped folders are exported from `scenes.py`
with the default accent baked in, so `DISPLAY_ACCENT` now only changes the
built-in scenes (clock, countdown, fallbacks), not the folders.

The folder is rescanned when files change, so new frames appear within a couple
of seconds, and each animation restarts from its first frame when its state
becomes active. Until a state has frames, the built-in scene from
`display/scenes.py` is used; test patterns and scrolling text still take priority
over sprites. A running timer still draws the countdown screen instead of the
idle animation, and `timer` has no shipped folder on purpose. An `idle` folder
replaces the clock screen too; delete `display/sprites/idle_animation/` (or set
`SPRITES=0`) to get the clock back.

Regenerate the shipped animations after editing `scenes.py`:

```bash
python -m display.export_sprites
python -m display.export_sprites --only idle   # one state
```

| Setting | Default | Meaning |
|---|---|---|
| `SPRITES` | 1 | `0` disables folder animations |
| `SPRITES_DIR` | `display/sprites/` | where the folders live |
| `SPRITES_FPS` | 8 | default loop speed |

```bash
curl http://127.0.0.1:8090/api/sprites          # loaded animations
curl -X POST http://127.0.0.1:8090/api/sprites/reload
```

Pillow is required for PNG loading: `pip install pillow`. The format is also
described in [display/sprites/README.md](../display/sprites/README.md).

## Hardware

This guide assumes a **WS2812B / NeoPixel** 16x16 panel: 5 V, data, ground. A
HUB75 panel needs a different firmware bridge; see the end of this document.

### Bill of materials

| Part | Notes |
|---|---|
| ESP32 dev board | ESP32-WROOM-32 or ESP32-S3; USB for data and flashing |
| 16x16 WS2812B panel | 256 LEDs, 5 V, usually GRB order |
| 5 V power supply | 5-10 A for the panel |
| USB cable | mini-PC to ESP32 |
| 1000 uF capacitor | Across panel 5 V / GND |
| 330-470 ohm resistor | In series with data |
| 74AHCT125 level shifter | 3.3 V ESP32 data to 5 V panel |
| Fuse | 5-10 A on the 5 V feed |
| Diffuser / grid | Optional but recommended |

### Power: USB is not enough for the panel

A WS2812B LED can draw about 60 mA at full white. 256 LEDs is 15.4 A worst case.
USB 2.0 gives 0.5 A, USB 3.0 about 0.9 A, and even a 5 V/3 A USB-C port is
marginal for a bright 16x16 panel.

Use the mini-PC USB port for **the ESP32 and data only**. Power the panel from its
own 5 V supply, and connect all grounds together. The firmware limits current to
`PANEL_MAX_MA` (2000 mA by default) and brightness to `PANEL_BRIGHTNESS` (40/255); a real
supply with a fuse protects the panel and wiring.

If you absolutely want a single cable, use a USB-C PD 5 V/3 A source and lower
`PANEL_MAX_MA` and `PANEL_BRIGHTNESS`. Expect dim output and possible port protection
trips; this is not the recommended build.

### Wiring (USB serial)

```text
mini-PC USB  ---- ESP32 (data + ESP32 power)
5V PSU  +  ---- fuse ---- panel 5V (inject at both ends)
5V PSU  -  ---- panel GND ---- ESP32 GND
ESP32 GPIO16 -- 330R -- 74AHCT125 -- panel DIN
1000 uF across panel 5V / GND
```

The ESP32 and panel must share ground. Keep the data wire short and pair it
with ground if possible.

## Option A: USB serial

### Build the firmware

PlatformIO:

```bash
cd firmware/esp32_usb_matrix
pio run -t upload
```

Arduino IDE:

1. Install **FastLED** (Tools -> Manage Libraries).
2. Generate a sketch and open it: `python3 firmware/esp32_usb_matrix/make_sketch.py`,
   then `firmware/esp32_usb_matrix/arduino/kera_matrix/kera_matrix.ino`.
3. Board **ESP32 Dev Module**, the USB port, Upload. If 921600 fails, set
   Upload Speed to 115200.
4. Close the Serial Monitor before sending frames - it holds the port.

The panel settings live in one config block at the top of `src/main.cpp` and can be
overridden with `-D` build flags instead of editing the file:

| Define | Default | Meaning |
|---|---|---|
| `LED_PIN` | 16 | ESP32 data pin |
| `WIDTH` / `HEIGHT` | 16 / 16 | Panel size |
| `NUM_LEDS` | 256 | `WIDTH * HEIGHT` |
| `PANEL_BRIGHTNESS` | 40 | Global cap, 0-255 (40 is ~16% of full scale) |
| `PANEL_MAX_MA` | 2000 | FastLED power limit for the 5 V rail |
| `SERPENTINE` | 1 | 1 for snake-wired panel, 0 for row-by-row |
| `BAUD` | 921600 | Must match `SERIAL_BAUD` on the host |

For example, a brighter panel on a stronger supply:

```bash
PLATFORMIO_BUILD_FLAGS="-DPANEL_BRIGHTNESS=90 -DPANEL_MAX_MA=5000" pio run -t upload
```

The boot sequence flashes red, green, and blue, then blanks until frames arrive.
If red and green are swapped, change `GRB` to `RGB` in `FastLED.addLeds<...>`.

### Bring-up before the daemon

`display/panel_test.py` sends frames straight to the ESP32, so the panel can be
checked without Flask or the assistant:

```bash
SERIAL_PORT=/dev/serial/by-id/usb-... python -m display.panel_test --pattern corners
python -m display.panel_test --port /dev/ttyUSB0 --pattern all --seconds 20
```

| Pattern | What it proves |
|---|---|
| `corners` | red top-left, green top-right, blue bottom-left, white bottom-right -> orientation and color order |
| `lines` | straight vertical lines at x=2 and x=13 -> `SERPENTINE` is correct (a zigzag means it is not) |
| `arrow` | arrow points up, red pixel bottom-left -> no rotation or mirroring |
| `bars` | red, green, blue, white left to right -> color order |
| `gradient` | smooth red/green ramp -> no dead pixels or stuck channels |
| `face` | the real idle scene -> accent color on hardware |
| `solid` | red, green, blue, white, off once per second |
| `--animation idle` | the actual PNG folder from `display/sprites/`, shown as drawn |
| `--timer 60` | live sand countdown: pile grows from the bottom, full at zero |

Play a sprite folder exactly as the daemon does, without Flask:

```bash
python3 -m display.panel_test --port /dev/cu.usbserial-110 --animation idle --seconds 20
python3 -m display.panel_test --animation listening
python3 -m display.panel_test --list-animations
```

`--list-animations` prints every loaded folder with frame count and fps, which is
the quickest way to check that your own folder was picked up.

Check the timer scene on hardware without the daemon:

```bash
python3 -m display.panel_test --port /dev/cu.usbserial-110 --timer 60
```

`--dry-run` builds and checks the packets without opening a port.

### Local bring-up on a Mac

1. Connect the ESP32 and find its port:

   ```bash
   python3 -m display.panel_test --list-ports
   ls /dev/cu.*
   # CP2102: /dev/cu.usbserial-110     CH340: /dev/cu.wchusbserial1420
   # the number after "usbserial-" differs per board
   ```

2. Send patterns straight to the panel:

   ```bash
   python3 -m display.panel_test --port /dev/cu.usbserial-110 --pattern corners
   python3 -m display.panel_test --port /dev/cu.usbserial-110 --pattern all --seconds 20
   ```

   `pyserial` is needed (`python3 -m pip install pyserial`). Patterns other than
   `face` do not need Pillow.

3. Run the preview daemon locally:

   ```bash
   SERIAL_PORT=/dev/cu.usbserial-110 python3 -m display.server
   # http://127.0.0.1:8090
   ```

   The daemon needs Flask and pyserial; inside the project venv:
   `./venv/bin/pip install pyserial` (Flask is already there).

Only one program can hold the serial port, so close the Arduino Serial Monitor
before these commands.

### Run the display daemon

Install the optional serial dependency if it is not already installed:

```bash
pip install pyserial
```

Find the stable device name:

```bash
ls /dev/serial/by-id/
```

Start the daemon:

```bash
SERIAL_PORT=/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0 \
SERIAL_BAUD=921600 \
python -m display.server
```

If the user is not in the `dialout` group on Ubuntu:

```bash
sudo usermod -aG dialout "$USER"
# log out and back in
```

### Checklist: panel on the mini-PC

1. Plug the ESP32 into the mini-PC; the firmware stays on the board, nothing to
   reflash.
2. Find the device:

   ```bash
   ls /dev/serial/by-id/
   # CH340 boards without a serial number may only offer /dev/ttyUSB0
   ```

3. Allow the service user to open the port (`dialout` group, then re-login).
4. Put the port in `.env` in the repo root:

   ```text
   SERIAL_PORT=/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0
   SERIAL_BAUD=921600
   ```

   The daemon reads `.env` from its `WorkingDirectory`, so the unit file does not
   need editing.

5. Start (or restart) the display unit:

   ```bash
   bash deploy/kaira.sh restart kaira-display   # first time: install-display
   ```

6. Verify:

   ```bash
   bash deploy/kaira.sh check
   curl -s http://127.0.0.1:8090/api/status | grep -o '"serial":[a-z]*'
   curl -s http://127.0.0.1:8090/api/sprites | head -c 200
   ```

   `"serial":true` means frames are reaching the ESP32.

7. Autostart after a reboot (user unit):

   ```bash
   sudo loginctl enable-linger "$USER"
   sudo reboot
   ```

   After the reboot `systemctl --user status kaira-display` should be `active`
   and the panel should show the idle animation.

Only one process can hold the serial port. Stop `kaira-display` before running
`panel_test` on the server, then start it again.

### Protocol

```text
A5 5A | type 0x01 | length (2 bytes, little endian) | 768 RGB bytes | crc8(payload)
```

- Row-major, 16x16, RGB888.
- CRC-8 polynomial `0x07`, initial value `0`.
- 30 fps at 921600 baud is about 23 KB/s.
- If no valid frame arrives for 3 seconds, the panel blanks.
- The firmware maps serpentine rows to the physical panel.

## Option B: WLED over Wi-Fi

1. Flash WLED 0.14 or newer from <https://install.wled.me/>.
2. Join Wi-Fi and open the WLED UI.
3. In **Settings > LED Preferences** set WS2812B, GRB, GPIO16, length 256,
   2D matrix 16x16, serpentine if needed, max current 5000 mA, brightness
   128-180.
4. In **Settings > Sync Interfaces** make sure Realtime/DDP is enabled.
5. Give the ESP32 a static IP or DHCP reservation.
6. Start the daemon with the ESP32 address:

```bash
WLED_HOST=192.168.1.50 python -m display.server
```

Both transports can be used together; set both `SERIAL_PORT` and `WLED_HOST`.

## Preview and test visualization

Run without any transport to use the browser preview only:

```bash
python -m display.server
```

Open:

```text
http://<mini-pc>:8090
```

The page shows a 16x16 canvas with the exact frames that go to the panel. It has:

- state buttons: idle, listening, thinking, speaking, error, timer, alarm, music;
- listening/speaking level slider;
- brightness slider;
- accent color picker;
- timer input;
- scrolling text input;
- test patterns: color bars, checkerboard, gradient, corners, snake;
- a demo mode that cycles states.

The preview API has no authentication. Run it on a trusted LAN, or bind it to
`127.0.0.1` with `DISPLAY_BIND=127.0.0.1`.

### Test patterns

Test patterns intentionally use real RGB colors so you can check panel order,
orientation, and dead LEDs. Sprite folders keep their own colors.

- `bars`: red, green, blue, white columns;
- `checker`: every-other 2x2 block;
- `gradient`: RGB gradient;
- `corners`: red top-left, green top-right, blue bottom-left, white bottom-right;
- `snake`: a pixel walking the border.

### Offline indicator

The daemon periodically probes the LLM endpoint (for `LLM_PROVIDER=deepseek` it
is `https://api.deepseek.com/v1/models`, for `groq` — `https://api.groq.com/openai/v1/models`). Two failed
probes in a row switch the display to the `offline` state: a crossed-out Wi-Fi
icon from `display/sprites/offline_animation/` (or the built-in scene of the same
name). As soon as a probe succeeds, the previous state comes back.

```text
NET_CHECK=1
NET_CHECK_URL=https://api.deepseek.com/v1/models   # optional override
NET_CHECK_INTERVAL=5                     # seconds between probes
NET_CHECK_TIMEOUT=6
```

`/api/status` reports `state: offline` and `offline: true` while the check is
failing. Set `NET_CHECK=0` to disable the feature.

### Timer animation

The countdown is drawn as falling sand: grains drop from the top, the pile grows
from the bottom row with a small mound in the middle, and when the timer reaches
zero the whole square is full. The fill is computed from the duration the timer
was started with, so a 5-minute timer is half full at 2:30.

`timer_watcher.py` refreshes the remaining time every second; the display state
treats those refreshes as the same timer and keeps the original start time.
When only the remaining time is known (no duration), the scene falls back to the
old two-line digits display. The sand screen replaces an `idle` sprite while a
timer is running.

### Accent color

Default is white (`#ffffff`). Change it permanently with:

```bash
DISPLAY_ACCENT=#ff8800 python -m display.server
```

The server also reads the project `.env` file, so `WLED_HOST`, `SERIAL_PORT`, and
`DISPLAY_ACCENT` can live there too.

Or use the color picker in the preview; the change is live and is reflected in
`/api/status`.

Regenerate the still/GIF previews (needs Pillow):

```bash
pip install pillow
python -m display.demo
```

`docs/display-preview.png` and `docs/display-preview.gif` are committed examples.

## API

| Method | Path | Body | What it does |
|---|---|---|---|
| POST | `/api/state` | `{"state":"listening"}` | Set a state |
| POST | `/api/level` | `{"level":0.6}` | Audio level |
| POST | `/api/text` | `{"text":"TIMER 5:00","color":"#ffffff"}` | Scrolling text; color optional |
| POST | `/api/timer` | `{"seconds":300}` | Countdown shown in idle |
| POST | `/api/brightness` | `{"value":128}` | Frame brightness |
| POST | `/api/accent` | `{"color":"#ff8800"}` | Set the accent color |
| POST | `/api/test` | `{"pattern":"bars"}` | Test pattern |
| POST | `/api/clear` | `{}` | Reset state, text, timer, pattern |
| GET | `/api/status` | - | Live state and transport status |
| GET | `/events` | - | SSE stream with base64 frames |

## Assistant integration

The assistant emits states when the display package is installed:

- `main.py`: `listening` while recording, `thinking` during STT/LLM, `speaking`
  during TTS, `error` on failure;
- `wakeword.py`: `idle` -> `listening` -> `idle`;
- `timer_watcher.py`: countdown in idle, `timer`/`alarm` when a timer fires;
- `telegrambot.py`: `thinking` while handling a message, then `idle`.

The client is fire-and-forget. If the daemon is not running, the assistant
continues normally.

### Autostart with systemd

The display daemon is optional and ships as `kaira-display`. One command installs and starts it:

```bash
bash deploy/kaira.sh install-display
```

The script fills [deploy/kaira-display.service](../deploy/kaira-display.service) with the detected
Python interpreter and project path, writes it to `~/.config/systemd/user/kaira-display.service`,
runs `daemon-reload`, and enables the unit. Check it with:

```bash
bash deploy/kaira.sh check             # ports, transport settings, API response
bash deploy/kaira.sh logs kaira-display
bash deploy/kaira.sh restart kaira-display
```

The daemon reads `SERIAL_PORT`, `SERIAL_BAUD`, `WLED_HOST`, `WLED_PORT`, `DISPLAY_ACCENT`,
`DISPLAY_PORT`, `DISPLAY_FPS`, and `DISPLAY_BIND` from `.env` (see [.env.example](../.env.example)
for display keys), so the unit file does not need editing when the panel changes.

To keep the daemon running after you log out, enable lingering once:

```bash
sudo loginctl enable-linger "$USER"
```

If `systemctl --user` is unavailable in the current session, `install-display` prints the manual
steps. The generated unit looks like this:

```ini
[Service]
Type=simple
WorkingDirectory=%h/VoiceAssistantClient
ExecStart=%h/VoiceAssistantClient/venv/bin/python -m display.server
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
```

## Troubleshooting

**USB: nothing on the panel**

- Run `python -m display.panel_test --pattern corners` first: it bypasses the daemon.
- Check `ls /dev/serial/by-id/` and the `SERIAL_PORT` path.
- Check permissions: user in `dialout`, then log out and back in.
- Confirm the firmware boot flash (red/green/blue). If it does not flash, the
  ESP32 is not powered or the pin/board is wrong.
- Check the baud rate: 921600 on both sides. If frames corrupt (random flicker,
  dropped frames), rebuild with `-DBAUD=460800` and set `SERIAL_BAUD=460800`.
- The firmware blanks after 3 seconds without valid frames.

**USB: random colors or flicker**

- Check common ground between ESP32 and panel PSU.
- Use the 330 ohm resistor and level shifter.
- Keep the USB cable and data wire away from power wires.
- Do not power the panel from USB; check the 5 V supply and fuse.

**WLED: preview works but the panel is black**

- Check `WLED_HOST`, ping the ESP32, and allow UDP 4048.
- Confirm the 2D matrix is 16x16 and length is 256.
- Test a WLED built-in effect first.

**Wrong colors**

- Set the color order in WLED or in `FastLED.addLeds` (GRB/RGB/BRG).
- If the panel looks dim, raise `PANEL_BRIGHTNESS` (40 is only ~16%); make sure
  the supply can handle the extra current before raising `PANEL_MAX_MA`.

**Mirrored or scrambled image**

- Toggle `SERPENTINE` in the firmware, or serpentine in WLED.
- Use the `corners` pattern: red must be top-left, green top-right, blue
  bottom-left, white bottom-right.

**Preview does not open**

- Check `http://127.0.0.1:8090/api/status` on the mini-PC.
- Check `DISPLAY_BIND` and the firewall.

## HUB75 panels

WLED and this firmware target WS2812B. A HUB75 panel has a 64-pin connector and
needs a different library (`ESP32-HUB75-MatrixPanel-DMA`). The renderer, preview,
API, and assistant integration stay the same; only the ESP32 bridge changes.

## Notes

- The display is a status display, not a text console. Long messages scroll.
- The preview and the physical panel share one renderer.
- The display daemon is separate from the assistant: restart it without touching
  the voice loop.
