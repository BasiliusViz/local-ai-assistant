#!/usr/bin/env python3
"""Есть ли в vLLM (за шлюзом) всё, что нужно OpenCode и агентам: основная
модель, модель решений и эмбеддер — одним прогоном.

    python server/checks/check_vllm.py                     # основная модель + маршрут на ней (guided + logprobs)
    python server/checks/check_vllm.py --long 24000        # + длинный запрос (~24 тыс. токенов) и кеш префикса
    python server/checks/check_vllm.py --parallel 8        # + 8 одновременных запросов
    python server/checks/check_vllm.py --decision-api decide --decision-url http://jev:8000/v1
                                             # + модель решений (JEV-27B-VL, /v1/decide)
    python server/checks/check_vllm.py --embed-model bge-m3 --compare-embed --compare-index 5
                                             # + эмбеддер: сверка с Ollama и с векторами в Qdrant
    python server/checks/check_vllm.py --skip-main ...     # только модель решений / эмбеддер

Только стандартная библиотека: запускается и на сервере, и у пользователя
(Windows/Linux). Ничего не меняет, но модель генерирует: короткие ответы,
а с --long / --parallel — заметная нагрузка на GPU на десятки секунд.

Настройки — переменные окружения или .env (рядом со скриптом либо в корне репозитория):
    VLLM_URL           адрес до /v1 включительно или без него
    VLLM_API_KEY       ключ шлюза (на экран не выводится)
    VLLM_AUTH_HEADER   заголовок ключа, по умолчанию Authorization
    VLLM_AUTH_PREFIX   префикс, по умолчанию "Bearer " (для x-api-key — пусто)
    VLLM_MODEL         модель; по умолчанию первая из /v1/models
Если VLLM_* не заданы, берутся OLLAMA_URL / OLLAMA_API_KEY / OLLAMA_AUTH_*.
Модель решений и эмбеддер — свои адреса, если они на другом сервере:
    VLLM_DECISION_URL, _API_KEY, _AUTH_HEADER, _AUTH_PREFIX, _MODEL,
    VLLM_DECISION_API  chat (guided decoding + logprobs чат-модели), decide
                       (JEV, POST /v1/decide) или systemone (Clef/Jev, /v1/systemone)
    VLLM_EMBED_URL, _API_KEY, _AUTH_HEADER, _AUTH_PREFIX, VLLM_EMBED_MODEL
Не заданы — те же, что у основной модели. Для сверки: OLLAMA_URL, OLLAMA_API
(native — родное /api/embed), EMBED_MODEL, QDRANT_URL, QDRANT_API_KEY.
Ключ лучше в переменной, а не в аргументе: аргументы попадают в историю.

Что проверяется и зачем:
  OpenCode: список моделей и окно (max_model_len), ответ, поток (stream),
            вызов инструментов и ответ после результата инструмента.
  Агенты:   ответ строго по схеме / из списка (guided decoding) и logprobs;
            маршрут «где искать: code/jira/dojo/docs» на 20 русских вопросах —
            точность и уверенность; у модели решений — формат ответа.
  Эмбеддер: размерность 1024, векторы разных текстов различаются, косинус
            с Ollama и с векторами из индекса > 0.99 (та же модель — индекс
            годится; нет — переезд эмбеддера = переиндексация всего).
  Сведения: выключается ли «размышление» (Qwen3), кеш префикса, параллельность.

Код выхода: 0 — всё нужное есть, 1 — чего-то нет, 2 — не запустилось.
"""
import argparse
import concurrent.futures as cf
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request

try:
    sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
except Exception:
    pass

RESULTS = []  # (группа, статус, имя, подробности)


def report(group, status, name, detail=""):
    RESULTS.append((group, status, name, detail))
    color = {"OK": "32", "FAIL": "31", "WARN": "33", "INFO": "36"}.get(status, "0")
    tty = sys.stdout.isatty()
    tag = f"\033[{color}m{status:<4}\033[0m" if tty else f"{status:<4}"
    print(f"  {tag} {name}" + (f" — {detail}" if detail else ""))


def load_env():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, ".env")
    if not os.path.exists(path):  # обычное место — .env в корне репозитория
        path = os.path.join(here, "..", "..", ".env")
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    env.update(os.environ)
    return env


