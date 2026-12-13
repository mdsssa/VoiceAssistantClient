import os
import re

import telebot
from dotenv import load_dotenv

import display
from main import ask_llm
from numbers_ru import digits_to_words
from prompts import TELEGRAM_PROMPT


load_dotenv()

bot = telebot.TeleBot(str(os.environ.get("BOT_TOKEN")))

history = [{"role": "system", "content": TELEGRAM_PROMPT}]

EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF"
    "\uFE0F\u200D\u20E3]"
)


def tidy(text: str) -> str:
    """Убирает эмодзи и лишние пробелы, даже если модель их добавила."""
    if not text:
        return ""
    text = EMOJI_RE.sub("", text)
    text = digits_to_words(text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@bot.message_handler()
def handler(message):
    if not message.text:
        return
    display.state("thinking")
    try:
        reply = tidy(ask_llm(message.text, history))
        if reply:
            bot.reply_to(message, reply.replace("**", "*"), parse_mode="Markdown")
    except Exception as e:
        # сеть/LLM/разметка не должны останавливать polling
        print(f"[telegrambot error] {e}")
    finally:
        display.state("idle")


if __name__ == "__main__":
    bot.polling()
