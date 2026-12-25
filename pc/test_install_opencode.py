"""Установщик агентов OpenCode: чужое в конфиге цело, права агентов узкие."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import install_opencode as m

HERE = Path(__file__).resolve().parent
SAMPLES = [HERE / "opencode.example.jsonc", HERE / "package" / "opencode.example.jsonc"]
REAL = {
    "kb": ["kb_search", "code_search", "cb_search", "jira_search", "jira_query"],
    "code-graph": ["query_graph", "get_node", "get_neighbors", "shortest_path", "god_nodes"],
    "dojo": ["dojo_findings", "dojo_engagements", "dojo_compare", "dojo_release_notes"],
}


@pytest.mark.parametrize("path", SAMPLES, ids=["example", "package"])
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_adds_and_removes_without_trace(path, eol):
    old = path.read_text(encoding="utf-8").replace("\n", eol)
    new = m.new_config(old, "srv", ["kb", "code-graph"])
    before, after = m.parse(old), m.parse(new)
    assert after["mcp"]["jira"] == before["mcp"]["jira"]
    assert after["mcp"]["kb"]["url"] == "http://srv:8010/mcp"
    assert set(after["mcp"]) == {"jira", "kb", "code-graph"}
    # Наши запреты последние: в правах побеждает последнее подошедшее правило
    keys = list(after["permission"])
    assert keys[: len(before["permission"])] == list(before["permission"])
    assert keys[-3:] == ["kb_*", "code-graph_*", "dojo_*"]
    assert m.strip_ours(new) == old
    assert m.new_config(new, "srv", ["kb", "code-graph"]) == new


@pytest.mark.parametrize(
    "text",
    [
        '{"permission": {}, "mcp": {}}',
        '{"permission": {"edit": "ask",}, "mcp": {"jira": {"a": [1, 2,],},},}',
        '{\n "x": {"mcp": {"no": 1}},\n "permission": {"bash": {"*": "ask"} // конец }\n },\n "mcp": {"j": {"u": "http://a//b"} /* } */ }\n}',
    ],
)
def test_odd_layouts(text):
    after = m.parse(m.new_config(text, "srv", ["kb"]))
    before = m.parse(text)
    assert after["mcp"].pop("kb") and after["mcp"] == before["mcp"]
    assert {k: v for k, v in after["permission"].items() if v != "deny"} == before["permission"]
    assert after.get("x") == before.get("x")
    assert m.strip_ours(m.new_config(text, "srv", ["kb"])) == text


def test_refuses_what_it_does_not_know():
    for text in (
        '{"permission": {}, "mcp": {"kb": {}}}',
        '{"permission": {}, "permissions": [], "mcp": {}}',
        '{"permission": {}, "mcp": {"servers": {}}}',
        '{"permission": {"kb_*": "allow", "*": "ask"}, "mcp": {}}',
        '{"mcp": {}}',
        '{"permission": {}, "mcp": {}',
    ):
        with pytest.raises(m.Stop):
            m.new_config(text, "srv", ["kb"])


def test_user_lines_inside_our_block_are_not_lost():
    new = m.new_config(SAMPLES[0].read_text(encoding="utf-8"), "srv", ["kb"])
    end = f"    {m.END}\n"
    inside = new.replace(end, '    , "jira_x_send": "ask"\n' + end, 1)
    assert m.parse(inside)["permission"]["jira_x_send"] == "ask"
    after = new.replace(end, "    ,\n" + end + '    "jira_x_send": "ask"\n', 1)
    assert m.parse(after)["permission"]["jira_x_send"] == "ask"
    for text in (inside, after):
        with pytest.raises(m.Stop, match="перенесите"):
            m.strip_ours(text)


def test_agents_are_read_only():
    yaml = pytest.importorskip("yaml")
    writes = ("comment", "create", "edit", "send", "split", "draft", "shell", "bash", "subagent")
    for name in m.AGENTS:
        head = yaml.safe_load((m.HERE / "agents" / f"{name}.md").read_text(encoding="utf-8").split("---")[1])
        assert head["mode"] == "subagent" and head["description"]
        first, *rest = head["permissions"]
        assert first == {"action": "*", "resource": "*", "effect": "deny"}
        for rule in rest:
            assert rule["effect"] == "allow" and rule["action"] != "*"
            assert not any(w in rule["action"] for w in writes)
            if rule["action"] == "skill":
                assert rule["resource"] in m.SKILLS
            elif not rule["action"].startswith("jira_"):
                server = next(s for s in REAL if rule["action"].startswith(s + "_"))
                assert m.fnmatch.filter(REAL[server], rule["action"][len(server) + 1 :]), rule
            if "dojo" in rule["action"]:
                assert name == "dojo"
    for name in m.SKILLS:
        head = yaml.safe_load((m.HERE / "skills" / name / "SKILL.md").read_text(encoding="utf-8").split("---")[1])
        assert head["name"] == name and head["description"]


class Mcp(BaseHTTPRequestHandler):
    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        tools = [{"name": t, "inputSchema": {}} for t in self.server.tools]
        result = {"tools": tools} if msg["method"] == "tools/list" else {
            "protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "x", "version": "1"}}
        body = json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": result}).encode()
        self.send_response(200 if "id" in msg else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body) if "id" in msg else 0))
        self.end_headers()
        if "id" in msg:
            self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Конфиг из образца и живые kb и dojo; code-graph молчит."""
    config = tmp_path / "opencode.jsonc"
    config.write_bytes(SAMPLES[0].read_bytes())
    running, ports = [], {"code-graph": 1}
    for name in ("kb", "dojo"):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Mcp)
        server.tools = REAL[name]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        running.append(server)
        ports[name] = server.server_port
    monkeypatch.setattr(m, "PORTS", {n: ports[n] for n in m.PORTS})
    monkeypatch.setattr(m, "check_version", lambda *a: None)
    yield config
    for server in running:
        server.shutdown()
        server.server_close()


