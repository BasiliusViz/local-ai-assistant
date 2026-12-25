# Спецификация: разобрать проект и подготовить показ коллегам

25.12.2026. Статус: **согласована пользователем, все пять предложений раздела 9 приняты.** Порядок
работ и проверки — `PLAN-SHOWCASE.md`. Перепроверена по коду на шаге 0: что исправлено — раздел 11,
куда уехал каждый файл — раздел 12.

## 1. Что хотим

1. Две понятные части: **что работает на сервере** (через MCP) и **что работает на своём компьютере**.
2. Модель — только vLLM. Всё, что держится на Ollama, Continue и Windows-сервере, — в одну папку `old/`.
3. README для всего: какой стек, что и зачем. В коде — понятные комментарии.
4. Показать, **как устроены MCP**, не отдавая доступов: ни ключей, ни адресов, ни данных.

Чего не делаем: новых возможностей. Поведение поиска, агентов и Jira остаётся прежним.

## 2. Как это устроено (схема для главного README)

```
        КОМПЬЮТЕР ПОЛЬЗОВАТЕЛЯ (pc/)                    СЕРВЕР (server/)
 ┌──────────────────────────────────┐        ┌────────────────────────────────────┐
 │ OpenCode                         │  MCP   │ kb :8010          документы, код,  │
 │  ├ основной агент                │  по    │                   задачи Jira      │
 │  ├ субагенты docs, code,         │ ─────> │ code-graph :8011  граф кода        │
 │  │  jira-search, analyst, dojo   │  HTTP  │ dojo :8012        уязвимости       │
 │  └ скиллы cb-ladder, task-plan   │        │ cb-graph :8013    граф релиза      │
 │                                  │        │        │                           │
 │ MCP Jira (свой токен, запись     │        │        v                           │
 │  только через «черновик -> да»)  │        │ Qdrant :6333      векторная база   │
 └───────┬──────────────────┬───────┘        └───▲───────────────────────┬────────┘
         │ личный токен     │ вопросы            │ выгрузка по расписанию │ эмбеддинги
         v                  v                    │                        v
       Jira            vLLM: модель     Confluence, Jira, Git,     vLLM: эмбеддер
                                        DefectDojo
```

| Возможность | Где работает | Чей доступ |
|---|---|---|
| Поиск по документам, коду, задачам | сервер, MCP `kb` | служебный, только чтение |
| Граф кода и релиза | сервер, MCP `code-graph`, `cb-graph` | служебный, только чтение |
| Уязвимости | сервер, MCP `dojo` | служебный, только AppSec |
| Агенты и скиллы | компьютер: файлы OpenCode | — |
| Мои задачи, создать, изменить, прокомментировать | компьютер, MCP `jira` | личный токен |
| Release notes одним файлом | компьютер, скрипт | личный токен Dojo |
| Личные новости | компьютер, пока план | личные ключи |

## 3. Новая структура

```
README.md                  главный: что это, схема, стек, с чего начать
CLAUDE.md                  карта для Claude (в показ не входит)
docker-compose.yml         остаётся в корне, см. раздел 6
.env.example               только нужное сейчас, без Ollama и веб-чата

server/                    ВСЁ, ЧТО НА СЕРВЕРЕ
  README.md                как развернуть, порты, расписание
  mcp/                     образ kb: Dockerfile, requirements.txt
    README.md              какие инструменты, как устроен поиск
    kb/                    код MCP-серверов kb и dojo, индексаторы, тесты
  graph/                   (бывшая code/) графы кода, карточки репозиториев, описания от модели
  export/                  выгрузка из источников, расписание каждого
    confluence/  jira/  repos/  dojo/
  schedule/                install-timers.sh, install-cron.sh
  update/                  update-code.sh, update-cb.sh
  checks/                  check.sh, check_mcp.py, check_vllm.py, check-qdrant.sh, check-egress.sh,
                           check-nexus.sh, check-cb.py, check-cb-graph.sh
  gate/                    вход по токену (nginx) со своими docker-compose.yml и .env; ещё не запущен
  eval/                    замер качества поиска; mcp_client.py — общий с checks/ и pc/

pc/                        ВСЁ, ЧТО НА СВОЁМ КОМПЬЮТЕРЕ
  README.md                установка по шагам, примеры вопросов
  opencode.example.jsonc   образец конфига
  install_opencode.py      установка агентов
  make_package.py, package/   папка и zip для коллег
  agents/  skills/
  jira/                    MCP Jira с личным токеном, тесты
  tools/                   dojo_release_notes.py

guides/                    ARCHITECTURE, SECURITY, USER-GUIDE; планы и история — guides/internal/ (сессия 2)
old/                       УСТАРЕВШЕЕ, раздел 4
```

