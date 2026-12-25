# Сервер

Здесь всё, что работает на Linux-сервере: поиск по документам, коду, задачам и уязвимостям. Клиент
(OpenCode на компьютере) обращается к нему по протоколу MCP. Все команды — из **корня проекта**.

Поставить по шагам — [INSTALL.md](INSTALL.md).

## Контейнеры и порты

| Контейнер | Порт | Что делает |
|---|---|---|
| `qdrant` | 6333, 6334 | векторная база: коллекции `knowledge` (документы, задачи, уязвимости), `code`, `code_cb` |
| `kb` | 8010 | MCP: поиск по документам, коду и Jira. В нём же выгрузка и индексация |
| `code-graph` | 8011 | MCP: граф вызовов кода |
| `dojo` | 8012 | MCP: уязвимости DefectDojo. Отдельный порт, чтобы открыть его только AppSec |
| `cb-graph` | 8013 | MCP: граф кода релиза. Нужен, если рядом с обычным кодом есть большой релиз |

Модель и эмбеддер — vLLM на других машинах, сервер обращается к ним по сети.

## Папки

| Папка | Что внутри |
|---|---|
| [mcp/](mcp/README.md) | MCP-серверы `kb` и `dojo`, индексация, тесты |
| [graph/](graph/README.md) | граф кода, карточки и описания репозиториев |
| [export/](export/README.md) | выгрузка из Confluence, Jira, DefectDojo, Git |
| `schedule/` | установка расписания обновлений |
| `update/` | обновить код и граф вручную |
| `checks/` | проверки: всё сразу, модель, база, выход в интернет |
| `eval/` | замер качества поиска на своих вопросах |
| `gate/` | вход по токену (nginx), **ещё не включён** |

## Установка

Нужны: Linux, Docker с Compose, Python 3.8+ и git на самом сервере, адреса модели и эмбеддера
(OpenAI-совместимый `/v1`). Места на диске — под базу и клоны кода.

**1. Настройки.** У каждой строки в образце есть объяснение.

```bash
cp .env.example .env && chmod 600 .env
nano .env
```

Обязательно: `VLLM_URL`, `VLLM_EMBED_URL`, папки `QDRANT_DIR`, `CODE_DIR`, `CB_DIR`, `DOCS_DIR`.
Источники — только те, что нужны. Нет выхода в интернет — заполнить `PIP_INDEX_URL`; образы
`python:3.11-slim` и `qdrant/qdrant` тогда должны быть доступны через своё зеркало.

**2. Проверить модель и эмбеддер.**

```bash
python3 server/checks/check_vllm.py --no-route
```

**3. Собрать и запустить.**

```bash
docker compose up -d --build qdrant kb dojo code-graph
```

Есть отдельный релиз — ещё и `cb-graph`, см. [graph/README.md](graph/README.md).

**4. Наполнить базу.** Свои документы (`.md`, `.txt`) положить в `DOCS_DIR/regulations/`:

```bash
docker compose exec kb python -m kb.doc_index /docs/regulations --source regulations
```

Confluence, Jira, DefectDojo и код — [export/README.md](export/README.md).

**5. Проверить всё сразу.** До 10 минут, ничего не меняет, отчёт — в `data/server-check.txt`:

```bash
bash server/checks/check.sh
```

**6. Включить расписание.** Сначала посмотреть, что будет поставлено:

```bash
./server/schedule/install-timers.sh --dry-run
```

```bash
sudo ./server/schedule/install-timers.sh
```

Нет systemd — `./server/schedule/install-cron.sh`.

## Расписание

| Что | Когда |
|---|---|
| Confluence | каждые два часа, в :00 |
| DefectDojo | каждые два часа, в :15 |
| Jira | каждые два часа, в :30 |
| Jira, сверка удалённых | в 3:15 |
| Код, граф, описания репозиториев | в 2:00 |

Время сдвинуто, чтобы источники не занимали эмбеддер одновременно. Посмотреть:

```bash
systemctl list-timers 'local-ai-*'
```

