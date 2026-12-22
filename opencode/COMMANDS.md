> OpenCode и Jira. Команды запускать из корня репозитория.

# Jira из OpenCode, без сервера

22.12.2026. Всё на своей машине (Windows), сервер LOCAL-AI не нужен.
На живой Jira из OpenCode проверено: «мои задачи». Остальное — на заглушках (1.18.16).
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
`JIRA_CREATE_PROJECT=<он же>` (пусто или `*` — проект спросит окном); при ошибке SSL — `JIRA_CA`. `KB_URL` не задавать.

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

## Папка для коллег

```powershell
py -3 opencode\make_package.py
```

Результат — `opencode\dist\jira-opencode.zip`: шесть скриптов, образцы настроек и README. Токена, тестов
и проверочных скриптов там нет. Тексты — в `opencode\package\`.

## Шаг 4. В OpenCode, по порядку

**Проверено на живой Jira 22.12.2026** (OpenCode 2.x, CPS09): пункты 1–7, пачка из 3 задач.
Не проверены: копия с заменой полей, пачки больше 3.

1. «мои задачи» — `jira_my_issues`, тот же список, что в шаге 2.
2. «анализ задачи 1» — `jira_analyze`; без сервера разбор без документации и кода.
3. «отпиши в ТЕСТ-1: проверка OpenCode» — черновик -> «да» -> OpenCode
   спрашивает разрешение -> Allow **once** -> комментарий в Jira.
4. Новая задача кнопками: «создай задачу» — окно «какие поля заполняем» -> значения
   (список — кнопками, текст — ввод) -> черновик -> «Создать» -> Allow **once**.
5. Копия: «создай такую же задачу как ТЕСТ-1: проверка OpenCode» — черновик со всеми
   скопированными полями; «Создать» — всё как в образце, «Изменить поля» — выбрать, что поменять.
6. Пачка: «создай 3 такие же как ТЕСТ-1: Проверка {1-3}» — одно окно на все (до 30).
7. «поменяй в ТЕСТ-1 приоритет на Low» — черновик «было -> стало».

Окно не появилось, модель спросила текстом — ответить текстом, это тоже работает.
Ошибка `Unknown tool 'tools.jira…'` — это OpenCode 2.x (Code Mode): в конфиг, в `mcp` -> `jira`,
добавить `"codemode": false`. Имена `jira_jira_*` в `permission` в 2.x те же (по исходникам 2.6.6).

Не нажимать Allow **always** на записи: дальше разрешение не спросит.
Прислать: где модель взяла не тот инструмент или записала без вопроса.