Откуда что переезжает:

| Было | Станет |
|---|---|
| `kb/`, `Dockerfile`, `requirements.txt` | `server/mcp/` |
| `code/` | `server/graph/` |
| `confluence/`, `jira/`, `repos/`, `dojo/` | `server/export/` |
| `install-*.sh` / `update-*.sh` / `check-*` | `server/schedule/`, `server/update/`, `server/checks/` |
| `vllm/check_vllm.py`, `server/check.sh`, `server/check_mcp.py` | `server/checks/` |
| `server/docker-compose.yml`, `server/.env.example` | `server/gate/` |
| `opencode/jira/`, `opencode/make_package.py`, `opencode/package/` | `pc/` |
| `server/agents/`, `server/skills/`, `server/install_opencode.py` | `pc/` |
| `tools/dojo_release_notes.py` | `pc/tools/` |
| `COMMANDS.md`, `opencode/COMMANDS.md`, `old/commands/COMMANDS-SERVER.md` | живое — в README своей части |

## 4. Что уходит в `old/`

В начале `old/README.md` — таблица «что, почему устарело, чем заменено». В каждом скрипте первая строка:
`УСТАРЕЛО: <причина>. Вместо него — <что>`. Оттуда ничего не запускается и не импортируется.

| Что | Почему | Вместо него |
|---|---|---|
| `win_old/` | сервер теперь на Linux | `server/` |
| `setup-continue.*`, `continue-*.yaml`, `guides/JIRA-CONTINUE.md`, `guides/USER-GUIDE.md`, `guides/confluence/` | клиент теперь OpenCode | `pc/` |
| `ollama_proxy.py`, `check-ollama-gateway.sh`, `webui/`, сервисы `open-webui`, `webui-tls`, `ollama-gate` | веб-чат работал через Ollama, отложен | — |
| `deploy.sh`, `healthcheck.sh`, `selftest.py` | проверяют и разворачивают под Ollama | `server/README.md`, `server/checks/check.sh` |
| `kb/reranker.py`, сервис `reranker` | выключен после замера | — |
| `kb/expander.py` | шёл через Ollama, выключен | вернуть позже, раздел 9 |
| `kb/eval.py`, `corpus/`, `testdocs/` | замер на чужой книге о Git | `server/eval/` |
| `kb/dojo_tool_eval.py`, `tool_call_test.py`, `smoke_client.py`, `auth_probe.py` | проверки под Continue и Ollama | `server/checks/` |
| `code/mcp_prefix.py` и тест | не запускается | `graph_server.py` |
| `vllm/PLAN-VLLM.md`, `VLLM-START.md`, `vllm/COMMANDS.md` | переезд закончен | `server/README.md` |
| `guides/`: DEPLOY, HAND-TEST, OASIS-TEST, OPEN-WEBUI, PLAN-OPEN-WEBUI, AGENTS-SPEC (все виды и схема к нему) | про прежний стек | `guides/` |

В `guides/internal/` (нужны нам, коллегам не показываем): HISTORY, HANDOFF*, все PLAN-*, SPEC-JIRA и этот файл.

**Правим, а не выбрасываем** — код живой, но написан под Ollama:

