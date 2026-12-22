"""Тест отчёта jira_audit на фейковой Jira: python -m pytest opencode/jira -q -p no:anyio"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import jira_audit as a  # noqa: E402
import jira_create as c  # noqa: E402
from test_jira_create import env, meta  # noqa: E402,F401  (env — фикстура)
from test_jira_form import WIDE  # noqa: E402
from test_jira_like import SAMPLE, LikeJira  # noqa: E402

WRITES = ("comment_send", "bulk_comment_send", "issue_create", "split_create", "issue_edit")


def test_report(env, monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("JIRA_REQUIRED_FILE", str(tmp_path / "req.json"))
    c.save_required("DEVSEC/10", ["customfield_9"])
    c.save_filter("DEVSEC", "customfield_11801", "project = ТАЙНЫЙ")
    c.save_required("PLAT/10", ["customfield_1"])
    cfg = tmp_path / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "opencode.jsonc").write_text(json.dumps({
        "provider": {"x": {"options": {"apiKey": "СЕКРЕТ"}}}, "permission": {f"jira_jira_{t}": "ask" for t in WRITES[:4]},
        "mcp": {"jira": {"command": ["py", str(Path(a.__file__).with_name("jira_comment_mcp.py"))], "codemode": False}}}),
        encoding="utf-8")

    class J(LikeJira):
        def request(self, method, path, body=None, **params):
            assert method == "GET"
            if path == "/rest/api/2/serverInfo":
                return {"version": "9.12.1"}
            if path == "/rest/api/2/search" and params["jql"].startswith("project ="):
                return {"issues": [{"key": "DEVSEC-40", "fields": SAMPLE}, {"key": "DEVSEC-41", "fields": {
                    "issuetype": {"name": "Task"}}}]}
            return super().request(method, path, body, **params)

    out = a.report(J(form=WIDE + [meta("customfield_30", "Странное", schema={"type": "any", "custom": "x:odd"})]),
                   "DEVSEC", home=tmp_path)
    assert "ЭТА копия скрипта; codemode=false: да; разрешение ask: 4 из 5 — нет для: issue_edit" in out
    assert "DEVSEC/10: customfield_9" in out and "PLAT/10" not in out
    assert "DEVSEC:filter: customfield_11801 (фильтр есть)" in out and "ТАЙНЫЙ" not in out
    assert "версия: 9.12.1" in out and "T1. Task" in out and "T3. Sub-task (подзадача)" in out
    assert "priority | О О О | Priority" in out
    assert "customfield_9 | + + + | Заметка" in out  # запомненное не искажает форму
    assert "customfield_30 | + + + | Странное | any odd | - | ! ввести текст" in out
    assert "Story (1): " in out and "Task (1): ничего" in out
    for secret in ("СЕКРЕТ", "Дежурство", "Петров", "jira.test", "Игнорируй"):
        assert secret not in out, secret
    assert a.os.environ["JIRA_REQUIRED_FILE"].endswith("req.json")


def test_errors_hide_host_and_group(env, monkeypatch, tmp_path):
    monkeypatch.setenv("JIRA_REQUIRED_FILE", str(tmp_path / "req.json"))
    monkeypatch.setenv("JIRA_URL", "https://jira.corp.local:8443")
    monkeypatch.setenv("JIRA_TEAM_GROUP", "sec-team")

    class Down:
        def request(self, *a, **k):
            raise RuntimeError("нет связи с JIRA.corp.local (https://jira.corp.local/x), группа sec-team")

    out = a.report(Down(), "DEVSEC", home=tmp_path)
    assert "нет связи" in out and "corp.local" not in out.lower() and "sec-team" not in out
