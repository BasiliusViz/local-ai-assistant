#!/usr/bin/env python3
"""Отвечают ли MCP-серверы и работает ли поиск. Модель не вызывается, нужен
только эмбеддер. Ничего не меняет. Порты — из корневого .env.

    python3 server/checks/check_mcp.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "eval"))
from mcp_client import McpClient, McpError  # noqa: E402

# имя, переменная порта, порт, инструменты для живого поиска
SERVERS = (
    ("kb", "KB_PORT", 8010, ("kb_search", "code_search")),
    ("code-graph", "CODE_GRAPH_PORT", 8011, ()),
    ("dojo", "DOJO_MCP_PORT", 8012, ()),
    ("cb-graph", "CB_GRAPH_PORT", 8013, ()),
)


def ports(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


def search(client: McpClient, tool: str) -> str:
    """Пустая строка — поиск сработал, иначе причина."""
    answer = json.loads(client.call(tool, {"query": "настройка доступа", "top_k": 1}))
    return str(answer.get("error") or "")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    env, bad = ports(ROOT / ".env"), 0
    for name, variable, port, searches in SERVERS:
        client = McpClient(f"http://127.0.0.1:{env.get(variable) or port}/mcp", timeout=30)
        try:
            client.connect()
            print(f"  [+] {name}: {', '.join(client.tools())}")
        except McpError as e:
            bad += 1
            print(f"  [-] {name}: {e}")
            continue
        for tool in searches:
            try:
                problem = search(client, tool)
            except (McpError, ValueError) as e:
                problem = str(e)
            bad += bool(problem)
            print(f"  [{'-' if problem else '+'}] живой поиск {tool}{': ' + problem if problem else ''}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