```bash
journalctl -u local-ai-code -n 50
```

## Обновление

```bash
git pull
docker compose up -d --build kb dojo
bash server/checks/check.sh
```

Код лежит внутри образа: без `--build` останется прежний. Менялся `server/graph/` — добавить в
команду `code-graph cb-graph`. Данные при этом не трогаются.

Обновить код и граф, не дожидаясь ночи:

```bash
./server/update/update-code.sh
```

## Проверки

| Команда | Что показывает |
|---|---|
| `bash server/checks/check.sh` | всё сразу |
| `python3 server/checks/check_mcp.py` | отвечают ли MCP-серверы, ищет ли поиск |
| `python3 server/checks/check_vllm.py --skip-main --compare-index 5` | тот ли эмбеддер, которым строили базу |
| `./server/checks/check-qdrant.sh` | что лежит в базе |
| `./server/checks/check-egress.sh --quiet` | может ли сервер отправить что-то в интернет (без проб наружу) |
| `./server/checks/check-nexus.sh` | доступно ли внутреннее зеркало пакетов |

Качество поиска. Вопросы свои, образец выдуманный:

```bash
mkdir -p data/eval
cp -n server/eval/questions.example.json data/eval/questions.json
python3 server/eval/search_eval.py run --url http://127.0.0.1:8010/mcp --label "до" --save data/eval/before.json
```

После изменений повторить с другим именем файла и сравнить:

```bash
python3 server/eval/search_eval.py compare data/eval/before.json data/eval/after.json
```

## Если сломалось

| Что видно | Что сделать |
|---|---|
| Контейнер не запущен | `docker compose ps`, затем `docker compose logs --tail 50 kb` |
| Поиск отвечает ошибкой эмбеддера | `python3 server/checks/check_vllm.py --skip-main`: адрес, ключ, имя модели |
| Поиск стал находить не то | сменили эмбеддер: проверка с `--compare-index 5`. База живёт только с тем, которым построена |
| Поправили `.env`, ничего не изменилось | `docker compose up -d`: значения читаются при создании контейнера |
| Поправили код, ничего не изменилось | `docker compose up -d --build kb dojo` |
| Документ не находится | дождаться расписания или запустить индексацию вручную; посмотреть `check-qdrant.sh` |
| `curl` на `/mcp` висит | так и должно быть: MCP отвечает на POST, проверять через `check_mcp.py` |
| В Git Bash на Windows «нет такого пути» | добавить `MSYS_NO_PATHCONV=1` перед `docker compose exec` |

**Не терять:** папка `QDRANT_DIR` — это база. `docker-compose.yml` не переносить: пути к данным
считаются от него. Копия базы — копия папки при остановленном `qdrant`.

## Вход по токену (не включён)

Сейчас порты отвечают любому, кто до них достаёт. `gate/` ставит перед ними одну дверь на порту
8020: без токена — отказ, у DefectDojo токен свой. На настоящем сервере ещё не запускался.

```bash
cd server/gate
cp -n .env.example .env && chmod 600 .env
nano .env
docker compose config -q && docker compose up -d
bash check-gate.sh
```

Запускать только из этой папки. Токены — `openssl rand -hex 32`, образ nginx и сеть Docker — по
подсказкам в файле. Пока порты 8010–8013 открыты в сети, токен можно обойти: их нужно закрыть
брандмауэром ([как именно](../guides/SECURITY.md#чего-пока-нет)). Без HTTPS токен идёт по сети открытым текстом.

## Тесты

```bash
python -m pytest server/mcp server/eval server/gate -q -p no:anyio
python -m pytest server/graph -q -p no:anyio
python -m pytest server/export/confluence -q -p no:anyio
python -m pytest server/export/jira -q -p no:anyio
python -m pytest server/export/repos -q -p no:anyio
```

Нужны `pytest` и пакеты из `server/mcp/requirements.txt`. Выгрузки проверяются по одной: файлы у них
называются одинаково. Без Qdrant и Docker часть тестов пропускается.
