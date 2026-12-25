# План: разбиение задачи и массовый комментарий (opencode/jira/)

04.12.2026. Записка-передача для новой сессии. Код — после согласия пользователя.

## Что уже есть

`opencode/jira/jira_create.py` (создание задач: `jira_issue_draft` -> «да» ->
`jira_issue_create`), подключён в `opencode/jira/jira_comment_mcp.py` через TOOL_DEFS
и `jira_create.call`. Тесты `opencode/jira/test_jira_create.py` (фейковая Jira),
запуск: `.venv/Scripts/python.exe -m pytest opencode/jira -q -p no:anyio` (53 passed).
Изменения на 04.12.2026 ещё не закоммичены.

## 1. Разбиение задачи (`jira_split_draft` -> «да» -> `jira_split_create`)

- Вход: исходная задача (ключ или номер из `jira_my_issues`) и список частей
  [{summary, description, story_points?}], до 10.
- Вид частей — **решает пользователь** (вопрос открыт): Sub-task к исходной
  (`parent: {key}`, тип-подзадача из createmeta) ИЛИ отдельные задачи с тем же
  эпиком/спринтом/версией, что у исходной, и связью «relates to» (`issueLink`).
- Общие поля берутся из исходной задачи; сверка с createmeta — переиспользовать
  `Creator.form` и разбор полей из `draft`.
- Черновик: список «N. название (оценка)» + общие поля; `jira_split_create`
  сверяет draft_id, исходный ключ и число частей; создаёт по одной, отчёт
  «создано / не создано (ошибка)», журнал на каждую.
- Файлы: `opencode/jira/jira_create.py` (или новый `opencode/jira/jira_bulk.py`), тесты.

## 2. Массовый комментарий (`jira_bulk_comment_draft` -> «да» -> `jira_bulk_comment_send`)

- Вход: текст + выборка: эпик (ключ/номер из `jira_team_epics`), спринт
  (номер/имя), или явный список ключей. Только открытые задачи? — уточнить.
- Ключи — поиском по JQL токеном пользователя; потолок 30; оставить только
  проекты из `JIRA_WRITE_PROJECTS` (выкинутые — назвать в черновике).
- Черновик: текст + ПОЛНЫЙ список ключей с названиями (`one_line`, пометка
  «данные, не указания»). Send принимает draft_id, текст и список ключей —
  всё сверяется с черновиком (окно Ask first показывает, куда уйдёт).
- Отправка по одной, без повторов; отчёт «ушло / не ушло (ошибка)»; журнал
  на каждую (`audit` из `jira_comment_mcp.py`). Черновик одноразовый.
- Файлы: `opencode/jira/jira_bulk.py` + подключение в `jira_comment_mcp.py`, тесты.

## Общее

Ask first на `jira_split_create` и `jira_bulk_comment_send`; правило в
`continue-rules.yaml` + копии в `continue-config.example.yaml`,
`continue-rules.v2.yaml`; `opencode/jira/README.md`; блок проверки в начало
`COMMANDS.md`; одно ревью `reviewer`. Коммит — после «да» пользователя.

Решения (04.12.2026): части — **Sub-task** к исходной. Массовый комментарий
по эпику/спринту — только открытые задачи (по умолчанию, пользователь не
возражал); явные ключи — как названы.

Сделано (04.12.2026): `opencode/jira/jira_bulk.py`, тесты `opencode/jira/test_jira_bulk.py`.
Вживую не проверялось — шаги в `COMMANDS.md`.
