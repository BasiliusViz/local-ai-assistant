# План: переезд с Ollama на vLLM

21.12.2026. Статус: **план, код не начат** (ждёт «да»). Команды — в начале
`COMMANDS.md`, раздел «Переезд на vLLM». Проверка самого vLLM уже есть
(`check_vllm.py`, `vllm/VLLM-START.md`): здесь её не повторяем, а
опираемся на её итог.

Два этапа: **А — переезд без поломок** (всё, что работает на Ollama, работает
на vLLM, откат — правкой `.env`), **Б — новое** (агентный слой,
`AGENTS-SPEC.md`). Б начинаем только после двух недель А без отката.

## 1. Где зашита Ollama

| Место | Что там | Что меняется |
|---|---|---|
| `kb/config.py` | `OLLAMA_URL` один на генерацию и эмбеддинги; `OLLAMA_API=native/openai`; `EMBED_DIM=1024` константой; `CODE_COLLECTION`, `CB_COLLECTION` константами | свой адрес эмбеддера; размерность и имена коллекций из env |
| `kb/embedder.py` | native `/api/embed` или `/v1/embeddings` | только `/v1`; длинный вход vLLM не режет, а отвечает 400 — обрезать по `EMBED_MAX_CHARS` (уже есть) и проверить |
| `kb/expander.py` | `reasoning_effort: "none"`, `response_format: json_object`; при ошибке **молча** ищет без переформулировки | способ выключить размышление — по итогу `check_vllm.py` (`reasoning_effort` или `chat_template_kwargs.enable_thinking=false`); тихий откат ловит selftest |
| `kb/report.py`, `code/summarize.py` | свой `chat_endpoint`, `num_ctx` в native, `reasoning_effort` | то же, что expander |
| `docker-compose.yml` | `KB_OLLAMA_*` у `kb`, `dojo`, `ollama-gate`; Open WebUI — `ENABLE_OLLAMA_API`, `OLLAMA_BASE_URLS`, `num_ctx`, `RAG_EMBEDDING_ENGINE=ollama` | новые переменные; Open WebUI — OpenAI-подключение |
| `ollama_proxy.py` / `ollama-gate` | белый список `/api/*` + `/v1/chat,completions,embeddings,models`, поток не буферизует | для vLLM нужны только `/v1/*`; проверить, что свой ключ затирает `Authorization` от Open WebUI |
| `continue-config.example.yaml`, `setup-continue.{sh,ps1}` | `provider: ollama`, `apiBase` без `/v1`, эмбеддер `bge-m3:567m` | `provider: openai`, `apiBase …/v1`, `capabilities: [tool_use]`, ключ в `requestOptions.headers` |
| `deploy.sh`, `healthcheck.sh`, `selftest.py` | список моделей через `/api/tags`, проверка `num_ctx` | `/v1/models`; вместо `num_ctx` — `--max-model-len` |
| `.env.example` | `GEN_MODEL=qwen3:8b`, `EMBED_MODEL=bge-m3`, `OLLAMA_*` | имена моделей vLLM (`--served-model-name`), блок vLLM |

`code-graph`, `cb-graph`, `qdrant` модель не зовут — не трогаем.

## 2. Решения, проверенные под закрытый контур