| Файл | Что меняем |
|---|---|
| `kb/config.py`, `embedder.py`, `docker-compose.yml` | имена `KB_OLLAMA_*` -> `KB_EMBED_*`, убрать ветку `native` |
| `kb/retriever.py` | убрать вызовы реранкера и переформулировки, они и так выключены |
| `kb/report.py` (отчёт по уязвимостям) | слал запрос модели на адрес эмбеддера (подтверждено на шаге 0), поэтому `--advice` не работал; дан `VLLM_URL` |
| `code/summarize.py` (описания репозиториев) | перевести с `OLLAMA_*` на `VLLM_*` |
| `kb/server.py` | слова про Continue убрать из комментариев; в описаниях инструментов их не было |
| `check_vllm.py` | оставить только проверки vLLM |

В `.env` сервера имена `VLLM_*` остаются, ключи заново вписывать не придётся.

## 5. README: что в каждом

Правила: по-русски, коротко, первый абзац понятен не программисту; команды можно копировать; адреса
выдуманные (`server.company.local`). Команду, которую не проверили, помечаем.

**`README.md` (главный)** — 1–2 экрана:
1. Что это и зачем, в трёх фразах. 2. Схема из раздела 2. 3. Что умеет: 6–8 примеров вопросов.
4. Стек (ниже). 5. Что на сервере, что на компьютере. 6. Безопасность в пяти строках.
7. С чего начать: пользователю — `pc/`, админу — `server/`. 8. Что не сделано и чего не обещаем.

Таблица стека:

| Что | Чем | Зачем именно это |
|---|---|---|
| Модель | vLLM, `qwen4:35b`, OpenAI-совместимый `/v1` | внутри контура, большое окно, умеет вызывать инструменты |
| Эмбеддер | `bge-m3`, размерность 1024 | понимает русский, ищет по смыслу |
| Клиент | OpenCode 2.x | субагенты, права, работа с файлами |
| Связь с инструментами | MCP по HTTP (сервер) и stdio (компьютер) | один протокол для любого клиента |
| Векторная база | Qdrant | фильтры по полям, работает на своём сервере |
| Серверы MCP | Python 3.11, `mcp` 2.0.0, `httpx`, `requests` | — |
| Нарезка кода | `tree-sitter` | режет по функциям, а не по строкам |
| Граф кода | Graphify 0.9.48; для релиза — SQLite и свой сервер | кто кого вызывает; граф релиза не помещался в память |
| Запуск | Docker Compose, таймеры systemd | одна машина, без Kubernetes |
| Вход по токену | nginx | одна дверь; написан, ещё не включён |
| Скрипты на компьютере | Python, только стандартная библиотека | ставить пакеты в контуре нельзя |

**`server/README.md`** — что нужно, установка по шагам, порты и контейнеры, расписание, как обновить,
как проверить (`checks/check.sh`), что делать, если сломалось.

**`server/mcp/README.md`** — главный для показа «как реализованы MCP»:
путь запроса от вопроса до ответа; таблица инструментов (имя, что даёт, параметры); как из документа
получается запись в базе; почему только чтение; как добавить свой инструмент — пример на 15 строк.

**`server/graph/README.md`, `server/export/*/README.md`** — есть, убрать лишнее, поправить пути.

**`pc/README.md`** — установка OpenCode и агентов, таблица агентов и скиллов, примеры вопросов, Jira с
личным токеном, как убрать.

**`guides/SECURITY.md`** — где лежат доступы, кто что видит, запись только через «да», чужой текст в
документах как угроза; честно: порты пока без токена, прав по людям в поиске нет.

## 6. Чтобы не сломать сервер

- `docker-compose.yml`, `.env` и `data/` **остаются в корне**: пути к данным считаются от файла compose.
  Уедет он — контейнеры поднимутся с пустой базой.
- Имена контейнеров, порты, коллекции и пути **внутри** образов не меняются. Переиндексация не нужна.
- Меняются пути к скриптам расписания: старые таймеры их не найдут. После обновления —
  `install-timers.sh` один раз; до этого база просто не обновляется.
- `kb/jira_live.py` берёт код из `jira/sync.py`: в образе папка остаётся на том же месте, а тестам нужен
  новый путь.
