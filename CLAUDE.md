# LOCAL-AI — ИИ-ассистент в закрытом контуре

Ассистент для разработчиков, DevOps и DevSecOps: отвечает по внутренней базе
знаний (Confluence, Jira, DefectDojo, код) и ничего не отправляет наружу.
Клиент — **OpenCode**, модель и эмбеддер — vLLM на отдельных машинах за шлюзом.

- `server/` — всё, что на Linux-сервере (MCP-серверы поиска, выгрузки, расписание);
- `pc/` — всё, что на компьютере пользователя (OpenCode, агенты, Jira с личным токеном);
- `old/` — устаревшее (Ollama, Continue, веб-чат, Windows-сервер). Оттуда ничего не
  запускается и не импортируется, таблица — `old/README.md`.

Репозиторий: https://github.com/BasiliusViz/local-ai-assistant (приватный), ветка `main`.

**Почему сделано так, а не иначе** (замеры, грабли, отклонённые варианты) —
в `guides/internal/HISTORY.md` (пути там прежние). Описание для людей — `README.md` и README
папок; этот файл — только карта.

**Это не APPSECPROJECT** (`~/Desktop/APPSECPROJECT` — RAG по CVE/CWE, свой
стек). Общего кода нет и быть не должно.

## Как это устроено

```
 OpenCode ──(генерация, напрямую)──> vLLM: модель (VLLM_URL)
        │ MCP по HTTP
        ▼
  kb :8010 ─────────┬──(эмбеддинги)──> vLLM: эмбеддер (VLLM_EMBED_URL)
  dojo :8012 ───────┴──> qdrant :6333 (коллекции knowledge, code, code_cb)
  code-graph :8011, cb-graph :8013 — графы кода, без qdrant
```

| Контейнер | Порт | Что даёт модели |
|---|---|---|
| `qdrant` | 6333 | векторная база: `knowledge` (документы, Jira, Dojo), `code`, `code_cb` |
| `kb` | 8010 | MCP: `kb_search` (документы), `code_search` (код), `cb_search` (релиз), `jira_search` (индекс), `jira_query` (живая Jira по JQL, только GET, `kb/jira_live.py`) |
| `code-graph` | 8011 | MCP Graphify: граф вызовов кода (кто вызывает, что сломается) |
| `cb-graph` | 8013 | граф релиза CB18.5, инструменты `cb_*` (`graph_server.py` поверх SQLite), карточки репозиториев `cb_repos` |
| `dojo` | 8012 | MCP: `dojo_findings`, `dojo_engagements`, `dojo_compare`, `dojo_release_notes`. Отдельный порт ради доступа: только AppSec |

Модель и эмбеддер стек **не разворачивает**. Видеокарта серверу не нужна.

## Конвейер данных: выгрузка -> индекс -> поиск

| Источник | Выгрузка | Индекс (в `kb`) | Поиск |
|---|---|---|---|
| Документы | кладутся в `DOCS_DIR/<источник>/` | `kb.doc_index /docs/<папка> --source <имя>` | `kb_search` |
| Confluence | `confluence/sync.py` в `kb` -> `.md` | `kb.doc_index` | `kb_search` |
| Jira (Server/DC) | `jira/sync.py` в `kb` -> `.json` | `kb.jira_index /docs/jira` | `jira_search` |
| DefectDojo | нет, API напрямую | `kb.dojo_index` | `dojo_findings` |
| Код | `server/export/repos/sync.py` на хосте (git по токену) | `kb.code_index` + граф в `code-graph` | `code_search` + граф |
| Релиз CB18.5 | `server/update/update-cb.sh` (вручную) | `code_cb` + граф в `cb-graph` | `cb_search` + `cb_*` |

Расписание (`server/schedule/install-timers.sh`, либо `install-cron.sh`):
Confluence :00, Dojo :15, Jira :30 раз в два часа, чтобы не делить эмбеддер;
Jira `--prune` ночью; код раз в сутки в 2:00 (`server/export/repos/cron.sh`).

Всё, кроме кода, индексируется инкрементально (хеш файла/записи в
`.index_state.*.json`). Код переиндексируется целиком.

## Карта репозитория

