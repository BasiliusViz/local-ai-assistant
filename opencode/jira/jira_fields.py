"""Какие поля есть у задачи Jira — БЕЗ значений. Перед анкетой «создай задачу».

Только чтение (GET), только стандартная библиотека, ваш токен. Печатает по
каждому полю: id, название, тип, обязательное ли при правке, заполнено ли.
Сами значения (тексты, эпики, спринты, люди) не печатаются — вывод можно
переслать, при желании заменив чувствительные названия на XXX.

Настройка один раз: скопировать opencode/jira/jira.env.example в opencode/jira/jira.env
(он в .gitignore) и вписать JIRA_URL и JIRA_TOKEN.

Запуск: двойной щелчок по файлу — спросит ключ задачи. Или:
    py -3 opencode\\jira\\jira_fields.py DEVSEC-123            все поля
    py -3 opencode\\jira\\jira_fields.py DEVSEC-123 --filled   только заполненные
Таблица сохраняется в opencode/jira/jira_fields_<КЛЮЧ>.txt (тоже в .gitignore).

Берите типичную задачу, где всё заполнено.
"""

import os
import sys
from pathlib import Path

# ===== ВПИСАТЬ СВОЁ (для разового запуска) ====================================
JIRA_URL = ""     # например "https://jira.company.local"
JIRA_TOKEN = ""   # личный токен. После запуска СОТРИТЕ его и не коммитьте файл
ISSUE_KEY = ""    # ключ типичной задачи, например "PLAT-123"; пусто — спросит
# ==============================================================================

sys.path.insert(0, str(Path(__file__).parent))
from jira_comment_mcp import KEY_RE, JiraError, env_jira  # noqa: E402

if JIRA_URL:
    os.environ["JIRA_URL"] = JIRA_URL
if JIRA_TOKEN:
    os.environ["JIRA_TOKEN"] = JIRA_TOKEN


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


def main(argv, ask=None):
    args = [a for a in argv if not a.startswith("--")]
    only_filled = "--filled" in argv
    if not args and ISSUE_KEY:
        args, only_filled = [ISSUE_KEY], True
    elif not args and ask:  # запуск двойным щелчком: спросить ключ
        args = [ask("Ключ задачи (например PLAT-123): ").strip()]
        only_filled = ask("Только заполненные поля? (да/нет) [да]: ").strip().lower() in ("", "да", "д", "y", "yes")
    if len(args) != 1 or not KEY_RE.match(args[0].upper()):
        print(__doc__)
        return 2
    try:
        out = render(rows(env_jira(), args[0].upper()), only_filled=only_filled)
    except JiraError as e:
        print(f"Ошибка: {e}")
        return 1
    print(out)
    report = Path(__file__).with_name(f"jira_fields_{args[0].upper()}.txt")
    report.write_text(out + "\n", encoding="utf-8")
    print(f"Сохранено: {report}")
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        for s in (sys.stdin, sys.stdout):
            s.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    code = main(sys.argv[1:], ask=input)
    if len(sys.argv) == 1:  # двойной щелчок: не закрывать окно сразу
        input("\nEnter — закрыть")
    sys.exit(code)