| Вопрос | Решение | Почему |
|---|---|---|
| Имена переменных | `OLLAMA_*` оставляем как «адрес модели», добавляем `LLM_BACKEND=ollama\|vllm` и `EMBED_URL`/`EMBED_API_KEY` (пусто = как у модели) | переименование всего — риск без пользы; откат = одна строка |
| Размышление у служебных вызовов | по `LLM_BACKEND`: Ollama — `reasoning_effort: none`, vLLM — что прошло в `check_vllm.py` (для Qwen3 обычно `chat_template_kwargs`) | `reasoning_effort: "none"` в части версий vLLM — 400 на валидации, а expander это проглотит |
| `num_ctx` | у vLLM нет; окно одно на процесс — `--max-model-len`. Continue: `contextLength + maxTokens ≤ max-model-len` | Ollama молча обрезал, vLLM отвечает 400 — ошибка видна, но ответа нет |
| Вызов инструментов | у vLLM `--enable-auto-tool-choice --tool-call-parser hermes` (Qwen); в Continue `capabilities: [tool_use]`; в Open WebUI — Function Calling: Native | без парсера вызов приходит текстом; Continue по имени модели может не признать инструменты |
| Ключ и шлюз | тот же шлюз (ключ, белый список `/v1/models`, `/v1/chat/completions`, `/v1/embeddings`, журнал, без буферизации SSE); `--api-key` vLLM — второй замок, не замена | `--api-key` один на всех и пути не режет; `/metrics`, `/tokenize`, `/pooling` наружу не нужны |
| Телеметрия vLLM | попросить у владельцев `VLLM_NO_USAGE_STATS=1`, `DO_NOT_TRACK=1`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` | vLLM по умолчанию шлёт статистику использования наружу |
| Пакеты у нас | новых нет: `httpx` уже в образе, `sync.py` не трогаем | Nexus не нужен |
| Эмбеддер | тот же `bge-m3` в vLLM (`--runner pooling`); решает `check_vllm.py --compare-index`: косинус мин > 0.99 по всем источникам — без переиндексации, иначе — параллельные коллекции (раздел 3) | другая сборка весов (GGUF у Ollama, HF у vLLM) даёт близкие, но не равные векторы |
| Параллельный режим | Ollama не гасим до конца этапа А; переключение по компоненту, у каждого свой откат | один шаг — одна причина, если что-то сломалось |

## 3. Эмбеддинги: переиндексация, откат, параллельный режим

Нужна, только если сверка не прошла, модель другая или размерность не 1024.

- Новые коллекции рядом: `knowledge_v2`, `code_v2`, `code_cb_v2` (имена из env), старые не трогаем.
- Индексируем в них разовыми `docker compose run --rm` с новым эмбеддером; рабочий `kb` всё это время ищет в старых.
- Состояние индексации раздельно: `.index_state.<источник>.json` сейчас не зависит от коллекции — в новую ничего не запишется (хеши «совпали»). Нужен суффикс коллекции в имени (doc, jira, dojo).
- Замер `kb.eval` по новым коллекциям (тот же разовый контейнер), сравнение с замером до.
- Переключение — имена коллекций и `EMBED_URL` в `.env`, `docker compose up -d kb dojo`; таймеры сами пишут в новые.
- Хвост: изменения за время переиндексации догоняет первый инкрементальный прогон после переключения.
- Откат — вернуть строки `.env`; старые коллекции живут две недели, потом удаляются руками.
- При другой модели — пересчитать `KB_MIN_SCORE` (0.48 замерен на bge-m3) и пороги в `kb/config.py`.
- Время: Confluence 120 тыс. кусков — заранее замерить скорость эмбеддера (`check_vllm.py --parallel`), переиндексацию ставить на ночь, таймеры на это время выключить.

## 4. Как проверяем

- `selftest.py`: модели в `/v1/models`; переформулировка действительно вернула варианты (а не тихий откат) и быстрее 5 с; в ответе нет `<think>`; вызов инструмента пришёл `tool_calls`, а не текстом; первый токен потока через шлюз раньше конца ответа; размерность эмбеддера = коллекции; длинный промпт под `contextLength` принят.
- `kb/eval.py` до и после, дважды: `KB_EXPAND=0` (только эмбеддер) и `KB_EXPAND=1` (эмбеддер + модель); хуже хотя бы на один вопрос — разбираемся до переключения.
- `kb/dojo_tool_eval.py` — выбор инструмента новой моделью через vLLM.
- Ручная проверка из Continue и Open WebUI по `guides/HAND-TEST.md`.

## 5. Шаги

### Этап А — переезд без поломок

| # | Шаг | Файлы |
|---|---|---|
| А0 | Замер «до» на Ollama: `kb.eval` (expand 0/1), `dojo_tool_eval`, `selftest` — сохранить вывод | — (только команды) |
| А1 | Получить у владельцев vLLM адреса, ключ, имена моделей, флаги и env телеметрии (раздел 2, `vllm/VLLM-START.md` §1); прогнать `check_vllm.py` целиком | — |
| А2 | `LLM_BACKEND`, `EMBED_URL`/`EMBED_API_KEY`/`EMBED_AUTH_*`, `EMBED_DIM`, имена коллекций — в config и compose | `kb/config.py`, `docker-compose.yml`, `.env.example` |
| А3 | Выключение размышления по бэкенду в служебных вызовах | `kb/expander.py`, `kb/report.py`, `code/summarize.py` |
| А4 | Эмбеддер со своим адресом; native только при `LLM_BACKEND=ollama` | `kb/embedder.py` |
| А5 | Суффикс коллекции в файлах состояния индексации | `kb/doc_index.py`, `kb/jira_index.py`, `kb/dojo_index.py` |
| А6 | Проверки на `/v1/models` вместо `/api/tags`, новые проверки selftest (раздел 4) | `selftest.py`, `deploy.sh`, `healthcheck.sh` |
| А7 | Тесты на всё выше (заглушка vLLM уже есть в тестах `check_vllm`) | `kb/test_*.py` |
| А8 | Переключить служебные вызовы `kb` (переформулировка) на vLLM, эмбеддер ещё на Ollama; selftest + eval | `.env` |
| А9 | Continue: шаблон и setup под `provider: openai`; сначала 1–2 пилота | `continue-config.example.yaml`, `setup-continue.{sh,ps1}`, `guides/USER-GUIDE.md` |
| А10 | Open WebUI: OpenAI-подключение через `ollama-gate`, без `num_ctx`; Function Calling: Native | `docker-compose.yml`, `ollama_proxy.py` (только `/v1/*` при vLLM), `guides/OPEN-WEBUI.md` |
| А11 | Эмбеддер: сверка прошла — переключить `EMBED_URL`; нет — раздел 3 | `.env` |
| А12 | Две недели работы, затем Ollama выключить, `LLM_BACKEND=vllm` по умолчанию, обновить карту проекта, `DEPLOY.md`, `HISTORY.md` | доки |

### Этап Б — что даёт vLLM (по `AGENTS-SPEC.md` §15)

| # | Шаг | Файлы |
|---|---|---|
| Б1 | Переформулировка через `response_format: json_schema` (guided) — без битого JSON | `kb/expander.py` |
| Б2 | Eval агентного слоя: 20–40 вопросов на источник, три замера | `kb/eval.py`, `kb/dojo_tool_eval.py` |
| Б3 | Модель решений: guided + logprobs основной модели, потом JEV/Clef, если пройдут `check_vllm.py` | `vllm/VLLM-START.md` §4 |
| Б4 | Нагрузка: параллельные вызовы агентов × пользователи через шлюз (`--parallel`) | `check_vllm.py` |
| Б5 | OpenCode с нашими MCP | `opencode.example.jsonc` |
| Б6 | Пилот: специалист Confluence + оценщик, затем остальное по спеку | `AGENTS-SPEC.md`, `PLAN-AGENTS-CONFIG.md` |

## 6. Риски

- Тихая деградация: expander при ошибке ищет без переформулировки — без новой проверки selftest это не заметить.
- Окно: что раньше молча обрезалось, на vLLM станет ошибкой 400 в Continue.
- Имена моделей: `qwen3:8b` не существует в vLLM — везде заменить, либо попросить `--served-model-name qwen3:8b` (тогда и откат проще).
- Эмбеддер и генерация — разные процессы vLLM на одной GPU: делят память (`--gpu-memory-utilization`), это решают владельцы.
