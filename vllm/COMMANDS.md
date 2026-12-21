> vLLM и шлюз модели. Команды запускать из корня репозитория.

# Переезд на vLLM

21.12.2026. План — `PLAN-VLLM.md`. Шаги А0–А1 можно делать сейчас,
остальные — после кода (помечены). Вывод каждого шага прислать целиком.

## Шаг А0. Замер «до» на Ollama

```bash
mkdir -p ~/vllm-baseline
python3 selftest.py | tee ~/vllm-baseline/selftest.txt
docker compose exec -e KB_EXPAND=0 kb python -m kb.eval | tee ~/vllm-baseline/eval-expand0.txt
docker compose exec -e KB_EXPAND=1 kb python -m kb.eval | tee ~/vllm-baseline/eval-expand1.txt
docker compose exec kb python -m kb.dojo_tool_eval --model "$(grep ^GEN_MODEL= .env | cut -d= -f2)" | tee ~/vllm-baseline/dojo-tools.txt
```

## Шаг А1. vLLM целиком (когда поднимут)

В `.env`: `VLLM_URL`, `VLLM_API_KEY`, `VLLM_AUTH_HEADER`, `VLLM_AUTH_PREFIX`
(как в «Этап 1» ниже).

```bash
python3 vllm/check_vllm.py --long 24000 --parallel 8
python3 vllm/check_vllm.py --skip-main --embed-url http://АДРЕС-ЭМБЕДДЕРА/v1 --embed-model bge-m3 \
  --compare-embed --compare-index 5
```

Прислать: какой способ выключить размышление прошёл, есть ли `tool_calls`,
окно, косинус мин по каждому источнику.

## Шаг А8. Переформулировка `kb` на vLLM (после кода А2–А7)

```bash
git pull
cp .env .env.ollama                 # откат: cp .env.ollama .env
# в .env: LLM_BACKEND=vllm, OLLAMA_URL=<шлюз vLLM>/v1, GEN_MODEL=<имя из /v1/models>,
# EMBED_URL=<текущий Ollama>/v1 — эмбеддер пока старый
docker compose up -d --build kb dojo
python3 selftest.py
docker compose exec -e KB_EXPAND=1 kb python -m kb.eval
```

Ждём selftest без FAIL и eval не хуже `~/vllm-baseline/eval-expand1.txt`.
Хуже — `cp .env.ollama .env && docker compose up -d kb dojo`.

## Шаг А10. Open WebUI на vLLM (после кода А10)

```bash
git pull
docker compose --profile webui up -d --build ollama-gate open-webui
./check-ollama-gateway.sh --v1
```

Дальше — ручная проверка в браузере: модель в списке, ответ идёт потоком,
инструмент вызывается.

## Шаг А11. Эмбеддер на vLLM, сверка прошла (косинус мин > 0.99)

```bash
# в .env: EMBED_URL=<шлюз vLLM эмбеддера>/v1
docker compose up -d kb dojo
python3 selftest.py
docker compose exec -e KB_EXPAND=0 kb python -m kb.eval
```

## Шаг А11-б. Эмбеддер на vLLM, сверка НЕ прошла — новые коллекции

```bash
sudo systemctl stop 'local-ai-*.timer'      # после: sudo systemctl start 'local-ai-*.timer'
MSYS_NO_PATHCONV=1 docker compose run --rm -e KB_EMBED_URL=<эмбеддер>/v1 \
  -e KB_COLLECTION=knowledge_v2 kb python -m kb.doc_index /docs/confluence --source confluence
# так же — остальные источники, jira_index, dojo_index, code_index (имена — в PLAN-VLLM §3)
docker compose run --rm -e KB_EMBED_URL=<эмбеддер>/v1 -e KB_COLLECTION=knowledge_v2 \
  -e KB_EXPAND=0 kb python -m kb.eval
```

Eval не хуже — переключить имена коллекций и `EMBED_URL` в `.env`,
`docker compose up -d kb dojo`, включить таймеры. Старые коллекции не
удалять две недели.

# Этап 1: модели — основная, решений, эмбеддер (OpenCode + vLLM)

