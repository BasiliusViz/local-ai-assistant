"""Разведка формы создания задачи в Jira Server/DC — перед анкетой «создай задачу».

Только чтение (GET), только стандартная библиотека. Запускается у пользователя,
с его личным токеном. Показывает:
  - версию Jira;
  - типы задач проекта и поля формы создания (обязательные, варианты значений);
  - номера полей «Эпик» и «Спринт» (customfield_… у каждой установки свои);
  - сколько открытых эпиков и работает ли поиск эпика по словам;
  - доски проекта и их активные/будущие спринты.

Полный ответ сохраняется в jira_probe.json рядом с местом запуска — его и
присылать (токена в нём нет).

Запуск (PowerShell):
    $env:JIRA_URL="https://jira.company.local"
    $env:JIRA_TOKEN="<личный токен>"
    python opencode/jira/jira_probe.py PROJ [слово_из_названия_эпика]

Переменные:
    JIRA_URL, JIRA_TOKEN       адрес и Personal Access Token
    JIRA_USER, JIRA_PASSWORD   только для Jira без PAT (Basic auth)
    JIRA_EPIC_TYPE             имя типа «эпик» (по умолчанию Epic)
    JIRA_CA                    путь к корневому сертификату компании, если
                               Python не доверяет сертификату Jira
"""

import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

TIMEOUT = 30


class Jira:
    def __init__(self, url, token="", user="", password="", ca=""):
        self.base = url.rstrip("/")
        self.headers = {"Accept": "application/json"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        elif user:
            pair = base64.b64encode(f"{user}:{password}".encode()).decode()
            self.headers["Authorization"] = f"Basic {pair}"
        self.ctx = ssl.create_default_context(cafile=ca or None)

    def get(self, path, **params):
        q = {k: v for k, v in params.items() if v is not None}
        url = f"{self.base}{path}" + (f"?{urllib.parse.urlencode(q)}" if q else "")
        req = urllib.request.Request(url, headers=self.headers, method="GET")
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=self.ctx) as r:
            return json.loads(r.read().decode("utf-8"))


def try_get(j, path, **params) -> Any:
    """GET, который не роняет разведку: ошибка возвращается как {'_error': ...}."""
    try:
        return j.get(path, **params)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        return {"_error": f"HTTP {e.code}", "_body": body}
    except Exception as e:  # сеть, SSL, JSON
        return {"_error": f"{type(e).__name__}: {e}"}


def field_summary(fid, f):
    allowed = f.get("allowedValues") or []
    names = [a.get("name") or a.get("value") or a.get("key") for a in allowed]
    return {
        "id": fid,
        "name": f.get("name"),
        "required": bool(f.get("required")),
        "type": (f.get("schema") or {}).get("type"),
        "custom": (f.get("schema") or {}).get("custom"),
        "allowed_count": len(allowed),
        "allowed_sample": [n for n in names if n][:10],
    }


def create_fields(j, project):
    """Поля формы создания по типам. Jira 9+ — новый путь, 8.x — старый."""
    out = {}
    types = try_get(j, f"/rest/api/2/issue/createmeta/{project}/issuetypes")
    if "_error" not in types:
        for t in types.get("values", []):
            fields = try_get(
                j,
                f"/rest/api/2/issue/createmeta/{project}/issuetypes/{t['id']}",
                maxResults=200,
            )
            if "_error" in fields:
                out[t["name"]] = fields
                continue
            out[t["name"]] = [
                field_summary(f.get("fieldId"), f) for f in fields.get("values", [])
            ]
        return "new", out

    old = try_get(
        j,
        "/rest/api/2/issue/createmeta",
        projectKeys=project,
        expand="projects.issuetypes.fields",
    )
    if "_error" in old:
        return "error", {"new": types, "old": old}
    for p in old.get("projects", []):
        for t in p.get("issuetypes", []):
            out[t["name"]] = [
                field_summary(fid, f) for fid, f in (t.get("fields") or {}).items()
            ]
    return "old", out