class Client:
    def __init__(self, url, key, header, prefix, timeout):
        url = url.rstrip("/")
        self.root = url[:-3].rstrip("/") if url.endswith("/v1") else url
        self.base = self.root + "/v1"
        self.headers = {"Content-Type": "application/json"}
        if key:
            self.headers[header] = f"{prefix}{key}"
        self.timeout = timeout

    def call(self, method, path, body=None, timeout=None, root=False):
        """-> (код, json|текст, секунды). Код 0 — нет соединения.
        root=True — путь от корня сервера, без /v1 (Ollama /api/*, Qdrant)."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request((self.root if root else self.base) + path, data=data, method=method,
                                     headers=self.headers)
        t = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                raw = r.read().decode("utf-8", "replace")
                code = r.status
        except urllib.error.HTTPError as e:
            raw, code = e.read().decode("utf-8", "replace"), e.code
        except Exception as e:  # noqa: BLE001 — нам нужна причина, любая
            return 0, str(e), time.time() - t
        try:
            return code, json.loads(raw), time.time() - t
        except ValueError:
            return code, raw, time.time() - t

    def stream(self, body):
        """-> (код, число кусков с текстом, был ли [DONE], ошибка)."""
        req = urllib.request.Request(self.base + "/chat/completions",
                                     data=json.dumps(body).encode(), method="POST",
                                     headers=self.headers)
        chunks, done = 0, False
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                for line in r:
                    line = line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        done = True
                        break
                    delta = json.loads(payload)["choices"][0].get("delta", {})
                    if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):
                        chunks += 1
                return 200, chunks, done, ""
        except urllib.error.HTTPError as e:
            return e.code, 0, False, e.read().decode("utf-8", "replace")[:200]
        except Exception as e:  # noqa: BLE001
            return 0, 0, False, str(e)


def short(x, n=200):
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    return s.replace("\n", " ")[:n]


def msg(resp):
    return resp["choices"][0]["message"]


def reasoning_of(m):
    return m.get("reasoning_content") or m.get("reasoning") or ""


TOOL = {
    "type": "function",
    "function": {
        "name": "kb_search",
        "description": "Search the internal knowledge base (Confluence docs).",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "search query"}},
            "required": ["query"],
        },
    },
}
SOURCES = ["code", "jira", "dojo", "docs"]


def check_models(c, model_arg):
    code, data, _ = c.call("GET", "/models")
    if code != 200 or not isinstance(data, dict) or not data.get("data"):
        report("OpenCode", "FAIL", "GET /v1/models", f"код {code}: {short(data)}")
        return model_arg, None
    models = data["data"]
    names = ", ".join(m.get("id", "?") for m in models)
    owner = {m.get("owned_by") for m in models}
    report("OpenCode", "OK", "GET /v1/models", f"{names} (owned_by: {', '.join(map(str, owner))})")
    if "vllm" not in owner:
        report("Сведения", "WARN", "это vLLM?", "owned_by не vllm — возможно, ещё Ollama или другой сервер")
    model = model_arg or models[0]["id"]
    if model_arg and model_arg not in [m.get("id") for m in models]:
        report("OpenCode", "FAIL", "модель в списке", f"{model_arg} нет среди: {names}")
    entry = next((m for m in models if m.get("id") == model), {})
    mml = entry.get("max_model_len")
    if mml is None:
        report("OpenCode", "WARN", "окно (max_model_len)", "сервер не сообщает — измерить --long")
    elif mml < 32768:
        report("OpenCode", "WARN", "окно (max_model_len)",
               f"{mml}: OpenCode тратит ~10k на свой промпт и инструменты, меньше 32k тесно")
    else:
        report("OpenCode", "OK", "окно (max_model_len)", str(mml))
    return model, mml


def check_chat(c, model):
    body = {"model": model, "max_tokens": 400, "temperature": 0,
            "messages": [{"role": "user", "content": "Ответь одним словом: столица Франции?"}]}
    code, data, sec = c.call("POST", "/chat/completions", body)
    if code != 200:
        report("OpenCode", "FAIL", "ответ (chat/completions)", f"код {code}: {short(data)}")
        return None
    m = msg(data)
    text, think = (m.get("content") or "").strip(), reasoning_of(m)
    if not text:
        report("OpenCode", "FAIL", "ответ (chat/completions)",
               f"пустой текст за {sec:.1f} с" + (" — всё ушло в размышление" if think else ""))
        return sec
    report("OpenCode", "OK", "ответ (chat/completions)", f"«{short(text, 60)}» за {sec:.1f} с")
    if think or "<think>" in text:
        report("Сведения", "INFO", "размышление включено",
               f"{len(think) or text.find('</think>')} символов; reasoning-парсер "
               + ("отдаёт его отдельно" if think else "НЕ настроен — <think> идёт в текст"))
    return sec


def check_nothink(c, model):
    """Как выключить размышление у служебных вызовов: reasoning_effort или chat_template_kwargs."""
    base = {"model": model, "max_tokens": 50, "temperature": 0,
            "messages": [{"role": "user", "content": "Скажи «да»."}]}
    for name, extra in (("reasoning_effort: none", {"reasoning_effort": "none"}),
                        ("chat_template_kwargs.enable_thinking=false",
                         {"chat_template_kwargs": {"enable_thinking": False}})):
        code, data, sec = c.call("POST", "/chat/completions", {**base, **extra})
        if code != 200:
            report("Сведения", "INFO", f"без размышления: {name}", f"не принят, код {code}: {short(data, 120)}")
            continue
        m = msg(data)
        thinks = bool(reasoning_of(m)) or "<think>" in (m.get("content") or "")
        report("Сведения", "INFO", f"без размышления: {name}",
               ("размышление осталось" if thinks else "работает") + f", {sec:.1f} с")


def check_stream(c, model):
    code, chunks, done, err = c.stream({"model": model, "max_tokens": 300, "stream": True,
                                        "messages": [{"role": "user", "content": "Посчитай от 1 до 5."}]})
    if code == 200 and chunks > 1 and done:
        report("OpenCode", "OK", "поток (stream)", f"{chunks} кусков, [DONE] есть")
    else:
        report("OpenCode", "FAIL", "поток (stream)",
               f"код {code}, кусков {chunks}, [DONE] {'есть' if done else 'нет'} {err}".strip()
               + " — шлюз может буферизовать ответ")


def check_tools(c, model):
    question = "Найди в базе знаний, как деплоить сервис payments. Обязательно вызови инструмент."
    body = {"model": model, "max_tokens": 800, "temperature": 0, "tools": [TOOL], "tool_choice": "auto",
            "messages": [{"role": "user", "content": question}]}
    code, data, sec = c.call("POST", "/chat/completions", body)
    hint = "vLLM нужен --enable-auto-tool-choice --tool-call-parser <по модели, для Qwen — hermes>"
    if code != 200:
        report("OpenCode", "FAIL", "вызов инструмента", f"код {code}: {short(data, 150)}. {hint}")
        return
    m = msg(data)
    calls = m.get("tool_calls") or []
    if not calls:
        tail = " (вызов попал в текст — не настроен tool-call-parser)" if "kb_search" in (m.get("content") or "") else ""
        report("OpenCode", "FAIL", "вызов инструмента", f"tool_calls нет{tail}. {hint}")
        return
    fn = calls[0]["function"]
    try:
        args = json.loads(fn.get("arguments") or "{}")
        ok = fn.get("name") == "kb_search" and isinstance(args.get("query"), str)
    except ValueError:
        args, ok = fn.get("arguments"), False
    if not ok:
        report("OpenCode", "FAIL", "вызов инструмента", f"кривой вызов: {short(fn)}")
        return
    report("OpenCode", "OK", "вызов инструмента", f"kb_search({short(args.get('query'), 60)!r}) за {sec:.1f} с")

    follow = body["messages"] + [
        {"role": "assistant", "content": m.get("content") or "", "tool_calls": calls},
        {"role": "tool", "tool_call_id": calls[0].get("id", "call_0"),
         "content": "Страница «Деплой payments»: 1) собрать образ в Jenkins job payments-build; "
                    "2) helm upgrade payments в namespace prod; 3) проверить /health."},
    ]
    code, data, sec = c.call("POST", "/chat/completions", {**body, "messages": follow})
    text = (msg(data).get("content") or "").strip() if code == 200 else ""
    if text:
        report("OpenCode", "OK", "ответ по результату инструмента", f"«{short(text, 70)}» за {sec:.1f} с")
    else:
        report("OpenCode", "FAIL", "ответ по результату инструмента", f"код {code}: {short(data, 150)}")


def check_structured(c, model):
    q = [{"role": "user", "content": "Где искать ответ: «какие открытые уязвимости в продукте billing?» "
                                     f"Выбери один источник из {SOURCES}."}]
    schema = {"type": "object", "properties": {"source": {"type": "string", "enum": SOURCES}},
              "required": ["source"], "additionalProperties": False}
    variants = (
        ("response_format json_schema (стандарт OpenAI)",
         {"response_format": {"type": "json_schema", "json_schema": {"name": "route", "schema": schema}}}),
        ("structured_outputs.choice (vLLM, новые версии)", {"structured_outputs": {"choice": SOURCES}}),
        ("guided_choice (vLLM, старые версии)", {"guided_choice": SOURCES}),
    )
    any_ok = False
    for name, extra in variants:
        body = {"model": model, "messages": q, "max_tokens": 300, "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False}, **extra}
        code, data, sec = c.call("POST", "/chat/completions", body)
        if code != 200:
            report("Агенты", "INFO", name, f"не принят, код {code}: {short(data, 100)}")
            continue
        text = (msg(data).get("content") or "").strip()
        try:
            val = json.loads(text)["source"] if name.startswith("response_format") else text
        except (ValueError, KeyError, TypeError):
            val = None
        if val in SOURCES:
            any_ok = True
            report("Агенты", "OK", name, f"«{val}» за {sec:.1f} с")
        else:
            report("Агенты", "INFO", name, f"принят, но ответ не по схеме: {short(text, 80)}")
    if not any_ok:
        report("Агенты", "FAIL", "ответ по схеме (guided decoding)", "ни один способ не сработал")


def check_logprobs(c, model):
    body = {"model": model, "max_tokens": 5, "temperature": 0, "logprobs": True, "top_logprobs": 3,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": "Ответь только «да» или «нет»: Париж — столица Франции?"}]}
    code, data, _ = c.call("POST", "/chat/completions", body)
    lp = (data["choices"][0].get("logprobs") or {}).get("content") if code == 200 else None
    if not lp:
        report("Агенты", "FAIL", "logprobs", f"код {code}, вероятностей нет: {short(data, 120)}")
        return
    first = lp[0]
    alts = ", ".join(f"{a['token']!r} {math.exp(a['logprob']):.2f}" for a in first.get("top_logprobs", []))
    report("Агенты", "OK", "logprobs", f"первый токен {first['token']!r} p={math.exp(first['logprob']):.2f}; "
                                       f"варианты: {alts}")


def check_long(c, model, tokens):
    filler = "The deployment pipeline builds the image, runs tests and publishes the chart. "  # ~15 токенов
    n = max(1, tokens // 15)
    half = n // 2
    text = filler * half + "Секретное слово для проверки: ГРАНИТ. " + filler * (n - half)
    body = {"model": model, "max_tokens": 30, "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": text + "\n\nКакое секретное слово в тексте выше? Только слово."}]}
    code, data, sec = c.call("POST", "/chat/completions", body, timeout=600)
    if code != 200:
        report("OpenCode", "FAIL", f"длинный запрос ~{tokens} ток.", f"код {code}: {short(data, 150)}")
        return
    used = (data.get("usage") or {}).get("prompt_tokens", "?")
    found = "ГРАНИТ" in (msg(data).get("content") or "").upper()
    report("OpenCode", "OK" if found else "WARN", f"длинный запрос {used} ток.",
           f"{sec:.1f} с, слово из середины {'найдено' if found else 'НЕ найдено'}")
    code, data, sec2 = c.call("POST", "/chat/completions", body, timeout=600)
    if code == 200:
        faster = sec2 < sec * 0.6
        report("Сведения", "INFO", "кеш префикса",
               f"повтор {sec2:.1f} с против {sec:.1f} с — " + ("похоже, работает" if faster else "ускорения нет"))


def check_parallel(c, model, n, single):
    body = {"model": model, "max_tokens": 60, "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": "Назови три цвета радуги."}]}
    t = time.time()
    with cf.ThreadPoolExecutor(n) as ex:
        codes = list(ex.map(lambda _: c.call("POST", "/chat/completions", body)[0], range(n)))
    total = time.time() - t
    ok = codes.count(200)
    extra = f", один запрос был {single:.1f} с" if single else ""
    report("Сведения", "OK" if ok == n else "FAIL", f"{n} запросов одновременно",
           f"успешно {ok}/{n} за {total:.1f} с{extra}; коды: {sorted(set(codes))}")




# ------------------------------------------------------------------ эмбеддер

INDEX_DIM = 1024  # bge-m3, server/mcp/kb/config.py EMBED_DIM
# Тексты разных источников в том виде, в каком их собирают индексаторы:
# заголовок + пустая строка + текст; у кода — шапка «репо/путь :: символ»
EMBED_TEXTS = [
    ("документ рус", "Деплой > Payments\n\nСервис payments разворачивается через Helm: собрать образ "
                     "в Jenkins, затем helm upgrade в namespace prod и проверить /health."),
    ("документ англ", "Architecture > Integration bus\n\nThe integration bus routes events between billing "
                      "and payments through Kafka topics with at-least-once delivery."),
    ("Jira рус", "PAY-1532 · Падает ночная выгрузка отчётов\n\nPAY-1532 [Ошибка] Падает ночная выгрузка "
                 "отчётов. Статус: В работе. После обновления драйвера PostgreSQL выгрузка завершается по таймауту."),
    ("Jira англ", "OPS-88 · Migrate CI runners to new cluster\n\nКомментарий, j.smith, 2026-11-02:\n"
                  "Runners moved, two jobs still fail on missing secrets."),
    ("Dojo англ", "4711 · SQL Injection in /api/login\n\nSeverity: High. The parameter 'username' is "
                  "concatenated into a SQL query. Mitigation: use parameterized queries."),
    ("Dojo рус", "4712 · Устаревшая библиотека log4j\n\nКритичность: Critical. В образе billing найдена "
                 "log4j 2.14 (CVE-2021-44228). Как чинить: обновить до 2.17.1."),
    ("код Python", "payments/app/deploy.py :: build_image\ndef build_image(tag: str) -> str\n"
                   "Собрать образ сервиса.\ndef build_image(tag):\n    return docker.build(path='.', tag=tag)"),
    ("код Java", "billing/src/main/java/InvoiceService.java :: InvoiceService.calculateFee\n"
                 "public BigDecimal calculateFee(Invoice invoice) {\n    return invoice.getTotal().multiply(FEE_RATE);\n}"),
]


def cos(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def embed(c, model, texts, native=False):
    """-> (векторы | None, ошибка). native — родное API Ollama /api/embed."""
    if native:
        code, data, _ = c.call("POST", "/api/embed", {"model": model, "input": texts}, root=True)
        if code == 200 and isinstance(data, dict) and data.get("embeddings"):
            return data["embeddings"], ""
        return None, f"код {code}: {short(data, 120)}"
    code, data, _ = c.call("POST", "/embeddings", {"model": model, "input": texts})
    if code != 200 or not isinstance(data, dict) or not data.get("data"):
        return None, f"код {code}: {short(data, 120)}"
    return [d["embedding"] for d in sorted(data["data"], key=lambda d: d.get("index", 0))], ""


def embed_many(c, model, texts, native=False, batch=16):
    out = []
    for i in range(0, len(texts), batch):
        vecs, err = embed(c, model, texts[i:i + batch], native)
        if vecs is None:
            return None, err
        out += vecs
    return out, ""


def check_embed(c, model, ollama=None, qdrant=None, per_source=0, max_chars=3000, native=False):
    """ollama = (Client, модель, native) — текущий эмбеддер индекса; qdrant — Client к Qdrant.
    native — кандидат сам Ollama с родным API."""
    texts = [t for _, t in EMBED_TEXTS]
    vecs, err = embed(c, model, texts, native)
    if vecs is None:
        report("Эмбеддер", "FAIL", f"эмбеддинги {model}", err)
        return
    dim = len(vecs[0])
    report("Эмбеддер", "OK" if dim == INDEX_DIM else "FAIL", f"эмбеддинги {model}",
           f"размерность {dim}" + ("" if dim == INDEX_DIM else f", индекс ждёт {INDEX_DIM} (bge-m3)"))
    # Заглушка или сломанный пулинг отдают почти одинаковые векторы — сверка
    # с самим собой тогда «сходится», а поиск — шум
    pair = max(cos(vecs[i], vecs[j]) for i in range(len(vecs)) for j in range(i + 1, len(vecs)))
    report("Эмбеддер", "OK" if pair < 0.98 else "FAIL", "векторы разных текстов различаются",
           f"самая похожая пара: косинус {pair:.3f}")
    if ollama:
        oc, omodel, native = ollama
        ref, err = embed(oc, omodel, texts, native)
        if ref is None:
            report("Эмбеддер", "WARN", f"сверка с Ollama ({omodel})", err)
        elif len(ref[0]) != dim:
            report("Эмбеддер", "FAIL", f"сверка с Ollama ({omodel})", f"размерность {len(ref[0])} против {dim}")
        else:
            sims = [cos(a, b) for a, b in zip(vecs, ref)]
            report("Эмбеддер", "OK" if min(sims) > 0.99 else "FAIL", f"сверка с Ollama ({omodel}), косинус",
                   ", ".join(f"{lab} {s:.4f}" for (lab, _), s in zip(EMBED_TEXTS, sims))
                   + ("" if min(sims) > 0.99 else " — векторы другие, переезд = переиндексация всего"))
    if qdrant and per_source:
        compare_index(qdrant, per_source, max_chars, [("кандидат " + model, c, model, native)]
                      + ([("Ollama " + ollama[1], *ollama)] if ollama else []))


def index_text(collection, p, max_chars):
    """Текст, который индексатор отправил в эмбеддер, восстановленный из payload
    (server/mcp/kb/doc_index.py, jira_index.py, dojo_index.py, code_index.embed_text)."""
    if collection == "code":
        parts = [f"{p.get('repo', '')}/{p.get('path', '')} :: {p.get('symbol', '')}"]
        parts += [p[k] for k in ("signature", "doc") if p.get(k)]
        parts.append(p.get("text", ""))
        return "\n".join(parts)[:max_chars]
    if p.get("source") in ("jira", "dojo"):
        return f"{p.get('title', '')}\n\n{p.get('text', '')}"
    return f"{p['heading']}\n\n{p.get('text', '')}" if p.get("heading") else p.get("text", "")


def sample_index(q, collection, per_source):
    """-> ({источник: [точки]}, ошибка). Источники — фасетом по source (Qdrant 1.12+),
    иначе первые страницы scroll."""
    want = {"with_payload": True, "with_vector": ["dense"]}
    picked = {}
    code, data, _ = q.call("POST", f"/collections/{collection}/facet", {"key": "source", "limit": 50}, root=True)
    hits = (data.get("result") or {}).get("hits") if code == 200 and isinstance(data, dict) else None
    if hits:
        for h in hits:
            body = {**want, "limit": per_source, "filter": {"must": [{"key": "source", "match": {"value": h["value"]}}]}}
            code, data, _ = q.call("POST", f"/collections/{collection}/points/scroll", body, root=True)
            if code != 200:
                return None, f"код {code}: {short(data, 120)}"
            picked[str(h["value"])] = data["result"]["points"]
        return picked, ""
    offset = None
    for _ in range(8):
        body = {**want, "limit": 128, **({"offset": offset} if offset is not None else {})}
        code, data, _ = q.call("POST", f"/collections/{collection}/points/scroll", body, root=True)
        if code != 200:
            return (picked or None), ("" if picked else f"код {code}: {short(data, 120)}")
        res = data.get("result") or {}
        for pt in res.get("points", []):
            src = (pt.get("payload") or {}).get("source") or collection
            lst = picked.setdefault(src, [])
            if len(lst) < per_source:
                lst.append(pt)
        offset = res.get("next_page_offset")
        if offset is None:
            break
    return picked, ""


def compare_index(q, per_source, max_chars, embedders):
    """Векторы из Qdrant против векторов эмбеддера на том же тексте: «та же ли модель, что в индексе»."""
    for collection in ("knowledge", "code"):
        picked, err = sample_index(q, collection, per_source)
        if picked is None:
            report("Эмбеддер", "WARN", f"индекс {collection}", f"Qdrant не ответил: {err}")
            continue
        if not picked:
            report("Эмбеддер", "INFO", f"индекс {collection}", "пусто")
            continue
        for src, points in sorted(picked.items()):
            texts, stored = [], []
            for pt in points:
                v = pt.get("vector")
                v = v.get("dense") if isinstance(v, dict) else v
                t = index_text(collection, pt.get("payload") or {}, max_chars)
                if v and t.strip():
                    texts.append(t)
                    stored.append(v)
            if not texts:
                continue
            for name, c, model, native in embedders:
                vecs, err = embed_many(c, model, texts, native)
                if vecs is None:
                    report("Эмбеддер", "FAIL", f"индекс {collection}/{src}: {name}", err)
                    continue
                sims = [cos(a, b) for a, b in zip(vecs, stored)]
                worst = min(sims)
                report("Эмбеддер", "OK" if worst > 0.99 else "FAIL", f"индекс {collection}/{src}: {name}",
                       f"кусков {len(sims)}, косинус мин {worst:.4f}, средн {sum(sims) / len(sims):.4f}"
                       + ("" if worst > 0.99 else " — не та модель/сборка, что в индексе"))


# ------------------------------------------------------------------ модель решений

ROUTE_OPTIONS = {
    "code": "исходный код репозиториев: функции, классы, где что вызывается и как реализовано",
    "jira": "задачи Jira: баги, тикеты, статусы, исполнители, спринты, комментарии",
    "dojo": "DefectDojo: уязвимости, находки сканеров, CVE, критичность",
    "docs": "документация Confluence: инструкции, регламенты, архитектура, процессы",
}
ROUTE_QUESTION = "Где искать ответ на вопрос пользователя?"
ROUTE_CASES = [
    ("Где в коде вызывается функция send_invoice?", "code"),
    ("Как реализована проверка JWT-токена в сервисе auth?", "code"),
    ("Какие классы наследуются от BaseRepository?", "code"),
    ("Покажи, где читается переменная окружения DB_POOL_SIZE", "code"),
    ("Что сломается, если поменять сигнатуру метода calculate_fee?", "code"),
    ("Какие открытые баги по проекту PAY назначены на меня?", "jira"),
    ("Кто взял в работу задачу про миграцию на PostgreSQL 16?", "jira"),
    ("Сколько задач в текущем спринте команды billing ещё не закрыто?", "jira"),
    ("Есть ли тикет про падение ночной выгрузки отчётов?", "jira"),
    ("Что обсуждали в комментариях к задаче ABC-1234?", "jira"),
    ("Какие критические уязвимости открыты в продукте billing?", "dojo"),
    ("Есть ли находки по CVE-2024-3094 в наших образах?", "dojo"),
    ("Сколько high-уязвимостей закрыли в релизе 18.5 по сравнению с 18.4?", "dojo"),
    ("Что нашёл SAST-сканер в сервисе payments на прошлой неделе?", "dojo"),
    ("Какие уязвимости типа SQL injection ещё не исправлены?", "dojo"),
    ("Как развернуть сервис payments в prod по регламенту?", "docs"),
    ("Где описана архитектура интеграционной шины?", "docs"),
    ("Какой порядок согласования доступа к прод-базе?", "docs"),
    ("Есть ли инструкция по настройке VPN для подрядчиков?", "docs"),
    ("Как устроен процесс релиза — какие этапы и кто подписывает?", "docs"),
]
KEYS = list(ROUTE_OPTIONS)
LETTERS = "ABCD"


def _norm(d):
    s = sum(d.values())
    return {k: v / s for k, v in d.items()} if s > 0 else d


def route_chat(c, model, text, state):
    """Запасной путь: чат-модель выбирает букву под guided decoding, вероятность — из logprobs
    первого токена, нормированных по четырём буквам. -> (probs, choice, confidence, ошибка)."""
    opts = "\n".join(f"{l}) {k} — {ROUTE_OPTIONS[k]}" for l, k in zip(LETTERS, KEYS))
    base = {"model": model, "max_tokens": 5, "temperature": 0, "logprobs": True, "top_logprobs": 20,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": f"Вопрос пользователя: «{text}»\n\n{ROUTE_QUESTION} "
                                                     f"Варианты:\n{opts}\n\nОтветь одной буквой."}]}
    variants = [("structured_outputs", {"structured_outputs": {"choice": list(LETTERS)}}),
                ("guided_choice", {"guided_choice": list(LETTERS)}), ("без схемы", {})]
    start = state.get("variant", 0)
    for i in range(start, len(variants)):
        code, data, _ = c.call("POST", "/chat/completions", {**base, **variants[i][1]})
        if code == 200:
            state["variant"] = i
            break
    else:
        return None, None, None, f"код {code}: {short(data, 120)}"
    ch = data["choices"][0]
    letter = (ch["message"].get("content") or "").strip()[:1].upper()
    found = {}
    lp = (ch.get("logprobs") or {}).get("content") or []
    for a in (lp[0].get("top_logprobs") or []) if lp else []:
        t = a["token"].strip().strip("()").upper()
        if t in LETTERS and t not in found:
            found[t] = a["logprob"]
    if not found and letter in LETTERS:
        found[letter] = 0.0
    if not found:
        return None, None, None, f"ответ не буква: {short(ch['message'].get('content'), 60)}"
    z = max(found.values())
    probs = _norm({KEYS[LETTERS.index(l)]: math.exp(v - z) for l, v in found.items()})
    probs = {k: probs.get(k, 0.0) for k in KEYS}
    choice = KEYS[LETTERS.index(letter)] if letter in LETTERS else max(probs, key=probs.get)
    return probs, choice, probs[choice], ""


def route_decide(c, model, text, state):
    """JEV (autotrust/JEV-27B-VL, serve_decide.py): POST /v1/decide."""
    options = [f"{k} — {ROUTE_OPTIONS[k]}" for k in KEYS]
    code, data, _ = c.call("POST", "/decide", {"kind": "choice", "state": text, "question": ROUTE_QUESTION,
                                               "options": options})
    if code != 200 or not isinstance(data, dict):
        return None, None, None, f"код {code}: {short(data, 120)}"
    p, ch = data.get("probabilities"), data.get("choice")
    if not isinstance(p, list) or len(p) != len(KEYS):
        return None, None, None, f"probabilities не список из {len(KEYS)}: {short(data, 120)}"
    probs = dict(zip(KEYS, p))
    choice = KEYS[options.index(ch)] if ch in options else ch
    return probs, choice, max(p) if all(isinstance(x, (int, float)) for x in p) else None, ""


def route_systemone(c, model, text, state):
    """Clef / Clef-flash / Jev: POST /v1/systemone (SGLang или свой сервер)."""
    body = {"model": model, "state": text,
            "questions": {"route": {"type": "choice", "instructions": ROUTE_QUESTION, "criteria": ROUTE_OPTIONS}}}
    code, data, _ = c.call("POST", "/systemone", body)
    ans = ((data.get("answers") or {}).get("route") if isinstance(data, dict) else None) if code == 200 else None
    if not isinstance(ans, dict):
        return None, None, None, f"код {code}: {short(data, 120)}"
    return ans.get("probabilities"), ans.get("choice"), ans.get("confidence"), ""


ROUTERS = {"chat": route_chat, "decide": route_decide, "systemone": route_systemone}


def format_problems(probs, choice, conf):
    """Что не так с типизированным ответом: варианты, сумма, выбор = максимум, уверенность."""
    if not isinstance(probs, dict) or set(probs) != set(KEYS):
        return f"варианты {sorted(probs) if isinstance(probs, dict) else probs!r}, ждали {KEYS}"
    if not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in probs.values()):
        return f"вероятности вне [0, 1]: {probs}"
    if abs(sum(probs.values()) - 1) > 0.02:
        return f"сумма вероятностей {sum(probs.values()):.3f}"
    if choice != max(probs, key=probs.get):
        return f"выбор {choice!r} не самый вероятный"
    if not isinstance(conf, (int, float)) or abs(conf - probs[choice]) > 0.02:
        return f"confidence {conf!r} не равна вероятности выбора {probs[choice]:.3f}"
    return ""


def check_route(c, model, api, label):
    fn, state = ROUTERS[api], {}
    t = time.time()
    rows = []
    for text, want in ROUTE_CASES:
        probs, choice, conf, err = fn(c, model, text, state)
        if probs is None:
            report("Агенты", "FAIL", f"{label}: ответ", f"«{text[:40]}…»: {err}")
            return
        if not rows:
            bad = format_problems(probs, choice, conf)
            extra = f", способ: {['structured_outputs', 'guided_choice', 'без схемы'][state['variant']]}" \
                if api == "chat" else ""
            report("Агенты", "FAIL" if bad else "OK", f"{label}: формат ответа",
                   bad or f"выбор {choice!r}, уверенность {conf:.2f}, вероятности по {len(probs)} вариантам{extra}")
            if bad:
                return
        rows.append((text, want, choice, float(conf)))
    sec = (time.time() - t) / len(rows)
    right = [r for r in rows if r[1] == r[2]]
    wrong = [r for r in rows if r[1] != r[2]]
    sure_wrong = [r for r in wrong if r[3] >= 0.8]
    acc = len(right) / len(rows)
    mean = lambda xs: f"{sum(xs) / len(xs):.2f}" if xs else "—"  # noqa: E731
    status = "OK" if acc >= 0.85 and len(sure_wrong) <= 1 else ("WARN" if acc >= 0.7 else "FAIL")
    report("Агенты", status, f"{label}: маршрут, {len(rows)} вопросов",
           f"точность {len(right)}/{len(rows)}; уверенность: верные {mean([r[3] for r in right])}, "
           f"ошибки {mean([r[3] for r in wrong])}; уверенных ошибок (p≥0.8) {len(sure_wrong)}; "
           f"{sec:.2f} с на вопрос")
    for text, want, choice, conf in wrong:
        print(f"         ✗ «{text}» → {choice} ({conf:.2f}), ждали {want}")


# ------------------------------------------------------------------ запуск

def main():
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    p.add_argument("--url")
    p.add_argument("--model")
    p.add_argument("--skip-main", action="store_true", help="не проверять основную модель")
    p.add_argument("--long", type=int, default=0, metavar="ТОКЕНОВ")
    p.add_argument("--parallel", type=int, default=0, metavar="N")
    p.add_argument("--no-route", action="store_true", help="без проверки маршрута на основной модели")
    p.add_argument("--decision-url")
    p.add_argument("--decision-model")
    p.add_argument("--decision-api", choices=list(ROUTERS))
    p.add_argument("--embed-url", help="адрес эмбеддера; ollama — текущий Ollama из .env (OLLAMA_*)")
    p.add_argument("--embed-model")
    p.add_argument("--compare-embed", action="store_true",
                   help="сверить векторы с Ollama (OLLAMA_URL, OLLAMA_API, EMBED_MODEL из .env)")
    p.add_argument("--compare-index", type=int, default=0, metavar="N",
                   help="сверить с векторами в Qdrant: N кусков на источник (QDRANT_URL)")
    p.add_argument("--qdrant-url")
    p.add_argument("--timeout", type=int, default=120)
    a = p.parse_args()

    env = load_env()

    def get(name, default=None, part=""):
        """VLLM_<part>_<name>, иначе основной VLLM_<name>, иначе OLLAMA_<name>."""
        if part and env.get(f"VLLM_{part}_{name}") is not None:
            return env[f"VLLM_{part}_{name}"]
        return env.get("VLLM_" + name, env.get("OLLAMA_" + name, default))

    def client(url, part=""):
        return Client(url, get("API_KEY", "", part), get("AUTH_HEADER", "Authorization", part),
                      get("AUTH_PREFIX", "Bearer ", part), a.timeout)

    def first_model(c):
        code, data, _ = c.call("GET", "/models")
        try:
            return data["data"][0]["id"] if code == 200 else None
        except (TypeError, KeyError, IndexError):
            return None

    url = a.url or get("URL")
    if not url:
        print("Нет адреса: VLLM_URL в окружении или .env, или --url", file=sys.stderr)
        return 2
    c = client(url)
    model = a.model or env.get("VLLM_MODEL")

    if not a.skip_main:
        print(f"Сервер: {c.base}  (ключ: {'есть' if get('API_KEY') else 'нет'})\n")
        model, _ = check_models(c, model)
        if not model:
            print("\nМодель не определена — дальше проверять нечего.")
            return 1
        print(f"\nМодель: {model}")
        single = check_chat(c, model)
        check_nothink(c, model)
        check_stream(c, model)
        check_tools(c, model)
        check_structured(c, model)
        check_logprobs(c, model)
        if not a.no_route:
            check_route(c, model, "chat", "основная модель")
        if a.long:
            check_long(c, model, a.long)
        if a.parallel:
            check_parallel(c, model, a.parallel, single)

    d_url = a.decision_url or env.get("VLLM_DECISION_URL")
    d_api = a.decision_api or env.get("VLLM_DECISION_API")
    d_model = a.decision_model or env.get("VLLM_DECISION_MODEL")
    if d_url or d_api or d_model:
        dc = client(d_url or url, "DECISION")
        d_api = d_api or "chat"
        d_model = d_model or (model if not d_url else None) or first_model(dc) or ""
        print(f"\nМодель решений: {dc.base}  api={d_api}  модель={d_model or '—'}")
        check_route(dc, d_model, d_api, f"модель решений ({d_api})")

    e_model = a.embed_model or env.get("VLLM_EMBED_MODEL")
    if e_model:
        o_native = env.get("OLLAMA_API", "openai").lower() == "native"
        oc = Client(env["OLLAMA_URL"], env.get("OLLAMA_API_KEY", ""), env.get("OLLAMA_AUTH_HEADER", "Authorization"),
                    env.get("OLLAMA_AUTH_PREFIX", "Bearer "), a.timeout) if env.get("OLLAMA_URL") else None
        e_url = a.embed_url or env.get("VLLM_EMBED_URL") or url
        if e_url == "ollama" and not oc:
            print("--embed-url ollama: OLLAMA_URL не задан", file=sys.stderr)
            return 2
        ec, e_native = (oc, o_native) if e_url == "ollama" else (client(e_url, "EMBED"), False)
        print(f"\nЭмбеддер: {ec.base}{' (родное API Ollama)' if e_native else ''}  модель={e_model}")
        ollama = None
        if a.compare_embed and oc:
            ollama = (oc, env.get("EMBED_MODEL", "bge-m3"), o_native)
        elif a.compare_embed:
            report("Эмбеддер", "WARN", "сверка с Ollama", "OLLAMA_URL не задан")
        qdrant = None
        if a.compare_index:
            qdrant = Client(a.qdrant_url or env.get("QDRANT_URL", "http://localhost:6333"),
                            env.get("QDRANT_API_KEY", ""), "api-key", "", a.timeout)
        check_embed(ec, e_model, ollama, qdrant, a.compare_index, int(env.get("KB_EMBED_MAX_CHARS", "3000")), e_native)

    print("\nИтог:")
    failed = False
    for group in ("OpenCode", "Агенты", "Эмбеддер", "Сведения"):
        rows = [r for r in RESULTS if r[0] == group]
        bad = [r[2] for r in rows if r[1] == "FAIL"]
        warn = [r[2] for r in rows if r[1] == "WARN"]
        failed |= bool(bad)
        if rows:
            print(f"  {group}: " + ("НЕТ: " + "; ".join(bad) if bad else "всё есть")
                  + (f" (посмотреть: {'; '.join(warn)})" if warn else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
