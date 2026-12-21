"""Одно поле Jira: описание, вид в форме создания и как хранится значение. Только GET.

Нужно, когда создание задачи спотыкается о своё поле проекта: черновик не берёт его
из образца, Jira отвечает «is required», хотя значение передано. По выводу видно тип
поля (строка custom в schema) и формат значения в задачах, где оно заполнено.

Токен — из opencode/jira/jira.env (как у jira_fields.py). Запуск:
    py -3 opencode\\jira\\jira_field_check.py CPS09 customfield_11801
Вывод можно переслать: названия при желании заменить на XXX, ключи и скобки оставить.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from jira_comment_mcp import env_jira  # noqa: E402


def show(title, value):
    print(f"\n=== {title}")
    print(json.dumps(value, ensure_ascii=False, indent=2)[:3000])


def main(project, fid):
    jira = env_jira()
    num = fid.rsplit("_", 1)[-1]
    try:
        fields = jira.request("GET", "/rest/api/2/field")
        show("описание поля (/field)", next((f for f in fields if f.get("id") == fid), "поля нет"))
    except Exception as e:
        print("field:", e)
    try:
        types = jira.request("GET", f"/rest/api/2/issue/createmeta/{project}/issuetypes").get("values") or []
        for t in types[:5]:
            r = jira.request("GET", f"/rest/api/2/issue/createmeta/{project}/issuetypes/{t['id']}",
                             maxResults=200)
            m = next((x for x in r.get("values") or [] if x.get("fieldId") == fid), None)
            if m:
                m = {**m, "allowedValues": (m.get("allowedValues") or [])[:3]}
            show(f"форма создания, тип «{t.get('name')}»", m or "поля нет в форме")
    except Exception as e:
        print("createmeta:", e)
    try:
        res = jira.request("GET", "/rest/api/2/search", jql=f"project = {project} AND cf[{num}] is not EMPTY "
                           "ORDER BY created DESC", maxResults=3, fields=fid)
        issues = res.get("issues") or []
        show(f"задачи с заполненным полем (всего {res.get('total')})",
             [{"key": i["key"], fid: i["fields"].get(fid)} for i in issues] or "ни одной")
    except Exception as e:
        print("search:", e)


if __name__ == "__main__":
    args = sys.argv[1:] or [input("Проект (ключ): ").strip(), input("Поле (customfield_...): ").strip()]
    if len(args) != 2:
        sys.exit("Нужно: проект и поле, например CPS09 customfield_11801")
    main(args[0].strip().upper(), args[1].strip())
