# Sprite animations

Drop a folder of 16x16 PNG frames here and the daemon loops it while that state
is active. No restart needed: the folder is rescanned every couple of seconds.

```text
sprites/
  idle_animation/
    1.png
    2.png
    3.png
    meta.json        # optional: {"fps": 10}
  listening_anim/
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
- Loop speed is 8 fps by default. Add `meta.json` to a folder to change it
  (`{"fps": 10}`); the panel's `SPRITES_FPS` sets the default.
- Transparent PNGs are composited on black.
- A folder without valid PNGs is ignored; a broken file is skipped, the rest of
  the folder still plays.

## Fallback

If a state has no folder, or sprites are disabled (`SPRITES=0`), the built-in
scenes from `display/scenes.py` are used. Test patterns (`/api/test`) and
scrolling text always win over sprite animations.

## Checking what was loaded

```bash
curl http://127.0.0.1:8090/api/sprites
curl -X POST http://127.0.0.1:8090/api/sprites/reload   # force a rescan
```

`/api/sprites` returns every loaded animation with its frame count, fps, and
directory, which makes a typo in the folder name easy to spot.

## Generating frames

```python
from PIL import Image

for i in range(8):
    Image.new("RGB", (16, 16), (0, i * 30, 255 - i * 30)).save(f"idle_animation/{i + 1}.png")
```
