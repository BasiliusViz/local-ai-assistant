# Подключение ИИ-ассистента LOCAL-AI

Чат OpenCode на вашем компьютере: задачи Jira, поиск по документации и коду.

## Где что взять

| Что | Где |
|---|---|
| Программа OpenCode, версия 2.x | ССЫЛКА-НА-OPENCODE |
| Проект | ССЫЛКА-НА-GITFLIC |
| Адреса, имя модели, ключ | ССЫЛКА-НА-VAULT |
| Токен Jira | создаёте сами: Jira → профиль → Personal Access Tokens → Create token |

Что лежит в Vault и куда это вставить:

| Значение из Vault | Куда |
|---|---|
| `URL-МОДЕЛИ` | `opencode.jsonc`, строка `baseURL` |
| `ИМЯ-МОДЕЛИ` | `opencode.jsonc`, в трёх местах |
| `КЛЮЧ-МОДЕЛИ` | переменная среды `LOCALAI_LLM_KEY`, шаг 4 |
| `URL-MCP-KB` | `opencode.jsonc`, блок `kb`, и `jira.env` |
| `URL-MCP-CODE-GRAPH` | `opencode.jsonc`, блок `code-graph` |
| `URL-MCP-CB-GRAPH` | `opencode.jsonc`, блок `cb-graph` |
| `URL-MCP-DOJO` | только AppSec: `opencode.jsonc`, блок `dojo` |

## Шаг 1. Установить программы

Поставить OpenCode и Python 3. Пакеты Python не нужны.

## Шаг 2. Скачать проект

Скачать архивом и распаковать так, чтобы получилась папка `C:\Tools\local-ai\pc`. Или через git:

```powershell
git clone ССЫЛКА-НА-GITFLIC C:\Tools\local-ai
```

## Шаг 3. Перенести папки

Открыть папку `C:\Tools\local-ai\pc` и скопировать из неё `agents` и `skills` в папку OpenCode:

```text
C:\Users\ВАШ-ЛОГИН\.config\opencode
```

Нет такой папки — создать. Должно получиться:

```text
.config\opencode\agents\docs.md, code.md, ...
.config\opencode\skills\cb-ladder, task-plan
.config\opencode\opencode.jsonc      <- шаг 5
```

Файл `agents\dojo.md` — агент по уязвимостям DefectDojo. Он нужен только AppSec, остальные его удаляют.

## Шаг 4. Вписать ключ модели

Пуск → «Изменение переменных среды текущего пользователя» → «Создать»:

| Поле | Значение |
|---|---|
| Имя | `LOCALAI_LLM_KEY` |
| Значение | `КЛЮЧ-МОДЕЛИ` из Vault |

## Шаг 5. Вписать адреса в opencode.jsonc

