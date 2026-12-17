import asyncio
import io
import os
import platform
import re
import subprocess
import sys
import time
import wave
from collections import deque

import numpy as np
import onnxruntime as ort
from livekit.wakeword import WakeWordModel
from dotenv import load_dotenv

import display
from display.netcheck import check_url, default_check_url

load_dotenv()

NET_CHECK_URL = (
    os.environ.get("NET_CHECK_URL", "").strip()
    or default_check_url(os.environ.get("LLM_PROVIDER", "local"))
)
NET_CHECK_ENABLED = NET_CHECK_URL and os.environ.get(
    "NET_CHECK", "1"
).strip().lower() not in {"0", "false", "no", "off"}
NET_CHECK_TIMEOUT = float(os.environ.get("NET_CHECK_TIMEOUT", "6"))

STT_URL = os.environ.get("STT_URL", "http://localhost:8001/transcribe")
WAKE_VERIFY = os.environ.get("KERA_WAKE_VERIFY", "0").strip().lower() not in {"0", "false", "no", "off"}
WAKE_DUMP = os.environ.get("KERA_WAKE_DUMP", "1").strip().lower() not in {"0", "false", "no", "off"}
WAKE_RE = re.compile(r"\b(к[эе]ра|к[эе]рра|кейра|кира)\b", re.IGNORECASE)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(BASE_DIR, "kera.onnx")
MODEL_NAME = "kera"
# Можно подкрутить из .env, не трогая код.
THRESHOLD = float(os.environ.get("KERA_WAKE_THRESHOLD", "0.40"))
CONFIRM = max(1, int(os.environ.get("KERA_WAKE_CONFIRM", "2")))
DEBOUNCE = float(os.environ.get("KERA_WAKE_DEBOUNCE", "2.0"))

LINUX_MIC = os.environ.get("KERA_MIC", "default")
FRAME_SAMPLES = 1280         # 80 мс при 16 кГц, как в WakeWordListener
FRAME_BYTES = FRAME_SAMPLES * 2
CHUNK_FRAMES = 25            # ~2 секунды аудио в одном окне
PREDICT_EVERY = 4            # предсказание не чаще, чем раз в 4 окна
GATE_RMS = float(os.environ.get("KERA_WAKE_GATE_RMS", "800"))  # ниже — тишина

IS_MAC = platform.system() == "Darwin"
MAIN_SCRIPT = os.path.join(BASE_DIR, "main.py")
# main.py запускаем тем же питоном, что и wakeword, но на Linux у проекта
# обычно есть свой venv — предпочитаем его, как было и раньше.
VENV_PYTHON = os.path.join(BASE_DIR, "venv", "bin", "python3")
PYTHON_BIN = sys.executable if IS_MAC or not os.path.exists(VENV_PYTHON) else VENV_PYTHON


def make_model() -> WakeWordModel:
    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    so.inter_op_num_threads = 1
    return WakeWordModel(models=[MODEL_PATH], sess_options=so)


def _arecord_cmd():
    return ["arecord", "-q", "-D", LINUX_MIC, "-f", "S16_LE",
            "-r", "16000", "-c", "1", "-t", "raw"]


def _rms(frame):
    return float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))


def _wav_bytes(samples: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def _dump_trigger(samples: np.ndarray) -> None:
    """Сохраняет 2 секунды, на которых сработал вейворд — для разбора ложных."""
    if not WAKE_DUMP:
        return
    try:
        folder = os.path.join(BASE_DIR, "wake_dumps")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, time.strftime("wake-%Y%m%d-%H%M%S.wav"))
        with open(path, "wb") as f:
            f.write(_wav_bytes(samples))
    except Exception as e:
        print(f"[wakeword] dump failed: {e}")


def _verify_with_stt(samples: np.ndarray) -> bool:
    """Второй фильтр: прогоняем 2 секунды через STT и ищем «Кэра».

    Вейворд-модель дешёвая и ловит похожие звуки; STT точнее. Если сервер
    недоступен — не блокируем пробуждение (fail-open).
    """
    if not WAKE_VERIFY:
        return True
    try:
        import requests

        r = requests.post(
            STT_URL,
            files={"file": ("wake.wav", _wav_bytes(samples), "audio/wav")},
            timeout=10,
        )
        text = (r.json().get("text") or "").strip()
    except Exception as e:
        print(f"[wakeword] verify failed, allow: {e}")
        return True
    print(f"[wakeword] verify text: {text!r}")
    return bool(WAKE_RE.search(text))


