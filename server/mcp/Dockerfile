# MCP-сервер поиска по базе знаний (kb/).
# Образ общий для контейнеров kb и dojo.

# Собирается из КОРНЯ проекта (context: . в docker-compose.yml): код берётся из
# нескольких папок. Что попадает в сборку — белый список в .dockerignore.

FROM python:3.11-slim

WORKDIR /app

# Индекс PyPI. Пустое значение — идём на pypi.org напрямую. Адрес внутреннего
# зеркала задаётся в .env, оттуда его прокидывает docker-compose.yml: в
# репозитории ему не место, у каждой площадки он свой.
# Хвост /simple обязателен: без него pip получит 404
ARG PIP_INDEX_URL=""
# Заполнять, только если у зеркала сертификат внутреннего УЦ: тогда pip
# перестанет проверять TLS для этого хоста
ARG PIP_TRUSTED_HOST=""

# Зависимости отдельным слоем: правки кода не тянут переустановку пакетов
COPY server/mcp/requirements.txt ./
RUN pip install --no-cache-dir \
    ${PIP_INDEX_URL:+--index-url "$PIP_INDEX_URL"} \
    ${PIP_TRUSTED_HOST:+--trusted-host "$PIP_TRUSTED_HOST"} \
    -r requirements.txt

COPY server/mcp/kb/ ./kb/
# Выгрузка Confluence и Jira живёт здесь же: на сервере не нужен Python, всё
# запускается через docker compose exec kb
COPY server/export/confluence/ ./confluence/
COPY server/export/jira/ ./jira/
# Автономный скрипт release notes: тест сверяет его документ с серверным
COPY pc/tools/ ./tools/

# Внутри контейнера localhost - это сам контейнер, а не хост.
# Соседние сервисы доступны по именам из compose.
ENV KB_OLLAMA_URL=http://ollama:11434/v1 \
    KB_QDRANT_URL=http://qdrant:6333 \
    KB_HOST=0.0.0.0 \
    KB_PORT=8010 \
    PYTHONUNBUFFERED=1

EXPOSE 8010

CMD ["python", "-m", "kb.server"]
