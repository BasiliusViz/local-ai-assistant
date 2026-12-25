"""Каждый файл из COPY разрешён белым списком .dockerignore, иначе сборка образа упадёт."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("context, dockerfile", [("", "server/mcp/Dockerfile"), ("server/graph", "server/graph/Dockerfile")])
def test_copy_sources_are_allowed(context, dockerfile):
    base = ROOT / context
    rules = (base / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "*" in rules
    allowed = [r[1:].rstrip("/") for r in rules if r.startswith("!")]
    copies = [line.split()[1:-1] for line in (ROOT / dockerfile).read_text(encoding="utf-8").splitlines()
              if line.startswith("COPY ")]
    sources = [s.rstrip("/") for group in copies for s in group]
    assert sources
    for source in sources:
        assert (base / source).exists(), f"нет {source}"
        assert any(source == a or source.startswith(a + "/") for a in allowed), f"{source} нет в .dockerignore"
        if not (ROOT / ".git").exists():      # проект отдан архивом, истории git нет
            continue
        tracked = subprocess.run(["git", "ls-files", source], cwd=base, capture_output=True, text=True).stdout
        assert tracked.strip(), f"{source} не в git: на сервере его не будет"
