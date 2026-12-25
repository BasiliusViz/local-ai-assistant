# Поставить сервер (Linux)

Делает один человек на команду. Пользователям — [INSTALL-LOCAL.md](INSTALL-LOCAL.md) и
[INSTALL-MCP.md](INSTALL-MCP.md).

**Узнать заранее:** адреса, имена и ключи модели и эмбеддера в vLLM; доступы только на чтение к
Confluence, Jira, Git, DefectDojo — тем, что нужны.

## 1. Что нужно

- Linux, Docker с Compose, Python 3.8+, git. Видеокарта не нужна.
- Модель и эмбеддер уже запущены в vLLM на других машинах: проект их не ставит.
- Место на диске под базу и копии кода.

```bash
docker compose version && python3 --version && git --version
```

**Нет интернета:** образы `python:3.11-slim` и `qdrant/qdrant` и пакеты Python должны быть доступны
через внутреннее зеркало; его адрес для пакетов — `PIP_INDEX_URL` в `.env`.

## 2. Папка и настройки

Склонировать репозиторий (или распаковать архив):

```bash
git clone АДРЕС-РЕПОЗИТОРИЯ local-ai && cd local-ai
```

```bash
cp -n .env.example .env && chmod 600 .env && nano .env
```

| Строка | Что вписать |
|---|---|
| `VLLM_URL`, `VLLM_MODEL` | адрес модели с `/v1` и её имя |
| `VLLM_API_KEY` | ключ, если он нужен |
| `VLLM_EMBED_URL`, `VLLM_EMBED_MODEL` | адрес эмбеддера с `/v1` и его имя |
| `QDRANT_DIR`, `DOCS_DIR`, `CODE_DIR`, `CB_DIR` | папки для базы, документов и кода |

Остальное можно заполнить позже: у каждой строки в файле есть объяснение.

## 3. Проверить модель и запустить

```bash
python3 server/checks/check_vllm.py --no-route
```

Ошибок нет — собрать и запустить. Первый раз сборка долгая:

```bash
docker compose up -d --build qdrant kb dojo code-graph
```

```bash
docker compose ps
```

## 4. Положить первые документы

Файлы `.md` или `.txt` — в папку `regulations` внутри `DOCS_DIR`, затем:

```bash
docker compose exec kb python -m kb.doc_index /docs/regulations --source regulations
```

Этого достаточно, чтобы поиск заработал. Остальные источники — по одному, когда нужны:

| Источник | Инструкция |
|---|---|
| Confluence | [server/export/confluence/README.md](../server/export/confluence/README.md) |
| Jira | [server/export/jira/README.md](../server/export/jira/README.md) |
| Код из Git | [server/export/repos/README.md](../server/export/repos/README.md) |
| DefectDojo | [server/export/README.md](../server/export/README.md) |

## 5. Проверить всё

Ничего не меняет, до 10 минут:

```bash
bash server/checks/check.sh
```

## 6. Включить обновление по расписанию

Сначала посмотреть, что поставится, потом поставить:

```bash
./server/schedule/install-timers.sh --dry-run
```

```bash
sudo ./server/schedule/install-timers.sh
```

## 7. Открыть доступ коллегам

**Входа по токену пока нет:** порт отвечает любому, кто до него достаёт. Поэтому брандмауэром:

| Порт | Кому открыть |
|---|---|
| 8010, 8011 | тем, кто пользуется ассистентом |
| 8013 | им же, если запущен граф релиза |
| 8012 | только AppSec: это уязвимости |
| 6333, 6334 | никому: это сама база |

Обычные правила `ufw` на порты Docker могут не действовать; как закрыть правильно —
[SECURITY.md](SECURITY.md#чего-пока-нет). Дальше дать коллегам адрес сервера и
[INSTALL-MCP.md](INSTALL-MCP.md).

## Если не получилось

Контейнер не запустился — `docker compose logs --tail 50 kb`. Остальное —
[server/README.md](../server/README.md#если-сломалось).
