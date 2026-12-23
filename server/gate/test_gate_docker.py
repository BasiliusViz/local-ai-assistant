"""Проверка gate на настоящем nginx: server/docker-compose.yml как есть, а вместо
MCP-серверов — заглушки с теми же именами в отдельной временной сети.

Нужен запущенный Docker и два образа, уже лежащие на машине (сами не скачиваем).
Нет чего-то из этого — тесты пропускаются. Старый стек не трогают.
"""

from __future__ import annotations

import http.client
import json
import os
import secrets
import socket
import subprocess
import time
import uuid
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
NGINX = os.environ.get("GATE_IMAGE", "nginx:1.27-alpine")
PYTHON = os.environ.get("GATE_TEST_PYTHON_IMAGE", "python:3.11-slim")

COMMON = secrets.token_hex(32)
DOJO = "Dojo_" + secrets.token_hex(20) + "-X"  # буквы разного регистра, - и _

# Заглушка MCP: возвращает, какие заголовки до неё дошли; на method=stream
# отвечает SSE с паузами
STUB = r"""
import json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
name, port = sys.argv[1], int(sys.argv[2])
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if msg.get("method") == "stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for i in range(3):
                data = f"data: {i}\n\n".encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data)); self.wfile.flush()
                time.sleep(0.7)
            self.wfile.write(b"0\r\n\r\n")
            return
        out = json.dumps({"name": name, "path": self.path, "headers": dict(self.headers)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Mcp-Session-Id", "s-1")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)
    def log_message(self, *a): pass
ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
"""


def run(*cmd: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, check=check, capture_output=True, text=True, encoding="utf-8", timeout=90, **kw
    )


def missing() -> str:
    try:
        for image in (NGINX, PYTHON):
            if run("docker", "image", "inspect", image, check=False).returncode:
                return f"нет Docker или образа {image}"
    except (OSError, subprocess.TimeoutExpired):
        return "нет Docker"
    return ""


REASON = missing()
pytestmark = pytest.mark.skipif(bool(REASON), reason=REASON or "-")


