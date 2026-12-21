# Этап 1: OpenCode + vLLM — подключиться и проверить

Статус: **готово к проверке** (17.12.2026). Цель этапа — убедиться, что в vLLM
есть всё нужное, и OpenCode работает с моделью и нашими MCP. Агенты и
скиллы — этап 2 (`PLAN-AGENTS-CONFIG.md`).

vLLM поднимаем не мы. Поэтому сначала — что попросить (раздел 1), потом —
проверка скриптом (раздел 2) и руками в OpenCode (раздел 3).

## 1. Что попросить у тех, кто поднимает vLLM

| Что | Флаг / настройка vLLM | Зачем | Без этого |
|---|---|---|---|
| OpenAI API `/v1` | по умолчанию (`vllm serve`) | OpenCode, `kb`, агенты | ничего не работает |
| Вызов инструментов | `--enable-auto-tool-choice --tool-call-parser <парсер модели>` (Qwen — `hermes`) | OpenCode зовёт MCP | модель не вызывает инструменты, вызов приходит текстом |
| Размышление отдельно | `--reasoning-parser <по модели>` (Qwen3 — `qwen3` / `deepseek_r1`, по версии) | `<think>` не попадает в ответ и в историю | мусор в ответах, окно забивается |
| Окно | `--max-model-len 32768` или больше | промпт OpenCode ~10k + данные | «exceeds context» |
| Кеш префикса | `--enable-prefix-caching` (в новых версиях включён) | инструкции агентов почти бесплатны | медленнее |
| Guided decoding | по умолчанию есть | модель решений (этап 2) | маршрутизатор и оценщик без схемы |
| logprobs | `--max-logprobs 5` или больше (по умолчанию 20) | уверенность модели решений | оценщик без вероятности |
| Шлюз | пускает `/v1/models`, `/v1/chat/completions`, `/v1/embeddings`; **не буферизует поток** (SSE) | OpenCode показывает ответ по мере генерации | ответ появляется целиком в конце или обрывается по таймауту |
| Эмбеддер | пока остаётся на Ollama; если на vLLM — `bge-m3` (`--task embed` / `--runner pooling`), и сверка `--compare-index` должна пройти | иначе переиндексация всего | — |
| Модель решений | JEV-27B-VL: LoRA на том же vLLM (`--enable-lora --lora-modules jev-decision=…`, `serve_decide.py`); или запасной путь — ничего (guided + logprobs основной модели) | маршрутизатор и оценщик (этап 2) | модель решений — только запасной путь, раздел 4 |

И узнать: имя модели в `/v1/models`, адрес шлюза, какой заголовок ключа
(`Authorization: Bearer` или `x-api-key`), сколько одновременных запросов
держит (`--max-num-seqs`, строка `GPU KV cache size` в логе при старте).

## 2. Проверка скриптом

`check_vllm.py` — только стандартная библиотека, запускается и на сервере, и у
пользователя на Windows. В `.env` (или переменных окружения):

```
VLLM_URL=http://АДРЕС-ШЛЮЗА/v1
VLLM_API_KEY=...
VLLM_AUTH_HEADER=x-api-key     # если шлюз как у Ollama
VLLM_AUTH_PREFIX=
VLLM_MODEL=                    # пусто — первая из /v1/models
```

```bash
python vllm/check_vllm.py                       # основное, ~1 мин
python vllm/check_vllm.py --long 24000          # окно на деле + кеш префикса
python vllm/check_vllm.py --parallel 8          # 8 одновременных запросов
# модель решений: JEV (/v1/decide) или Clef (/v1/systemone); адрес — свой или тот же
python vllm/check_vllm.py --skip-main --decision-api decide --decision-url http://АДРЕС/v1
# эмбеддер: сверка с Ollama и с векторами в Qdrant (по 5 кусков на источник)
python vllm/check_vllm.py --skip-main --embed-model bge-m3 --compare-embed --compare-index 5
```

Модель решений и эмбеддер на другом сервере — `VLLM_DECISION_URL`,
`VLLM_DECISION_API` (`chat` / `decide` / `systemone`), `VLLM_DECISION_MODEL`,
`VLLM_EMBED_URL`, `VLLM_EMBED_MODEL` (ключ и заголовок — `..._API_KEY`,
`..._AUTH_HEADER`, `..._AUTH_PREFIX`; не заданы — как у основной).

