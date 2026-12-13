import time

from ddgs import DDGS


def web_search(query: str, max_results: int = 5) -> str:
    """Возвращает короткую сводку результатов поиска в виде текста для модели."""
    results = None
    last_error = ""
    for attempt in range(3):
        try:
            results = DDGS().text(
                query,
                region="ru-ru",
                safesearch="moderate",
                max_results=max_results,
            )
            if results:
                break
        except Exception as e:  # DDG нестабилен: лимиты, таймауты, смена вёрстки
            last_error = str(e)
            time.sleep(1 + attempt)

    if results is None:
        return f"Поиск не удался: {last_error or 'нет ответа'}"

    if not results:
        return "Ничего не найдено."

    lines = []
    for i, r in enumerate(results, 1):
        title = (r.get("title") or "").strip()
        body = (r.get("body") or "").strip()
        if len(body) > 350:
            body = body[:350].rsplit(" ", 1)[0] + "…"
        lines.append(f"{i}. {title}: {body}")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    print(web_search(" ".join(sys.argv[1:]) or "test"))
