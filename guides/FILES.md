# Что делает каждый файл

Одна строка на файл. Подробности — в README папки и в шапке самого файла. Файлы `test_*.py` —
тесты соседнего файла с тем же именем, `README.md` и `old/` (устаревшее) здесь не перечислены.

## Корень

| Файл | Что делает |
|---|---|
| `docker-compose.yml` | запускает контейнеры сервера: `qdrant`, `kb`, `dojo`, `code-graph`, `cb-graph` |
| `.env.example` | образец всех настроек сервера с объяснениями; копируется в `.env` |
| `make_showcase.py` | собирает архив проекта и проверяет, что в нём нет ключей и внутренних адресов |
| `.dockerignore` | что попадает в сборку образа `kb` |
| `.gitignore`, `.gitattributes` | что не попадает в git; переводы строк для Linux |

## server/mcp/ — поиск (контейнеры `kb` и `dojo`)

| Файл | Что делает |
|---|---|
| `Dockerfile`, `requirements.txt` | сборка образа и пакеты Python |
| `kb/server.py` | MCP-сервер на порту 8010: инструменты поиска по документам, коду и Jira |
| `kb/dojo_server.py` | MCP-сервер на порту 8012: инструменты по уязвимостям |
| `kb/config.py` | все настройки поиска: адреса, ключи, пороги |
| `kb/embedder.py` | получает от vLLM числа (вектор) для текста |
| **Документы** | |
| `kb/doc_index.py` | режет документы на куски и кладёт в базу |
| `kb/retriever.py` | ищет по документам |
| **Код** | |
| `kb/code_index.py` | режет код на функции и кладёт в базу |
| `kb/code_chunks.py` | нарезка для языков кроме Python |
| `kb/code_retriever.py` | ищет место в коде по описанию |
| `kb/code_survey.py` | показывает до индексации, что возьмётся, а что нет и почему |
| **Jira** | |
| `kb/jira_index.py` | кладёт выгруженные задачи в базу |
| `kb/jira_retriever.py` | ищет задачи по смыслу |
| `kb/jira_live.py` | точные запросы (JQL) прямо в Jira, только чтение |
| **DefectDojo** | |
| `kb/dojo.py` | клиент API DefectDojo |
| `kb/dojo_index.py` | кладёт находки в базу |
| `kb/dojo_retriever.py` | ищет находки |
| `kb/dojo_compare.py` | сравнивает два engagement: что исправлено, что появилось |
| `kb/release_notes.py` | текст release notes по исправленным уязвимостям |
| `kb/report.py` | отчёт по уязвимостям продукта одним HTML-файлом |
| **Служебное** | |
| `kb/embed_speed.py` | замер скорости эмбеддера |

## server/graph/ — граф кода (контейнеры `code-graph` и `cb-graph`)

| Файл | Что делает |
|---|---|
| `Dockerfile`, `.dockerignore` | сборка образа и что в неё входит |
| `sync.sh` | обновляет репозитории и перестраивает граф |
| `jenkins_graph.py` | добавляет в граф связи Jenkins: какой пайплайн какие шаги вызывает |
| `graph_store.py` | складывает графы репозиториев релиза в одну базу SQLite |
| `graph_server.py` | MCP-сервер графа релиза поверх этой базы, порт 8013 |
| `cb-entry.sh` | запуск контейнера `cb-graph` |
| `graph_report.py` | отчёт по базе графа: что загрузилось, чего нет |
| `repo_cards.py` | карточки репозиториев: что это, из чего состоит, от кого зависит |
| `summarize.py` | модель пишет описания репозиториев по коду |
| `summary_survey.py` | считает заранее, сколько вызовов модели на это уйдёт |

## server/export/ — выгрузка источников

| Файл | Что делает |
|---|---|
| `confluence/sync.py` | выгружает страницы Confluence в файлы |
| `confluence/storage_to_md.py` | переводит страницу Confluence в Markdown |
| `confluence/mock_server.py` | заглушка Confluence для проверки без настоящего |
| `confluence/requirements.txt` | пакеты для выгрузки Confluence |
| `jira/sync.py` | выгружает задачи Jira в файлы |
| `jira/epic_type.py` | подсказывает, как в вашей Jira называется тип «эпик» |
| `repos/sync.py` | скачивает и обновляет репозитории по токену |
| `repos/list.example.txt`, `repos/cb.example.txt` | образцы списков: обычный код и релиз |
| `confluence/cron.sh`, `jira/cron.sh`, `dojo/cron.sh`, `repos/cron.sh` | обновление источника целиком; их запускает расписание |

