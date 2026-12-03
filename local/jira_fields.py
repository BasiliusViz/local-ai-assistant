"""Какие поля есть у задачи Jira — БЕЗ значений. Перед анкетой «создай задачу».

Только чтение (GET), только стандартная библиотека, ваш токен. Печатает по
каждому полю: id, название, тип, обязательное ли при правке, заполнено ли.
Сами значения (тексты, эпики, спринты, люди) не печатаются — вывод можно
переслать, при желании заменив чувствительные названия на XXX.

Запуск (PowerShell):
    $env:JIRA_URL="https://jira.company.local"; $env:JIRA_TOKEN="<токен>"
    py -3 local\\jira_fields.py DEVSEC-123            все поля
    py -3 local\\jira_fields.py DEVSEC-123 --filled   только заполненные

Берите типичную задачу, где всё заполнено. Переменные — как у
jira_comment_mcp.py (JIRA_URL, JIRA_TOKEN, JIRA_CA).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from jira_comment_mcp import KEY_RE, JiraError, env_jira  # noqa: E402


def filled(value) -> bool:
    return value not in (None, "", [], {})


def rows(jira, key):
    issue = jira.request("GET", f"/rest/api/2/issue/{key}", expand="names")
    names = issue.get("names") or {}
    values = issue.get("fields") or {}
    try:  # тип и обязательность; без прав на правку — просто без них
        meta = (jira.request("GET", f"/rest/api/2/issue/{key}/editmeta") or {}).get("fields") or {}
    except JiraError:
        meta = {}
    out = []
    for fid in sorted(set(names) | set(values) | set(meta)):
        m = meta.get(fid) or {}
        schema = m.get("schema") or {}
        kind = schema.get("type", "")
        if kind == "array" and schema.get("items"):
            kind = f"array<{schema['items']}>"
        out.append({
            "id": fid,
            "name": str(names.get(fid) or m.get("name") or ""),
            "type": kind,
            "required": bool(m.get("required")),
            "editable": fid in meta,
            "filled": filled(values.get(fid)),
        })
    return out


def render(items, only_filled=False) -> str:
    items = [r for r in items if r["filled"] or not only_filled]
    # заполненные и свои поля (customfield) — наверх: это и нужно для анкеты
    items.sort(key=lambda r: (not r["filled"], not r["id"].startswith("customfield"), r["name"].lower()))
    head = f"{'id':<20} {'название':<32} {'тип':<16} {'обяз.':<6} {'правка':<7} заполнено"
    lines = [head, "-" * len(head)]
    for r in items:
        lines.append(
            f"{r['id']:<20} {r['name'][:32]:<32} {r['type'][:16]:<16} "
            f"{'да' if r['required'] else '':<6} {'да' if r['editable'] else 'нет':<7} "
            f"{'да' if r['filled'] else '-'}"
        )
    lines.append(f"\nПолей: {len(items)}, заполнено: {sum(r['filled'] for r in items)}. Значения не печатаются.")
    return "\n".join(lines)


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1 or not KEY_RE.match(args[0].upper()):
        print(__doc__)
        return 2
    try:
        print(render(rows(env_jira(), args[0].upper()), only_filled="--filled" in argv))
    except JiraError as e:
        print(f"Ошибка: {e}")
        return 1
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.exit(main(sys.argv[1:]))
