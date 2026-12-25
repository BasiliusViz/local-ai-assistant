"""Эмбеддинги из vLLM по OpenAI-совместимому /v1/embeddings.

Критично: модель обязана совпадать с той, которой индексировали
(kb/doc_index.py, bge-m3). Иначе векторы окажутся из разных пространств
и поиск будет возвращать шум, не падая с ошибкой.

Зовут все индексаторы (*_index.py) и поиск (*retriever.py).
"""

import httpx

from kb import config


class EmbedError(RuntimeError):
    """Эмбеддер не ответил; текст ошибки — что проверить в .env."""
    pass


def embed(text: str) -> list[float]:
    """Вектор для одной строки."""
    return embed_batch([text])[0]


def embed_batch(texts: list[str]) -> list[list[float]]:
    """Векторы для нескольких строк, в том же порядке."""
    if not texts:
        return []

    if not config.EMBED_URL:
        raise EmbedError("Адрес эмбеддера не задан: впишите VLLM_EMBED_URL в .env")
    url = f"{config.EMBED_URL}/embeddings"
    try:
        resp = httpx.post(
            url,
            json={"model": config.EMBED_MODEL, "input": texts},
            headers=config.EMBED_HEADERS,
            timeout=config.HTTP_TIMEOUT,
        )
        if resp.status_code in (401, 403):
            raise EmbedError(
                f"{resp.status_code}: доступ к {url} не разрешён. "
                "Проверьте в .env VLLM_EMBED_API_KEY; если шлюз ждёт ключ в другом "
                "заголовке — VLLM_EMBED_AUTH_HEADER и VLLM_EMBED_AUTH_PREFIX "
                "(для x-api-key префикс должен быть пустым)"
            )
        if resp.status_code == 404:
            raise EmbedError(
                f"404: пути {url} нет, либо на сервере нет модели {config.EMBED_MODEL}. "
                "Проверьте VLLM_EMBED_URL и VLLM_EMBED_MODEL в .env"
            )
        if resp.status_code >= 400:
            # Тело ответа — главное: там причина («input length exceeds the
            # context length» и т. п.). Без него 400 не отличить от 400
            longest = max(len(t) for t in texts)
            raise EmbedError(
                f"{resp.status_code} от {url}: {resp.text[:300].strip()} "
                f"(в запросе {len(texts)} строк, самая длинная — {longest} символов)"
            )
    except httpx.HTTPError as e:
        raise EmbedError(
            f"Не удалось получить эмбеддинги с {url}: {e}. "
            f"Проверьте доступность сервера и что модель "
            f"{config.EMBED_MODEL} на нём есть."
        ) from e

    payload = resp.json()
    vectors = [item["embedding"] for item in payload.get("data", [])]

    if len(vectors) != len(texts):
        raise EmbedError(
            f"Эмбеддер вернул {len(vectors)} векторов на {len(texts)} строк"
        )

    got = len(vectors[0])
    if got != config.EMBED_DIM:
        raise EmbedError(
            f"Размерность вектора {got}, а коллекция ждёт {config.EMBED_DIM}. "
            f"Похоже, модель эмбеддингов не та, которой индексировали."
        )

    return vectors


if __name__ == "__main__":
    v = embed("проверка")
    print(f"OK, размерность: {len(v)}")
