# Подключение ИИ-ассистента LOCAL-AI

Чат OpenCode на вашем компьютере: задачи Jira, поиск по документации и коду.

| Что | Где взять |
|---|---|
| OpenCode, версия 2.x | ССЫЛКА-НА-OPENCODE |
| Проект | ССЫЛКА-НА-GITFLIC |
| Адреса и ключ модели | ССЫЛКА-НА-VAULT |
| Токен Jira | свой: Jira → профиль → Personal Access Tokens → Create token |

## Что где будет лежать

Папок две: в одной проект, в другой настройки OpenCode.

```text
C:\Tools\local-ai\                      <- проект, скачали в шаге 2
    pc\
        agents\                          <- отсюда копируем в шаге 3
        skills\                          <- отсюда копируем в шаге 3
        jira\
            jira_comment_mcp.py          <- помощник Jira, не трогаем
            jira.env.example             <- образец
            jira.env                     <- создаём в шаге 5, здесь токен Jira

C:\Users\ВАШ-ЛОГИН\.config\opencode\    <- настройки OpenCode
    agents\                              <- скопировали в шаге 3
    skills\                              <- скопировали в шаге 3
    opencode.jsonc                       <- создаём в шаге 4, здесь модель и адреса
```

## 1. Установить

OpenCode и Python 3.

## 2. Скачать проект

Распаковать так, чтобы получилась папка `C:\Tools\local-ai\pc`. Потом её не переносить: OpenCode
запускает помощника Jira оттуда.

## 3. Скопировать агентов

| Откуда | Куда |
|---|---|
| `C:\Tools\local-ai\pc\agents` | `C:\Users\ВАШ-ЛОГИН\.config\opencode\agents` |
| `C:\Tools\local-ai\pc\skills` | `C:\Users\ВАШ-ЛОГИН\.config\opencode\skills` |

Нет папки `.config\opencode` — создать. Файл `agents\dojo.md` нужен только AppSec, остальные удаляют
его из скопированной папки.

## 4. Прописать модель и адреса

Файл: `C:\Users\ВАШ-ЛОГИН\.config\opencode\opencode.jsonc`. Создать его, вставить текст ниже и заменить всё, что
начинается с `ИЗ-VAULT-`, значениями из Vault (ССЫЛКА-НА-VAULT):

| Что заменить | Что взять из Vault |
|---|---|
| `ИЗ-VAULT-URL-МОДЕЛИ` | адрес модели, в конце `/v1` |
| `ИЗ-VAULT-КЛЮЧ-МОДЕЛИ`, в двух местах | ключ модели |
| `ИЗ-VAULT-URL-MCP-KB` | адрес поиска по документам и коду, порт 8010 |
| `ИЗ-VAULT-URL-MCP-CODE-GRAPH` | адрес графа кода, порт 8011 |
| `ИЗ-VAULT-URL-MCP-CB-GRAPH` | адрес графа релиза, порт 8013 |

Имя модели `qwen4:35b` уже вписано, менять не нужно.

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
        "baseURL": "ИЗ-VAULT-URL-МОДЕЛИ",
        "apiKey": "ИЗ-VAULT-КЛЮЧ-МОДЕЛИ",
        "headers": { "x-api-key": "ИЗ-VAULT-КЛЮЧ-МОДЕЛИ" }
      },
      "models": {
        "qwen4:35b": {
          "name": "qwen4:35b",
          "tool_call": true,
          "limit": { "context": 32768, "output": 4096 }
        }
      }
    }
  },
  "model": "localai/qwen4:35b",
  "small_model": "localai/qwen4:35b",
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
      "url": "ИЗ-VAULT-URL-MCP-KB",
      "oauth": false,
      "enabled": true,
      "timeout": 120000,
      "codemode": false
    },
    "code-graph": {
      "type": "remote",
      "url": "ИЗ-VAULT-URL-MCP-CODE-GRAPH",
      "oauth": false,
      "enabled": true,
      "timeout": 120000,
      "codemode": false
    },
    "cb-graph": {
      "type": "remote",
      "url": "ИЗ-VAULT-URL-MCP-CB-GRAPH",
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

**Только AppSec** — вставить ещё этот блок перед строкой `"jira": {`, `ИЗ-VAULT-URL-MCP-DOJO` тоже взять из Vault, порт 8012:

```json
    "dojo": {
      "type": "remote",
      "url": "ИЗ-VAULT-URL-MCP-DOJO",
      "oauth": false,
      "enabled": true,
      "timeout": 120000,
      "codemode": false
    },
```

**Нет доступа к серверу** — удалить блоки `kb`, `code-graph`, `cb-graph`, а шаг 3 пропустить. Jira будет работать.

**Свой `opencode.jsonc` уже есть** — модель не менять, перенести к себе содержимое `permission` и `mcp`.

В файле лежит ключ модели: никому его не отправлять. Строки `jira_jira_…` не удалять: они заставляют
OpenCode спрашивать перед записью в Jira.

## 5. Прописать Jira

В папке `C:\Tools\local-ai\pc\jira` сделать копию файла `jira.env.example` и назвать её `jira.env`.
Открыть Блокнотом, стереть всё и вставить:

```text
JIRA_URL=АДРЕС-JIRA
JIRA_TOKEN=
JIRA_WRITE_PROJECTS=КЛЮЧИ-ПРОЕКТОВ
KB_URL=ИЗ-VAULT-URL-MCP-KB
```

| Строка | Что вписать |
|---|---|
| `JIRA_TOKEN` | после знака `=` свой токен Jira |
| `JIRA_WRITE_PROJECTS` | проекты, куда можно писать: `DEMO,TEST` |
| `KB_URL` | вместо `ИЗ-VAULT-URL-MCP-KB` — тот же адрес, что в шаге 4. Нет доступа к серверу — строку удалить |

Имя файла — ровно `jira.env`, не `jira.env.txt`. Чтобы видеть это, в Проводнике включить «Вид» →
«Расширения имён файлов». Файл никому не отправлять: в нём ваш токен.

## 6. Запустить

Полностью закрыть OpenCode, открыть и написать `мои задачи`. На запрос разрешения отвечать
**Allow once**.

# Если что-то не работает

| Что видно | Что сделать |
|---|---|
| Модель не отвечает | в `ИЗ-VAULT-URL-МОДЕЛИ` в конце должно быть `/v1`; проверить имя и ключ модели |
| Не видит Jira | проверить Python; файл называется `jira.env` и лежит в `C:\Tools\local-ai\pc\jira`; путь в блоке `jira` верный, косые черты прямые |
| `401` от Jira | токен неверный или истёк |
| `403` от Jira | нет прав на проект |
| Ошибка SSL от Jira | в `jira.env` добавить строку `JIRA_CA=C:/путь/корневой-сертификат.pem` |
| Не ищет по документам и коду | проверить порт, ниже; если открыт — добавить адрес сервера в переменную среды `NO_PROXY` |
| Не видит агентов | `agents` и `skills` должны лежать рядом с `opencode.jsonc`; OpenCode должен быть 2.x («О программе») |

После правки `opencode.jsonc` или `jira.env` полностью перезапустить OpenCode.

Python установлен:

```powershell
py -3 --version
```

Jira отвечает, ждём список своих задач:

```powershell
py -3 C:\Tools\local-ai\pc\jira\jira_comment_mcp.py --my
```

Сервер виден, ждём `TcpTestSucceeded : True`. Другие порты: 8011, 8013, для AppSec 8012:

```powershell
Test-NetConnection АДРЕС-СЕРВЕРА -Port 8010
```
