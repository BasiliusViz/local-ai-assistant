"""Заглушка Confluence Server REST API для проверки коннектора без Confluence.

Отдаёт /rest/api/content и /rest/api/space в том же формате, что настоящий
Confluence Server/Data Center: storage-формат (XHTML), пагинация через
start/limit, макросы, таблицы, вложенные списки.

Страницы намеренно содержат то, на чём конвертеры обычно ломаются:
таблицы, code-макросы, info-панели, ссылки на другие страницы, вложения.

Запуск:
    python server/export/confluence/mock_server.py        # http://localhost:8090
"""

import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

PORT = 8090
TOKEN = "test-token"
# Имитация закрытого администратором списка спейсов (частая настройка)
SPACES_FORBIDDEN = False
# Имитация закрытого поиска /rest/api/search (встречается реже)
SEARCH_FORBIDDEN = False
# Имитация старой версии Confluence без totalSize в ответе поиска
NO_TOTAL_SIZE = False

SPACES = [
    {"key": "DEV", "name": "Разработка", "type": "global"},
    {"key": "OPS", "name": "Эксплуатация", "type": "global"},
    # Личное пространство: в режиме «все пространства» его брать не надо
    {"key": "~ivanov", "name": "Иван Иванов", "type": "personal"},
]

# storage-формат Confluence: XHTML со своими тегами ac: и ri:
PAGES = [
    {
        "id": "1001",
        "space": "DEV",
        "title": "Регламент код-ревью",
        "updated": "2026-07-01T10:00:00.000+03:00",
        "body": """<h2>Требования к merge request</h2>
<p>Каждый merge request требует <strong>двух аппрувов</strong>, один из них
&mdash; от владельца компонента.</p>
<ac:structured-macro ac:name="info">
  <ac:rich-text-body><p>Красный пайплайн не повод для аппрува.</p></ac:rich-text-body>
</ac:structured-macro>
<h2>Именование веток</h2>
<table>
  <tbody>
    <tr><th>Тип</th><th>Формат</th></tr>
    <tr><td>Фича</td><td>feature/JIRA-123-short</td></tr>
    <tr><td>Багфикс</td><td>fix/JIRA-456-short</td></tr>
  </tbody>
</table>
<ac:structured-macro ac:name="code">
  <ac:parameter ac:name="language">bash</ac:parameter>
  <ac:plain-text-body><![CDATA[git checkout -b feature/JIRA-123-short]]></ac:plain-text-body>
</ac:structured-macro>
<p>Подробнее см. <ac:link><ri:page ri:content-title="Регламент выкатки"/></ac:link>.</p>""",
    },
    {
        "id": "1002",
        "space": "OPS",
        "title": "Регламент выкатки",
        "updated": "2026-07-15T12:30:00.000+03:00",
        "body": """<h2>Процедура</h2>
<p>Выкатка идёт в три этапа:</p>
<ol>
  <li>canary &mdash; один под из десяти, наблюдение 15 минут
    <ul><li>метрики: error rate, p99 latency</li>
        <li>при росте ошибок выше 0.5% откат автоматический</li></ul>
  </li>
  <li>50% трафика, наблюдение 30 минут</li>
  <li>полная выкатка</li>
</ol>
<h2>Откат</h2>
<ac:structured-macro ac:name="code">
  <ac:plain-text-body><![CDATA[kubectl rollout undo deployment/payment-gateway]]></ac:plain-text-body>
</ac:structured-macro>
<p>Если проблема в миграции базы &mdash; сначала откатывается схема, потом деплой.</p>
<ac:image><ri:attachment ri:filename="rollback-scheme.png"/></ac:image>""",
    },
    {
        "id": "1003",
        "space": "OPS",
        "title": "Дежурство",
        "updated": "2026-08-01T09:00:00.000+03:00",
        # Вложена в «Регламент выкатки»: проверяем выгрузку поддерева
        "parent": "1002",
        "body": """<p>Дежурная смена DevOps: канал <code>#devops-duty</code>.</p>
<p>Время реакции на инцидент P1 &mdash; 15 минут в рабочее время,
30 минут ночью.</p>""",
    },
    {
        "id": "1004",
        "space": "OPS",
        "title": "Эскалация инцидентов",
        "updated": "2026-08-02T11:00:00.000+03:00",
        # Второй уровень вложенности: под «Дежурством»
        "parent": "1003",
        "body": """<h2>Порядок эскалации</h2>
<ol>
  <li>дежурный DevOps &mdash; 15 минут</li>
  <li>владелец сервиса &mdash; ещё 15 минут</li>
  <li>руководитель направления</li>
</ol>""",
    },
]


PAGES += [
    {
        "id": "1005",
        "space": "OPS",
        "title": "Архив",
        "updated": "2025-01-10T10:00:00.000+03:00",
        # Раздел, который обычно исключают: CONFLUENCE_EXCLUDE=1005
        "body": "<p>Устаревшие регламенты.</p>",
    },
    {
        "id": "1006",
        "space": "OPS",
        "title": "Старый регламент выкатки",
        "updated": "2024-05-01T10:00:00.000+03:00",
        "parent": "1005",
        "body": "<p>Выкатка по пятницам вечером.</p>",
    },
    {
        "id": "2001",
        "space": "~ivanov",
        "title": "Мои заметки",
        "updated": "2026-08-10T10:00:00.000+03:00",
        "body": "<p>Личное.</p>",
    },
]


def ancestors_of(page: dict) -> list[dict]:
    """Цепочка родителей от корня, как expand=ancestors в Confluence."""
    chain, parent = [], page.get("parent")
    by_id = {p["id"]: p for p in PAGES}
    while parent:
        chain.insert(0, {"id": parent, "title": by_id[parent]["title"]})
        parent = by_id[parent].get("parent")
    return chain


