"""Проверка доступности интернета для индикации «нет сети» на матрице.

Демон периодически стучится в URL (по умолчанию — сервер LLM) и переключает
состояние `offline`. Проверка идёт в фоновом потоке и не блокирует рендер.
"""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request


def default_check_url(provider: str) -> str:
    """URL для проверки сети по провайдеру LLM."""
    provider = (provider or "").strip().lower()
    if provider == "deepseek":
        return "https://api.deepseek.com/v1/models"
    if provider == "groq":
        return "https://api.groq.com/openai/v1/models"
    return ""


def check_url(url: str, timeout: float = 6.0) -> bool:
    """True, если до сервера есть сеть. Любой HTTP-ответ считается успехом."""
    request = urllib.request.Request(
        url, method="GET", headers={"User-Agent": "kera-display"}
    )
    try:
        with urllib.request.urlopen(request, timeout=max(0.5, float(timeout))):
            return True
    except urllib.error.HTTPError:
        return True  # сервер ответил (401/404 и т.п.) — сеть работает
    except Exception:
        return False


class NetworkMonitor:
    def __init__(self, url: str, interval: float = 10.0, timeout: float = 3.0, fail_threshold: int = 2):
        self.url = url
        self.interval = max(1.0, float(interval))
        self.timeout = max(0.5, float(timeout))
        self.fail_threshold = max(1, int(fail_threshold))
        self.offline = False
        self._fails = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def probe(self) -> bool:
        return check_url(self.url, self.timeout)

    def _run(self, on_change) -> None:
        while not self._stop.is_set():
            ok = self.probe()
            if ok:
                self._fails = 0
                if self.offline:
                    self.offline = False
                    print("[net] связь восстановлена")
                    on_change(False)
            else:
                self._fails += 1
                if not self.offline and self._fails >= self.fail_threshold:
                    self.offline = True
                    print(f"[net] нет связи с {self.url}")
                    on_change(True)
            self._stop.wait(self.interval)

    def start(self, on_change) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(on_change,), name="kera-netcheck", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