Маршрут «где искать: code/jira/dojo/docs» — 20 русских вопросов, по 5 на
источник. Основная модель проверяется всегда (guided decoding + logprobs —
запасной путь модели решений), модель решений — если задана. В выводе:
точность, средняя уверенность на верных и на ошибках, число уверенных ошибок
(p ≥ 0.8) и сами ошибки. OK — точность ≥ 85% и уверенных ошибок ≤ 1.

Эмбеддер: 8 текстов (документ, Jira, Dojo, код; рус/англ) собраны так же, как
их собирают индексаторы. `--compare-index` берёт куски прямо из Qdrant
(`knowledge` по каждому `source`, и `code`), восстанавливает текст, ушедший в
эмбеддер, из payload и сравнивает с хранящимся вектором — это и есть ответ «та
же ли модель, что в индексе». С `--compare-embed` то же делается и для текущего
Ollama: если не сходится и он — индекс собран не им (или сломана сборка текста).

Что смотреть в итоге:
- **OpenCode: всё есть** — можно подключать (раздел 3).
- **Агенты: всё есть** — guided decoding и logprobs работают, этап 2 возможен.
- **Сведения** — какой способ выключает размышление (`reasoning_effort` или
  `chat_template_kwargs`): его потом использовать в служебных вызовах `kb`.

Падает вызов инструмента — нет `--tool-call-parser`. Пустой ответ «всё ушло в
размышление» — нет `--reasoning-parser` или мал `max_tokens`. Поток FAIL —
шлюз буферизует ответ.

## 3. OpenCode руками

1. Поставить OpenCode (одна версия для всех; в контуре — из Nexus).
   Пакет провайдера `@ai-sdk/openai-compatible` он тянет из npm при первом
   запуске → нужен npm-прокси Nexus. Это проверить первым.
