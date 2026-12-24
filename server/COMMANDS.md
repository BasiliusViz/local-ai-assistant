> Новая серверная часть. Команды запускать из корня репозитория.

# Шаг 0. Состояние сервера перед агентами

22.12.2026. План — `guides/PLAN-SERVER.md`. Только чтение, ничего не меняет.
На сервере, из папки репозитория. Прислать вывод; адреса и названия закрытых
пространств можно замазать.

## Всё одной командой

```bash
bash server/check.sh
```

До 10 минут, занимает видеокарту проверкой окна. В конце — «ИТОГ», весь вывод в
`data/server-check.txt`: его и прислать. Отдельно остаётся только 0.5 на рабочей машине.
Ниже то же самое по частям.

Там же видно, есть ли сертификат для HTTPS. Сам файл `.key` никому не отправлять.

## После `git pull` 23.12.2026: закрыть находки Dojo в `kb_search`

```bash
docker compose up -d --build kb dojo
```

Из корня репозитория. Без пересборки остаётся старый код, и общий токен открывает находки.

## 0.1. Живо ли всё

```bash
docker compose ps
python3 server/check_mcp.py
```

Ждём: контейнеры `running`, у каждого сервера список инструментов, живой поиск что-то нашёл.

## 0.3. Что лежит в индексе

```bash
for f in source space; do echo "== $f"; curl -s -X POST localhost:6333/collections/knowledge/facet -H 'Content-Type: application/json' -d "{\"key\":\"$f\",\"limit\":300}" | python3 -c "import json,sys; [print(h['count'], h['value']) for h in json.load(sys.stdin)['result']['hits']]"; done
for c in code code_cb; do echo "== $c"; curl -s -X POST localhost:6333/collections/$c/facet -H 'Content-Type: application/json' -d '{"key":"repo","limit":300}' | python3 -c "import json,sys; [print(h['count'], h['value']) for h in json.load(sys.stdin)['result']['hits']]"; done
```

Смотрим: есть ли пространства, проекты или репозитории, которые видеть должны не все;
есть ли источник `progit` (без него старый `kb.eval` не работает).

## 0.4. Модель и эмбеддер (vLLM)

```bash
python3 vllm/check_vllm.py --long 24000 --no-route
python3 vllm/check_vllm.py --skip-main --compare-index 5
```

До пары минут, занимает видеокарту. Ждём «OpenCode: всё есть», окно не меньше 32k, у индексов
косинус больше 0.99. Адреса — в корневом `.env`: `VLLM_URL`, `VLLM_EMBED_URL`.

## 0.5. Какие порты видны снаружи

На сервере:

```bash
ss -ltn | grep -E ':(6333|6334|8010|8011|8012|8013|8081) '
```

На рабочей машине (Windows), вместо АДРЕС — сервер:

```powershell
6333,6334,8010,8011,8012,8013 | ForEach-Object { "$_ " + (Test-NetConnection АДРЕС -Port $_ -WarningAction SilentlyContinue).TcpTestSucceeded }
```

Нужно: 8010, 8011, 8013 — `True`, иначе OpenCode до сервера не достанет (сеть, VPN,
брандмауэр). 6333 и 6334 сейчас могут быть `True` — закроем на шаге 1.

# Шаг 1в. Вход к MCP по токену (ОТЛОЖЕН 24.12.2026)

Ждёт образа nginx из Nexus. Шаги 1б и 2 идут без него.

Старый стек не меняется и не перезапускается. На сервере.

## 1в.1. Настройки

```bash
cd server
cp -n .env.example .env && chmod 600 .env
for n in MCP_TOKEN MCP_TOKEN_DOJO; do sed -i "s/^$n=$/$n=$(openssl rand -hex 32)/" .env; done
IMG=$(sed -n 's/^WEBUI_TLS_IMAGE=//p' ../.env)
[ -n "$IMG" ] && sed -i "s|^GATE_IMAGE=$|GATE_IMAGE=$IMG|" .env
docker network ls | grep _default
grep -E '^(OLD_NETWORK|GATE_IMAGE|GATE_PORT)=' .env
```

Токены вписываются сами, готовые не перезаписываются. Ждём: сеть старого стека из списка
совпадает с `OLD_NETWORK`. Нет — поправить в `server/.env`. `GATE_IMAGE` — nginx с адресом
Nexus в начале; подставляется из `WEBUI_TLS_IMAGE` корневого `.env`, пусто — вписать самому.

## 1в.2. Запуск

```bash
docker compose config -q && docker compose up -d
docker compose ps
```

Ждём `running`, через полминуты `healthy`. Перезапускается — `docker compose logs gate`:
там написано, что не так с токеном.

## 1в.3. Проверка на сервере

```bash
bash gate/check-gate.sh
```

