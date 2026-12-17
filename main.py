import argparse
import json
import os
import re
import tempfile
from datetime import datetime
from difflib import SequenceMatcher

import numpy as np
import requests
import sounddevice as sd
import soundfile as sf
from dotenv import load_dotenv

from audio import play_sound, speak
import display
from prompts import VOICE_PROMPT
from recipes import search_and_send_recipe
from spotifyConnect import (
    play_music,
    pause_music,
    resume_music,
    skip_track,
    previous_music_track,
    change_volume,
    seek_track,
    start_my_wave,
    whats_playing,
    like_current_track,
)
from timers import set_timer, set_alarm, cancel_all_timers, list_timers
from tools import tools
from weather import get_weather
from web_search import web_search


load_dotenv()

AVAILABLE_FUNCTIONS = {
    "get_weather": get_weather,
    "play_music": play_music,
    "pause_music": pause_music,
    "resume_music": resume_music,
    "skip_track": skip_track,
    "previous_music_track": previous_music_track,
    "change_volume": change_volume,
    "seek_track": seek_track,
    "whats_playing": whats_playing,
    "like_current_track": like_current_track,
    "start_my_wave": start_my_wave,
    "search_and_send_recipe": search_and_send_recipe,
    "set_timer": set_timer,
    "set_alarm": set_alarm,
    "cancel_all_timers": cancel_all_timers,
    "list_timers": list_timers,
    "web_search": web_search,
}

SERVER = "localhost"
STT_URL = f"http://{SERVER}:8001/transcribe"
SAMPLE_RATE = 16000


LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "local")
if LLM_PROVIDER == "groq":
    LLM_URL = "https://api.groq.com/openai/v1/chat/completions"
    LLM_MODEL = "openai/gpt-oss-120b"
    LLM_HEADERS = {"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}
elif LLM_PROVIDER in {"deepseek", "openai", "custom"}:
    # Любой OpenAI-совместимый API: DeepSeek, GigaChat-прокси, OpenRouter и т.п.
    default_url = (
        "https://api.deepseek.com/v1/chat/completions"
        if LLM_PROVIDER == "deepseek"
        else ""
    )
    LLM_URL = os.environ.get("LLM_URL", "").strip() or default_url
    LLM_MODEL = os.environ.get("LLM_MODEL", "").strip() or (
        "deepseek-flash" if LLM_PROVIDER == "deepseek" else None
    )
    LLM_HEADERS = {"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"}
    if not LLM_URL:
        raise RuntimeError("LLM_PROVIDER=openai/custom требует LLM_URL")
else:
    LLM_URL = os.environ.get("LOCAL_LLM_URL", f"http://{SERVER}:8002/v1/chat/completions")
    LLM_MODEL = None
    LLM_HEADERS = {}


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SOUND_LISTENING_START = os.path.join(BASE_DIR, "sounds", "readyToListenV2.mp3")
SOUND_LISTENING_END = os.path.join(BASE_DIR, "sounds", "listeningEndV2.mp3")


HISTORY_LIMIT = 30


def _make_vad():
    """WebRTC VAD: отличает речь от шума, не завязываясь на громкость."""
    if os.environ.get("KERA_VAD", "1").strip().lower() in {"0", "false", "no", "off"}:
        return None
    try:
        import webrtcvad

        return webrtcvad.Vad(int(os.environ.get("KERA_VAD_MODE", "1")))
    except Exception as e:
        print(f"[record] VAD недоступен, работаю по громкости: {e}")
        return None


def record_until_silence(threshold=1500, silence_duration=None, max_duration=15):
    """Пишет звук, пока не наступит тишина после того, как человек начал говорить.

    По умолчанию используется WebRTC VAD: он смотрит на признаки речи, а не
    только на громкость, поэтому гул, музыка и шум не держат запись открытой.
    Если webrtcvad не установлен — откат на старую схему по громкости.
    """
    display.state("listening")
    if silence_duration is None:
        silence_duration = float(os.environ.get("KERA_SILENCE", "2.0"))
    was_playing = pause_music()

    vad = _make_vad()
    chunk_size = 480 if vad is not None else 1024  # 30 мс для VAD, 64 мс для громкости
    frames = []
    silence_chunks = 0
    speech_hits = 0
    silence_limit = int(SAMPLE_RATE / chunk_size * silence_duration)
    max_chunks = int(SAMPLE_RATE / chunk_size * max_duration)
    started_speaking = False

    stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='int16')
    stream.start()
    play_sound(SOUND_LISTENING_START, blocking=False)

    try:
        for _ in range(max_chunks):
            data, _ = stream.read(chunk_size)
            frames.append(data.copy())
            volume = np.abs(data).mean()
            display.level(min(1.0, volume / 8000.0))

            if vad is not None:
                is_speech = vad.is_speech(data.astype(np.int16).tobytes(), SAMPLE_RATE)
                if is_speech:
                    speech_hits += 1
                    silence_chunks = 0
                else:
                    speech_hits = 0
                    if started_speaking:
                        silence_chunks += 1
                if not started_speaking and speech_hits >= 3:
                    started_speaking = True
                if started_speaking and silence_chunks >= silence_limit:
                    break
            else:
                if volume > threshold:
                    started_speaking = True
                    silence_chunks = 0
                elif started_speaking:
                    silence_chunks += 1
                    if silence_chunks > silence_limit:
                        break
    finally:
        stream.stop()
        stream.close()
        if was_playing:
            resume_music()

    if not started_speaking:
        return None

    return np.concatenate(frames, axis=0)


