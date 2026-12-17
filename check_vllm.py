#!/usr/bin/env python3
"""Есть ли в vLLM (за шлюзом) всё, что нужно OpenCode и агентам.

    python check_vllm.py                     # основные проверки
    python check_vllm.py --long 24000        # + длинный запрос (~24 тыс. токенов) и кеш префикса
    python check_vllm.py --parallel 8        # + 8 одновременных запросов
    python check_vllm.py --embed-model bge-m3 --compare-embed   # + эмбеддер, сверка с Ollama

Только стандартная библиотека: запускается и на сервере, и у пользователя
(Windows/Linux). Ничего не меняет, но модель генерирует: короткие ответы,
а с --long / --parallel — заметная нагрузка на GPU на десятки секунд.

Настройки — переменные окружения или .env рядом со скриптом:
    VLLM_URL           адрес до /v1 включительно или без него
    VLLM_API_KEY       ключ шлюза (на экран не выводится)
    VLLM_AUTH_HEADER   заголовок ключа, по умолчанию Authorization
    VLLM_AUTH_PREFIX   префикс, по умолчанию "Bearer " (для x-api-key — пусто)
    VLLM_MODEL         модель; по умолчанию первая из /v1/models
Если VLLM_* не заданы, берутся OLLAMA_URL / OLLAMA_API_KEY / OLLAMA_AUTH_*.
Ключ лучше в переменной, а не в аргументе: аргументы попадают в историю.

Что проверяется и зачем:
  OpenCode: список моделей и окно (max_model_len), ответ, поток (stream),
            вызов инструментов и ответ после результата инструмента.
  Агенты:   ответ строго по схеме / из списка (guided decoding) и logprobs —
            на этом стоит модель решений (маршрутизатор, оценщик).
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
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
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
        self.base = url if url.endswith("/v1") else url + "/v1"
        self.headers = {"Content-Type": "application/json"}
        if key:
            self.headers[header] = f"{prefix}{key}"
        self.timeout = timeout

    def call(self, method, path, body=None, timeout=None):
        """-> (код, json|текст, секунды). Код 0 — нет соединения."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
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


def embed(c, model, texts):
    code, data, _ = c.call("POST", "/embeddings", {"model": model, "input": texts})
    if code != 200 or not isinstance(data, dict):
        return None, f"код {code}: {short(data, 120)}"
    return [d["embedding"] for d in data["data"]], ""


def check_embed(c, model, ollama):
    texts = ["Как задеплоить сервис payments в prod?", "SQL injection in login form",
             "def build_image(tag): return docker.build(tag)"]
    vecs, err = embed(c, model, texts)
    if vecs is None:
        report("Сведения", "FAIL", f"эмбеддер {model}", err)
        return
    report("Сведения", "OK", f"эмбеддер {model}", f"размерность {len(vecs[0])}")
    if not ollama:
        return
    ref, err = embed(ollama[0], ollama[1], texts)
    if ref is None:
        report("Сведения", "WARN", "сверка с Ollama", err)
        return
    if len(ref[0]) != len(vecs[0]):
        report("Сведения", "FAIL", "сверка с Ollama", f"размерность {len(ref[0])} против {len(vecs[0])}")
        return

    def cos(a, b):
        return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))
    sims = [cos(a, b) for a, b in zip(vecs, ref)]
    worst = min(sims)
    report("Сведения", "OK" if worst > 0.99 else "FAIL", "сверка с Ollama (косинус)",
           ", ".join(f"{s:.4f}" for s in sims)
           + ("" if worst > 0.99 else " — векторы другие, переезд = переиндексация всего"))


def main():
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    p.add_argument("--url")
    p.add_argument("--model")
    p.add_argument("--long", type=int, default=0, metavar="ТОКЕНОВ")
    p.add_argument("--parallel", type=int, default=0, metavar="N")
    p.add_argument("--embed-model")
    p.add_argument("--compare-embed", action="store_true",
                   help="сверить векторы с Ollama (OLLAMA_URL, EMBED_MODEL из .env)")
    p.add_argument("--timeout", type=int, default=120)
    a = p.parse_args()

    env = load_env()

    def get(name, default=None):
        return env.get("VLLM_" + name, env.get("OLLAMA_" + name, default))
    url = a.url or get("URL")
    if not url:
        print("Нет адреса: VLLM_URL в окружении или .env, или --url", file=sys.stderr)
        return 2
    c = Client(url, get("API_KEY", ""), get("AUTH_HEADER", "Authorization"),
               get("AUTH_PREFIX", "Bearer "), a.timeout)
    print(f"Сервер: {c.base}  (ключ: {'есть' if get('API_KEY') else 'нет'})\n")

    model, _ = check_models(c, a.model or env.get("VLLM_MODEL"))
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
    if a.long:
        check_long(c, model, a.long)
    if a.parallel:
        check_parallel(c, model, a.parallel, single)
    if a.embed_model:
        ollama = None
        if a.compare_embed and env.get("OLLAMA_URL"):
            ollama = (Client(env["OLLAMA_URL"], env.get("OLLAMA_API_KEY", ""),
                             env.get("OLLAMA_AUTH_HEADER", "Authorization"),
                             env.get("OLLAMA_AUTH_PREFIX", "Bearer "), a.timeout),
                      env.get("EMBED_MODEL", a.embed_model))
        check_embed(c, a.embed_model, ollama)

    print("\nИтог:")
    failed = False
    for group in ("OpenCode", "Агенты", "Сведения"):
        rows = [r for r in RESULTS if r[0] == group]
        bad = [r[2] for r in rows if r[1] == "FAIL"]
        failed |= bool(bad)
        if rows:
            print(f"  {group}: " + ("всё есть" if not bad else "НЕТ: " + "; ".join(bad)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
