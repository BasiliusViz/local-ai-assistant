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
git log --oneline -1; git status --short | head
docker compose ps
./healthcheck.sh
(systemctl list-timers --all; systemctl --user list-timers --all) 2>/dev/null | grep local-ai
```

Ждём: контейнеры `running`, три коллекции не пустые, таймеры со свежей датой в `LAST`
(расписание через cron — вместо таймеров `crontab -l`).

## 0.2. Инструменты и модель

```bash
python3 selftest.py
```

Ждём все проверки зелёными. Код на сервере старее репозитория — это нормально, пока не обновляем.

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

# Шаг 1в. Вход к MCP по токену

Старый стек не меняется и не перезапускается. На сервере.

## 1в.1. Настройки

```bash
cd server
cp -n .env.example .env && chmod 600 .env
for n in MCP_TOKEN MCP_TOKEN_DOJO; do sed -i "s/^$n=$/$n=$(openssl rand -hex 32)/" .env; done
docker network ls | grep _default
grep -E '^(OLD_NETWORK|GATE_IMAGE|GATE_PORT)=' .env
```

Токены вписываются сами, готовые не перезаписываются. Ждём: сеть старого стека из списка
совпадает с `OLD_NETWORK`. Нет — поправить в `server/.env`. `GATE_IMAGE` — адрес nginx в Nexus
(как `WEBUI_TLS_IMAGE` в корневом `.env`).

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

На сервере, из корня репозитория. Нужен работающий шаг 1в.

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
export LOCALAI_MCP_TOKEN=$(sed -n 's/^MCP_TOKEN=//p' server/.env)
python3 server/eval/search_eval.py run --label "старый kb" --save data/eval/old.json
```

Ждём таблицу по источникам, под ней промахи: что ждали и что нашлось. Колонка «ошибок»
должна быть `0`, иначе это поломка, а не качество поиска. Только документы — `--source docs`.
В обход gate: `--url http://127.0.0.1:8010/mcp`.

Прислать таблицу. Файл `old.json` не удалять: с ним сравним новый `kb`. Повторный прогон его
сам не затрёт: нужно другое имя или `--force`. В нём вопросы и
названия документов, наружу не отдавать.

## 1б.3. Сравнение (после шага 1г)

```bash
python3 server/eval/search_eval.py compare data/eval/old.json data/eval/new.json
```

Ждём «Итог: лучше» или «столько же». «Сравнение неполное» — на части вопросов сервер ответил
ошибкой: починить и повторить прогон.
