"""Тесты замера на заглушке MCP: настоящий HTTP, выдуманные данные."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search_eval  # noqa: E402
from mcp_client import McpClient, McpError  # noqa: E402
from search_eval import BadQuestions, load_questions, main, matches  # noqa: E402

TOKEN = "t" * 32
PROPS = {"query": {}, "top_k": {}, "response_format": {}, "source_filter": {}}
TOOLS = {"kb_search": PROPS, "code_search": {"query": {}, "top_k": {}}, "jira_search": PROPS}


class Stub:
    """MCP-сервер: ответы по словам вопроса, sse=True — отвечает потоком."""

    def __init__(self, sse: bool = False) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.answers: dict[str, dict | str] = {}
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    return self.reply(401, b"{}")
                if msg["method"] != "initialize" and self.headers.get("Mcp-Session-Id") != "s1":
                    return self.reply(400, b"no session")
                if "id" not in msg:
                    return self.reply(202, b"")
                body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], **stub.handle(msg)}, ensure_ascii=False)
                if not sse:
                    return self.reply(200, body.encode())
                progress = '{"jsonrpc":"2.0","method":"notifications/progress","params":{}}'
                text = f": ping\n\nevent: message\ndata: {progress}\n\nevent: message\ndata: {body}\n\n"
                self.reply(200, text.encode(), "text/event-stream")

            def reply(self, status, body, kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Mcp-Session-Id", "s1")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/mcp"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def handle(self, msg: dict) -> dict:
        if msg["method"] == "initialize":
            return {"result": {"protocolVersion": "2025-06-18"}}
        if msg["method"] == "tools/list":
            return {"result": {"tools": [
                {"name": n, "inputSchema": {"properties": p}} for n, p in TOOLS.items()
            ]}}
        args = msg["params"]["arguments"]
        self.calls.append((msg["params"]["name"], args))
        answer = self.answers.get(args["query"], {"found": 0, "results": []})
        if answer == "упал":
            return {"error": {"code": -32603, "message": "внутри сломалось"}}
        text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        return {"result": {"content": [{"type": "text", "text": text}], "isError": False}}


@pytest.fixture(params=[False, True], ids=["json", "sse"])
def stub(request, monkeypatch):
    s = Stub(sse=request.param)
    monkeypatch.setenv("LOCALAI_MCP_TOKEN", TOKEN)
    yield s
    s.server.shutdown()
    s.server.server_close()


def q(qid, source="docs", question=None, **kw):
    return {"id": qid, "source": source, "question": question or qid, **kw}


def write(path: Path, *items) -> Path:
    path.write_text(json.dumps({"questions": items}, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("expected, hit, ok", [
    ("Регламент выкатки", {"title": "регламент выкатки (2026)"}, True),
    ("ROM-1", {"key": "ROM-1"}, True),
    ("ROM-1", {"key": "ROM-12"}, False),
    ("ROM-1", {"key": "PROM-1"}, False),
    ("pageId=77", {"location": "https://wiki/x?pageId=771"}, False),
    ("pageId=77", {"location": "https://wiki/x?pageId=77&a=1"}, True),
    ("src\\retry.py", {"location": "pay/src/retry.py:14"}, True),
    ("retry.py", {"location": "pay/src/noretry.py:14"}, False),
    # упоминание в тексте — не попадание
    ("Регламент", {"title": "Другое", "text": "см. Регламент"}, False),
    ("ROM-1", {"key": None}, False),
])
def test_matches(expected, hit, ok):
    assert matches(expected, hit) is ok


def test_example_is_valid():
    items = load_questions(Path(search_eval.__file__).with_name("questions.example.json"))
    assert {i["tool"] for i in items} == {"kb_search", "code_search", "jira_search"}
    assert any(i["no_answer"] for i in items)


@pytest.mark.parametrize("item, message", [
    (q("a"), "одно из двух"),
    (q("a", expect=["x"], no_answer=True), "одно из двух"),
    (q("a", source="wiki", expect=["x"]), "укажите tool"),
    (q("a", expect=[""]), "список строк"),
    (q("", expect=["x"]), "id"),
    (q("a", expect=["x"], expekt=["x"]), "непонятные поля expekt"),
    ("строка", "объектом"),
])
def test_bad_questions(tmp_path, item, message):
    with pytest.raises(BadQuestions, match=message):
        load_questions(write(tmp_path / "q.json", item))


def test_duplicate_id(tmp_path):
    with pytest.raises(BadQuestions, match="не повторяющийся"):
        load_questions(write(tmp_path / "q.json", q("a", expect="x"), q("a", expect="y")))


def test_run_counts_and_saves(stub, tmp_path, capsys):
    stub.answers = {
        "первый": {"found": 2, "results": [{"title": "Нужный", "document": "a"}, {"title": "Другой"}]},
        "второй": {"found": 2, "results": [{"title": "Другой"}, {"title": "Нужный"}]},
        "мимо": {"found": 1, "results": [{"title": "Другой"}]},
        "лишнее": {"found": 1, "results": [{"title": "Мусор"}]},
        "ошибка": {"error": "Qdrant недоступен"},
        "код": {"found": 1, "results": [{"location": "pay/src/retry.py:3"}]},
        "сбой": "упал",
    }
    questions = write(
        tmp_path / "q.json",
        q("d1", question="первый", expect="Нужный", args={"source_filter": "confluence"}),
        q("d2", question="второй", expect=["Нет такого", "Нужный"]),
        q("d3", question="мимо", expect="Нужный"),
        q("d4", question="нет в базе", no_answer=True),
        q("d5", question="лишнее", no_answer=True),
        # ошибка — не «честно не нашлось»
        q("d6", question="ошибка", no_answer=True),
        q("d7", question="сбой", expect="Нужный"),
        q("c1", "code", "код", expect="src/retry.py"),
    )
    saved = tmp_path / "eval" / "old.json"
    assert main(["run", "--url", stub.url, "--questions", str(questions),
                 "--save", str(saved), "--label", "старый", "--top", "3"]) == 0

    text = saved.read_text(encoding="utf-8")
    assert TOKEN not in text
    data = json.loads(text)
    got = {r["id"]: (r["ok"], r["rank"], bool(r["error"])) for r in data["results"]}
    assert got == {
        "d1": (True, 1, False), "d2": (True, 2, False), "d3": (False, None, False),
        "d4": (True, None, False), "d5": (False, None, False), "d6": (False, None, True),
        "d7": (False, None, True), "c1": (True, 1, False),
    }
    assert stub.calls[0] == ("kb_search", {
        "query": "первый", "top_k": 3, "response_format": "detailed", "source_filter": "confluence",
    })
    assert stub.calls[-1] == ("code_search", {"query": "код", "top_k": 3})

    out = capsys.readouterr().out
    assert "3/7 (43%)" in out and "1/1 (100%)" in out and "4/8 (50%)" in out
    assert "ждали: Нужный; нашлось: Другой" in out
    assert "поиск вернул: Мусор" in out
    assert "Qdrant недоступен" in out and "внутри сломалось" in out


def test_jira_lines(stub, tmp_path):
    """Список задач старый kb отдаёт строками «ссылка | название»."""
    lines = ["https://jira/browse/ROM-12 | Другое", "https://jira/browse/ROM-1 | Печать | склад"]
    stub.answers = {"x": {"results": lines}, "мусор": {"results": lines}, "сбой": {"results": [7]}}
    questions = write(tmp_path / "q.json", q("a", "jira", "x", expect="ROM-1"),
                      q("b", "jira", "мусор", no_answer=True), q("c", "jira", "сбой", no_answer=True))
    saved = tmp_path / "r.json"
    assert main(["run", "--url", stub.url, "--questions", str(questions), "--save", str(saved)]) == 0
    a, b, c = json.loads(saved.read_text(encoding="utf-8"))["results"]
    assert (a["ok"], a["rank"]) == (True, 2)
    assert a["found"][1] == "https://jira/browse/ROM-1 Печать | склад"
    assert not b["ok"] and not b["error"]
    assert not c["ok"] and "непонятная находка" in c["error"]


def test_saved_result_is_protected(stub, tmp_path, capsys):
    stub.answers = {"сбой": "упал"}
    good = write(tmp_path / "good.json", q("a", expect="x"))
    bad = write(tmp_path / "bad.json", q("a", question="сбой", expect="x"))
    saved = tmp_path / "r.json"
    cmd = ["run", "--url", stub.url, "--save", str(saved), "--questions"]
    assert main([*cmd, str(good)]) == 0
    before = saved.read_text(encoding="utf-8")
    assert main([*cmd, str(good)]) == 2
    assert "уже есть" in capsys.readouterr().err
    assert main([*cmd, str(bad), "--force"]) == 2  # одни ошибки не затирают даже с --force
    assert saved.read_text(encoding="utf-8") == before
    assert main([*cmd, str(good), "--force"]) == 0


def test_only_top_counts(stub, tmp_path):
    stub.answers = {"x": {"results": [{"title": "Другой"}, {"title": "Нужный"}]}}
    questions = write(tmp_path / "q.json", q("a", question="x", expect="Нужный"))
    saved = tmp_path / "r.json"
    main(["run", "--url", stub.url, "--questions", str(questions), "--top", "1", "--save", str(saved)])
    assert json.loads(saved.read_text(encoding="utf-8"))["results"][0]["ok"] is False


def test_problems_are_explained(stub, tmp_path, capsys, monkeypatch):
    questions = write(tmp_path / "q.json", q("a", expect="x"), q("b", "cb", expect="x"))
    args = ["run", "--url", stub.url, "--questions", str(questions)]
    assert main(args) == 2
    assert "нет инструментов: cb_search" in capsys.readouterr().err
    assert main([*args, "--source", "jira"]) == 2
    assert "нет вопросов" in capsys.readouterr().err

    monkeypatch.setenv("LOCALAI_MCP_TOKEN", "bad")
    assert main(args) == 2
    err = capsys.readouterr().err
    assert "401" in err and "bad" not in err

    assert main(["run", "--url", "localhost/mcp", "--questions", str(questions)]) == 2
    assert main(["run", "--questions", str(tmp_path / "no.json")]) == 2
    assert "questions.example.json" in capsys.readouterr().err


def test_no_connection():
    with pytest.raises(McpError, match="нет связи"):
        McpClient("http://127.0.0.1:1/mcp", timeout=5).connect()


def result(path: Path, *items, top=5) -> str:
    base = {"source": "docs", "tool": "kb_search", "expect": ["x"], "no_answer": False,
            "args": {}, "seconds": 1.0, "found": [], "error": "", "rank": None}
    rows = [{**base, "question": r["id"], **r} for r in items]
    path.write_text(json.dumps({"label": path.stem, "top": top, "results": rows}), encoding="utf-8")
    return str(path)


def test_compare(tmp_path, capsys):
    old = result(tmp_path / "old.json", {"id": "a", "ok": True, "rank": 1}, {"id": "b", "ok": False},
                 {"id": "c", "ok": True}, {"id": "gone", "ok": True}, {"id": "edited", "ok": True})
    new = result(tmp_path / "new.json", {"id": "a", "ok": False}, {"id": "b", "ok": True},
                 {"id": "c", "ok": False, "tool": "docs_search"},
                 {"id": "edited", "ok": False, "question": "другой"}, top=3)
    assert main(["compare", old, new]) == 1
    out = capsys.readouterr().out
    assert "нечестное" in out
    assert "Не сравниваем 2" in out
    assert "2/3 (67%)" in out and "1/3 (33%)" in out
    assert "+ b" in out and "- a" in out and "- c" in out
    assert "хуже на 1" in out

    assert main(["compare", new, old]) == 0
    assert main(["compare", old, old]) == 0
    assert "столько же" in capsys.readouterr().out


def test_compare_ignores_errors(tmp_path, capsys):
    old = result(tmp_path / "old.json", {"id": "a", "ok": False, "error": "HTTP 502"}, {"id": "b", "ok": True})
    new = result(tmp_path / "new.json", {"id": "a", "ok": True}, {"id": "b", "ok": True})
    for pair in ((old, new), (new, old)):
        assert main(["compare", *pair]) == 2
        out = capsys.readouterr().out
        assert "HTTP 502" in out and "неполное" in out and "Итог" not in out
        assert "1/1 (100%)" in out


def test_compare_rejects_other_files(tmp_path, capsys):
    bad = write(tmp_path / "q.json", q("a", expect="x"))
    assert main(["compare", str(bad), str(bad)]) == 2
    assert "не результат замера" in capsys.readouterr().err
