# План: разбор проекта и показ коллегам

Что и почему — `SPEC-SHOWCASE.md`, решения в её разделе 9 приняты. Ветка `restructure`, один шаг — один
коммит. `main` и сервер не трогать, ничего не пушить: это после слова пользователя.

## Сессия 1

| # | Шаг | Готово, когда |
|---|---|---|
| 0 | **Перепроверить спецификацию.** Список всех файлов из `git ls-files`: куда едет каждый, кто его зовёт (импорты, Dockerfile, compose, `.sh`, документы). Прогнать все тесты до изменений | нет файла без места; ничего нужного не уходит в `old/`; записано, сколько тестов проходило; ошибки спецификации исправлены в ней |
| 1 | `old/`: перенести через `git mv`, `old/README.md` с таблицей, пометка «УСТАРЕЛО» в скриптах; из compose убрать веб-чат, `ollama-gate`, реранкер | живой код ничего оттуда не зовёт, тесты проходят |
| 2 | `server/`: перенести, поправить Dockerfile, `.dockerignore`, compose, скрипты, тесты | тесты проходят, `docker compose config` без ошибок, пути внутри образов прежние |
| 3 | `pc/`: перенести, поправить установщик, `make_package.py`, `.gitignore` (`jira.env`, отчёты, `dist/`) | тесты Jira и установщика проходят |
| 4 | Живой код — только vLLM: таблица «Правим» в разделе 4 | слова `ollama` в `server/`, `pc/`, compose и `.env.example` нет, кроме совместимости со старым `.env` |

## Сессия 2

| # | Шаг | Готово, когда |
|---|---|---|
| 5 | README (раздел 5), `guides/` (планы и историю — в `guides/internal/`), влить три `COMMANDS.md`, `.env.example`, `CLAUDE.md` под новую структуру | каждая команда и путь из README существуют; пользователь прочитал |
| 6 | Комментарии (раздел 7) | у каждого файла шапка: что, зачем, кто запускает; нет отсылок к Continue, Ollama и переписке |
| 7 | `make_showcase.py` с проверкой на ключи, адреса и слова; одно ревью агентом `reviewer` | архив собран, проверка чистая, замечания исправлены |
| 8 | Инструкция переключения сервера и компьютера с откатом | пользователь прошёл её, `check.sh` без ошибок, агенты отвечают как раньше |
| 9 | Слить в `main`, отдать архив | по слову пользователя |

## Проверять на каждом шаге

- Тесты `kb`, `code`, `confluence`, `repos`, `jira`, `opencode/jira`, `server/eval`, установщика: не
  меньше, чем проходило на шаге 0 (513, сейчас 520). Независимые наборы — одновременно.
- `bash -n` на всех `.sh`, `python -m py_compile` на всех `.py`; `.sh` — только LF.
- Поиск старых путей (`kb/`, `opencode/jira`, `./update-code.sh` и прочих) по живым файлам.
- Описания инструментов MCP: менять только слова про Continue, их читает модель.

## Что нельзя сломать

- `docker-compose.yml`, `.env`, `data/` остаются в корне; имена контейнеров, порты, коллекции, пути внутри
  образов и `CHUNKER_VERSION` прежние — иначе пустая база или полная переиндексация.
- Имена `VLLM_*` в `.env` прежние: пользователь ничего не вписывает заново.
- `guides/presentation/` не трогать и не коммитить.

## Чего не проверить на рабочей машине

Docker Desktop не запускается: сборка образов и живой поиск впервые проверятся на сервере, шаг 8. В
отчётах писать об этом прямо.

---

# Передача после сессии 1 (25.12.2026)

Ветка `claude/restructure-40dc96` (в плане она названа `restructure`). Не отправлена, в `main` не влита.

## Сделано

Шаги 0–4. Коммит на шаг. Куда уехал каждый файл — раздел 12 спецификации, что в ней было не так — раздел 11.

| Тесты | До | Сейчас |
|---|---|---|
| kb | 132 (30 ждут Qdrant) | 143 (+9 `test_vllm.py`, +2 `test_docker_context.py`) |
| граф | 84 | 80 (−6 ушли в `old/` с `mcp_prefix.py`, +2 про vLLM) |
| Confluence / Jira / repos | 27 / 13 / 45 | 27 / 13 / 45 |
| Jira на компьютере / установщик / eval | 165 / 14 / 33 | 165 / 14 / 33 |
| gate | 26 ждут Docker | 26 ждут Docker |
| **Всего прошло** | **513** | **520** |

Проверено ещё: `docker compose config` до и после на трёх выдуманных `.env` — порты, папки данных, ключи и адреса
эмбеддера те же; раскладка образа `kb`, собранная по строкам `COPY`, проходит те же тесты; расписание в
`--dry-run` показывает новые пути и убирает старые строки cron.

## Не проверено

- Сборка образов и живой поиск: Docker на рабочей машине не запускается. 56 тестов (Qdrant, gate) пропущены.
- `kb.report --advice` и `summarize.py` на настоящем vLLM: только на заглушке. Размышление выключается через
  `chat_template_kwargs.enable_thinking`, как в проверках `check_vllm.py`.
