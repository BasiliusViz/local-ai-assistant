# Переключение на новую структуру

По порядку, по одной команде. После каждой — чего ждать; не совпало — остановиться и не идти дальше.
Порядок: А (отправить ветку) → Б (сервер) → В (OpenCode) → Г (влить в `main`). Откат сервера — в конце.

**Не проверялось:** сборка образов и запуск на сервере. На рабочей машине Docker не работает, там проверены
`docker compose config` и тесты. Данные не меняются: база, папки, порты и `.env` прежние, переиндексации нет.

## А. На этом компьютере (PowerShell)

Отправить ветку, `main` не меняется:

```powershell
git -C C:\Users\darti\Desktop\LOCAL-AI push origin claude/showcase-docs-9abe79
```

Ждём `new branch`.

## Б. Сервер

**1.** Папка проекта; все следующие команды — из неё:

```bash
cd /srv/local-ai
```

**2.** Нет ли своих правок:

```bash
git status --short | grep -v '^??'
```

Ждём: пусто.

**3.** Адреса на месте (значения не печатаются):

```bash
grep -cE '^(VLLM_URL|VLLM_EMBED_URL|VLLM_EMBED_MODEL)=.' .env
```

Ждём `3`.

**4.** Отчёт «до», до 10 минут:

```bash
bash server/check.sh; cp data/server-check.txt data/check-before.txt
```

Ждём «ИТОГ». Если что-то не работает уже сейчас, это видно здесь.

**5.** Остановить расписание, чтобы обновление не началось посередине:

```bash
sudo systemctl stop 'local-ai-*.timer'
```

**6.** Не идёт ли обновление прямо сейчас:

```bash
systemctl list-units 'local-ai-*.service' --state=active,activating --no-legend
```

Ждём: пусто. Не пусто — подождать и повторить.

**7.** Пометить рабочие образы, на них откатываемся:

```bash
for s in kb dojo code-graph cb-graph; do docker tag "$(docker inspect -f '{{.Image}}' $s)" "$(docker inspect -f '{{.Config.Image}}' $s):before"; done
```

**8.** Проверить пометки:

```bash
docker images | grep -c before
```

Ждём `4`. Меньше — **дальше не идти**: откатываться будет не на что.

**9.** Перейти на ветку:

```bash
git fetch origin && git switch claude/showcase-docs-9abe79
```

Ждём `Switched to a new branch`.

**10.** Собрать образы. Поиск в это время работает:

```bash
docker compose build kb dojo code-graph cb-graph
```

Ждём конец без `ERROR`. Упало — `git switch main && sudo systemctl start 'local-ai-*.timer'`: контейнеры
не трогались, всё как было.

**11.** Запустить новое. Поиск прервётся примерно на минуту:

```bash
docker compose up -d kb dojo code-graph cb-graph
```

Ждём `Started` у четырёх. Предупреждение `orphan containers` — это веб-чат, не мешает.

**12.** Расписание с новыми путями, от того же пользователя, что и раньше:

```bash
sudo ./server/schedule/install-timers.sh
```

Ждём пять таймеров в списке. Без systemd — `./server/schedule/install-cron.sh`.

**13.** Отчёт «после»:

```bash
bash server/checks/check.sh
```

Ждём «Все проверки выполнились» или то же, что было «до».

**14.** Сравнить:

```bash
diff data/check-before.txt data/server-check.txt
```

Ждём: разница только в датах, времени, версии кода и секундах; число записей в индексе то же.

**15.** Сколько описаний репозиториев перепишется ночью. Модель не вызывается, занимает несколько минут:

```bash
python3 server/graph/summarize.py prepare | tail -1
```

Ждём «Вызовов модели понадобится» — единицы или десятки, «уже готово» — почти всё. Если наоборот, ночью
займётся видеокарта: разобраться до 2:00. Описаний никогда не делали — будет ноль готовых, это нормально.

**16.** Остановить веб-чат, если он ещё запущен: он работал через Ollama. Контейнеры не удаляются:

```bash
docker stop open-webui webui-tls ollama-gate reranker
```

`No such container` — его и не было.

## В. Компьютер с OpenCode (PowerShell)

Агенты переустанавливать не нужно: их тексты и адреса прежние. Меняется только место скриптов Jira.

**1.** Откуда OpenCode запускает Jira:

```powershell
Select-String -Path $env:USERPROFILE\.config\opencode\opencode.jsonc -Pattern 'jira_comment_mcp.py'
```

В пути нет `opencode/jira` (отдельная папка вроде `C:/Tools/jira-opencode`) — **больше ничего не нужно**,
перейти к проверке. Есть — выполнить 2–4 в папке проекта.

**2.** Взять ветку (в папке не должно быть своих правок):

```powershell
git fetch origin; git switch claude/showcase-docs-9abe79
```

**3.** Перенести файл с токеном:

```powershell
Move-Item opencode\jira\jira.env pc\jira\jira.env
```

**4.** Проверить доступ:

```powershell
py -3 pc\jira\jira_comment_mcp.py --my
```

Ждём список своих задач. Затем в `opencode.jsonc` заменить `opencode/jira` на `pc/jira` и полностью
перезапустить OpenCode.

**Проверка в новом чате:** «спроси субагента docs: …» (вопрос с известным ответом) — ответ со ссылкой;
«мои задачи» — список.

**Назад:** `Move-Item pc\jira\jira.env opencode\jira\jira.env`, `git switch main`, вернуть путь в конфиге.

## Г. Влить в `main` — когда Б и В прошли

В основной папке лежат незакоммиченные правки; 25.12.2026 проверено, что все они уже есть в ветке.

**1.** Убедиться, что новых с тех пор нет:

```powershell
cd C:\Users\darti\Desktop\LOCAL-AI
```

```powershell
git diff 390446b --stat -- . ":!guides/presentation"
```

Ждём ровно две строки: `PLAN-SHOWCASE.md` и `SPEC-SHOWCASE.md`. Есть другие — остановиться.

**2.** Копия правок на всякий случай:

```powershell
git diff --output=..\local-ai-before.patch
```

**3.** Убрать правки, которые уже в ветке:

```powershell
git restore .
```

```powershell
Remove-Item guides\SPEC-SHOWCASE.md, guides\PLAN-SHOWCASE.md
```

**4.** Влить и отправить:

```powershell
git merge claude/showcase-docs-9abe79
```

Ждём `Fast-forward`.

```powershell
git push origin main
```

**5.** Сервер — обратно на `main`, пересборка не нужна, код тот же:

```bash
git switch main && git pull
```

**6.** Через неделю убрать старые образы на сервере:

```bash
docker images --format '{{.Repository}}:{{.Tag}}' | grep ':before$' | xargs docker rmi
```

## Откат сервера

Если после шага Б-11 что-то не так. Без сборки, пара минут.

**1.**

```bash
sudo systemctl stop 'local-ai-*.timer'
```

**2.**

```bash
git switch main
```

**3.** Вернуть помеченные образы:

```bash
for s in kb dojo code-graph cb-graph; do i=$(docker inspect -f '{{.Config.Image}}' $s); docker tag "$i:before" "$i:latest"; done
```

**4.** Обязательно с `--no-build`:

```bash
docker compose up -d --no-build kb dojo code-graph cb-graph
```

**5.**

```bash
sudo ./install-timers.sh
```

**6.** Ждём то же, что в отчёте «до»:

```bash
bash server/check.sh
```

Веб-чат, если останавливали: `docker start ollama-gate open-webui webui-tls`.
