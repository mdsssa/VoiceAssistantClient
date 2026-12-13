"""Преобразование цифр в русские слова для TTS.

Silero не умеет читать числа, поэтому перед синтезом любые цифры в тексте
заменяются словами: «7.42» -> «семь точка сорок два», «07:30» -> «семь тридцать»,
«-5» -> «минус пять», «25%» -> «двадцать пять процентов».
"""

import re

ONES_M = ("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
ONES_F = ("ноль", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
TEENS = (
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
)
TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят",
        "семьдесят", "восемьдесят", "девяносто")
HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот",
            "шестьсот", "семьсот", "восемьсот", "девятьсот")


def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def _triad(n: int, feminine: bool = False) -> list[str]:
    words: list[str] = []
    if n >= 100:
        words.append(HUNDREDS[n // 100])
        n %= 100
    if 10 <= n <= 19:
        words.append(TEENS[n - 10])
    else:
        if n >= 20:
            words.append(TENS[n // 10])
            n %= 10
        if n:
            words.append((ONES_F if feminine else ONES_M)[n])
    return words


def int_to_words(number: int) -> str:
    if number == 0:
        return "ноль"
    parts: list[str] = []
    if number < 0:
        parts.append("минус")
        number = -number

    units = (
        (10**9, ("миллиард", "миллиарда", "миллиардов"), False),
        (10**6, ("миллион", "миллиона", "миллионов"), False),
        (10**3, ("тысяча", "тысячи", "тысяч"), True),
    )
    for value, forms, feminine in units:
        if number >= value:
            count, number = divmod(number, value)
            parts.extend(_triad(count, feminine))
            parts.append(_plural(count, *forms))
    parts.extend(_triad(number))
    return " ".join(p for p in parts if p)


def _fraction_words(fraction: str) -> str:
    # «82,77» читаем как «восемьдесят два точка семьдесят семь»,
    # но «0,05» — по цифрам, иначе потеряется ведущий ноль.
    if fraction.startswith("0") or len(fraction) > 3:
        return " ".join(ONES_M[int(d)] for d in fraction)
    return int_to_words(int(fraction))


def _number_words(raw: str) -> str:
    raw = raw.replace(",", ".")
    sign = ""
    if raw.startswith("-"):
        sign = "минус "
        raw = raw[1:]
    if "." in raw:
        whole, fraction = raw.split(".", 1)
        return sign + int_to_words(int(whole)) + " точка " + _fraction_words(fraction)
    return sign + int_to_words(int(raw))


def _time_words(match: re.Match) -> str:
    hours = int(match.group(1))
    minutes = int(match.group(2))
    if minutes == 0:
        return f"{int_to_words(hours)} ноль ноль"
    if minutes < 10:
        return f"{int_to_words(hours)} ноль {int_to_words(minutes)}"
    return f"{int_to_words(hours)} {int_to_words(minutes)}"


def _percent_words(match: re.Match) -> str:
    value = int(match.group(1))
    return f"{int_to_words(value)} {_plural(value, 'процент', 'процента', 'процентов')}"


def digits_to_words(text: str) -> str:
    """Заменяет цифры в тексте на слова, сохраняя пунктуацию."""
    if not text or not re.search(r"\d", text):
        return text

    text = text.replace("°C", " градусов").replace("°С", " градусов")
    text = re.sub(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", _time_words, text)
    text = re.sub(r"(?<![\w.])(\d+)\s*%", _percent_words, text)
    text = re.sub(r"(?<![\w.])-?\d+(?:[.,]\d+)?(?![\w])", lambda m: _number_words(m.group(0)), text)
    return text


if __name__ == "__main__":
    for sample in (
        "Сейчас 7.42 и -5 градусов, влажность 25%",
        "Будильник на 07:30",
        "В 2026 году, 3 тысячи рублей",
        "Таймер на 5 минут",
    ):
        print(sample, "->", digits_to_words(sample))