def transcribe(audio) -> str:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        sf.write(f.name, audio, SAMPLE_RATE)
        path = f.name
    try:
        with open(path, 'rb') as f:
            r = requests.post(STT_URL, files={'file': f})
        text = r.json().get("text", "")
    finally:
        os.remove(path)
    print(text)
    return text


def trim_history(history):
    """Оставляет system-сообщение + последние HISTORY_LIMIT сообщений.

    Срез не должен начинаться с tool-сообщения: иначе получается «tool без
    tool_call», и некоторые LLM-серверы отвечают ошибкой.
    """
    system = history[0]
    rest = history[1:]
    if len(rest) > HISTORY_LIMIT:
        rest = rest[-HISTORY_LIMIT:]
    while rest and rest[0].get("role") != "user":
        rest.pop(0)
    return [system] + rest


def _build_payload(messages, max_tokens, use_tools=True) -> dict:
    payload = {
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    if use_tools:
        payload["tools"] = tools
    # DeepSeek по умолчанию думает (thinking=high): это медленно и дорого.
    # Для голосового ассистента выключаем, если явно не попросили обратное.
    thinking = os.environ.get("LLM_THINKING", "").strip().lower()
    if LLM_PROVIDER == "deepseek" and not thinking:
        thinking = "disabled"
    if thinking:
        payload["thinking"] = {"type": thinking}
    if LLM_MODEL:
        payload["model"] = LLM_MODEL
    return payload


def _chat(messages, max_tokens, use_tools=True) -> dict:
    """Один запрос к LLM. Всегда возвращает message, даже если ответ странный."""
    try:
        r = requests.post(
            LLM_URL,
            headers=LLM_HEADERS,
            json=_build_payload(messages, max_tokens, use_tools),
            timeout=float(os.environ.get("LLM_TIMEOUT", "45")),
        )
    except requests.RequestException as e:
        print(f"[llm] запрос не дошёл: {e}")
        return {"content": "Произошла неизвестная ошибка"}
    print(f"DEBUG LLM raw response: {r.status_code} {r.text}")
    try:
        data = r.json()
    except ValueError:
        return {"content": "Произошла неизвестная ошибка"}
    if data.get("choices"):
        return data["choices"][0]["message"]
    return data.get("message") or {"content": "Произошла неизвестная ошибка"}


MONTHS_RU = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def _dated_user(text: str) -> str:
    """Добавляет к сообщению пользователя текущую дату и время.

    Важно держать системный промпт неизменным: DeepSeek кэширует только
    совпадающие префиксы, и меняющаяся дата в system ломала бы кэш каждый раз.
    """
    now = datetime.now()
    return (
        f"[Сейчас {now.day} {MONTHS_RU[now.month - 1]} {now.year}, {now:%H:%M} по Томску (UTC+7). "
        "Для свежих фактов используй web_search.]\n"
        + text
    )


SENTENCE_SPLIT = re.compile(r"(?<=[.!?])(?=\s|[А-ЯA-ZЁ]|$)")


def _dedup_reply(text: str) -> str:
    """Убирает повтор одного и того же блока предложений (типичный сбой малой модели)."""
    if not text:
        return text
    sentences = [s for s in SENTENCE_SPLIT.split(text) if s and s.strip()]
    n = len(sentences)
    for start in range(n):
        max_len = (n - start) // 2
        for length in range(max_len, 0, -1):
            first = " ".join(s.strip() for s in sentences[start:start + length])
            second = " ".join(s.strip() for s in sentences[start + length:start + 2 * length])
            if not first:
                continue
            if first == second or (
                len(first) > 40 and SequenceMatcher(None, first, second).ratio() >= 0.85
            ):
                text = " ".join(sentences[:start + length]).strip()
                break
        else:
            continue
        break
    return re.sub(r"[ \t]{2,}", " ", text).strip()


MAX_TOOL_CHARS = 1500


def _run_tool(call) -> str:
    fn_name = call["function"]["name"]
    try:
        fn_args = json.loads(call["function"]["arguments"] or "{}")
        result = str(AVAILABLE_FUNCTIONS[fn_name](**fn_args))
    except Exception as e:
        return f"Ошибка при вызове {fn_name}: {e}"
    # Длинный результат поиска раздувает контекст и валит локальную модель.
    if len(result) > MAX_TOOL_CHARS:
        result = result[:MAX_TOOL_CHARS].rsplit(" ", 1)[0] + "…"
    return result


SEARCH_HINTS = re.compile(
    r"(новост|курс|цен[аыу]|сколько стоит|что нового|событ|матч|счёт|счет|"
    r"расписан|релиз|выходит|кто так|что так|пробк|афиш|когда|где купить|"
    r"сегодня|вчера|завтра|сейчас|стоит ли|какой сейчас)",
    re.IGNORECASE,
)


def _needs_search(text: str) -> bool:
    """Запрос явно про свежие данные — ищем в интернете до ответа модели."""
    if re.search(r"погод|таймер|будильник|включи|поставь|пауза|громче|тише", text, re.I):
        return False
    return bool(SEARCH_HINTS.search(text))


def ask_llm(text, history) -> str:
    history.append({"role": "user", "content": _dated_user(text)})
    history[:] = trim_history(history)

    # Для явно «свежих» вопросов подкладываем результаты поиска сразу, чтобы
    # модель не пыталась отвечать по памяти даже без вызова функции.
    extra = None
    if _needs_search(text):
        try:
            extra = {
                "role": "system",
                "content": (
                    f"Свежие результаты веб-поиска по запросу «{text}»:\n{web_search(text)}\n"
                    "Ответь пользователю по этим данным. Если их мало — вызови web_search ещё раз."
                ),
            }
            print(f"[web_search preload] {text}: {len(extra['content'])} chars")
        except Exception as e:
            print(f"[web_search preload] {e}")

    message: dict = {}
    # До трёх раундов инструментов: поиск, потом уточнение, потом ответ.
    first_call = True
    for _ in range(3):
        if first_call and extra:
            messages = [history[0], extra] + history[1:]
        else:
            messages = history
        first_call = False
        message = _chat(messages, 300)
        calls = message.get("tool_calls") or []
        if not calls:
            break
        history.append(message)
        for call in calls:
            history.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": _run_tool(call),
            })
    else:
        # Модель зациклилась на инструментах — просим финальный ответ.
        message = _chat(history, 300)

    reply = (message.get("content") or "").strip().replace("Celsius", "")
    if extra and reply == "Произошла неизвестная ошибка":
        # Локальный сервер мог не принять лишнее system-сообщение — отвечаем без него.
        message = _chat(history, 300)
        reply = (message.get("content") or "").strip().replace("Celsius", "")
    if reply == "Произошла неизвестная ошибка":
        # Сервер мог отклонить tools/tool-сообщения или контекст переполнился.
        # Пробуем короткий запрос без инструментов.
        short = [history[0]] + [m for m in history[1:] if m.get("role") == "user"][-2:]
        message = _chat(short, 200, use_tools=False)
        reply = (message.get("content") or "").strip().replace("Celsius", "")
    if not reply:
        reminder = {"role": "user", "content": "Дай финальный ответ пользователю, кратко и по-русски."}
        extra = _chat(history + [reminder], 300)
        reply = (extra.get("content") or "").strip().replace("Celsius", "")
    if not reply:
        reply = "Не смогла ответить, попробуй переформулировать."
    reply = _dedup_reply(reply)
    history.append({"role": "assistant", "content": reply})
    print(message)
    return reply


def one_exchange(history):
    try:
        audio = record_until_silence()
        if audio is None:
            display.state("idle")
            return

        display.state("thinking")
        play_sound(SOUND_LISTENING_END)
        text = transcribe(audio)
        if not text.strip():
            display.state("idle")
            return

        reply = ask_llm(text, history)
        display.state("speaking")
        speak(reply)
        display.state("idle")
    except Exception as e:
        print(f"[voice error] {e}")
        display.state("error")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--single-turn", action="store_true")
    args = parser.parse_args()

    history = [{"role": "system", "content": VOICE_PROMPT}]

    if args.single_turn:
        one_exchange(history)
        return

    print("Кэра готова.")
    try:
        while True:
            input("Нажми Enter чтобы начать говорить...")
            one_exchange(history)
    except KeyboardInterrupt:
        print("\nПока!")


if __name__ == "__main__":
    main()
