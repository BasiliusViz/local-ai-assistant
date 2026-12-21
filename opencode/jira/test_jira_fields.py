"""Тесты jira_fields на фейковой Jira: значения полей не попадают в вывод."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import jira_comment_mcp as m  # noqa: E402
import jira_fields as f  # noqa: E402


class FakeJira:
    def __init__(self, editmeta_error=False):
        self.calls = []
        self.editmeta_error = editmeta_error

    def request(self, method, path, body=None, **params):
        self.calls.append((method, path, params))
        if path.endswith("/editmeta"):
            if self.editmeta_error:
                raise m.JiraError("Jira ответила 403")
            return {"fields": {
                "summary": {"name": "Summary", "required": True, "schema": {"type": "string"}},
                "customfield_10105": {"name": "Story Points", "schema": {"type": "number"}},
                "customfield_10200": {"name": "Sprint", "schema": {"type": "array", "items": "string"}},
            }}
        return {
            "names": {"summary": "Summary", "customfield_10105": "Story Points",
                      "customfield_10200": "Sprint", "customfield_10300": "SpGcCoefficient",
                      "description": "Description"},
            "fields": {"summary": "СЕКРЕТНОЕ название", "customfield_10105": 5,
                       "customfield_10200": ["Спринт секретный 12"], "customfield_10300": None,
                       "description": ""},
        }


def test_names_without_values():
    jira = FakeJira()
    out = f.render(f.rows(jira, "PLAT-3"))
    assert "Story Points" in out and "SpGcCoefficient" in out and "array<string>" in out
    assert "СЕКРЕТНОЕ" not in out and "секретный" not in out and " 5 " not in out
    assert all(c[0] == "GET" for c in jira.calls)
    sp = next(l for l in out.splitlines() if l.startswith("customfield_10105"))
    assert sp.rstrip().endswith("да")
    gc = next(l for l in out.splitlines() if l.startswith("customfield_10300"))
    assert gc.rstrip().endswith("-")


def test_filled_only_and_no_edit_rights():
    out = f.render(f.rows(FakeJira(editmeta_error=True), "PLAT-3"), only_filled=True)
    assert "SpGcCoefficient" not in out and "Description" not in out
    assert "Полей: 3, заполнено: 3" in out


def test_bad_args(capsys):
    assert f.main([]) == 2 and f.main(["не ключ"]) == 2


def test_env_file(tmp_path, monkeypatch):
    """opencode/jira/jira.env: значения подхватываются, переменные окружения главнее."""
    p = tmp_path / "jira.env"
    p.write_text('﻿# коммент\nJIRA_URL="https://jira.test"\nJIRA_TOKEN=abc\nKB_URL=\n', encoding="utf-8")
    monkeypatch.setenv("JIRA_URL", "")  # пустое = не задано; monkeypatch вернёт как было
    monkeypatch.setenv("KB_URL", "")
    monkeypatch.setenv("JIRA_TOKEN", "из-окружения")
    m.load_env_file(p)
    import os
    assert os.environ["JIRA_URL"] == "https://jira.test" and os.environ["JIRA_TOKEN"] == "из-окружения"


def test_interactive_key(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(f, "env_jira", lambda: FakeJira())
    monkeypatch.setattr(f, "__file__", str(tmp_path / "jira_fields.py"))
    answers = iter(["plat-3", ""])
    assert f.main([], ask=lambda _: next(answers)) == 0
    assert (tmp_path / "jira_fields_PLAT-3.txt").read_text(encoding="utf-8").count("SpGcCoefficient") == 0
