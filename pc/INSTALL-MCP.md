# Подключить сервер: поиск по документам и коду

Для тех, у кого **есть доступ к серверу LOCAL-AI**. Сначала пройти [INSTALL-LOCAL.md](INSTALL-LOCAL.md):
OpenCode, модель, Jira. Здесь — ещё четыре шага, и к локальным инструментам добавятся серверные.

| Агент | Что даёт | Порт сервера |
|---|---|---|
| `docs` | ответы по документам и Confluence со ссылками | 8010 |
| `code` | место в коде и кто вызывает функцию | 8010, 8011 |
| `jira-search` | поиск и подсчёт задач по всем проектам | 8010 |
| `analyst` | план работ по задаче с документами и кодом | 8010, 8011 |
| `dojo` | уязвимости, только для AppSec | 8012 |

**Узнать заранее:** адрес сервера, без `http://` и порта. Ниже он `server.company.local`.

## 1. Видит ли компьютер сервер

```powershell
Test-NetConnection server.company.local -Port 8010
```

Ждём `TcpTestSucceeded : True`. `False` — порт закрыт, нужны VPN или правило в брандмауэре. До этого
работайте по [INSTALL-LOCAL.md](INSTALL-LOCAL.md).

## 2. Скопировать агентов

Закрыть OpenCode. Из папки проекта скопировать агентов и скилл, старые файлы заменятся:

```powershell
New-Item -ItemType Directory -Force $env:USERPROFILE\.config\opencode\agents, $env:USERPROFILE\.config\opencode\skills | Out-Null
```

```powershell
Copy-Item pc\agents\*.md $env:USERPROFILE\.config\opencode\agents\ -Force
```

```powershell
Copy-Item pc\skills\task-plan $env:USERPROFILE\.config\opencode\skills\ -Recurse -Force
```

Файл `dojo.md` нужен только AppSec, остальные удаляют его из `.config\opencode\agents`.

## 3. Прописать сервер в конфиге

Открыть `%USERPROFILE%\.config\opencode\opencode.jsonc`, сначала сделав его копию.

**В `permission`** последними, после строк `jira_jira_…`, добавить:

```json
"kb_*": "deny",
"code-graph_*": "deny",
"dojo_*": "deny"
```

Так и надо: поиском пользуются агенты, у них своё разрешение.

**В `mcp`** перед строкой `"jira": {` вставить, заменив адрес сервера:

```json
"kb": {
  "type": "remote",
  "url": "http://server.company.local:8010/mcp",
  "oauth": false,
  "enabled": true,
  "timeout": 120000,
  "codemode": false
},
"code-graph": {
  "type": "remote",
  "url": "http://server.company.local:8011/mcp",
  "oauth": false,
  "enabled": true,
  "timeout": 120000,
  "codemode": false
},
```

Между строками и блоками нужны запятые, после последнего — нет. AppSec добавляет такой же блок с
именем `dojo` и портом 8012.

## 4. Документы и код в разборе задачи

В `pc\jira\jira.env` убрать `#` у строки `KB_URL` и вписать адрес:

```
KB_URL=http://server.company.local:8010/mcp
```

Полностью перезапустить OpenCode.

Обновить потом — `git pull` и повторить шаг 2.

## 5. Проверить в чате

| Написать | Должно быть |
|---|---|
| `посмотри в документации, как получить доступ` | ответ со ссылкой на страницу |
| `где в коде проверяется токен?` | файл и строка |
| `разбери задачу DEMO-12` | план с файлами и страницами |

Модель сама не позвала агента — сказать прямо: «спроси субагента docs: …».

## Если не получилось

| Что видно | Что сделать |
|---|---|
| Не ищет по документам и коду | порт закрыт: VPN, брандмауэр; можно пробросить порты по SSH — [pc/README.md](README.md#если-не-работает) |
| Порт открыт, а поиска нет | мешает прокси: добавить адрес сервера в переменную среды `NO_PROXY` |
| OpenCode не запускается или ругается на конфиг | лишняя или пропущенная запятая; вернуть копию и повторить шаг 3 |
| Не видит агентов | `agents` и `skills` должны лежать рядом с `opencode.jsonc`; OpenCode должен быть 2.x |

Убрать поиск, Jira останется: удалить эти файлы агентов, блоки `kb` и `code-graph` и строки из шага 3.