def jql_quote(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    project = sys.argv[1].strip().upper()
    word = sys.argv[2].strip() if len(sys.argv) > 2 else ""

    url = os.getenv("JIRA_URL", "").strip()
    token = os.getenv("JIRA_TOKEN", "").strip()
    user = os.getenv("JIRA_USER", "").strip()
    if not url or not (token or user):
        print("Задайте JIRA_URL и JIRA_TOKEN (или JIRA_USER/JIRA_PASSWORD).")
        sys.exit(1)
    epic_type = os.getenv("JIRA_EPIC_TYPE", "").strip() or "Epic"

    j = Jira(url, token, user, os.getenv("JIRA_PASSWORD", ""), os.getenv("JIRA_CA", ""))
    report: dict = {"project": project}

    info = try_get(j, "/rest/api/2/serverInfo")
    report["server"] = {k: info.get(k) for k in ("version", "deploymentType", "_error")}
    print(f"Jira: {info.get('version') or info.get('_error')}")
    if "_error" in info and "401" in info["_error"]:
        print("  Токен не принят: проверьте JIRA_TOKEN.")
        sys.exit(2)

    # Поля эпика и спринта по их «плагинному» типу — имена бывают переведены
    all_fields = try_get(j, "/rest/api/2/field")
    special = {}
    if isinstance(all_fields, list):
        for f in all_fields:
            custom = (f.get("schema") or {}).get("custom") or ""
            for tag in ("gh-epic-link", "gh-epic-label", "gh-sprint"):
                if custom.endswith(tag):
                    special[tag] = {"id": f["id"], "name": f["name"]}
    report["special_fields"] = special
    print("Эпик:   ", special.get("gh-epic-link", "не найдено (Jira 10+? там Parent)"))
    print("Спринт: ", special.get("gh-sprint", "не найдено"))

    mode, fields = create_fields(j, project)
    report["create_meta"] = {"mode": mode, "types": fields}
    print(f"\nФорма создания ({mode} API):")
    for tname, flist in fields.items():
        if isinstance(flist, dict):
            print(f"  {tname}: {flist.get('_error')}")
            continue
        req = [f["name"] for f in flist if f["required"]]
        opt = [f["name"] for f in flist if not f["required"]]
        print(f"  {tname}")
        print(f"    обязательные: {', '.join(req) or '—'}")
        print(f"    прочие:       {', '.join(opt) or '—'}")

    base_jql = (
        f"project = {jql_quote(project)} AND issuetype = {jql_quote(epic_type)}"
        " AND statusCategory != Done"
    )
    cnt = try_get(j, "/rest/api/2/search", jql=base_jql, maxResults=0)
    report["epics_open"] = cnt.get("total", cnt.get("_error"))
    print(f"\nОткрытых эпиков: {report['epics_open']}")
    if word:
        found = try_get(
            j,
            "/rest/api/2/search",
            jql=f"{base_jql} AND summary ~ {jql_quote(word)} ORDER BY updated DESC",
            maxResults=10,
            fields="summary",
        )
        hits = [
            f"{i['key']}  {i['fields'].get('summary')}"
            for i in found.get("issues", [])
        ]
        report["epic_search"] = {"word": word, "hits": hits, "_error": found.get("_error")}
        print(f"Поиск эпика по «{word}»: {len(hits)} шт.")
        for h in hits:
            print(f"  {h}")

    boards = try_get(j, "/rest/agile/1.0/board", projectKeyOrId=project)
    report["boards"] = []
    print("\nДоски и спринты:")
    if "_error" in boards:
        print(f"  {boards['_error']} (Agile API недоступен?)")
        report["boards"] = boards
    for b in boards.get("values", [])[:10]:
        entry = {"id": b.get("id"), "name": b.get("name"), "type": b.get("type")}
        if b.get("type") == "scrum":
            sp = try_get(
                j, f"/rest/agile/1.0/board/{b['id']}/sprint", state="active,future"
            )
            entry["sprints"] = [
                {"id": s.get("id"), "name": s.get("name"), "state": s.get("state")}
                for s in sp.get("values", [])
            ] or sp.get("_error")
        report["boards"].append(entry)
        sprints = entry.get("sprints")
        n = len(sprints) if isinstance(sprints, list) else sprints or "—"
        print(f"  [{entry['id']}] {entry['name']} ({entry['type']}): спринтов {n}")

    with open("jira_probe.json", "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print("\nПолный отчёт: jira_probe.json (токена в нём нет)")


if __name__ == "__main__":
    main()
