# audio.py — общая озвучка: проигрывание звуков и TTS.
# Используется в main.py (ответы) и timer_watcher.py (сработавшие таймеры).

import os
import platform
import shutil
import subprocess
import tempfile

import requests

import spotifyConnect
from numbers_ru import digits_to_words


IS_MAC = platform.system() == "Darwin"
TTS_URL = os.environ.get("TTS_URL", "http://localhost:8003/synthesize")


def _players(path):
    """Внешние плееры по очереди: aplay ходит через ALSA и часто не видит Pulse."""
    if IS_MAC:
        return [["afplay", path]]
    if path.endswith(".mp3"):
        return [["mpg123", "-q", path]]
    return [["paplay", path], ["pw-play", path], ["aplay", "-q", path]]


def _play_wav_native(path):
    """WAV через PortAudio — тот же путь, которым работает микрофон."""
    try:
        import sounddevice as sd
        import soundfile as sf
    except Exception:
        return False
    try:
        data, rate = sf.read(path, dtype="float32")
        sd.play(data, rate)
        sd.wait()
        return True
    except Exception as e:
        print(f"[play] sounddevice failed: {e}")
        return False


def play_sound(path, blocking=True):
    """Проигрывает файл, пробуя плееры по очереди, и логирует причину тишины."""
    if blocking and not IS_MAC and path.endswith(".wav") and _play_wav_native(path):
        return True
    for cmd in _players(path):
        if shutil.which(cmd[0]) is None:
            continue
        try:
            if not blocking:
                subprocess.Popen(cmd)
                return True
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0:
                return True
            detail = (result.stderr or result.stdout).strip().splitlines()
            print(f"[play] {cmd[0]} failed ({result.returncode}): {detail[-1] if detail else 'no output'}")
        except Exception as e:
            print(f"[play] {cmd[0]} error: {e}")
    print(f"[play] no working player for {os.path.basename(path)}")
    return False


def speak(text, pause_spotify=True):
    """Озвучивает текст, на время ставя музыку на паузу.
    Любая ошибка TTS/плеера логируется и не роняет вызывающий процесс."""
    text = digits_to_words(text)
    was_playing = False
    try:
        if pause_spotify:
            was_playing = spotifyConnect.pause_music()

        r = requests.post(TTS_URL, json={"text": text})
        if not r.ok or not r.content:
            print(f"[speak] TTS не ответил: {r.status_code}")
            return

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(r.content)
            path = f.name
        try:
            play_sound(path)
        finally:
            os.remove(path)
    except Exception as e:
        print(f"[speak error] {e}")
    finally:
        if was_playing:
            spotifyConnect.resume_music()
