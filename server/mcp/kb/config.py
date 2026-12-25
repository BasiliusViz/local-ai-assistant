"""Настройки поиска по базе знаний. Всё переопределяется переменными окружения."""

import os
from pathlib import Path


def _env_files():
    """Где искать .env: в корне проекта (папка с docker-compose.yml), потом рядом с запуском."""
    for folder in Path(__file__).resolve().parents:
        if (folder / "docker-compose.yml").is_file():
            yield folder / ".env"
            break
    yield Path.cwd() / ".env"


def _load_env_file() -> None:
    """Подтянуть .env из корня проекта, если скрипт запущен вне контейнера.

    В контейнере переменные приходят от docker-compose, и файла там нет — эта
    функция просто ничего не найдёт. А при запуске руками с рабочей машины
    (kb/report.py и прочие) читать настройки больше неоткуда.

    Уже заданные переменные окружения не перетираются: они важнее файла.
    """
    for env_file in _env_files():
        if not env_file.exists():
            continue
        try:
            lines = env_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        return


_load_env_file()


def _env(name: str, fallback: str, default: str) -> str:
    """Переменная с префиксом KB_, иначе та же без префикса, иначе умолчание.

    Внутри контейнера всё приходит как KB_*: их подставляет docker-compose,
    отделяя настройки поиска от настроек остального стека. А в .env те же
    значения лежат под именами без префикса (OLLAMA_URL, GEN_MODEL) — и когда
    скрипт запускают руками с рабочей машины, KB_* просто нет.

    Без этого запаса kb/report.py и подобные молча брали умолчание
    http://localhost:11434 и стучались в собственную машину вместо сервера
    с моделью.
    """
    value = os.getenv(name)
    if value is not None and value.strip():
        return value
    value = os.getenv(fallback)
    if value is not None and value.strip():
        return value
    return default


# Ollama. Обращаемся по OpenAI-совместимому /v1, а не /api/*:
# впереди переезд на vLLM, и так менять придётся только базовый URL.
OLLAMA_URL = _env("KB_OLLAMA_URL", "OLLAMA_URL", "http://localhost:11434/v1").strip().rstrip("/")
EMBED_MODEL = _env("KB_EMBED_MODEL", "EMBED_MODEL", "bge-m3")
EMBED_DIM = 1024

# Ключ доступа к Ollama. У самой Ollama аутентификации нет, но в проде она
# обычно стоит за прокси или за OpenAI-совместимым шлюзом (vLLM, LiteLLM),
# который ключ требует. Пусто - заголовок не отправляется вовсе.
OLLAMA_API_KEY = _env("KB_OLLAMA_API_KEY", "OLLAMA_API_KEY", "").strip()
# Разные шлюзы ждут ключ по-разному: Bearer - стандарт OpenAI-совместимых,
# x-api-key встречается у прокси-серверов
OLLAMA_AUTH_HEADER = _env("KB_OLLAMA_AUTH_HEADER", "OLLAMA_AUTH_HEADER", "Authorization").strip()
# Пустой префикс — осмысленное значение (для x-api-key), поэтому здесь
# нельзя использовать _env: он считает пустую строку отсутствием
OLLAMA_AUTH_PREFIX = os.getenv(
    "KB_OLLAMA_AUTH_PREFIX", os.getenv("OLLAMA_AUTH_PREFIX", "Bearer ")
)


def auth_headers() -> dict[str, str]:
    """Заголовки авторизации к Ollama. Пустой словарь, если ключа нет."""
    if not OLLAMA_API_KEY:
        return {}
    return {OLLAMA_AUTH_HEADER: f"{OLLAMA_AUTH_PREFIX}{OLLAMA_API_KEY}"}


# Какое API дёргать: OpenAI-совместимое (/v1/embeddings, /v1/chat/completions)
# или родное для Ollama (/api/embed, /api/chat). Шлюзы иногда пробрасывают
# только одно из двух. По умолчанию OpenAI-совместимое — задел на переезд
# с Ollama на vLLM, где родного API нет вовсе.
OLLAMA_API = _env("KB_OLLAMA_API", "OLLAMA_API", "openai").strip().lower()

# База без /v1 — нужна для родных путей
OLLAMA_BASE = OLLAMA_URL[:-3] if OLLAMA_URL.endswith("/v1") else OLLAMA_URL
OLLAMA_BASE = OLLAMA_BASE.rstrip("/")


def embeddings_url() -> str:
    if OLLAMA_API == "native":
        return f"{OLLAMA_BASE}/api/embed"
    return f"{OLLAMA_BASE}/v1/embeddings"  # адрес в .env бывает и без /v1


def chat_url() -> str:
    if OLLAMA_API == "native":
        return f"{OLLAMA_BASE}/api/chat"
    return f"{OLLAMA_BASE}/v1/chat/completions"

# Qdrant
QDRANT_URL = _env("KB_QDRANT_URL", "QDRANT_URL", "http://localhost:6333")
COLLECTION = os.getenv("KB_COLLECTION", "knowledge")
DENSE_VECTOR = "dense"

# Поиск. Сколько фрагментов отдаём модели по умолчанию и максимум.
# Фрагмент документации — до 1500 символов, то есть примерно 500 токенов:
# восемь штук это уже около 4000 токенов промпта. Больше поднимать опасно,
# пока окно контекста узкое — обрывы ответов начинаются именно отсюда.
DEFAULT_TOP_K = 8
MAX_TOP_K = 25

# Порог релевантности. Dense-поиск возвращает результат ВСЕГДА, даже на
# «рецепт борща» — без отсечки модель получит мусор и начнёт по нему отвечать.
# Замерено на testdocs (bge-m3, cosine): релевантные 0.57-0.65,
# посторонние 0.27-0.42. 0.48 — середина зазора.
# ПЕРЕПРОВЕРИТЬ после заливки реальных данных: на большом корпусе разделение
# всегда хуже, чем на трёх файлах.
MIN_SCORE = float(os.getenv("KB_MIN_SCORE", "0.48"))

EXPAND_MODEL = _env("KB_EXPAND_MODEL", "GEN_MODEL", "qwen3:8b")

# Чанк отдаётся целиком в обоих режимах. Обрезка в concise была ошибкой:
# экономила копейки контекста, а модель копировала обрубок в ответ.
# Режимы различаются только полнотой метаданных.

HTTP_TIMEOUT = 60.0
