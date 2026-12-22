"""Папка для коллег: полная (MCP из неё запускается) и без лишнего (токен, тесты, проверки)."""

import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_package  # noqa: E402


def test_package_runs_alone_and_has_nothing_extra(tmp_path):
    out = make_package.build(tmp_path)
    have = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert have == set(make_package.FILES.values())
    with zipfile.ZipFile(f"{out}.zip") as z:
        assert {n for n in z.namelist() if not n.endswith("/")} == {f"{out.name}/{x}" for x in have}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("JIRA_", "KB_", "PYTHONPATH"))}
    msg = "\n".join(json.dumps(x) for x in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})) + "\n"
    res = subprocess.run([sys.executable, str(out / "jira" / "jira_comment_mcp.py")], input=msg.encode(),
                         capture_output=True, timeout=30, cwd=tmp_path, env=env)
    answers = [json.loads(x) for x in res.stdout.decode("utf-8").splitlines() if x.strip()]
    names = {t["name"] for t in answers[-1]["result"]["tools"]}
    assert len(names) == 19 and "jira_issue_fields" in names, res.stderr
    # каждая запись в Jira — под вопросом OpenCode
    conf = (out / "opencode.example.jsonc").read_text(encoding="utf-8")
    writes = {n for n in names if n.endswith(("_send", "_create")) or n == "jira_issue_edit"}
    assert writes == set(re.findall(r'"jira_(jira_\w+)": "ask"', conf))


def test_own_token_is_not_deleted(tmp_path):
    out = make_package.build(tmp_path)
    mine = out / "jira" / "jira.env"
    mine.write_text("JIRA_TOKEN=x", encoding="utf-8")
    with pytest.raises(SystemExit):
        make_package.build(tmp_path)
    assert mine.exists()