class Gate:
    def __init__(self) -> None:
        self.project = "gatetest-" + uuid.uuid4().hex[:8]
        self.network = self.project + "-old"
        self.stubs: list[str] = []
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.env = {
            **os.environ,
            "MCP_TOKEN": COMMON,
            "MCP_TOKEN_DOJO": DOJO,
            "GATE_IMAGE": NGINX,
            "GATE_BIND": "127.0.0.1",
            "GATE_PORT": str(self.port),
            "OLD_NETWORK": self.network,
        }

    def compose(self, *args: str, check: bool = True, **env: str):
        return run(
            "docker", "compose", "-p", self.project, *args,
            cwd=SERVER, env={**self.env, **env}, check=check,
        )

    def start(self) -> None:
        run("docker", "network", "create", self.network)
        # cb-graph намеренно нет: gate обязан подняться и без него
        for name, port in (("kb", 8010), ("code-graph", 8011), ("dojo", 8012)):
            stub = f"{self.project}-{name}"
            self.stubs.append(stub)
            run(
                "docker", "run", "-d", "--name", stub, "--network", self.network,
                "--network-alias", name, PYTHON, "python", "-c", STUB, name, str(port),
            )
        self.compose("up", "-d", "--pull", "never")
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                if (
                    self.request("GET", "/healthz")[0] == 200
                    and self.post("/kb/mcp", COMMON)[0] == 200
                    and self.post("/code-graph/mcp", COMMON)[0] == 200
                    and self.post("/dojo/mcp", DOJO)[0] == 200
                ):
                    return
            except OSError:
                pass
            time.sleep(0.3)
        raise RuntimeError("gate не поднялся:\n" + self.logs())

    def stop(self) -> None:
        self.compose("down", "-t", "1", check=False)
        if self.stubs:
            run("docker", "rm", "-f", *self.stubs, check=False)
        run("docker", "network", "rm", self.network, check=False)

    def logs(self) -> str:
        out = self.compose("logs", "--no-color", "gate", check=False)
        return out.stdout + out.stderr

    def request(self, method: str, path: str, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(method, path, body, headers or {})
            r = conn.getresponse()
            return r.status, dict(r.getheaders()), r.read().decode()
        finally:
            conn.close()

    def post(self, path: str, token: str | None, scheme: str = "Bearer", **headers: str):
        h = {"Content-Type": "application/json", **headers}
        if token is not None:
            h["Authorization"] = f"{scheme} {token}"
        return self.request("POST", path, json.dumps({"method": "x"}), h)


@pytest.fixture(scope="module")
def gate():
    g = Gate()
    try:
        g.start()
        yield g
    finally:
        g.stop()


@pytest.mark.parametrize("path", ["/kb/mcp", "/code-graph/mcp", "/cb-graph/mcp", "/dojo/mcp"])
@pytest.mark.parametrize("token", [None, "", "x" * 64])
def test_wrong_token_is_401(gate, path, token):
    status, headers, body = gate.post(path, token)
    assert status == 401
    assert headers["WWW-Authenticate"].startswith("Bearer")
    assert "error" in json.loads(body)


def test_token_must_match_exactly(gate):
    for bad in (COMMON[:-1], COMMON + "0", "x" + COMMON, COMMON.upper()):
        assert gate.post("/kb/mcp", bad)[0] == 401
    assert gate.post("/dojo/mcp", DOJO.lower())[0] == 401
    assert gate.post("/kb/mcp", COMMON, scheme="Basic")[0] == 401
    # Название схемы по стандарту — в любом регистре
    assert gate.post("/kb/mcp", COMMON, scheme="bearer")[0] == 200


def test_dojo_has_its_own_token(gate):
    assert gate.post("/dojo/mcp", COMMON)[0] == 401
    assert gate.post("/kb/mcp", DOJO)[0] == 401
    status, _, body = gate.post("/dojo/mcp", DOJO)
    assert (status, json.loads(body)["name"]) == (200, "dojo")


def test_routes_and_headers(gate):
    for name, port in (("kb", 8010), ("code-graph", 8011)):
        status, headers, body = gate.post(f"/{name}/mcp", COMMON, **{"Mcp-Protocol-Version": "2025-06-18"})
        got = json.loads(body)
        sent = {k.lower(): v for k, v in got["headers"].items()}
        assert (status, got["name"], got["path"]) == (200, name, "/mcp")
        assert sent["host"] == f"{name}:{port}"
        assert "authorization" not in sent  # токен дальше gate не идёт
        assert sent["mcp-protocol-version"] == "2025-06-18"
        assert headers["Mcp-Session-Id"] == "s-1"


def test_missing_container_does_not_break_others(gate):
    status, _, body = gate.post("/cb-graph/mcp", COMMON)
    assert status == 502
    assert "недоступен" in json.loads(body)["error"]
    assert gate.post("/kb/mcp", COMMON)[0] == 200


def test_other_paths_are_404(gate):
    for path in ("/", "/mcp", "/kb", "/kb/mcp/", "/kb/mcp/../../x", "/kb/other"):
        assert gate.post(path, COMMON)[0] == 404


def test_stream_is_not_buffered(gate):
    conn = http.client.HTTPConnection("127.0.0.1", gate.port, timeout=30)
    start = time.monotonic()
    conn.request(
        "POST", "/kb/mcp", json.dumps({"method": "stream"}),
        {"Authorization": f"Bearer {COMMON}", "Content-Type": "application/json"},
    )
    r = conn.getresponse()
    times = []
    while line := r.readline():
        if line.startswith(b"data:"):
            times.append(time.monotonic() - start)
    conn.close()
    assert len(times) == 3
    # Заглушка шлёт с паузой 0,7 с; накопленный поток пришёл бы весь разом
    assert times[2] - times[0] > 1.0


def test_token_not_in_logs(gate):
    gate.post("/kb/mcp", COMMON)
    gate.post(f"/kb/mcp?token={COMMON}", None)
    # контейнера нет — nginx пишет об этом в error_log вместе с адресом
    assert gate.post(f"/cb-graph/mcp?token={COMMON}", COMMON)[0] == 502
    big = {"Content-Length": str(5 * 1024 * 1024)}
    assert gate.request("POST", f"/kb/mcp?token={COMMON}", headers=big)[0] == 413
    gate.post("/dojo/mcp", DOJO)
    deadline = time.time() + 10
    while "/dojo/mcp" not in (logs := gate.logs()) and time.time() < deadline:
        time.sleep(0.3)
    assert "/kb/mcp 200" in logs and "/kb/mcp 401" in logs
    assert COMMON not in logs and DOJO not in logs


def test_compose_refuses_empty_token(gate):
    for name in ("MCP_TOKEN", "MCP_TOKEN_DOJO"):
        out = gate.compose("config", check=False, **{name: ""})
        assert out.returncode != 0
        assert name in out.stderr


@pytest.mark.parametrize(
    "common, dojo, message",
    [
        ("", DOJO, "MCP_TOKEN пуст"),
        (COMMON, "", "MCP_TOKEN_DOJO пуст"),
        (COMMON, COMMON, "одинаковы"),
        ("short", DOJO, "короче 32"),
        ("a" * 40 + '" 1; default 1; #', DOJO, "лишние знаки"),
        (COMMON + "\r", DOJO, "лишние знаки"),
    ],
)
def test_start_refuses_bad_tokens(common, dojo, message):
    """Вторая защита: сам контейнер, даже если compose обошли."""
    out = run(
        "docker", "run", "--rm", "-e", f"MCP_TOKEN={common}", "-e", f"MCP_TOKEN_DOJO={dojo}",
        "-v", f"{SERVER / 'gate'}:/gate:ro", "--tmpfs", "/run/gate",
        "--entrypoint", "/bin/sh", NGINX, "/gate/start.sh",
        check=False,
    )
    assert out.returncode == 1
    assert message in out.stderr
    for token in (common, dojo):
        assert not token or token not in out.stderr
