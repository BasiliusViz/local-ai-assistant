# Подключение ИИ-ассистента LOCAL-AI

Чат OpenCode на вашем компьютере: задачи Jira, поиск по документации и коду.

| Что | Где взять |
|---|---|
| OpenCode, версия 2.x | ССЫЛКА-НА-OPENCODE |
| Проект | ССЫЛКА-НА-GITFLIC |
| Адреса, имя и ключ модели | ССЫЛКА-НА-VAULT |
| Токен Jira | свой: Jira → профиль → Personal Access Tokens → Create token |

## 1. Установить

OpenCode и Python 3.

## 2. Скачать проект

Распаковать так, чтобы получилась папка `C:\Tools\local-ai\pc`.

## 3. Перенести папки

Из `C:\Tools\local-ai\pc` скопировать `agents` и `skills` в папку OpenCode (нет её — создать):

```text
C:\Users\ВАШ-ЛОГИН\.config\opencode
```

Файл `agents\dojo.md` нужен только AppSec, остальные его удаляют.

## 4. Прописать конфиг

В той же папке создать файл `opencode.jsonc`, вставить текст ниже и заменить:

| Что заменить | На что |
|---|---|
| `URL-МОДЕЛИ`, `ИМЯ-МОДЕЛИ`, `КЛЮЧ-МОДЕЛИ` | из Vault |
| `URL-MCP-KB`, `URL-MCP-CODE-GRAPH`, `URL-MCP-CB-GRAPH` | из Vault |
| `МОЙ-ТОКЕН-JIRA` | свой токен Jira |
| `КЛЮЧИ-ПРОЕКТОВ` | проекты Jira, куда можно писать: `DEMO,TEST` |

В Блокноте удобнее через Ctrl+H → «Заменить все».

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
        "apiKey": "КЛЮЧ-МОДЕЛИ",
        "headers": { "x-api-key": "КЛЮЧ-МОДЕЛИ" }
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
      "environment": {
        "JIRA_URL": "АДРЕС-JIRA",
        "JIRA_TOKEN": "МОЙ-ТОКЕН-JIRA",
        "KB_URL": "URL-MCP-KB",
        "JIRA_WRITE_PROJECTS": "КЛЮЧИ-ПРОЕКТОВ"
      },
      "enabled": true,
      "timeout": 180000,
      "codemode": false
    }
  }
}
```

**Только AppSec** — вставить ещё этот блок перед строкой `"jira": {`, адрес `URL-MCP-DOJO` из Vault:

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

**Нет доступа к серверу** — удалить блоки `kb`, `code-graph`, `cb-graph` и строку `KB_URL`, папки из
шага 3 не копировать. Jira будет работать.

**Свой `opencode.jsonc` уже есть** — модель не менять, перенести к себе содержимое `permission` и `mcp`.

В файле теперь ваш токен: никому его не отправлять. Строки `jira_jira_…` не удалять: они заставляют
OpenCode спрашивать перед записью в Jira.

## 5. Запустить

Полностью закрыть OpenCode, открыть и написать `мои задачи`. На запрос разрешения отвечать
**Allow once**.

# Если что-то не работает

| Что видно | Что сделать |
|---|---|
| Модель не отвечает | в `URL-МОДЕЛИ` в конце должно быть `/v1`; проверить имя и ключ модели |
| Не видит Jira | проверить Python и путь к `jira_comment_mcp.py`, косые черты прямые; открыть новый чат |
| `401` от Jira | токен неверный или истёк |
| `403` от Jira | нет прав на проект |
| Ошибка SSL от Jira | рядом с `JIRA_URL` добавить `"JIRA_CA": "C:/путь/корневой-сертификат.pem",` |
| Не ищет по документам и коду | проверить порт, ниже; если открыт — добавить адрес сервера в переменную среды `NO_PROXY` |
| Не видит агентов | `agents` и `skills` должны лежать рядом с `opencode.jsonc`; OpenCode должен быть 2.x («О программе») |

После любой правки конфига полностью перезапустить OpenCode.

Python установлен:

```powershell
py -3 --version
```

Сервер виден, ждём `TcpTestSucceeded : True`. Другие порты: 8011, 8013, для AppSec 8012:

```powershell
Test-NetConnection АДРЕС-СЕРВЕРА -Port 8010
```