2. `opencode.example.jsonc` → `~/.config/opencode/opencode.jsonc`
   (Windows: `%USERPROFILE%\.config\opencode\`), заменить адреса, имя модели,
   окно (`limit.context` = `max_model_len` из скрипта).
3. Ключ — в переменной `LOCALAI_LLM_KEY`.
4. Закрытый контур — переменные окружения (имена сверить с версией):
   `OPENCODE_DISABLE_AUTOUPDATE=1`, `OPENCODE_DISABLE_MODELS_FETCH=1`,
   `OPENCODE_DISABLE_LSP_DOWNLOAD=1`.
5. `opencode` в папке любого проекта. Проверить:
   - [ ] модель отвечает, ответ идёт потоком;
   - [ ] `/mcp` (или список инструментов) — видны `kb`, `code-graph`, `cb-graph`;
   - [ ] «поищи в базе, как деплоить X» → вызывается `kb_search`, ответ со ссылками;
   - [ ] «jira открытые задачи проекта X» → `jira_query`, ответ не переполняет окно;
   - [ ] «посмотри в коде, где используется X» → `code_search`;
   - [ ] прочитать файл проекта и предложить правку → спрашивает разрешение (`ask`);
   - [ ] длинный разговор (10+ ходов) — не падает по окну;
   - [ ] `check-egress.sh` (или наблюдение за сетью на Windows) во время работы —
         никаких обращений наружу (opencode.ai, models.dev, npmjs.org, github).
6. Записать результаты сюда, в раздел 5.

## 4. Модель решений: что нашли (17.12.2026)

**Jev** — закрытый сервис по API, в контур не годится. Открытые модели с тем же
форматом:

| | JEV-27B-VL (`autotrust/JEV-27B-VL`) | Clef-flash (`Cloudflare/clef-flash`) |
|---|---|---|
| Лицензия | Apache-2.0 | Apache-2.0 |
| Основа, размер | Qwen3.8-27B + LoRA `jev-decision` (0.45 ГБ) + голова решений; bf16 ~52 ГБ, FP8 (сторонний квант Atlas3D) ~35 ГБ | Qwen3.5-9B + своя голова (0.24 ГБ); bf16 ~19 ГБ. Старшая — Clef 27B, новая — Clef-2 (Qwen4-35B-A3B) |
| Как поднимается | **vLLM**: `serve_decide.py` — обычный OpenAI-сервер vLLM + маршрут `/v1/decide`; `--enable-lora --max-lora-rank 32 --lora-modules jev-decision=<папка>/adapter_vllm --logprobs-mode processed_logprobs --max-num-seqs 8 --trust-request-chat-template --enable-prefix-caching --mamba-cache-mode align`. Привязан к vLLM 0.30.x (подменяет внутренний `entrypoints.launchers.api_server.entry`) | **не vLLM**: SGLang (образ `lmsysorg/sglang:dev-clef`, маршрут `/v1/systemone`) или transformers 5.10 + torch 2.11 + `joint_schema_model.py` |
| Формат ответа | `POST /v1/decide {kind: choice/noul/score, state, question, options}` → `probabilities` (список по options), `choice`; калибровка температурой (`calibration.json`) | `POST /v1/systemone {model, state, questions: {id: {type, instructions, criteria}}}` → `answers.id: {choice, confidence, probabilities}`; софтмакс по логитам головы |
| Окно | до 256k (по умолчанию 32k) | 16k токенов (`max_length`) |
| Русский | не заявлен (`language: en`, голова учена на английском) | не заявлен, замеры английские |
| Бонус | System 2 — та же нетронутая Qwen3.8-27B в том же движке: если основная модель — Qwen3.8-27B, модель решений = одна LoRA на том же vLLM, без своей GPU | быстрее всех (медиана ~40 мс), но второй рантайм рядом с vLLM |

Код прочитан до запуска (`serve_decide.py`, `serve.sh`, `joint_schema_model.py`):
сетевых вызовов, `eval`, pickle нет; `trust_remote_code` не нужен. Но:
- `serve.sh` сам делает `hf download`, если папки весов нет, — веса класть
  заранее, запускать с готовой папкой;
- в `/v1/decide` `state` может содержать `{"image": "https://..."}` — vLLM сам
  скачает картинку (выход наружу, SSRF). Наш вызов шлёт только текст; на
  сервере — без выхода в интернет / `--allowed-media-domains`;
- `--max-num-seqs 8` обязателен (больше — неверные вероятности LoRA-пути): если
  LoRA на одном движке с основной моделью, это потолок её параллельности;
- `load_release_model` у Clef качает с Hugging Face, если путь — не папка.

**Вывод.** Начинаем на запасном пути — guided decoding + logprobs основной
модели: ничего ставить не надо, `check_vllm.py` уже меряет на нём маршрут.
Кандидат №1 — JEV-27B-VL (тот же vLLM; если основная модель Qwen3.8-27B — одна
LoRA). №2 — Clef-flash (меньше и быстрее, но SGLang или transformers рядом).
Любую — только после замера на наших 20 русских вопросах: точность и
уверенные ошибки против запасного пути. Формат обоих скрипт проверяет
(`--decision-api decide` / `systemone`).

## 5. Результаты: что есть / чего нет / кого просить

Живого vLLM у нас нет: всё ниже проверено на заглушке (vLLM, `/v1/decide`,
`/v1/systemone`, Ollama `/api/embed`, Qdrant scroll/facet — включая плохие
случаи: другой эмбеддер, одинаковые векторы, старый `guided_choice`, кривой
формат, ошибки маршрута). Живые прогоны — `COMMANDS.md`, блок «этап 1».

| Что | Есть | Чего нет | Кого просить |
|---|---|---|---|
| Основная модель для OpenCode | проверка готова (`check_vllm.py`) | адрес, ключ, имя модели; флаги из раздела 1; живой прогон | владельцы vLLM |
| Guided decoding + logprobs (запасной путь модели решений) | проверка + маршрут на 20 вопросах | живой замер точности | мы, после выдачи адреса |
| Модель решений JEV-27B-VL | найдена, код прочитан, формат проверяется | весов в контуре; vLLM 0.30.x + LoRA, `--max-num-seqs 8`; русский не проверен | Nexus/зеркало HF — веса; владельцы vLLM — LoRA-модуль или отдельный процесс |
| Модель решений Clef-flash | найдена, код прочитан, формат проверяется | второй рантайм (SGLang `dev-clef` или transformers 5.10), своя доля GPU; русский не проверен | владельцы GPU; Nexus — образ и веса |
| Эмбеддер на vLLM | сверка готова: 8 текстов 4 источников рус/англ, с Ollama и с векторами Qdrant | `bge-m3` на vLLM не поднят; `kb` берёт эмбеддер и модель с одного `OLLAMA_URL` — для раздельных адресов нужна своя переменная (не сделано) | владельцы vLLM; у нас — переменная, если переезд |
| Эмбеддер = индекс (сейчас, Ollama) | `--compare-embed --compare-index 5` проверит | живой прогон | мы, на сервере |
| `kb` через `/v1` | `OLLAMA_API=openai` + `selftest.py` | живой прогон | мы, на сервере |