```
docker-compose.yml, .env, data/  В КОРНЕ намеренно: пути к данным считаются от compose
.env.example                     все настройки, с объяснениями
.dockerignore                    белый список сборки kb: новая папка в образ — дописать сюда

server/
  mcp/        образ kb и dojo: Dockerfile (собирается из корня), requirements.txt
    kb/       server.py (:8010), dojo_server.py (:8012), config.py (пороги и переменные),
              embedder.py, retriever.py (документы), *_retriever.py, *_index.py,
              code_chunks.py (нарезка tree-sitter), code_survey.py (обзор перед индексацией),
              dojo.py (клиент), dojo_compare.py (ветки), release_notes.py, report.py
              (HTML-отчёт), embed_speed.py (замер эмбеддера), test_*.py
  graph/      образ code-graph и cb-graph: Graphify + jenkins_graph.py, graph_store.py +
              graph_server.py (граф релиза), repo_cards.py, summarize.py (описания от модели,
              на хосте), sync.sh; свой белый список .dockerignore
  export/     confluence/ jira/ dojo/ repos/ — выгрузка и cron.sh каждого. confluence и jira
              лежат в образе kb как /app/confluence и /app/jira
  schedule/   install-timers.sh, install-cron.sh
  update/     update-code.sh (граф + векторы), update-cb.sh (релиз)
  checks/     check.sh (всё сразу), check_mcp.py, check_vllm.py, check-qdrant.sh,
              check-egress.sh, check-nexus.sh, check-cb.py, check-cb-graph.sh
  gate/       вход по токену (nginx), свой compose и .env; ещё не запущен
  eval/       замер поиска на своих вопросах, mcp_client.py (общий с checks/ и pc/)

pc/
  install_opencode.py  агенты agents/ и скиллы skills/ в OpenCode; нужна server/eval рядом
  jira/       MCP Jira по stdio с личным токеном (единственная запись в стеке, всё через
              черновик -> «да»): jira_comment_mcp.py — точка входа, jira_tasks, jira_create,
              jira_form, jira_edit, jira_bulk; планы — guides/internal/PLAN-JIRA-*.md
  package/, make_package.py   папка и zip для коллег в pc/dist/ (не в git)
  tools/      dojo_release_notes.py — release notes одним файлом, только stdlib (тест
              сверяет с kb/release_notes, поэтому копия есть и в образе)

guides/       ARCHITECTURE, SECURITY; internal/ — планы, HISTORY, HANDOFF, SWITCH (в показ не входит)
make_showcase.py  папка и zip для показа в showcase/ (не в git): сначала ищет ключи, адреса, слова
```

README есть у `server/`, `server/mcp/`, `server/graph/`, `server/export/` и папок в нём, `pc/`, `pc/jira/`.
Поменял команду или путь — поправь README: `make_showcase.py` проверяет ссылки в них.

## Правила, которые нельзя нарушать

- **После правки `server/mcp/`, `server/export/{confluence,jira}` или `pc/tools/` —
  `docker compose up -d --build kb dojo`.** Код внутри образа, `git pull` без `--build` ничего не меняет
- **Все инструменты только на чтение.** Модель не пишет ни в базу, ни в
  Jira/Dojo: галлюцинация, закрывшая уязвимость, — инцидент
- **Вызов инструментов по слову:** `jira_search` — «jira», `dojo_findings` — «dojo»; в OpenCode
  за это отвечают агенты (`pc/agents/`)
- **У источника есть свой инструмент — из общего `kb_search` он исключён**
  (`OWN_TOOL_SOURCES` в `server/mcp/kb/retriever.py`)
- **Правка нарезки -> увеличить `CHUNKER_VERSION`** (`JIRA_`/`DOJO_`), иначе
  хеши совпадут и старая нарезка останется
- **`MIN_SCORE` применяется, только когда фильтров нет** (Jira, Dojo): внутри
  выборки косинусы низкие закономерно
- Новые вызовы модели — через OpenAI-совместимый `/v1`, служебным —
  `chat_template_kwargs: {"enable_thinking": false}` (иначе ответ съедает размышление)
- Новые переменные окружения прокидывать в `docker-compose.yml`, иначе в
  контейнере их нет
- Выгрузки (`sync.py`) — только стандартная библиотека: в контуре может быть
  нельзя ставить пакеты
