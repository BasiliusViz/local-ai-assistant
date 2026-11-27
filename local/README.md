# local/ — скрипты на машине пользователя

Запускаются у себя, а не на сервере LOCAL-AI, с **личным** токеном Jira.
Только стандартная библиотека Python 3 — ставить ничего не нужно.

Почему не на сервере: сервер только читает. Запись через общий токен шла бы
от технической учётки и была бы доступна любому, кто достучится до порта
(аутентификации на портах нет). С личным токеном автор в Jira — сам человек.

| Файл | Что делает |
|---|---|
| `jira_comment_mcp.py` | MCP-сервер для Continue (stdio): комментарии в задачи Jira |
| `jira_probe.py` | разведка формы создания задачи: поля, эпики, спринты (только чтение) |
| `test_jira_comment_mcp.py` | тесты на фейковой Jira: `python -m pytest local -q` |

## Комментарии в Jira из Continue

Как это работает: «отпиши в задачу DEVSEC-12: …» -> модель показывает
черновик (задача, статус, текст) -> «да» -> комментарий от вашего имени,
ссылка на него в ответе. Без «да» в Jira ничего не уходит: отправляется
только показанный черновик, и только один раз.

### Настройка (один раз)

1. Python 3: `py -3 --version`.
2. Скопировать `jira_comment_mcp.py` к себе, например в `C:\tools\`.
3. Токен: Jira -> профиль -> Personal Access Tokens -> создать.
4. Проверить доступ (только читает):

   ```powershell
   $env:JIRA_URL="https://jira.company.local"; $env:JIRA_TOKEN="<токен>"; py -3 C:\tools\jira_comment_mcp.py --check DEVSEC-12
   ```

   Ждём «Токен принят: <имя>» и название задачи.

   Весь путь без Continue — черновик, «да» в консоли, комментарий:

   ```powershell
   py -3 C:\tools\jira_comment_mcp.py --try DEVSEC-12 "проверка, не обращайте внимания"
   ```
5. В `~/.continue/config.yaml`, раздел `mcpServers`:

   ```yaml
   - name: jira-comments
     type: stdio
     command: py
     args: ["-3", "C:/tools/jira_comment_mcp.py"]
     env:
       JIRA_URL: https://jira.company.local
       JIRA_TOKEN: <токен>
       JIRA_WRITE_PROJECTS: DEVSEC
   ```

6. Continue -> Tools -> `jira_comment_send` -> **Ask first**.

### Переменные

| Переменная | Зачем |
|---|---|
| `JIRA_URL`, `JIRA_TOKEN` | адрес Jira и личный токен |
| `JIRA_USER`, `JIRA_PASSWORD` | только для Jira без PAT (Basic auth) |
| `JIRA_WRITE_PROJECTS` | куда можно писать, через запятую. Пусто — в любой проект |
| `JIRA_COMMENT_FOOTER` | приписка в конце, например `_написано с ИИ-ассистентом_` |
| `JIRA_AUDIT_LOG` | журнал отправленного, по умолчанию `~/.local-ai/jira_comments.log` |
| `JIRA_CA` | корневой сертификат компании, если ошибка SSL |

Markdown модели переводится в разметку Jira: заголовки, **жирный**, списки
`1.`, `код`, блоки кода, ссылки.

### Ошибки

- `401` — токен не принят или истёк.
- `403` — нет прав комментировать эту задачу.
- `404` — нет задачи или нет прав её видеть.
- `CERTIFICATE_VERIFY_FAILED` — задать `JIRA_CA`.
- Continue не видит инструменты — в `command` нужен `py` (или полный путь к
  `python.exe`), не `python` из Microsoft Store.