def wait_for_wakeword_linux() -> float:
    model = make_model()
    proc = subprocess.Popen(_arecord_cmd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    frames = deque(maxlen=CHUNK_FRAMES)
    rms_hist = deque(maxlen=CHUNK_FRAMES)
    step = 0
    hits = 0
    try:
        while True:
            buf = proc.stdout.read(FRAME_BYTES)
            if len(buf) < FRAME_BYTES:
                err = proc.stderr.read().decode(errors="ignore").strip()
                raise RuntimeError(
                    f"arecord остановился (устройство {LINUX_MIC}): {err or 'нет вывода'}"
                )
            frame = np.frombuffer(buf, dtype=np.int16)
            frames.append(frame)
            rms_hist.append(_rms(frame))
            if len(frames) < CHUNK_FRAMES:
                continue  # копим первые 2 секунды
            step += 1
            if step % PREDICT_EVERY:
                continue
            if GATE_RMS and max(rms_hist) < GATE_RMS:
                hits = 0
                continue  # тишина, модель не трогаем
            scores = model.predict(np.concatenate(list(frames)))
            conf = float(scores.get(MODEL_NAME, 0.0))
            # Одиночный всплеск score на речи из телевизора/музыки — не повод
            # просыпаться: ждём CONFIRM подряд высоких предсказаний.
            if conf >= THRESHOLD:
                hits += 1
                if hits >= CONFIRM:
                    chunk = np.concatenate(list(frames))
                    _dump_trigger(chunk)
                    if _verify_with_stt(chunk):
                        return conf
                    hits = 0
            else:
                hits = 0
    finally:
        proc.terminate()
        proc.wait()


# ---------- macOS: WakeWordListener ----------
async def wait_for_wakeword_mac() -> float:
    from livekit.wakeword import WakeWordListener

    model = make_model()
    async with WakeWordListener(model, threshold=THRESHOLD, debounce=DEBOUNCE) as listener:
        detection = await listener.wait_for_detection()
        return detection.confidence


def _say_offline() -> None:
    """Озвучивает отсутствие интернета, не трогая Spotify."""
    try:
        from audio import speak

        speak("Отсутствует подключение к интернету", pause_spotify=False)
    except Exception as e:
        print(f"[wakeword] не смогла озвучить offline: {e}")


def _network_ok() -> bool:
    if not NET_CHECK_ENABLED:
        return True
    return check_url(NET_CHECK_URL, NET_CHECK_TIMEOUT)


def run_main_script():
    try:
        subprocess.run([PYTHON_BIN, MAIN_SCRIPT, "--single-turn"])
    except Exception as e:
        print(f"[wakeword] не получилось запустить main.py: {e}")


async def main_mac():
    print("Жду 'Кэра'...")
    display.state("idle")
    while True:
        try:
            conf = await wait_for_wakeword_mac()
            print(f"Finaly Heard! (conf={conf:.2f})")
            if not _network_ok():
                print("[wakeword] нет сети — сообщаю")
                await asyncio.to_thread(_say_offline)
                display.state("idle")
                await asyncio.sleep(DEBOUNCE)
                continue
            display.state("listening")
            await asyncio.to_thread(run_main_script)
            display.state("idle")
            print("Жду 'Кэра'...")
        except Exception as e:
            # микрофон/модель могут отвалиться — ждём и пробуем снова,
            # вместо того чтобы уходить в рестарт-луп systemd
            print(f"[wakeword error] {e}")
            display.state("error")
            await asyncio.sleep(3)
            display.state("idle")


def main_linux():
    print(f"Жду 'Кэра'... (микрофон {LINUX_MIC}, threshold={THRESHOLD}, confirm={CONFIRM})")
    display.state("idle")
    while True:
        try:
            conf = wait_for_wakeword_linux()
            print(f"Finaly Heard! (conf={conf:.2f})")
            if not _network_ok():
                print("[wakeword] нет сети — сообщаю")
                _say_offline()
                display.state("idle")
                time.sleep(DEBOUNCE)
                continue
            display.state("listening")
            run_main_script()
            display.state("idle")
            time.sleep(DEBOUNCE)  # не ловим хвост собственного ответа/музыки
            print("Жду 'Кэра'...")
        except Exception as e:
            print(f"[wakeword error] {e}")
            display.state("error")
            time.sleep(3)
            display.state("idle")


def debug_scores():
    """Печатает score модели и rms — чтобы подобрать THRESHOLD и GATE_RMS.
    Работает только на Linux: читает микрофон через arecord."""
    model = make_model()
    proc = subprocess.Popen(_arecord_cmd(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frames = deque(maxlen=CHUNK_FRAMES)
    best = 0.0
    rms_max = 0.0
    t0 = time.time()
    try:
        while True:
            buf = proc.stdout.read(FRAME_BYTES)
            if len(buf) < FRAME_BYTES:
                print("arecord остановился")
                return
            frame = np.frombuffer(buf, dtype=np.int16)
            rms_max = max(rms_max, _rms(frame))
            frames.append(frame)
            if len(frames) < CHUNK_FRAMES:
                continue
            scores = model.predict(np.concatenate(list(frames)))
            best = max(best, max((float(v) for v in scores.values()), default=0.0))
            if time.time() - t0 >= 0.5:
                print(f"rms_max={rms_max:7.0f}  score_max={best:.3f}  scores={scores}")
                best, rms_max, t0 = 0.0, 0.0, time.time()
    finally:
        proc.terminate()
        proc.wait()


if __name__ == "__main__":
    try:
        if "--debug" in sys.argv:
            if IS_MAC:
                print("Режим --debug работает только на Linux: нужен arecord.")
            else:
                debug_scores()
        elif IS_MAC:
            asyncio.run(main_mac())
        else:
            main_linux()
    except KeyboardInterrupt:
        pass
