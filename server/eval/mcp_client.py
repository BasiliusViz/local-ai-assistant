"""Маленький клиент MCP по HTTP (Streamable HTTP), только стандартная библиотека:
на сервере пакеты ставить может быть нельзя. Умеет ровно то, что нужно замеру:
initialize, tools/list, tools/call; ответ — обычный JSON или поток SSE.

Зовут search_eval.py, server/checks/check_mcp.py и pc/install_opencode.py.
"""

from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.request

PROTOCOL = "2025-06-18"


class McpError(Exception):
    """Понятная человеку причина: сеть, токен, ошибка сервера или инструмента."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Перенаправление унесло бы токен на другой адрес
    def redirect_request(self, *args, **kwargs):
        return None


# Прокси из окружения не берём: сервер свой, внутри сети
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class McpClient:
    """Подключение к одному MCP-серверу: connect(), tools(), call()."""

    def __init__(self, url: str, token: str = "", timeout: float = 120) -> None:
        if not url.startswith(("http://", "https://")):
            raise McpError(f"адрес должен начинаться с http:// или https://: {url}")
        self.url = url
        self.token = token
        self.timeout = timeout
        self.session = ""
        self.protocol = ""
        self._id = 0

    def connect(self) -> dict:
        info = self._request("initialize", {
            "protocolVersion": PROTOCOL,
            "capabilities": {},
            "clientInfo": {"name": "localai-eval", "version": "1"},
        })
        self.protocol = info.get("protocolVersion", PROTOCOL)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return info

    def tools(self) -> dict[str, dict]:
        """Имя инструмента -> его параметры (properties из inputSchema)."""
        out: dict[str, dict] = {}
        cursor = None
        while True:
            page = self._request("tools/list", {"cursor": cursor} if cursor else {})
            for tool in page.get("tools", []):
                out[tool["name"]] = tool.get("inputSchema", {}).get("properties", {})
            cursor = page.get("nextCursor")
            if not cursor:
                return out

    def call(self, name: str, arguments: dict) -> str:
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        text = "\n".join(
            part.get("text", "") for part in result.get("content", []) if part.get("type") == "text"
        )
        if result.get("isError"):
            raise McpError(f"инструмент вернул ошибку: {text[:300]}")
        return text

    def _request(self, method: str, params: dict) -> dict:
        self._id += 1
        answer = self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        if answer is None:
            raise McpError(f"пустой ответ на {method}")
        if "error" in answer:
            raise McpError(f"{method}: {answer['error'].get('message', answer['error'])}")
        return answer.get("result") or {}

    def _send(self, message: dict) -> dict | None:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        req = urllib.request.Request(self.url, json.dumps(message).encode(), headers, method="POST")
        try:
            with _opener.open(req, timeout=self.timeout) as r:
                self.session = r.headers.get("Mcp-Session-Id") or self.session
                if "id" not in message:
                    return None  # уведомление: тело ответа не нужно
                if "text/event-stream" in (r.headers.get("Content-Type") or ""):
                    return _from_stream(r, message["id"])
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise McpError("401: токен не подошёл или не задан") from None
            body = e.read(300).decode("utf-8", "replace")
            raise McpError(f"HTTP {e.code}: {body}") from None
        except (TimeoutError, socket.timeout):  # до Python 3.10 это разные ошибки
            raise McpError(f"нет ответа за {self.timeout:g} с") from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise McpError(f"нет связи с {self.url}: {getattr(e, 'reason', e)}") from None
        if not raw:
            return None
        try:
            answer = json.loads(raw)
        except ValueError:
            raise McpError("ответ — не JSON; это точно адрес MCP (…/mcp)?") from None
        if not isinstance(answer, dict):
            raise McpError("неожиданный ответ: ждали один объект JSON-RPC")
        return answer


def _from_stream(stream, want_id: int) -> dict | None:
    """Первое сообщение с нашим id; уведомления о ходе работы пропускаем."""
    data: list[str] = []
    for raw in stream:
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
        elif not line and data:
            try:
                message = json.loads("\n".join(data))
            except ValueError:
                message = None
            data = []
            if isinstance(message, dict) and message.get("id") == want_id and "method" not in message:
                return message
    return None
