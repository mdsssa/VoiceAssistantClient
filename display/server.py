"""HTTP API + live preview for the 16x16 display.

Run:
    python -m display.server

Open:
    http://<mini-pc>:8090

Set WLED_HOST to also push frames to a WLED instance over DDP.
"""

from __future__ import annotations

import base64
import json
import os
import time

from flask import Flask, Response, jsonify, request, send_from_directory

try:  # optional: allow display settings in the project .env
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

from .ddp import DDPSender
from .netcheck import NetworkMonitor
from .renderer import Renderer, STATES
from .scenes import DEFAULT_ACCENT
from .animations import DEFAULT_FPS as SPRITE_FPS, SpriteLibrary


def _parse_color(value: str | None, default=DEFAULT_ACCENT):
    if not value:
        return default
    value = value.strip().lstrip("#")
    if len(value) != 6:
        return default
    try:
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return default


def create_app() -> Flask:
    app = Flask(__name__, static_folder="static", static_url_path="/static")

    wled_host = os.environ.get("WLED_HOST", "").strip()
    wled_port = int(os.environ.get("WLED_PORT", "4048"))
    serial_port = os.environ.get("SERIAL_PORT", "").strip()
    serial_baud = int(os.environ.get("SERIAL_BAUD", "921600"))
    accent = _parse_color(os.environ.get("DISPLAY_ACCENT"), DEFAULT_ACCENT)
    fps = int(os.environ.get("DISPLAY_FPS", "30"))

    sprites = None
    if os.environ.get("SPRITES", "1").strip().lower() not in {"0", "false", "no", "off"}:
        sprites_root = os.environ.get("SPRITES_DIR", "").strip() or None
        try:
            sprites = SpriteLibrary(
                sprites_root,
                default_fps=float(os.environ.get("SPRITES_FPS", SPRITE_FPS)),
            )
        except Exception as e:
            print(f"Sprites disabled: {e}")

    ddp = DDPSender(wled_host, port=wled_port) if wled_host else None
    serial_link = None
    if serial_port:
        try:
            from .serial_link import SerialLink

            serial_link = SerialLink(serial_port, serial_baud)
        except Exception as e:
            print(f"Serial display disabled: {e}")

    renderer = Renderer(ddp=ddp, serial_link=serial_link, fps=fps, sprites=sprites)
    renderer.state.set_accent(accent)
    renderer.start()
    app.config["RENDERER"] = renderer
    app.config["WLED_HOST"] = wled_host
    app.config["SERIAL_PORT"] = serial_port
    app.config["SPRITES"] = sprites

    net_url = os.environ.get("NET_CHECK_URL", "").strip()
    if not net_url:
        provider = os.environ.get("LLM_PROVIDER", "local").strip().lower()
        if provider == "deepseek":
            net_url = "https://api.deepseek.com/v1/models"
        elif provider == "groq":
            net_url = "https://api.groq.com/openai/v1/models"
    network_monitor = None
    if net_url and os.environ.get("NET_CHECK", "1").strip().lower() not in {"0", "false", "no", "off"}:
        network_monitor = NetworkMonitor(
            net_url,
            interval=float(os.environ.get("NET_CHECK_INTERVAL", "5")),
            timeout=float(os.environ.get("NET_CHECK_TIMEOUT", "6")),
        )
        network_monitor.start(renderer.state.set_offline)
    app.config["NET_MONITOR"] = network_monitor

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/api/status")
    def status():
        return jsonify(renderer.status())

    @app.post("/api/state")
    def set_state():
        data = request.get_json(silent=True) or {}
        name = str(data.get("state", "")).lower()
        if name not in STATES:
            return jsonify({"ok": False, "error": f"unknown state: {name}"}), 400
        renderer.state.set_state(name)
        return jsonify({"ok": True, "state": name})

    @app.post("/api/level")
    def set_level():
        data = request.get_json(silent=True) or {}
        try:
            value = float(data.get("level", 0))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "level must be a number"}), 400
        renderer.state.set_level(value)
        return jsonify({"ok": True, "level": max(0.0, min(1.0, value))})

    @app.post("/api/text")
    def set_text():
        data = request.get_json(silent=True) or {}
        value = str(data.get("text", ""))
        color = data.get("color")
        renderer.state.set_text(value, _parse_color(color, renderer.state.accent) if color else None)
        return jsonify({"ok": True})

    @app.post("/api/accent")
    def set_accent():
        data = request.get_json(silent=True) or {}
        color = _parse_color(data.get("color"), renderer.state.accent)
        renderer.state.set_accent(color)
        return jsonify({"ok": True, "accent": color})

    @app.post("/api/timer")
    def set_timer():
        data = request.get_json(silent=True) or {}
        try:
            seconds = int(data.get("seconds", 0))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "seconds must be an integer"}), 400
        renderer.state.set_timer(seconds)
        return jsonify({"ok": True, "seconds": max(0, seconds)})

    @app.get("/api/sprites")
    def sprites_list():
        library = app.config.get("SPRITES")
        if library is None:
            return jsonify({"enabled": False, "root": "", "animations": {}})
        library.refresh()
        return jsonify(
            {
                "enabled": True,
                "root": str(library.root),
                "animations": library.summary(),
            }
        )

    @app.post("/api/sprites/reload")
    def sprites_reload():
        library = app.config.get("SPRITES")
        if library is None:
            return jsonify({"ok": False, "error": "sprites are disabled"}), 400
        library.reload()
        return jsonify({"ok": True, "animations": library.summary()})

    @app.post("/api/brightness")
    def set_brightness():
        data = request.get_json(silent=True) or {}
        try:
            value = int(data.get("value", 255))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "value must be an integer"}), 400
        renderer.state.set_brightness(value)
        return jsonify({"ok": True, "brightness": max(0, min(255, value))})

    @app.post("/api/test")
    def test_pattern():
        data = request.get_json(silent=True) or {}
        pattern = str(data.get("pattern", "")).strip().lower()
        renderer.state.set_pattern(pattern)
        return jsonify({"ok": True, "pattern": pattern})

    @app.post("/api/clear")
    def clear():
        renderer.state.reset()
        return jsonify({"ok": True})

    @app.get("/events")
    def events():
        def generate():
            while True:
                frame, meta = renderer.snapshot()
                payload = dict(meta)
                payload["frame"] = base64.b64encode(frame).decode("ascii")
                yield f"data: {json.dumps(payload, separators=(',', ':'))}\n\n"
                time.sleep(1 / 20)

        headers = {
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        }
        return Response(generate(), mimetype="text/event-stream", headers=headers)

    return app


app = create_app()


def main() -> None:
    host = os.environ.get("DISPLAY_BIND", "0.0.0.0")
    port = int(os.environ.get("DISPLAY_PORT", "8090"))
    wled = app.config.get("WLED_HOST") or ""
    serial_port = app.config.get("SERIAL_PORT") or ""
    print(f"Kera display preview: http://127.0.0.1:{port} (this machine)")
    if host in ("0.0.0.0", "::"):
        print(f"                      http://<mini-pc>:{port} (LAN)")
    else:
        print(f"                      http://{host}:{port}")
    print(f"WLED DDP target: {wled or 'disabled'}")
    print(f"USB serial target: {serial_port or 'disabled'}")
    app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