Создать в папке OpenCode файл `opencode.jsonc`, вставить текст целиком и заменить `URL-…` и
`ИМЯ-МОДЕЛИ` значениями из Vault:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "share": "disabled",
  "autoupdate": false,
  "provider": {
    "localai": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "LOCAL-AI",
      "options": {
        "baseURL": "URL-МОДЕЛИ",
        "apiKey": "{env:LOCALAI_LLM_KEY}",
        "headers": { "x-api-key": "{env:LOCALAI_LLM_KEY}" }
      },
      "models": {
        "ИМЯ-МОДЕЛИ": {
          "name": "Основная модель (vLLM)",
          "tool_call": true,
          "limit": { "context": 32768, "output": 4096 }
        }
      }
    }
  },
  "model": "localai/ИМЯ-МОДЕЛИ",
  "small_model": "localai/ИМЯ-МОДЕЛИ",
  "enabled_providers": ["localai"],
  "permission": {
    "edit": "ask",
    "bash": "ask",
    "webfetch": "deny",
    "jira_jira_comment_send": "ask",
    "jira_jira_bulk_comment_send": "ask",
    "jira_jira_issue_create": "ask",
    "jira_jira_split_create": "ask",
    "jira_jira_issue_edit": "ask",
    "kb_*": "deny",
    "code-graph_*": "deny",
    "cb-graph_*": "deny",
    "dojo_*": "deny"
  },
  "mcp": {
    "kb": {
      "type": "remote",
      "url": "URL-MCP-KB",
      "oauth": false,
      "enabled": true,
      "timeout": 120000,
      "codemode": false
    },
    "code-graph": {
      "type": "remote",
      "url": "URL-MCP-CODE-GRAPH",
      "oauth": false,
      "enabled": true,
      "timeout": 120000,
      "codemode": false
    },
    "cb-graph": {
      "type": "remote",
      "url": "URL-MCP-CB-GRAPH",
      "oauth": false,
      "enabled": true,
      "timeout": 120000,
      "codemode": false
    },
    "jira": {
      "type": "local",
      "command": ["py", "-3", "C:/Tools/local-ai/pc/jira/jira_comment_mcp.py"],
      "enabled": true,
      "timeout": 180000,
      "codemode": false
    }
  }
}
```

- Строки `jira_jira_…` не удалять: без них OpenCode может писать в Jira без вопроса.
- Строки `kb_*`, `code-graph_*` со словом `deny` — так и надо: поиском пользуются агенты, у них
  своё разрешение.
- **Нет доступа к серверу:** удалить блоки `kb`, `code-graph`, `cb-graph` и папки из шага 3 не
  копировать. Jira будет работать.
- **Свой `opencode.jsonc` уже есть:** модель не менять, перенести к себе содержимое `permission` и `mcp`.

**Только AppSec — уязвимости DefectDojo.** Вставить этот блок в `mcp` перед строкой `"jira": {`:

```json
    "dojo": {
      "type": "remote",
      "url": "URL-MCP-DOJO",
      "oauth": false,
      "enabled": true,
      "timeout": 120000,
      "codemode": false
    },
```

## Шаг 6. Вписать токен Jira

В папке `C:\Tools\local-ai\pc\jira` скопировать `jira.env.example`, назвать копию `jira.env` и
заменить её текст:

```text
JIRA_URL=АДРЕС-JIRA
JIRA_TOKEN=
JIRA_WRITE_PROJECTS=КЛЮЧИ-ПРОЕКТОВ
KB_URL=URL-MCP-KB
```

После `JIRA_TOKEN=` вставить свой токен. `КЛЮЧИ-ПРОЕКТОВ` — куда можно писать, через запятую: `DEMO,TEST`. Нет доступа к серверу — строку
`KB_URL` убрать. Токен личный, никому его не отправлять.

## Шаг 7. Запустить

Полностью закрыть OpenCode, открыть и написать в чат `мои задачи`. Готово.

На запрос разрешения отвечать **Allow once**, не Allow always.

# Если что-то не работает

| Что видно | Что сделать |
|---|---|
| Модель не отвечает | в `URL-МОДЕЛИ` в конце должно быть `/v1`; проверить имя модели и переменную `LOCALAI_LLM_KEY`; перезапустить OpenCode |
| Не видит Jira | проверить путь в блоке `jira`, косые черты прямые; перезапустить OpenCode, открыть новый чат |
| `401` от Jira | токен неверный или истёк |
| `403` от Jira | нет прав на проект |
| Ошибка SSL от Jira | в `jira.env` добавить `JIRA_CA=C:/путь/корневой-сертификат.pem` |
| Не ищет по документам и коду | проверить порт, ниже; если открыт — добавить адрес сервера в переменную среды `NO_PROXY` |
| Не видит агентов | папки `agents` и `skills` должны лежать рядом с `opencode.jsonc`; версия OpenCode должна быть 2.x |

## Проверки

Python установлен:

```powershell
py -3 --version
```

Jira отвечает, ждём список своих задач:

```powershell
py -3 C:\Tools\local-ai\pc\jira\jira_comment_mcp.py --my
```

Сервер виден, ждём `TcpTestSucceeded : True`. Так же проверить порты 8011 и 8013, для AppSec ещё 8012:

```powershell
Test-NetConnection АДРЕС-СЕРВЕРА -Port 8010
```

Версия OpenCode — в приложении, «О программе».
