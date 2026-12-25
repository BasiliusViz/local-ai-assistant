# Поставить у себя: Jira и локальные инструменты

Для тех, у кого **нет доступа к серверу LOCAL-AI**. Всё работает с вашего компьютера и с вашими
доступами. Есть доступ к серверу — пройти эту инструкцию, потом [INSTALL-MCP.md](INSTALL-MCP.md).

| Работает | Не будет без сервера |
|---|---|
| чат с моделью и работа с файлами в OpenCode | поиск по документам и Confluence |
| Jira: мои задачи, разбор, создание, комментарии, правка | поиск по коду и граф вызовов |
| release notes из DefectDojo одним файлом | агенты `docs`, `code`, `jira-search`, `analyst`, `dojo` |

Помощник Jira подключается к OpenCode как MCP, но запускается на вашем компьютере: сервер и открытые
порты ему не нужны.

**Узнать заранее:** адрес модели (`…/v1`), её имя и ключ — у администратора vLLM; адрес Jira.

## 1. Python

```powershell
py -3 --version
```

Нужен Python 3 (проверено на 3.12). Нет — поставить с [python.org](https://www.python.org/downloads/)
или из внутреннего каталога программ. Пакеты Python не нужны.

## 2. OpenCode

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

## 3. Папка проекта

Склонировать репозиторий (или распаковать архив) туда, где он останется. Все команды ниже — из этой папки:

```powershell
git clone АДРЕС-РЕПОЗИТОРИЯ C:\Tools\local-ai; cd C:\Tools\local-ai
```

Обновить потом — `git pull`: `jira.env` и конфиг останутся ваши.

## 4. Подключить модель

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
> переписывайте его: установщик агентов ([INSTALL-MCP.md](INSTALL-MCP.md)) дописывает строки именно в `permission` и `mcp`.

## 5. Jira со своим токеном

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

У `JIRA_WRITE_PROJECTS` убрать `#` в начале строки. Проверить, ждём список своих задач:

```powershell
py -3 pc\jira\jira_comment_mcp.py --my
```

Полностью перезапустить OpenCode.

## 6. Проверить в чате

| Написать | Должно быть |
|---|---|
| `мои задачи` | список ваших задач из Jira |
| `анализ задачи DEMO-12` | разбор задачи |
| `создай задачу` | вопросы по полям, потом черновик |

«KB_URL не задан — поиск по базе пропущен» в разборе — не ошибка: сервера у вас нет, задача
разбирается без документов и кода.

Запись в Jira всегда идёт через черновик и ваше «да». На запрос OpenCode отвечайте **Allow once**.
Все возможности — [pc/jira/README.md](../pc/jira/README.md).

## Инструменты без чата

Работают в терминале, OpenCode и модель не нужны. Все только читают.

| Что | Команда |
|---|---|
| Мои задачи | `py -3 pc\jira\jira_comment_mcp.py --my` |
| Данные для разбора задачи | `py -3 pc\jira\jira_comment_mcp.py --analyze DEMO-12` |
| Какие поля требует проект Jira | `py -3 pc\jira\jira_audit.py DEMO` |
| Release notes из DefectDojo | ниже |

Ключ DefectDojo (API v2 Key из профиля) скрипт спросит сам, на экране его не видно:

```powershell
py -3 pc\tools\dojo_release_notes.py --url https://dojo.company.local --product demo-shop --from release-1.1 --to release-1.2
```

## Если не получилось

| Что видно | Что сделать |
|---|---|
| OpenCode не отвечает на «привет» | проверить адрес с `/v1`, имя модели и `LOCALAI_LLM_KEY`; после правки перезапустить OpenCode |
| Помощник не видит Jira | проверить путь в блоке `jira`, полностью перезапустить OpenCode, начать новый чат |
| `Unknown tool 'tools.jira…'` | в блок `mcp` → `jira` добавить `"codemode": false` |
| `401` от Jira | токен неверный или истёк |
| Ошибка SSL от Jira | в `jira.env`: `JIRA_CA=C:/путь/корневой-сертификат.pem` |