- Jira MCP из OpenCode по новому пути.

## Осталось для сессии 2

Шаги 5–9. Дополнительно найдено:

- `COMMANDS.md` в корне наполовину про Continue, `server/README.md` и `guides/internal/HANDOFF-SERVER.md` говорят про «старый kb».
- `server/export/jira/README.md` и `server/graph/README.md` упоминают Continue.
- `server/graph/repo_cards.py` читает файлы клонов по символическим ссылкам: чужой репозиторий мог бы подсунуть
  ссылку на файл вне клона. Было и раньше, не исправлялось; пропускать ссылки в `find_readme` и `walk`.
- Планы и `HISTORY.md` хранят прежние пути; менять их не нужно, это история.
- `deploy.sh` ушёл в `old/`, а `server/README.md` с установкой ещё не написан.

## Переключение компьютера (Windows)

В основной папке лежат незакоммиченные правки: они уже есть в ветке первым коммитом. Сначала убедиться, что
новых нет, и только потом сбросить (`guides/presentation/` не трогать). Затем влить ветку и перенести токен:

```powershell
cd C:\Users\darti\Desktop\LOCAL-AI
git diff 390446b --stat
```

Ожидаемы только две строки: `SPEC-SHOWCASE.md` и `PLAN-SHOWCASE.md` как удалённые (в основной папке они не под git).
Их сверить отдельно: в каждой паре строки должны совпасть.

```powershell
git hash-object guides/internal/SPEC-SHOWCASE.md; git rev-parse 390446b:guides/internal/SPEC-SHOWCASE.md
git hash-object guides/internal/PLAN-SHOWCASE.md; git rev-parse 390446b:guides/internal/PLAN-SHOWCASE.md
```

Есть что-то ещё — сначала разобраться. Нет — продолжать:

```powershell
git restore .
Remove-Item guides\SPEC-SHOWCASE.md, guides\PLAN-SHOWCASE.md
git merge claude/restructure-40dc96
Move-Item opencode\jira\jira.env pc\jira\jira.env
```

В `%USERPROFILE%\.config\opencode\opencode.jsonc` в пути к `jira_comment_mcp.py` заменить `opencode/jira` на `pc/jira`,
перезапустить OpenCode. До этого Jira в OpenCode не работает: файла на старом месте нет. Агенты переустанавливать
не нужно, их файлы не менялись.

## Переключение сервера

Нужна отправленная ветка (или уже влитый `main`). Не проверялось, Docker здесь нет.

```bash
cd /srv/local-ai
git status --short | grep -v '^??'          # должно быть пусто
bash server/check.sh                        # отчёт «до»; скопировать data/server-check.txt
systemctl list-units 'local-ai-*.service' --state=activating   # пусто — обновление сейчас не идёт
# пометить рабочие образы: на них откатываемся
for s in kb dojo code-graph cb-graph; do docker tag "$(docker inspect -f '{{.Image}}' $s)" "$(docker inspect -f '{{.Config.Image}}' $s):before"; done
docker images | grep before                 # должно быть четыре строки

git fetch && git switch claude/restructure-40dc96
docker compose config -q
docker compose build kb dojo code-graph cb-graph    # упало — дальше не идти: git switch main, всё работает как было
sudo systemctl stop 'local-ai-*.timer'
docker rm -f open-webui webui-tls ollama-gate reranker      # если были; том с чатами остаётся
docker compose up -d kb dojo code-graph cb-graph
sudo ./server/schedule/install-timers.sh    # от того же пользователя, что раньше; без systemd — install-cron.sh
bash server/checks/check.sh                 # отчёт «после», сравнить с «до»
```

- `.env` не меняется. `repos/list.txt` и `repos/cb.txt` можно не переносить: скрипты найдут их на старом месте.
- Переиндексация не нужна: `CHUNKER_VERSION`, коллекции и папки прежние.
- До `install-timers.sh` расписание не работает: старые юниты зовут скрипты, которых больше нет.
- `server/.env` для gate, если его уже завели, — в `server/gate/.env`.
- **Описания репозиториев.** Ночью `summarize.py` теперь пойдёт в vLLM и перепишет все описания заново: имя модели
  входит в отметку «уже описано». Это часы работы модели; юнит обрывается через 3 часа и продолжает следующей
  ночью. Сначала попробовать на одном: `python3 server/graph/summarize.py run --repo <имя>`.

Откат — на помеченные образы, без сборки: в `main` образ графа не собирается (старая ошибка, найдена на ревью:
`summary_survey.py` есть в `Dockerfile`, но не в `.dockerignore`; в ветке исправлено).

```bash
git switch main
for s in kb dojo code-graph cb-graph; do i=$(docker inspect -f '{{.Config.Image}}' $s); docker tag "$i:before" "$i:latest"; done
docker compose up -d kb dojo code-graph cb-graph
sudo ./install-timers.sh
docker compose --profile webui up -d --no-build     # только если веб-чат был нужен
```
