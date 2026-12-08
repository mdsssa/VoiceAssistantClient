# Sprite animations

Every subfolder here is one animation: PNG frames played in a loop while that
state is active. The repo ships generated folders for `idle`, `listening`,
`thinking`, `speaking`, `error`, `alarm`, and `music`; edit them or add your own.

```text
display/sprites/
  idle_animation/
    1.png
    2.png
    3.png
    meta.json        # {"fps": 4.0}
  listening_animation/
    1.png
    2.png
  thinking/
    1.png
```

## Folder name -> state

The folder name is lowercased and the `_animation`, `_anim`, or `_loop` suffix is
stripped, so all of these drive `idle`:

```text
idle/  idle_animation/  idle_anim/  idle_loop/
```

Known states: `idle`, `listening`, `thinking`, `speaking`, `error`, `timer`,
`alarm`, `music`. An unknown folder is loaded but never shown.

## Frames

- PNG only, any size; images are scaled to 16x16 with nearest-neighbour.
- Files are sorted naturally: `2.png` comes before `10.png`.
- The animation restarts from the first frame every time its state becomes active.
- Loop speed is 8 fps by default. `meta.json` can set it: `{"fps": 10}`.
- Transparent PNGs are composited on black.
- A folder without valid PNGs is ignored; a broken file is skipped, the rest of
  the folder still plays.

## Colors

Frames are shown exactly as drawn. The shipped set was exported from `scenes.py`
with the default white accent baked in, so changing `DISPLAY_ACCENT` affects only
the built-in scenes, not these folders. Regenerate them if you want a different
default color, or just draw your own frames in whatever color you like.

## Fallback

If a state has no folder, or sprites are disabled (`SPRITES=0`), the built-in
scenes from `display/scenes.py` are used. Test patterns (`/api/test`) and
scrolling text always win over sprite animations. An active timer still shows the
countdown screen instead of the idle animation, which is why there is no
generated `timer_animation`. An `idle` folder also replaces the clock screen:
remove `idle_animation/` if you want the clock back.

## Regenerating the shipped set

The checked-in folders are exported from `scenes.py`:

```bash
python -m display.export_sprites
python -m display.export_sprites --only idle --dir /tmp/sprites
```

This rewrites `*_animation/*.png` and their `meta.json`. Your own folders are left
alone.

## Checking what was loaded

```bash
curl http://127.0.0.1:8090/api/sprites
curl -X POST http://127.0.0.1:8090/api/sprites/reload   # force a rescan
```

`/api/sprites` returns every loaded animation with its frame count, fps, and
directory, which makes a typo in the folder name easy to spot.

## Drawing frames

```python
from PIL import Image

for i in range(8):
    Image.new("RGB", (16, 16), (0, i * 30, 255 - i * 30)).save(f"whoosh_animation/{i + 1}.png")
```