- `repos/list.txt`, `repos/cb.txt` не в git, при `git pull` останутся на старом месте. Скрипты ищут их и там,
  и в `server/export/repos/`: переносить не обязательно, `.env` менять не нужно.
- На Windows то же с `jira.env`: он лежит рядом со скриптом. Перенести и поправить путь в `opencode.jsonc`.
- Веб-чат, если контейнеры ещё запущены, перестанет управляться из compose: остановить до обновления.
- Работаем в ветке `restructure`, `main` не трогаем, пока не проверено. Откат — вернуться на `main`.

## 7. Комментарии

- В начале каждого файла: **что делает, зачем нужен, кто его запускает**. Сейчас шапки нет только у
  четырёх служебных файлов Python, но часть остальных говорит про Continue и Ollama — их поправить.
- У функций, которые зовут из других файлов, — одна-две строки, если из имени не ясно.
  Сейчас без описания 359 функций из 716; нужны не всем.
- Внутри — только «почему так», а не пересказ кода. Комментировать каждую строку не будем: такой текст
  быстро расходится с кодом.
- Пишем для коллеги, который видит проект впервые: без «пришлите мне», без ссылок на переписку и на то,
  кто и чем писал код. Упоминаний Claude в коде нет, в документах убраны 25.12.2026; остаётся файл
  `CLAUDE.md` (рабочая карта), в показ он не входит. Скрипт показа ищет это слово и останавливается.
- Описания инструментов MCP не переписываем: их читает модель, от правки меняется её поведение.

## 8. Показ: что отдаём

Отдельный архив, собирает скрипт `make_showcase.py` из текущих файлов, **без истории git**.

| Входит | Не входит |
|---|---|
| `README.md`, `server/`, `pc/`, `guides/`, `docker-compose.yml`, `.env.example` | `.env`, `jira.env`, `data/`, `old/`, `guides/internal/`, `guides/presentation/`, `CLAUDE.md`, история git |

Перед сборкой скрипт ищет ключи, IP и слова из списка и останавливается, если нашёл.

Проверено 25.12.2026: в текущих файлах ключей, паролей и внутренних IP не найдено, `.env` в историю git не попадал.
Но встречаются внутренние названия: проекты Jira (`CPS09`, `DEVSEC`), продукт `abinf`, релиз `CB18.5`,
поле `SpToHCoefficient`, название эпика в `kb/server.py`. Своим коллегам это обычно можно, решать вам.

## 9. Решения (приняты 25.12.2026, как предложено)

1. **Кому показываем?** Только своим в компании (названия оставляем) или шире (заменяем на выдуманные)?
   *Предлагаю: своим, названия проектов заменить только в примерах README.*
2. **Как отдаём:** архив без истории или доступ в этот репозиторий? *Предлагаю архив.*
3. **Веб-чат** — в `old/`? Потом его можно вернуть, переделав под vLLM. *Предлагаю да.*
4. **Переформулировка запроса** (`expander.py`) — в `old/` или сразу перевести на vLLM?
   *Предлагаю в `old/`: сначала замер без неё.*
5. **Новый `kb` (шаг 1г).** После этой уборки нынешний `kb` уже без Ollama, писать второй с нуля почти незачем.
   *Предлагаю шаг 1г отменить и развивать этот.*

## 10. Порядок работ

Один шаг — один коммит в ветке `restructure`, после каждого — тесты.

| # | Шаг | Готово, когда |
|---|---|---|
| 1 | `old/`: перенести устаревшее, убрать сервисы из compose | живой код ничего оттуда не зовёт, тесты проходят |
| 2 | `server/`: перенести, поправить пути в Dockerfile, compose, скриптах | тесты проходят, `docker compose config` без ошибок |
| 3 | `pc/`: перенести, поправить пути | тесты Jira и установщика проходят |
| 4 | Перевод живого кода на vLLM (раздел 4) | слова `ollama` в `server/` и `pc/` нет |
| 5 | Все README, `guides/`, `.env.example` | вы прочитали и поправили |
| 6 | Комментарии (раздел 7) | у каждого файла есть шапка |
| 7 | Одно ревью, `make_showcase.py` | архив собран, проверка на ключи чистая |
| 8 | Сервер: переключиться на ветку, пересобрать, переставить таймеры | `check.sh` без ошибок, агенты отвечают как раньше |
| 9 | Слить в `main`, отдать архив | — |

