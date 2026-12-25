#!/usr/bin/env python3
"""Замер поиска на своих вопросах через MCP — сравнить «до» и «после» изменения.

    python3 server/eval/search_eval.py run --label "до" --save data/eval/before.json
    python3 server/eval/search_eval.py compare data/eval/before.json data/eval/after.json

Вопросы — data/eval/questions.json (не в git), образец — questions.example.json.
Токен берётся из переменной окружения LOCALAI_MCP_TOKEN: в аргументах его
увидели бы в списке процессов и в истории команд.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_client import McpClient, McpError  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "data" / "eval" / "questions.json"

# Источник -> инструмент, если в вопросе не указан свой
TOOLS = {"docs": "kb_search", "code": "code_search", "cb": "cb_search", "jira": "jira_search"}
# Где искать адрес находки. Текст намеренно не смотрим: документ, в котором
# нужное название лишь упомянуто, — не попадание
ADDRESS = ("document", "title", "location", "url", "key", "summary")
KNOWN = {"id", "source", "tool", "question", "expect", "no_answer", "args"}


class BadQuestions(Exception):
    pass


def load_questions(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise BadQuestions(f"нет файла {path}; образец — server/eval/questions.example.json") from None
    except ValueError as e:
        raise BadQuestions(f"{path}: это не JSON — {e}") from None
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise BadQuestions(f"{path}: нет списка questions")

    out, errors, seen = [], [], set()
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            errors.append(f"вопрос {n}: должен быть объектом {{...}}")
            continue
        qid = str(item.get("id") or "")
        where = f"вопрос {n} ({qid or 'без id'})"
        if not qid or qid in seen:
            errors.append(f"{where}: нужен свой, не повторяющийся id")
        seen.add(qid)
        if unknown := set(item) - KNOWN:
            errors.append(f"{where}: непонятные поля {', '.join(sorted(unknown))}")
        question, source = item.get("question"), item.get("source")
        if not isinstance(question, str) or not question.strip():
            errors.append(f"{where}: пустой question")
        if not isinstance(source, str) or not source:
            errors.append(f"{where}: пустой source")
        elif not item.get("tool") and source not in TOOLS:
            errors.append(f"{where}: source — {', '.join(TOOLS)}; для другого укажите tool")
        expect = item.get("expect") or []
        expect = [expect] if isinstance(expect, str) else expect
        if not isinstance(expect, list) or not all(isinstance(e, str) and e.strip() for e in expect):
            errors.append(f"{where}: expect — строка или список строк")
            expect = []
        no_answer = item.get("no_answer", False)
        if not isinstance(no_answer, bool):
            errors.append(f"{where}: no_answer — true или false")
        elif no_answer == bool(expect):
            errors.append(f"{where}: нужно одно из двух — expect или no_answer: true")
        args = item.get("args") or {}
        if not isinstance(args, dict):
            errors.append(f"{where}: args — объект {{...}}")
        out.append({
            "id": qid,
            "source": source,
            "tool": item.get("tool") or TOOLS.get(str(source), ""),
            "question": question,
            "expect": expect,
            "no_answer": no_answer,
            "args": args,
        })
    if errors:
        raise BadQuestions("\n".join(errors))
    return out


def matches(expected: str, hit: dict) -> bool:
    """Есть ли ожидаемое в адресе находки. Границы слова нужны, чтобы ABC-1 не
    совпало с ABC-12, а pageId=77 — с pageId=771."""
    want = expected.strip().replace("\\", "/")
    pattern = re.compile(r"(?<!\w)" + re.escape(want) if re.match(r"\w", want) else re.escape(want),
                         re.IGNORECASE)
    tail = re.compile(r"\w")
    for field in ADDRESS:
        value = str(hit.get(field) or "").replace("\\", "/")
        for m in pattern.finditer(value):
            if not (tail.match(want[-1]) and tail.match(value[m.end():m.end() + 1])):
                return True
    return False


def as_hit(item) -> dict:
    """Находка -> словарь. Списки задач Jira kb отдаёт строками
    «ссылка | название», остальное — объектами."""
    if isinstance(item, dict):
        return item
    if isinstance(item, str) and " | " in item:
        url, title = item.split(" | ", 1)
        return {"url": url.strip(), "summary": title.strip()}
    raise McpError(f"непонятная находка в ответе: {str(item)[:100]}")


def shown(hit: dict) -> str:
    """Чем подписать находку в списке промахов."""
    if hit.get("key"):
        return f"{hit['key']} {hit.get('summary', '')}".strip()
    if hit.get("url") and hit.get("summary"):
        return f"{hit['url']} {hit['summary']}"
    return str(hit.get("title") or hit.get("document") or hit.get("location") or hit.get("url") or "?")


def arguments(q: dict, params: dict, top: int) -> dict:
    """Аргументы вызова. Необязательные ставим, только если инструмент их знает:
    после изменений набор может стать другим."""
    if "query" in params:
        args = {"query": q["question"]}
    elif "jql" in params:
        args = {"jql": q["question"]}
    else:
        raise McpError(f"у {q['tool']} нет параметра query — замер его не умеет")
    for name in ("top_k", "max_results"):
        if name in params:
            args[name] = top
    # Название документа kb_search отдаёт только в подробном ответе; коду и Jira
    # он не нужен: там подробный ответ длиннее, и часть находок обрезается
    if q["source"] == "docs" and "response_format" in params:
        args["response_format"] = "detailed"
    args.update(q["args"])
    return args


def ask(client: McpClient, q: dict, params: dict, top: int) -> dict:
    """Один вопрос -> {ok, rank, seconds, found, error}."""
    out = {"ok": False, "rank": None, "seconds": 0.0, "found": [], "error": ""}
    start = time.perf_counter()
    try:
        text = client.call(q["tool"], arguments(q, params, top))
        out["seconds"] = round(time.perf_counter() - start, 3)
        try:
            payload = json.loads(text)
        except ValueError:
            raise McpError(f"ответ — не JSON: {text[:150]}") from None
        if not isinstance(payload, dict):
            raise McpError("неожиданный ответ инструмента")
        if payload.get("error"):
            raise McpError(str(payload["error"])[:300])
        hits = payload.get("results", payload.get("issues"))
        if not isinstance(hits, list):
            raise McpError("в ответе нет списка results")
        hits = [as_hit(h) for h in hits[:top]]
    except McpError as e:
        out["seconds"] = out["seconds"] or round(time.perf_counter() - start, 3)
        out["error"] = str(e)
        return out
    out["found"] = [shown(h) for h in hits]
    if q["no_answer"]:
        out["ok"] = not hits
        return out
    for i, hit in enumerate(hits, 1):
        if any(matches(e, hit) for e in q["expect"]):
            out["ok"], out["rank"] = True, i
            break
    return out


def summary(items: list[dict]) -> list[tuple[str, dict]]:
    """Итоги по источникам и общий."""
    groups: dict[str, list[dict]] = {}
    for r in items:
        groups.setdefault(r["source"], []).append(r)
    rows = [(name, groups[name]) for name in groups]
    if len(rows) > 1:
        rows.append(("всего", items))
    out = []
    for name, rs in rows:
        good = [r["seconds"] for r in rs if not r["error"]]
        out.append((name, {
            "total": len(rs),
            "ok": sum(r["ok"] for r in rs),
            "first": sum(r["rank"] == 1 for r in rs),
            "with_answer": sum(not r["no_answer"] for r in rs),
            "errors": sum(bool(r["error"]) for r in rs),
            "median": statistics.median(good) if good else None,
            "max": max(good) if good else None,
        }))
    return out


def seconds(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f} с"


def print_summary(items: list[dict]) -> None:
    print(f"\n{'источник':10} {'попаданий':>14} {'первым':>8} {'ошибок':>7} {'медиана':>9} {'макс.':>8}")
    for name, s in summary(items):
        share = f"{s['ok']}/{s['total']} ({s['ok'] / s['total']:.0%})"
        first = f"{s['first']}/{s['with_answer']}"
        print(f"{name:10} {share:>14} {first:>8} {s['errors']:>7} "
              f"{seconds(s['median']):>9} {seconds(s['max']):>8}")


def reason(r: dict) -> str:
    if r["error"]:
        return "ошибка: " + r["error"]
    if r["no_answer"]:
        return "ответа в базе нет, а поиск вернул: " + "; ".join(r["found"][:3])
    found = "; ".join(r["found"][:3]) or "ничего"
    return f"ждали: {' или '.join(r['expect'])}; нашлось: {found}"


def cmd_run(a: argparse.Namespace) -> int:
    if a.save and a.save.exists() and not a.force:
        raise BadQuestions(f"{a.save} уже есть. Другое имя в --save или --force, чтобы заменить")
    questions = load_questions(a.questions)
    if a.source:
        questions = [q for q in questions if q["source"] in a.source]
        if not questions:
            raise BadQuestions(f"нет вопросов с source {', '.join(a.source)}")

    client = McpClient(a.url, os.environ.get(a.token_env, "").strip(), a.timeout)
    client.connect()
    tools = client.tools()
    if lost := sorted({q["tool"] for q in questions} - set(tools)):
        raise McpError(f"на {a.url} нет инструментов: {', '.join(lost)}. Есть: {', '.join(tools)}")

    print(f"{a.label or a.url}: вопросов {len(questions)}, смотрим первые {a.top}")
    items = []
    for q in questions:
        r = {**q, **ask(client, q, tools[q["tool"]], a.top)}
        items.append(r)
        print(f"  [{'+' if r['ok'] else '-'}] {q['id']}: {q['question'][:60]}  {r['seconds']:.1f} с", flush=True)

    print_summary(items)
    if misses := [r for r in items if not r["ok"]]:
        print("\nПромахи:")
        for r in misses:
            print(f"  {r['id']}: {r['question']}\n      {reason(r)}")

    # Все вопросы с ошибкой — это не замер, а поломка
    if all(r["error"] for r in items):
        print("\nВсе вопросы с ошибкой — результат не сохраняю")
        return 2
    if a.save:
        a.save.parent.mkdir(parents=True, exist_ok=True)
        a.save.write_text(json.dumps({
            "label": a.label or a.url,
            "when": datetime.now().isoformat(timespec="seconds"),
            "url": a.url,
            "top": a.top,
            "results": items,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nСохранено: {a.save}")
    return 0


def load_result(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["results"], data["top"], data["label"]
    except FileNotFoundError:
        raise BadQuestions(f"нет файла {path}") from None
    except (ValueError, KeyError, TypeError):
        raise BadQuestions(f"{path}: это не результат замера (его пишет run --save)") from None
    return data


def cmd_compare(a: argparse.Namespace) -> int:
    old, new = load_result(a.old), load_result(a.new)
    print(f"было:  {old['label']} ({old.get('when', '?')})\nстало: {new['label']} ({new.get('when', '?')})")
    if old["top"] != new["top"]:
        print(f"ВНИМАНИЕ: смотрели разное число находок ({old['top']} и {new['top']}) — сравнение нечестное")

    # Сравниваем только одинаковые вопросы: иначе разница — от правки вопросов.
    # Инструмент не сверяем: после изменений он может называться иначе
    same = ("source", "question", "expect", "no_answer", "args")
    before = {r["id"]: r for r in old["results"]}
    pairs = [
        (before[r["id"]], r) for r in new["results"]
        if r["id"] in before and all(before[r["id"]][k] == r[k] for k in same)
    ]
    skipped = len(before.keys() | {r["id"] for r in new["results"]}) - len(pairs)
    if skipped:
        print(f"Не сравниваем {skipped}: есть только в одном прогоне или вопрос изменился")
    if not pairs:
        raise BadQuestions("общих вопросов нет")
    # Сбой сервера — не качество поиска: такие вопросы в счёт не идут
    broken = [(o, n) for o, n in pairs if o["error"] or n["error"]]
    pairs = [(o, n) for o, n in pairs if not (o["error"] or n["error"])]
    if broken:
        print(f"\nНе в счёт, была ошибка: {len(broken)}")
        for o, n in broken:
            print(f"  ! {n['id']}: {'было' if o['error'] else 'стало'} — {(o['error'] or n['error'])[:150]}")
    if not pairs:
        raise BadQuestions("сравнивать нечего: все общие вопросы с ошибкой")

    print(f"\n{'источник':10} {'было':>12} {'стало':>12} {'первым':>14} {'медиана':>18}")
    rows = zip(summary([p[0] for p in pairs]), summary([p[1] for p in pairs]))
    for (name, s), (_, t) in rows:
        print(f"{name:10} {s['ok']:>5}/{s['total']} ({s['ok'] / s['total']:.0%})"
              f" {t['ok']:>5}/{t['total']} ({t['ok'] / t['total']:.0%})"
              f" {s['first']:>6} -> {t['first']}"
              f" {seconds(s['median']):>9} -> {seconds(t['median'])}")

    worse = [(o, n) for o, n in pairs if o["ok"] and not n["ok"]]
    better = [(o, n) for o, n in pairs if n["ok"] and not o["ok"]]
    if better:
        print("\nСтали находиться:")
        for _, n in better:
            print(f"  + {n['id']}: {n['question']}")
    if worse:
        print("\nПерестали находиться:")
        for _, n in worse:
            print(f"  - {n['id']}: {n['question']}\n      {reason(n)}")
    diff = len(better) - len(worse)
    if broken:
        print("\nСравнение неполное: устраните ошибки и повторите прогон, где они были")
        return 2
    print("\nИтог: " + ("столько же" if diff == 0 else f"{'лучше' if diff > 0 else 'хуже'} на {abs(diff)}"))
    return 1 if diff < 0 else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Замер поиска через MCP")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="задать вопросы и посчитать попадания")
    r.add_argument("--url", default="http://127.0.0.1:8020/kb/mcp", help="адрес MCP (по умолчанию %(default)s)")
    r.add_argument("--token-env", default="LOCALAI_MCP_TOKEN", metavar="ИМЯ",
                   help="переменная окружения с токеном (по умолчанию %(default)s); нет её — без токена")
    r.add_argument("--questions", type=Path, default=QUESTIONS)
    r.add_argument("--source", action="append", help="только этот источник; можно повторить")
    r.add_argument("--top", type=int, default=5, help="сколько первых находок смотреть, 1–10 (%(default)s)")
    r.add_argument("--timeout", type=float, default=120, help="секунд на вопрос (%(default)s)")
    r.add_argument("--label", default="", help="подпись прогона")
    r.add_argument("--save", type=Path, help="куда сохранить результат")
    r.add_argument("--force", action="store_true", help="заменить файл --save, если он уже есть")
    r.set_defaults(func=cmd_run)

    c = sub.add_parser("compare", help="сравнить два сохранённых прогона")
    c.add_argument("old", type=Path)
    c.add_argument("new", type=Path)
    c.set_defaults(func=cmd_compare)

    a = ap.parse_args(argv)
    # Больше 10 задач jira_search не отдаёт: источники мерились бы по-разному
    if a.cmd == "run" and not 1 <= a.top <= 10:
        ap.error("--top — от 1 до 10")
    try:
        return a.func(a)
    except (BadQuestions, McpError) as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
