# Как развернуть с нуля, подробно

Коротко, в четыре шага — [быстрый старт в README](../README.md#быстрый-старт). Здесь то же по командам и установка сервера.

| Кто вы | Что делать | Где |
|---|---|---|
| Пользователь, сервер уже есть | часть А | свой компьютер, Windows |
| Нужна только Jira в чате, без сервера | часть А, шаг 5 пропустить | свой компьютер |
| Ставите сервер для команды | сначала часть Б, потом А | Linux-сервер, потом компьютер |

Адреса вида `server.company.local` — примеры, подставьте свои.

## Что узнать заранее

| Что | У кого | Куда вписать |
|---|---|---|
| Адрес модели (`…/v1`), её имя и ключ | администратор vLLM | `opencode.jsonc`, на сервере `.env` |
| Адрес и имя эмбеддера | он же | `.env` на сервере |
| Адрес сервера LOCAL-AI | кто его ставил | команда в шаге А5, `jira.env` |
| Токен Jira | создаёте сами, шаг А6 | `jira.env` |
| Доступы Confluence, Jira, Git, DefectDojo только на чтение | администраторы систем | `.env` на сервере |

# Часть А. Свой компьютер (Windows)

## А1. Python

```powershell
py -3 --version
```

Нужен Python 3 (проверено на 3.12). Нет — поставить с [python.org](https://www.python.org/downloads/)
или из внутреннего каталога программ. Пакеты Python не нужны.

## А2. OpenCode

Нужна версия **2.x**: в 1.x запреты для агентов не действуют. Подойдёт любой вариант:

- **Приложение с окном** — [opencode.ai/download](https://opencode.ai/download), раздел Desktop,
  Windows x64: файл `opencode-desktop-win-x64.exe`.
- **Для терминала** — там же архив `opencode-windows-x64.zip`, либо через npm, если стоит Node.js:

```powershell
npm install -g @opencode/cli
```

Проверить версию: в приложении — «О программе», в терминале:

```powershell
opencode --version
```

**Нет интернета:** скачать файл на машине с доступом, проверить по правилам компании и выложить на
внутренний ресурс. Лучше одна версия на всех.

## А3. Папка проекта

Склонировать репозиторий (или распаковать архив) туда, где он останется. Все команды ниже — из этой папки:

```powershell
git clone АДРЕС-РЕПОЗИТОРИЯ C:\Tools\local-ai; cd C:\Tools\local-ai
```

Обновить потом — `git pull` и ещё раз команда `install` из шага А5: `jira.env` и конфиг останутся ваши.

## А4. Подключить модель

Конфиг лежит в `%USERPROFILE%\.config\opencode\opencode.jsonc`.

**Конфига ещё нет** — взять наш образец. Если файл уже есть, команда его не тронет:

```powershell
New-Item -ItemType Directory -Force $env:USERPROFILE\.config\opencode | Out-Null
```

```powershell
if (-not (Test-Path $env:USERPROFILE\.config\opencode\opencode.jsonc)) { Copy-Item pc\opencode.example.jsonc $env:USERPROFILE\.config\opencode\opencode.jsonc }
```

```powershell
notepad $env:USERPROFILE\.config\opencode\opencode.jsonc
```

| Что заменить | На что |
|---|---|
| `АДРЕС-ШЛЮЗА` | адрес модели, в конце остаётся `/v1` |
| `ИМЯ-МОДЕЛИ` — в трёх местах | имя, под которым модель запущена в vLLM |
| `"context": 32768` | размер окна модели, не больше настоящего |
| `C:/ПУТЬ/LOCAL-AI/…` в блоке `jira` | `C:/Tools/local-ai/pc/jira/jira_comment_mcp.py`, косые черты прямые |

**Конфиг и модель уже есть** — свою модель не менять. Перенести из образца только блок `mcp` → `jira`
и пять строк `jira_jira_…` из `permission`.

**Ключ модели** — не в файл, а в переменную среды `LOCALAI_LLM_KEY`. Откроется окно, там
«Создать» в верхней половине:

```powershell
rundll32 sysdm.cpl,EditEnvironmentVariables
```

Полностью закрыть OpenCode, открыть снова, написать «привет». Не ответил — дальше не идти, сначала
исправить модель: таблица в конце.

> OpenCode 2.x понимает этот вид конфига, хотя в его документации показан более новый. Не
> переписывайте его: установщик из шага А5 дописывает строки именно в `permission` и `mcp`.

## А5. Агенты и поиск на сервере

Нужна только Jira — шаг пропустить. Видит ли компьютер сервер:

```powershell
Test-NetConnection server.company.local -Port 8010
```

Ждём `TcpTestSucceeded : True`. Затем проверка, она ничего не меняет:

```powershell
py -3 pc/install_opencode.py check --server server.company.local
```

Ждём «Всё готово к установке». Закрыть OpenCode и поставить:

```powershell
py -3 pc/install_opencode.py install --server server.company.local
```

- «Не узнал версию OpenCode» — так бывает у приложения с окном. Если в «О программе» 2.x, добавить
  в конец `--any-version`.
- Команда AppSec добавляет `--dojo`: появится агент по уязвимостям.
- Копию прежнего конфига установщик делает сам.

## А6. Jira со своим токеном

Токен: Jira → ваш профиль → Personal Access Tokens → Create token.

```powershell
if (-not (Test-Path pc\jira\jira.env)) { Copy-Item pc\jira\jira.env.example pc\jira\jira.env }
```

```powershell
notepad pc\jira\jira.env
```

| Строка | Что вписать |
|---|---|
| `JIRA_URL` | адрес Jira |
| `JIRA_TOKEN` | ваш токен. Никому не отправлять |
| `JIRA_WRITE_PROJECTS` | ключи проектов, куда можно писать: `DEMO,TEST` |
| `KB_URL` | есть сервер: `http://server.company.local:8010/mcp`. Нет — не трогать |

У последних двух убрать `#` в начале строки. Проверить, ждём список своих задач:

```powershell
py -3 pc\jira\jira_comment_mcp.py --my
```

Полностью перезапустить OpenCode.

## А7. Проверить в чате

| Написать | Должно быть |
|---|---|
| `мои задачи` | список ваших задач из Jira |
| `посмотри в документации, как получить доступ` | ответ со ссылкой на страницу |
| `где в коде проверяется токен?` | файл и строка |

Запись в Jira всегда идёт через черновик и ваше «да». На запрос OpenCode отвечайте **Allow once**.
Что ещё можно спросить — [pc/README.md](../pc/README.md).

# Часть Б. Сервер (Linux)

## Б1. Что нужно

- Linux, Docker с Compose, Python 3.8+, git. Видеокарта не нужна.
- Модель и эмбеддер уже запущены в vLLM на других машинах: проект их не ставит.
- Место на диске под базу и копии кода.

```bash
docker compose version && python3 --version && git --version
```

**Нет интернета:** образы `python:3.11-slim` и `qdrant/qdrant` и пакеты Python должны быть доступны
через внутреннее зеркало; его адрес для пакетов — `PIP_INDEX_URL` в `.env`.

## Б2. Папка и настройки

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

## Б3. Проверить модель и запустить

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

## Б4. Положить первые документы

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

## Б5. Проверить всё

Ничего не меняет, до 10 минут:

```bash
bash server/checks/check.sh
```

## Б6. Включить обновление по расписанию

Сначала посмотреть, что поставится, потом поставить:

```bash
./server/schedule/install-timers.sh --dry-run
```

```bash
sudo ./server/schedule/install-timers.sh
```

## Б7. Открыть доступ коллегам

**Входа по токену пока нет:** порт отвечает любому, кто до него достаёт. Поэтому брандмауэром:

| Порт | Кому открыть |
|---|---|
| 8010, 8011 | тем, кто пользуется ассистентом |
| 8013 | им же, если запущен граф релиза |
| 8012 | только AppSec: это уязвимости |
| 6333, 6334 | никому: это сама база |

Обычные правила `ufw` на порты Docker могут не действовать; как закрыть правильно —
[SECURITY.md](SECURITY.md#чего-пока-нет). Дальше коллеги проходят часть А с адресом этого сервера.

# Если не получилось

| Что видно | Что сделать |
|---|---|
| OpenCode не отвечает на «привет» | проверить адрес с `/v1`, имя модели и `LOCALAI_LLM_KEY`; после правки перезапустить OpenCode |
| `TcpTestSucceeded : False` | порт закрыт: VPN или брандмауэр |
| `check` проходит, а в OpenCode поиска нет | мешает прокси: добавить адрес сервера в переменную среды `NO_PROXY` |
| Помощник не видит Jira | проверить путь в блоке `jira`, полностью перезапустить OpenCode, начать новый чат |
| `401` от Jira | токен неверный или истёк |
| Ошибка SSL от Jira | в `jira.env`: `JIRA_CA=C:/путь/корневой-сертификат.pem` |
| Контейнер не запустился | `docker compose logs --tail 50 kb` |

Больше случаев — в [pc/README.md](../pc/README.md) и [server/README.md](../server/README.md).