Делится на две сессии: шаги 1–4 и 5–9. Docker на рабочей машине сейчас не запускается, поэтому
сборку образов впервые проверим на шаге 8, на сервере. До этого лучше починить локальный Docker.

## 11. Что в спецификации оказалось не так (шаг 0)

1. **Папка `docs/` в корне занята.** На сервере там данные: `DOCS_DIR=/srv/local-ai/docs`, внутри
   проекта. Документы показа легли бы в папку, откуда индексируется Confluence. Поэтому остаётся `guides/`.
2. **`.gitignore` должен помнить прежние места.** После обновления `opencode/jira/jira.env` с токеном, выгрузка
   Jira и списки репозиториев остаются в старых папках. Убрать старые строки — и токен попал бы в `git add`.
3. **`repos/list.txt` нельзя просто перенести:** путь к нему записан в `.env` сервера. Скрипты ищут в обоих местах.
4. **`.dockerignore` переписан белым списком.** Со старым после переезда в сборку ушли бы лишние папки, а имена
   данных (`code/`, `docs/`) пришлось бы держать отдельно.
5. **Две пометки в скриптах — не пути, а метки**, менять нельзя: `MARK` в `install-cron.sh` (по ней находятся старые
   строки cron) и `IGNORE_MARK` в `sync.sh` (по ней — файлы исключений, уже записанные в клоны).
6. **Настройки ищутся от корня.** `sync.py` трёх выгрузок, `kb/config.py`, `summarize.py`, `check_vllm.py` брали `.env` из
   папки уровнем выше. Теперь корень — папка с `docker-compose.yml`; в образе раскладка прежняя.
7. **`install_opencode.py` зависит от `server/eval/mcp_client.py`.** Клиент общий с проверками сервера, второй копии нет:
   на компьютере нужны обе папки, `pc/` и `server/`.
8. **В `.env.example` не было ни одного поля `VLLM_*`**, только Ollama. Добавлены.
9. **Не были упомянуты:** `kb/embed_speed.py` (живой, остаётся с `kb`), `jira/epic_type.py` (живой), `guides/agents-architecture.svg`
   (рисунок к AGENTS-SPEC, в `old/`), `guides/USER-GUIDE.md` (весь про Continue, в `old/`; новый — в сессии 2),
   `check-cb*.{py,sh}`, корневой `COMMANDS.md` (живое перейдёт в README в сессии 2).
10. **Описания репозиториев пойдут заново.** Имя модели входит в отметку «уже описано», поэтому со сменой модели
    `summarize.py` перепишет всё: первые ночные прогоны будут долгими.
11. **Образ графа не собирался и до переноса:** `summary_survey.py` стоял в `COPY`, но не в `.dockerignore`. Исправлено,
    есть тест на оба образа (`server/mcp/test_docker_context.py`).

## 12. Куда уехал каждый файл

Все 215 файлов на начало работ. Собрано из `git ls-files`, у каждого проверено, что он на новом месте.

