"""Обращения к vLLM: эмбеддер и модель для отчёта. Вместо серверов — заглушка на этой машине."""

import importlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from kb import config, embedder, report


class Stub(BaseHTTPRequestHandler):
    seen: list = []
    answer = "Обновите пакет."

    def _send(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.seen.append((self.path, dict(self.headers), None))
        self._send({"data": [{"id": "qwen4:35b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append((self.path, dict(self.headers), body))
        if self.path.endswith("/embeddings"):
            self._send({"data": [{"embedding": [0.0] * 1024} for _ in body["input"]]})
        else:
            self._send({"choices": [{"message": {"content": self.answer}}]})

    def log_message(self, *a):
        pass


@pytest.fixture
def vllm(monkeypatch):
    Stub.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("KB_EMBED_API_KEY", "KB_EMBED_AUTH_HEADER", "KB_EMBED_AUTH_PREFIX",
                 "KB_LLM_URL", "KB_LLM_MODEL", "KB_LLM_API_KEY", "VLLM_MODEL"):
        monkeypatch.delenv(name, raising=False)

    def setup(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        importlib.reload(config)

    yield f"http://127.0.0.1:{server.server_port}", setup
    server.shutdown()
    server.server_close()
    monkeypatch.undo()
    importlib.reload(config)


@pytest.mark.parametrize("tail", ["", "/", "/v1", "/v1/"])
def test_embedder_from_compose_names(vllm, tail):
    url, setup = vllm
    setup(KB_EMBED_URL=url + tail, KB_EMBED_API_KEY="k", KB_EMBED_AUTH_HEADER="x-api-key", KB_EMBED_AUTH_PREFIX="")
    assert len(embedder.embed("проверка")) == 1024
    path, headers, body = Stub.seen[0]
    assert path == "/v1/embeddings" and body == {"model": "bge-m3", "input": ["проверка"]}
    assert {k.lower(): v for k, v in headers.items()}["x-api-key"] == "k"


def test_embedder_from_env_file_names(vllm):
    """Запуск руками, без контейнера: в .env только VLLM_*, ключ общий с моделью."""
    url, setup = vllm
    setup(VLLM_EMBED_URL=url, VLLM_API_KEY="k", KB_EMBED_URL="")
    embedder.embed("проверка")
    assert Stub.seen[0][1]["Authorization"] == "Bearer k"


def test_empty_embedder_key_means_no_key(vllm):
    """Пустой VLLM_EMBED_API_KEY — без ключа: ключ модели на эмбеддер не уходит."""
    url, setup = vllm
    setup(VLLM_EMBED_URL=url, VLLM_EMBED_API_KEY="", VLLM_API_KEY="k", KB_EMBED_URL="")
    embedder.embed("проверка")
    assert "Authorization" not in Stub.seen[0][1]


def test_no_embedder_address(vllm):
    _, setup = vllm
    setup(KB_EMBED_URL="", VLLM_EMBED_URL="")
    with pytest.raises(embedder.EmbedError, match="VLLM_EMBED_URL"):
        embedder.embed("проверка")


def test_report_asks_model_not_embedder(vllm):
    url, setup = vllm
    setup(KB_EMBED_URL="http://127.0.0.1:1/v1", KB_LLM_URL=url + "/v1", KB_LLM_API_KEY="k")
    hit = SimpleNamespace(finding_id="7", title="t", severity="High", cwe="", component="", location="",
                          description="", mitigation="")
    assert report.advise([hit], 1) == {"7": "Обновите пакет."}
    assert [s[0] for s in Stub.seen] == ["/v1/models", "/v1/chat/completions"]
    assert Stub.seen[1][2]["model"] == "qwen4:35b" and Stub.seen[1][1]["Authorization"] == "Bearer k"


def test_report_without_model_still_made(vllm):
    _, setup = vllm
    setup(KB_LLM_URL="", VLLM_URL="")
    assert report.advise([SimpleNamespace(finding_id="7")], 1) == {}
