# План: редактирование существующей задачи (opencode/jira/)

07.12.2026. Записка-передача для новой сессии. Код — после согласия пользователя.

## Что уже есть

`opencode/jira/jira_comment_mcp.py` (MCP по stdio, токен пользователя) подключает
`jira_create.py` (создание, образец) и `jira_bulk.py` (подзадачи, комментарий
во много задач) через TOOL_DEFS и `call`. Всё пишущее — по схеме
«черновик -> «да» -> запись», повтор черновика не проходит, журнал
`JIRA_AUDIT_LOG`. Тесты на фейковой Jira: `python -m pytest opencode/jira -q -p no:anyio`.
Изменять существующую задачу сейчас нельзя ничем.

## Инструменты: `jira_issue_edit_draft` -> «да» -> `jira_issue_edit`

- Файл: новый `opencode/jira/jira_edit.py` (класс `Editor`, TOOL_DEFS, `call`),
  подключение в `jira_comment_mcp.py`; тесты `opencode/jira/test_jira_edit.py`.
- Вход: `key` (ключ или номер из `jira_my_issues`) и что поменять:
  summary, description, assignee («я»/логин/«нет»), priority, version, sprint
  (номер из `jira_sprints`/«нет»), epic (номер из `jira_team_epics`/«нет»),
  story_points, labels, components, `extra` «Поле=значение».
- Черновик: читает задачу и `GET /rest/api/2/issue/{key}/editmeta`; поля,
  которых нет в editmeta, отклоняет с заметкой («нельзя менять: …»).
  Показывает по каждому полю «было -> стало», остальное не трогается.
  Разбор значений (эпик, спринт, версия, исполнитель, свои поля) —
  переиспользовать `Creator` из `jira_create.py`.
- Описание: по умолчанию **дописать в конец** (`description_mode=append`);
  заменить целиком — только явно («замени описание»), и тогда черновик
  показывает старое описание целиком, чтобы его не потерять.
- Запись: `jira_issue_edit(draft_id, key)` сверяет ключ с черновиком, заново
  читает задачу: если выбранные поля поменялись после черновика — отказ
  «задачу уже изменили, сделайте черновик заново». Затем
  `PUT /rest/api/2/issue/{key}` только с изменёнными полями
  (`?notifyUsers` не трогаем), журнал: ключ, поля, было/стало.
- Проекты: только `JIRA_WRITE_PROJECTS` (как у подзадач) — **решает пользователь**.
- Не делаем: статус (переходы `transitions` — отдельно, если нужно),
  удаление, автора, связи, вложения, Time Tracking.

## Правила и документы

- `continue-rules.yaml` + `continue-config.example.yaml`: «поменяй в DEVSEC-1
  исполнителя / добавь в описание / перенеси в спринт 2» -> `jira_issue_edit_draft`;
  `jira_issue_edit` — только после «да». Проверить YAML на разбор.
- Ask first на `jira_issue_edit`: `opencode/jira/README.md`, `guides/JIRA-CONTINUE.md`,
  пересобрать `guides/confluence/`:
  `python guides/confluence/md2wiki.py guides/JIRA-CONTINUE.md guides/confluence`.
- `COMMANDS.md`: шаг проверки на тестовой Jira; `--edit KEY` для проверки без Continue.

## Вопросы пользователю

1. Менять статус (переходы) — в этом же шаге или отдельно?
2. Редактирование только в проектах `JIRA_WRITE_PROJECTS` или в любом, куда пускает токен?
3. Описание по умолчанию дописывать в конец (как в плане) или заменять?