| Было | Стало | Файлы | Кто зовёт |
|---|---|---|---|
| `./` | на месте | `.dockerignore`, `.env.example`, `.gitattributes`, `.gitignore`, `CLAUDE.md`, `COMMANDS.md`, `docker-compose.yml` | корень |
| `./` | `server/mcp/` | `Dockerfile`, `requirements.txt` | админ, таймеры, `check.sh` |
| `./` | `server/checks/` | `check-cb-graph.sh`, `check-cb.py`, `check-egress.sh`, `check-nexus.sh`, `check-qdrant.sh` | админ, таймеры, `check.sh` |
| `./` | `old/ollama/` | `check-ollama-gateway.sh`, `deploy.sh`, `healthcheck.sh`, `ollama_proxy.py`, `selftest.py` | никто |
| `code/` | `server/graph/` | `.dockerignore`, `Dockerfile`, `README.md`, `cb-entry.sh`, `graph_report.py`, `graph_server.py`, `graph_store.py`, `jenkins_graph.py`, `repo_cards.py`, `summarize.py`, `summary_survey.py`, `sync.sh`, `test_graph_store.py`, `test_jenkins_graph.py`, `test_repo_cards.py`, `test_summarize.py`, `test_summary_survey.py` | образ `code-graph`/`cb-graph`; `summarize.py` — `update-code.sh` |
| `code/` | `old/code/` | `mcp_prefix.py`, `test_mcp_prefix.py` | никто |
| `confluence/` | `server/export/confluence/` | `README.md`, `cron.sh`, `mock_server.py`, `requirements.txt`, `storage_to_md.py`, `sync.py`, `test_sync.py` | образ `kb`; `cron.sh` — таймер |
| `./` | `old/continue/` | `continue-config.example.yaml`, `continue-rules.v2.yaml`, `continue-rules.yaml`, `setup-continue.ps1`, `setup-continue.sh` | никто |
| `corpus/` | `old/corpus/` | `asciidoc_to_md.py` | никто |
| `dojo/` | `server/export/dojo/` | `cron.sh` | таймер |
| `guides/` | `old/guides/` | `AGENTS-SPEC.docx`, `AGENTS-SPEC.md`, `DEPLOY.md`, `HAND-TEST.md`, `OASIS-TEST.md`, `agents-architecture.svg` | никто |
| `guides/` | на месте | `HANDOFF-JIRA.md`, `HANDOFF.md`, `HISTORY.md`, `PLAN-AGENTS-CONFIG.md`, `PLAN-CB-GRAPH.md`, `PLAN-CB-SUMMARY.md`, `PLAN-CB.md`, `PLAN-HARNESS.md`, `PLAN-JIRA-ANALYZE.md`, `PLAN-JIRA-BULK.md`, `PLAN-JIRA-CHECK.md`, `PLAN-JIRA-CREATE.md`, `PLAN-JIRA-EDIT.md`, `PLAN-JIRA-LIKE.md`, `PLAN-JIRA-SIMILAR.md`, `PLAN-NEWS.md`, `PLAN-SERVER.md`, `PLAN-SHOWCASE.md`, `SPEC-JIRA.md`, `SPEC-SHOWCASE.md` | документы |
| `guides/` | `old/continue/` | `JIRA-CONTINUE.md`, `USER-GUIDE.md` | никто |
| `guides/` | `old/webui/` | `OPEN-WEBUI.md`, `PLAN-OPEN-WEBUI.md` | никто |
| `guides/confluence/` | `old/continue/confluence/` | `JIRA-CONTINUE.wiki.txt`, `config.yaml`, `md2wiki.py` | никто |
| `./` | `server/schedule/` | `install-cron.sh`, `install-timers.sh` | админ, таймеры, `check.sh` |
| `jira/` | `server/export/jira/` | `README.md`, `cron.sh`, `epic_type.py`, `sync.py`, `test_sync.py` | образ `kb`, `kb/jira_live.py`; `cron.sh` — таймер |
| `kb/` | `server/mcp/kb/` | `__init__.py`, `code_chunks.py`, `code_index.py`, `code_retriever.py`, `code_survey.py`, `config.py`, `doc_index.py`, `dojo.py`, `dojo_compare.py`, `dojo_index.py`, `dojo_retriever.py`, `dojo_server.py`, `embed_speed.py`, `embedder.py`, `jira_index.py`, `jira_live.py`, `jira_retriever.py`, `release_notes.py`, `report.py`, `retriever.py`, `server.py`, `test_code_chunks.py`, `test_code_embed.py`, `test_code_search.py`, `test_doc_index.py`, `test_dojo_compare.py`, `test_dojo_index.py`, `test_dojo_readonly.py`, `test_dojo_retriever.py`, `test_jira.py`, `test_jira_live.py`, `test_release_notes.py`, `test_retriever_closed.py` | образ `kb`/`dojo`: `python -m kb.server`, `kb.dojo_server`; индексаторы — `cron.sh`, `update-*.sh` |
| `kb/` | `old/kb/` | `auth_probe.py`, `dojo_tool_eval.py`, `eval.py`, `expander.py`, `reranker.py`, `smoke_client.py`, `tool_call_test.py` | никто |
| `opencode/` | `pc/` | `COMMANDS.md`, `README.md`, `make_package.py`, `opencode.example.jsonc` | админ, пользователь |
| `opencode/jira/` | `pc/jira/` | `README.md`, `conftest.py`, `jira.env.example`, `jira_audit.py`, `jira_bulk.py`, `jira_comment_mcp.py`, `jira_create.py`, `jira_edit.py`, `jira_field_check.py`, `jira_fields.py`, `jira_form.py`, `jira_probe.py`, `jira_tasks.py`, `test_jira_audit.py`, `test_jira_bulk.py`, `test_jira_comment_mcp.py`, `test_jira_cps09.py`, `test_jira_create.py`, `test_jira_edit.py`, `test_jira_fields.py`, `test_jira_form.py`, `test_jira_like.py`, `test_jira_similar.py`, `test_jira_tasks.py`, `test_make_package.py` | OpenCode по `opencode.jsonc` |
| `opencode/package/` | `pc/package/` | `README.md`, `jira.env.example`, `opencode.example.jsonc` | `make_package.py` |
| `repos/` | `server/export/repos/` | `README.md`, `cb.example.txt`, `cron.sh`, `list.example.txt`, `sync.py`, `test_sync.py` | `cron.sh` — таймер; `update-cb.sh` |
| `server/` | `server/gate/` | `.env.example`, `docker-compose.yml` | админ, пользователь |
| `server/` | на месте | `.gitattributes`, `COMMANDS.md`, `HANDOFF.md`, `README.md` | документы |
| `server/agents/` | `pc/agents/` | `analyst.md`, `code.md`, `docs.md`, `dojo.md`, `jira-search.md` | `install_opencode.py` |
| `server/` | `server/checks/` | `check.sh`, `check_mcp.py` | админ, пользователь |
| `server/eval/` | на месте | `mcp_client.py`, `questions.example.json`, `search_eval.py`, `test_search_eval.py` | админ; `mcp_client.py` — `check_mcp.py`, `install_opencode.py` |
| `server/gate/` | на месте | `check-gate.sh`, `nginx.conf`, `start.sh`, `test_gate_docker.py` | свой `docker-compose.yml` |
| `server/` | `pc/` | `install_opencode.py`, `test_install_opencode.py` | админ, пользователь |
| `server/skills/cb-ladder/` | `pc/skills/cb-ladder/` | `SKILL.md` | `install_opencode.py` |
| `server/skills/task-plan/` | `pc/skills/task-plan/` | `SKILL.md` | `install_opencode.py` |
| `testdocs/` | `old/testdocs/` | `deploy-payment-gateway.md`, `onboarding.md`, `security-requirements.md` | никто |
| `tools/` | `pc/tools/` | `dojo_release_notes.py` | пользователь; тест `kb/test_release_notes.py` в образе |
| `./` | `server/update/` | `update-cb.sh`, `update-code.sh` | админ, таймеры, `check.sh` |
| `vllm/` | `old/vllm/` | `COMMANDS.md`, `PLAN-VLLM.md`, `VLLM-START.md` | никто |
| `vllm/` | `server/checks/` | `check_vllm.py` | админ, таймеры, `check.sh` |
| `webui/` | `old/webui/` | `nginx-http.conf.template`, `nginx-https.conf.template`, `system-prompt.txt` | никто |
| `win_old/` | `old/windows-server/` | `.env.windows.example`, `QUICKSTART-WINDOWS.md`, `deploy.ps1`, `healthcheck.ps1`, `index-files.ps1`, `init-collection.ps1`, `update-code.ps1` | никто |

Новые: `old/README.md`, `old/webui/docker-compose.old.yml` (вырезанные сервисы), `server/mcp/conftest.py`,
`server/mcp/kb/test_vllm.py`, `server/mcp/test_docker_context.py`.