17.12.2026. Проверяем всё, на чём стоят агенты. Что попросить у владельцев
vLLM, чек-лист OpenCode и итоговая таблица — `vllm/VLLM-START.md`.
В `.env`: `VLLM_URL`, `VLLM_API_KEY`, `VLLM_AUTH_HEADER`, `VLLM_AUTH_PREFIX`.
Вывод каждого шага прислать целиком.

## Шаг 1. Основная модель + маршрут на ней

```bash
git pull
python3 vllm/check_vllm.py
python3 vllm/check_vllm.py --long 24000 --parallel 8 --no-route
```

Ждём `OpenCode: всё есть` и `Агенты: всё есть`. Строка «основная модель:
маршрут, 20 вопросов» — точность запасного пути модели решений.

## Шаг 2. Эмбеддер в индексе — тот же, что в Ollama (без vLLM)

На сервере (Qdrant на `localhost:6333`). Сначала текущий Ollama против
векторов в Qdrant — подтверждает, что сверка сама по себе честная:

```bash
python3 vllm/check_vllm.py --skip-main --embed-url ollama --embed-model bge-m3 --compare-index 5
```

Адрес, ключ и `OLLAMA_API` (native/openai) берутся из `.env`. Ждём `Эмбеддер: всё есть`, косинус мин > 0.99 по каждому
источнику (`knowledge/<source>`, `code`).

## Шаг 3. Эмбеддер на vLLM (когда поднимут bge-m3)

```bash
python3 vllm/check_vllm.py --skip-main --embed-url http://АДРЕС/v1 --embed-model bge-m3 \
  --compare-embed --compare-index 5
```

Все строки `индекс …: кандидат` OK — переезд без переиндексации. FAIL —
эмбеддер остаётся на Ollama.

## Шаг 4. `kb` через `/v1` (OpenAI-совместимое API)

```bash
grep OLLAMA_API .env              # native -> поменять на openai
sed -i 's/^OLLAMA_API=native/OLLAMA_API=openai/' .env
docker compose up -d kb dojo      # пересоздать с новой переменной
python3 selftest.py
```

Ждём живой поиск без ошибок. Падает — вернуть `OLLAMA_API=native` и
`docker compose up -d kb dojo`.

## Шаг 5. Модель решений (когда поднимут)

JEV-27B-VL (`/v1/decide`) или Clef-flash (`/v1/systemone`):

```bash
python3 vllm/check_vllm.py --skip-main --decision-api decide --decision-url http://АДРЕС/v1
python3 vllm/check_vllm.py --skip-main --decision-api systemone --decision-url http://АДРЕС/v1 \
  --decision-model Cloudflare/clef-flash
```

Ждём «формат ответа» OK и точность маршрута не хуже, чем у основной модели в
шаге 1, уверенных ошибок (p ≥ 0.8) — не больше одной.

# Шлюз Ollama под OpenCode — проверка /v1

09.12.2026. OpenCode ходит в модель только через `/v1/chat/completions`
(Continue — через `/api/chat`). Проверяем, пускает ли шлюз `/v1` и какое
окно у модели через него. На сервере, из папки репозитория:

```bash
git pull
./check-ollama-gateway.sh --v1
```

Модель ответит дважды по одному токену (короткий и длинный запрос, ~8 тыс.
токенов) — видеокарта занята на несколько секунд, лучше не в час пик.
Как читать:

- `ЗАКРЫТО POST /v1/chat/completions` — шлюз не пускает; просить открыть
  этот путь (только его, pull/delete/create не нужны)
- `окно ~4096` (или около того) — `/v1` открыт, но промпт режется; нужен
  `OLLAMA_CONTEXT_LENGTH=16384` на машине с Ollama или модель с `num_ctx 16384`
- `ИТОГ: ... OpenCode можно пробовать` — делаем пробный `opencode.json`

Прислать весь вывод (ключ скрипт не печатает).

10.12.2026: `/v1` открыт, 8 тыс. токенов прошли целиком, модель на шлюзе —
`qwen3.6:35b`. Настоящий размер окна — длинным запросом (до минуты):

```bash
git pull
./check-ollama-gateway.sh --v1 32000
```

Если при запуске `./.env: line 128: ...: command not found` — в строке 128
`.env` значение с пробелами или запятыми без кавычек. Взять значение в
двойные кавычки: `ИМЯ="а, б, в"`. Иначе bash-скрипты получают его обрезанным.