def descendants_of(root_id: str) -> list[dict]:
    """Все потомки на любой глубине — как CQL ancestor в настоящем Confluence."""
    out, frontier = [], [root_id]
    while frontier:
        current = frontier.pop()
        for page in PAGES:
            if page.get("parent") == current:
                out.append(page)
                frontier.append(page["id"])
    return out


def page_json(page: dict, with_body: bool, with_ancestors: bool = True) -> dict:
    out = {
        "id": page["id"],
        "type": "page",
        "title": page["title"],
        "space": {"key": page["space"]},
        "version": {"number": 3, "when": page["updated"]},
        "_links": {"webui": f"/spaces/{page['space']}/pages/{page['id']}"},
    }
    if with_ancestors:
        out["ancestors"] = ancestors_of(page)
    if with_body:
        out["body"] = {"storage": {"value": page["body"], "representation": "storage"}}
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"  {self.command} {self.path}")

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        # Confluence Server принимает Personal Access Token как Bearer
        auth = self.headers.get("Authorization", "")
        if auth != f"Bearer {TOKEN}":
            self._send(401, {"message": "Unauthorized"})
            return

        url = urlparse(self.path)
        query = parse_qs(url.query)

        if url.path == "/rest/api/space":
            if SPACES_FORBIDDEN:
                self._send(403, {"message": "Forbidden"})
                return
            kind = query.get("type", [None])[0]
            start = int(query.get("start", ["0"])[0])
            limit = int(query.get("limit", ["25"])[0])
            items = [s for s in SPACES if not kind or s["type"] == kind]
            window = items[start : start + limit]
            self._send(200, {
                "results": [
                    {"key": s["key"], "name": s["name"], "type": s["type"]} for s in window
                ],
                "start": start,
                "limit": limit,
                "size": len(window),
            })
            return

        # общий поиск: нас интересует только cql=type=space. Формат ответа —
        # как у Confluence: у каждого результата объект space внутри
        if url.path == "/rest/api/search":
            if SEARCH_FORBIDDEN:
                self._send(403, {"message": "Forbidden"})
                return
            cql = query.get("cql", [""])[0]
            start = int(query.get("start", ["0"])[0])
            limit = int(query.get("limit", ["25"])[0])
            items = SPACES if re.fullmatch(r"\s*type\s*=\s*space\s*", cql) else []
            window = items[start : start + limit]
            self._send(200, {
                "results": [
                    {
                        "entityType": "space",
                        "title": s["name"],
                        "space": {"key": s["key"], "name": s["name"], "type": s["type"]},
                    }
                    for s in window
                ],
                "start": start,
                "limit": limit,
                "size": len(window),
            })
            return

        # одно пространство по ключу. Настоящий Confluence отвечает 404 и на
        # несуществующее, и на закрытое для токена — различить их нельзя
        m = re.match(r"^/rest/api/space/([^/]+)$", url.path)
        if m:
            for s in SPACES:
                if s["key"] == m.group(1):
                    self._send(200, {"key": s["key"], "name": s["name"], "type": s["type"]})
                    return
            self._send(404, {"message": "No space with key"})
            return

        # поиск по CQL: нас интересует только ancestor=<id>
        if url.path == "/rest/api/content/search":
            cql = query.get("cql", [""])[0]
            start = int(query.get("start", ["0"])[0])
            limit = int(query.get("limit", ["25"])[0])
            expand = query.get("expand", [""])[0]

            m = re.search(r"ancestor\s*=\s*(\d+)", cql)
            in_space = re.search(r'space\s*=\s*"([^"]+)"', cql)
            if m:
                items = descendants_of(m.group(1))
            elif in_space:
                items = [p for p in PAGES if p["space"] == in_space.group(1)]
            elif re.fullmatch(r"\s*type\s*=\s*page\s*", cql):
                items = list(PAGES)
            else:
                items = []
            window = items[start : start + limit]
            payload = {
                "results": [page_json(p, "body" in expand) for p in window],
                "start": start,
                "limit": limit,
                "size": len(window),
            }
            # Общее число — есть не во всех версиях Confluence
            if not NO_TOTAL_SIZE:
                payload["totalSize"] = len(items)
            self._send(200, payload)
            return

        # одна страница по id
        m = re.match(r"^/rest/api/content/(\d+)$", url.path)
        if m:
            for p in PAGES:
                if p["id"] == m.group(1):
                    self._send(200, page_json(p, with_body=True))
                    return
            self._send(404, {"message": "Not found"})
            return

        if url.path == "/rest/api/content":
            space = query.get("spaceKey", [None])[0]
            start = int(query.get("start", ["0"])[0])
            limit = int(query.get("limit", ["25"])[0])
            expand = query.get("expand", [""])[0]

            items = [p for p in PAGES if not space or p["space"] == space]
            window = items[start : start + limit]
            payload = {
                "results": [page_json(p, "body" in expand) for p in window],
                "start": start,
                "limit": limit,
                "size": len(window),
            }
            # Confluence отдаёт ссылку на следующую страницу, пока есть данные
            if start + limit < len(items):
                nxt = f"/rest/api/content?start={start + limit}&limit={limit}"
                if space:
                    nxt += f"&spaceKey={space}"
                payload["_links"] = {"next": nxt}
            self._send(200, payload)
            return

        self._send(404, {"message": "Unknown endpoint"})


if __name__ == "__main__":
    print(f"Заглушка Confluence на http://localhost:{PORT}")
    print(f"Токен: {TOKEN}")
    print(f"Спейсы: {', '.join(s['key'] for s in SPACES)}, страниц: {len(PAGES)}")
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