- `.sh` — только LF. `.ps1` — UTF-8 с BOM, без `$ErrorActionPreference="Stop"`
- Git Bash портит пути в `docker compose exec` (`/docs/x` -> `C:/Program
  Files/Git/docs/x`): `MSYS_NO_PATHCONV=1`
- Проверять `kb` через `curl :8010/mcp` нельзя — GET висит. Проверка:
  `python3 server/checks/check_mcp.py`, всё сразу — `bash server/checks/check.sh`
- Не переименовывать пометки, по которым скрипты узнают своё на сервере: `MARK` в
  `install-cron.sh`, `IGNORE_MARK` в `server/graph/sync.sh`
- Папку `docs/` в корне не заводить: на сервере там данные (`DOCS_DIR`)

## Доступ к модели (всё в `.env`)

- `VLLM_URL`, `VLLM_MODEL` — модель (описания репозиториев, `kb.report --advice`);
  `VLLM_EMBED_URL`, `VLLM_EMBED_MODEL` — эмбеддер
- Ключ — `VLLM_API_KEY`; шлюз без Bearer: `VLLM_AUTH_HEADER=x-api-key`,
  `VLLM_AUTH_PREFIX=` (пустой). Свои у эмбеддера — `VLLM_EMBED_*`
- `OLLAMA_API_KEY`, `OLLAMA_AUTH_*` читаются только как запас для старых `.env`

## Что проверено, а что нет

Проверено в работе: поиск по документам, Confluence (на Linux, по расписанию;
23.09.2026 — все пространства через `CONFLUENCE_SPACES`, 19 тыс. страниц,
120 тыс. кусков, ссылки на страницы в ответах), DefectDojo (в том числе обзор
по всем продуктам), код и граф, расширение запроса.

`jira_query` (12.12.2026): живая Jira по всем 14 проектам из Continue; ответ
ужимается до `JIRA_LIVE_MAX_CHARS`, иначе переполнял окно 16k.

Написано, но на живом стенде **не проверялось**: индекс Jira (`jira_search`), `server/export/repos/sync.py` на
живых серверах, ветки DefectDojo (`dojo_compare.py`, живой API), релиз CB18.5
(`cb_search`; `cb-graph` на SQLite развёрнут, в Continue не проверен; карточки `cb_repos` и
Obsidian — только тесты, `guides/internal/PLAN-CB-GRAPH.md`).

**Не сделано:** аутентификации на портах нет (граница доступа — только порт и
брандмауэр), `acl_groups` — заглушка `["all"]`, аудита нет, эталонный набор —
15 вопросов (мал для выводов), индексация кода не инкрементальная, удаление
клонов, убранных из списка.

## Следующий шаг

Разбор проекта и показ коллегам: `guides/internal/PLAN-SHOWCASE.md`. Осталось: переключить сервер и
компьютер (`guides/internal/SWITCH.md`), влить в `main`.
Агенты OpenCode и вход по токену — `guides/internal/PLAN-SERVER.md`; второй `kb` с нуля не пишем.

Jira из Continue (`pc/jira/`, 07.12.2026): на тестовой Jira проверены мои задачи,
комментарии, подзадачи, `JIRA_WRITE_PROJECTS: "*"`, задачи по образцу
(`jira_issue_like`: модель пропускала необязательный `like` у `jira_issue_draft`;
свои поля проекта вроде SpToHCoefficient копируются). Не проверены: поправки
к образцу и эпик родителя в подзадачах (`guides/internal/PLAN-JIRA-LIKE.md`), создание
задачи, похожие задачи, комментарий во много задач, анализ задачи (с машины
пользователя не видны порты сервера 8010–8013 — сеть/VPN, сервер исправен).
Из OpenCode 2.x на живой Jira (CPS09, 22.12.2026) пользователь проверил всё: мои задачи, анализ,
комментарий, создание анкетой, копию, пачку из 3, правку. Обязательные поля по типам —
`guides/internal/PLAN-JIRA-CHECK.md`. Что открыто и не проверено — `guides/internal/HANDOFF-JIRA.md`.

Релиз CB18.5: описания репозиториев от модели — `guides/internal/PLAN-CB-SUMMARY.md`.

Пробный `sooperset/mcp-atlassian` рядом с нашим индексом: живые точные запросы
к Jira/Confluence (JQL/CQL) как дополнение к смысловому поиску. Подробности —
`guides/internal/HANDOFF.md`.