## server/ — расписание, обновление, проверки

| Файл | Что делает |
|---|---|
| `INSTALL.md` | как поставить сервер |
| `schedule/install-timers.sh` | ставит расписание через таймеры systemd |
| `schedule/install-cron.sh` | то же через cron, если systemd не подходит |
| `update/update-code.sh` | обновить код вручную: репозитории, граф, поиск |
| `update/update-cb.sh` | скачать и обработать код релиза |
| `checks/check.sh` | **все проверки сервера одной командой** |
| `checks/check_mcp.py` | отвечают ли MCP-серверы и работает ли поиск |
| `checks/check_vllm.py` | есть ли в vLLM нужные модель и эмбеддер |
| `checks/check-qdrant.sh` | состояние векторной базы, память, диск |
| `checks/check-egress.sh` | может ли сервер отправить что-то в интернет |
| `checks/check-nexus.sh` | доступен ли Nexus и что в нём есть для сборки |
| `checks/check-cb.py` | не перемешался ли код релиза с обычным |
| `checks/check-cb-graph.sh` | полная проверка графа релиза |
| `eval/search_eval.py` | замер качества поиска на своих вопросах, «до» и «после» |
| `eval/questions.example.json` | образец вопросов для замера |
| `eval/mcp_client.py` | маленький клиент MCP, общий для замера, проверок и установщика |
| `.gitattributes` | переводы строк Linux для всей папки |

## server/gate/ — вход по токену (написан, не включён)

| Файл | Что делает |
|---|---|
| `docker-compose.yml`, `.env.example` | запуск входа на порту 8020 и образец настроек |
| `nginx.conf` | проверяет токен и пересылает запрос нужному контейнеру |
| `start.sh` | при старте собирает список токенов для nginx |
| `check-gate.sh` | проверка: без токена не пускает, с токеном отвечает |

## pc/ — свой компьютер

| Файл | Что делает |
|---|---|
| `INSTALL-LOCAL.md` | как поставить у себя: OpenCode, Jira, локальные скрипты |
| `INSTALL-MCP.md` | как подключить сервер: агенты, поиск по документам и коду |
| `INSTALL-FULL.md` | обе инструкции одной страницей, для вставки в Confluence |
| `install_opencode.py` | ставит в OpenCode агентов, скиллы и подключения к серверу |
| `opencode.example.jsonc` | образец конфига OpenCode |
| `make_package.py` | собирает архив для коллег, которым нужна только Jira |
| `package/jira.env.example`, `package/opencode.example.jsonc` | образцы настроек для этого архива |
| `tools/dojo_release_notes.py` | release notes из DefectDojo одним файлом, без сервера |
| **Агенты** | |
| `agents/docs.md` | ищет в документах и Confluence |
| `agents/code.md` | ищет в коде и графе |
| `agents/jira-search.md` | ищет и считает задачи Jira, только чтение |
| `agents/analyst.md` | разбирает задачу и пишет план работ |
| `agents/dojo.md` | ищет уязвимости, только для AppSec |
| **Скиллы** | |
| `skills/cb-ladder/SKILL.md` | как искать в коде релиза: от репозитория к файлу |
| `skills/task-plan/SKILL.md` | как выглядит готовый план по задаче |

## pc/jira/ — Jira с личным токеном

| Файл | Что делает |
|---|---|
| `jira_comment_mcp.py` | точка входа: её запускает OpenCode; здесь же комментарии |
| `jira_tasks.py` | мои задачи и разбор задачи |
| `jira_create.py` | создание задачи, в том числе по образцу |
| `jira_form.py` | анкета создания с кнопками |
| `jira_edit.py` | правка существующей задачи |
| `jira_bulk.py` | подзадачи и комментарий сразу во много задач |
| `jira.env.example` | образец настроек: адрес Jira, токен, куда можно писать |
| **Диагностика, только чтение** | |
| `jira_audit.py` | полная проверка проекта Jira для анкеты |
| `jira_probe.py` | какие поля просит форма создания |
| `jira_fields.py` | какие поля есть у задачи, без значений |
| `jira_field_check.py` | разбор одного поля, если создание на нём спотыкается |

## guides/

| Файл | Что внутри |
|---|---|
| `ARCHITECTURE.md` | устройство: кто за что отвечает и как идёт запрос |
| `SECURITY.md` | что защищено, а что ещё нет |
| `FILES.md` | этот список |
