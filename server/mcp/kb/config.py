"""Настройки поиска по базе знаний. Всё переопределяется переменными окружения.

Своей команды нет: отсюда берут настройки все модули kb. Значения приходят из .env через
docker-compose.yml, при запуске без контейнера — прямо из .env.
"""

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


def _env(name: str, *fallbacks: str, default: str = "") -> str:
    """Первая непустая из переменных, иначе умолчание.

    Внутри контейнера всё приходит как KB_*: их подставляет docker-compose. В .env те же
    значения лежат под именами VLLM_* — и когда скрипт запускают руками с рабочей машины,
    KB_* просто нет. Без запаса он стучался бы в собственную машину вместо сервера с моделью.
    """
    for key in (name, *fallbacks):
        value = os.getenv(key)
        if value is not None and value.strip():
            return value
    return default


def _env_set(*names: str, default: str) -> str:
    """Первая ЗАДАННАЯ переменная, даже пустая: у префикса пустая строка — осмысленное
    значение (для x-api-key), и подменять её на Bearer нельзя. У ключа пустая строка — «без
    ключа»: иначе ключ модели ушёл бы на чужой эмбеддер. Так же читает docker-compose.yml."""
    return next((os.environ[n] for n in names if n in os.environ), default)


def with_v1(url: str) -> str:
    """Адрес с /v1 на конце: в .env его пишут и так и так."""
    url = url.strip().rstrip("/")
    return url if not url or url.endswith("/v1") else f"{url}/v1"


def _auth(key: str, header: str, prefix: str) -> dict[str, str]:
    """Заголовок с ключом. Пустой словарь, если ключа нет."""
    return {header.strip(): f"{prefix}{key.strip()}"} if key.strip() else {}


# Эмбеддер и модель — vLLM, OpenAI-совместимый /v1. Адреса раздельные: это разные серверы.
# Разные шлюзы ждут ключ по-разному: Bearer — стандарт, x-api-key — у прокси.
# OLLAMA_* — запас для старых .env, как в docker-compose.yml.
EMBED_URL = with_v1(_env("KB_EMBED_URL", "VLLM_EMBED_URL"))
EMBED_MODEL = _env("KB_EMBED_MODEL", "VLLM_EMBED_MODEL", default="bge-m3")
EMBED_DIM = 1024
EMBED_HEADERS = _auth(
    _env_set("KB_EMBED_API_KEY", "VLLM_EMBED_API_KEY", "VLLM_API_KEY", "OLLAMA_API_KEY", default=""),
    _env("KB_EMBED_AUTH_HEADER", "VLLM_EMBED_AUTH_HEADER", "VLLM_AUTH_HEADER", "OLLAMA_AUTH_HEADER",
         default="Authorization"),
    _env_set("KB_EMBED_AUTH_PREFIX", "VLLM_EMBED_AUTH_PREFIX", "VLLM_AUTH_PREFIX", "OLLAMA_AUTH_PREFIX",
             default="Bearer "),
)

# Модель нужна только отчёту по уязвимостям (kb/report.py --advice). Поиск её не вызывает
LLM_URL = with_v1(_env("KB_LLM_URL", "VLLM_URL"))
LLM_MODEL = _env("KB_LLM_MODEL", "VLLM_MODEL")  # пусто — первая из /v1/models
LLM_HEADERS = _auth(
    _env_set("KB_LLM_API_KEY", "VLLM_API_KEY", "OLLAMA_API_KEY", default=""),
    _env("KB_LLM_AUTH_HEADER", "VLLM_AUTH_HEADER", "OLLAMA_AUTH_HEADER", default="Authorization"),
    _env_set("KB_LLM_AUTH_PREFIX", "VLLM_AUTH_PREFIX", "OLLAMA_AUTH_PREFIX", default="Bearer "),
)

# Qdrant
QDRANT_URL = _env("KB_QDRANT_URL", "QDRANT_URL", default="http://localhost:6333")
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

# Чанк отдаётся целиком в обоих режимах. Обрезка в concise была ошибкой:
# экономила копейки контекста, а модель копировала обрубок в ответ.
# Режимы различаются только полнотой метаданных.

HTTP_TIMEOUT = 60.0
