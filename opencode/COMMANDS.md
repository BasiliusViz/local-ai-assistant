> OpenCode и Jira. Команды запускать из корня репозитория.

# Jira из OpenCode, без сервера

22.12.2026. Всё на своей машине (Windows), сервер LOCAL-AI не нужен.
Проверено на заглушках с OpenCode 1.18.16; на живой Jira и модели — нет.
Окно модели нужно от 32k: промпт OpenCode с инструментами Jira — ~47 тыс. символов.

## Шаг 1. Настройки Jira

```powershell
git pull
Copy-Item opencode\jira\jira.env.example opencode\jira\jira.env
notepad opencode\jira\jira.env
```

Скрипты переехали из `local\`. Если там остался ваш `local\jira.env` — вместо
копирования образца: `Move-Item local\jira.env opencode\jira\jira.env`. В файле:
`JIRA_URL`, `JIRA_TOKEN`, `JIRA_WRITE_PROJECTS=<тестовый проект>`,
`JIRA_CREATE_PROJECT=<он же>`; при ошибке SSL — `JIRA_CA`. `KB_URL` не задавать.

## Шаг 2. Доступ к Jira без модели (только чтение)

```powershell
py -3 opencode\jira\jira_comment_mcp.py --check ТЕСТ-1
```

```powershell
py -3 opencode\jira\jira_comment_mcp.py --my
```

Ждём «Токен принят: <имя>» и список своих задач.

## Шаг 3. Подключить к OpenCode

В свой `%USERPROFILE%\.config\opencode\opencode.jsonc` перенести из
`opencode/opencode.example.jsonc` блок `mcp` -> `jira` (вписать полный путь) и пять строк
`jira_jira_*` из `permission`. Провайдера модели не трогать.

```powershell
opencode mcp list
```

Ждём `jira connected`.

## Шаг 4. В OpenCode, по порядку

1. «мои задачи» — `jira_my_issues`, тот же список, что в шаге 2.
2. «анализ задачи 1» — `jira_analyze`; без сервера разбор без документации и кода.
3. «отпиши в ТЕСТ-1: проверка OpenCode» — черновик -> «да» -> OpenCode
   спрашивает разрешение -> Allow **once** -> комментарий в Jira.
4. «создай такую же задачу как ТЕСТ-1: проверка OpenCode» — `jira_issue_like`.
5. «поменяй в ТЕСТ-1 приоритет на Low» — черновик «было -> стало».

Не нажимать Allow **always** на записи: дальше разрешение не спросит.
Прислать: где модель взяла не тот инструмент или записала без вопроса.