def go(action, config, *more):
    return m.main([action, "--config", str(config), *more])


def test_install_update_remove(home, capsys):
    original = home.read_bytes()
    assert go("check", home, "--server", "127.0.0.1") == 0
    assert home.read_bytes() == original and not (home.parent / "agents").exists()

    mine = home.parent / "agents" / "mine.md"
    mine.parent.mkdir()
    mine.write_text("моё", encoding="utf-8")
    docs = home.parent / "agents" / "docs.md"
    docs.write_text("чужой", encoding="utf-8")
    assert go("install", home, "--server", "127.0.0.1") == 1
    assert go("remove", home) == 0
    assert home.read_bytes() == original and docs.read_text(encoding="utf-8") == "чужой"
    docs.write_text(m.OURS + " прежний", encoding="utf-8")
    assert go("install", home, "--server", "127.0.0.1") == 0
    assert set(m.parse(m.read(home))["mcp"]) == {"jira", "kb"}
    assert not (home.parent / "agents" / "dojo.md").exists()
    assert "Не подключены" in capsys.readouterr().out
    saved = max((home.parent / "local-ai-backup").iterdir(), key=lambda p: (len(p.name), p.name))
    assert (saved / "opencode.jsonc").read_bytes() == original
    assert (saved / "agents_docs.md.bak").read_text(encoding="utf-8") .endswith("прежний")

    assert go("install", home, "--server", "127.0.0.1", "--dojo") == 0
    assert (home.parent / "agents" / "dojo.md").exists()
    assert "dojo" in m.parse(m.read(home))["mcp"]

    assert go("remove", home) == 0
    assert home.read_bytes() == original
    assert [p.name for p in (home.parent / "agents").iterdir()] == ["mine.md"]


def test_retired_skill_is_cleaned_up(home):
    skill = home.parent / "skills" / "cb-ladder" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("чужой", encoding="utf-8")
    assert go("install", home, "--server", "127.0.0.1") == 0 and skill.exists()
    skill.write_text(m.OURS, encoding="utf-8")
    assert go("install", home, "--server", "127.0.0.1") == 0 and not skill.parent.exists()


def test_dead_server_changes_nothing(home, monkeypatch):
    monkeypatch.setattr(m, "PORTS", {n: 1 for n in m.PORTS})
    original = home.read_bytes()
    assert go("install", home, "--server", "127.0.0.1") == 1
    assert home.read_bytes() == original and not (home.parent / "agents").exists()


def test_old_opencode_is_refused(monkeypatch):
    monkeypatch.setattr(m.shutil, "which", lambda _: "opencode")
    for version, ok in (("1.18.16", False), ("2.6.6", True), ("", False)):
        monkeypatch.setattr(m.subprocess, "run", lambda *a, v=version, **k: type("R", (), {"stdout": v})())
        if ok:
            m.check_version()
        else:
            with pytest.raises(m.Stop):
                m.check_version()
    m.check_version(anyway=True)


def test_config_in_other_encoding(home):
    home.write_bytes("{} // привет".encode("cp1251"))
    assert go("remove", home) == 1