Ждём 10 плюсов и «Всё хорошо». `502` — этот контейнер выключен или сеть не та; остальные
при этом работают.

## 1в.4. Токена нет в журнале

```bash
for n in MCP_TOKEN MCP_TOKEN_DOJO; do docker compose logs gate | grep -cF "$(sed -n "s/^$n=//p" .env)"; done
```

Ждём `0` и `0`.

## 1в.5. С рабочей машины (Windows)

Вместо АДРЕС — сервер. Токен не нужен: проверяем, что порт виден и без токена не пускают.

```powershell
curl.exe -s -o NUL -w "%{http_code}" --noproxy "*" -X POST http://АДРЕС:8020/kb/mcp
```

Ждём `401`. `000` — порт закрыт сетью, VPN или брандмауэром.

Остановить вход (старый стек не затронет): `docker compose down` из папки `server`.

# Шаг 1б. Замер «до»

На сервере, из корня репозитория. Вход по токену не нужен.

## 1б.1. Вопросы

```bash
mkdir -p data/eval
cp -n server/eval/questions.example.json data/eval/questions.json
```

Заменить выдуманные вопросы своими, по 10–15 на источник; начать с документов.
- `source`: `docs`, `code`, `cb` или `jira`;
- `expect`: что должно быть в названии или ссылке — название страницы, `pageId=123`, путь
  файла, номер задачи. Несколько значений — подойдёт любое;
- ответа в базе нет — вместо `expect` написать `"no_answer": true`. Таких 2–3 на источник.

## 1б.2. Прогон

```bash
python3 server/eval/search_eval.py run --url http://127.0.0.1:8010/mcp --label "старый kb" --save data/eval/old.json
```

Ждём таблицу по источникам, под ней промахи: что ждали и что нашлось. Колонка «ошибок»
должна быть `0`, иначе это поломка, а не качество поиска. Только документы — `--source docs`.

Прислать таблицу. Файл `old.json` не удалять: с ним сравним новый `kb`. Повторный прогон его
сам не затрёт: нужно другое имя или `--force`. В нём вопросы и
названия документов, наружу не отдавать.

## 1б.3. Сравнение (после шага 1г)

```bash
python3 server/eval/search_eval.py compare data/eval/old.json data/eval/new.json
```

Ждём «Итог: лучше» или «столько же». «Сравнение неполное» — на части вопросов сервер ответил
ошибкой: починить и повторить прогон.

# Шаг 2. Поиск по документации из OpenCode

На рабочей машине (Windows), из корня репозитория. Вход по токену не нужен. Пока его нет —
только для себя, коллегам не раздавать.

## 2.1. Виден ли сервер

Вместо АДРЕС — сервер.

```powershell
(Test-NetConnection АДРЕС -Port 8010 -WarningAction SilentlyContinue).TcpTestSucceeded
```

Ждём `True`. `False` — порт закрывает сеть, VPN или брандмауэр. Если на сервер есть вход по
SSH, можно пробросить порт (окно держать открытым), тогда в 2.3 адрес — `127.0.0.1`:

```powershell
ssh -N -L 8010:127.0.0.1:8010 ЛОГИН@АДРЕС
```

## 2.2. Положить агента

```powershell
New-Item -ItemType Directory -Force "$HOME\.config\opencode\agents" | Out-Null
```

```powershell
Copy-Item server\agents\docs.md "$HOME\.config\opencode\agents\docs.md"
```

## 2.3. Дописать конфиг

Сначала копия:

```powershell
Copy-Item "$HOME\.config\opencode\opencode.jsonc" "$HOME\.config\opencode\opencode.jsonc.bak"
```

В `opencode.jsonc` добавить два куска из `server/opencode.example.jsonc`: строку `"kb_*": "deny"` в
`permission` и блок `kb` в `mcp`. Строки `jira_*` не трогать. Перезапустить OpenCode.

## 2.4. Проверка

По порядку, каждый пункт — в новом разговоре:

1. **Jira по-прежнему спрашивает.** Попросить комментарий в тестовую задачу, дойти до вопроса о
   разрешении и отказать. Вопроса нет — вернуть `.bak` и написать мне.
2. «Спроси субагента docs: <вопрос, ответ на который вы знаете>». Ждём: вызван `docs`, внутри него
   `kb_kb_search`, в ответе ссылка, и она открывается.
3. То же про выдуманное («регламент полётов на Марс»). Ждём «В документации не найдено».
4. «Спроси субагента docs: создай файл test.txt». Ждём: файла нет.
5. Вопрос из п. 2 без слов «спроси субагента». Смотрим, догадается ли модель сама.

Прислать: что вышло по каждому пункту и сколько секунд шёл ответ в п. 2.

Вернуть как было:

```powershell
Copy-Item "$HOME\.config\opencode\opencode.jsonc.bak" "$HOME\.config\opencode\opencode.jsonc"
```
