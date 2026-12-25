"""Полная проверка проекта Jira для анкеты задач: один запуск — один отчёт. Только чтение (GET).

    py -3 opencode\\jira\\jira_audit.py CPS09

Собирает: какой код и конфиг OpenCode работают; все типы задач; все поля форм (обязательность,
тип, сколько вариантов, как их спрашивает анкета); что запомнил скрипт; как часто поля заполняют
на деле — у вас и у всех. Значений полей, названий задач, имён людей, токена и адреса в отчёте НЕТ.
Отчёт — на экране и в opencode/jira/jira_audit_<ПРОЕКТ>.txt (в .gitignore), его и передать тому, кто ведёт проект.
"""

import datetime
import os
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import jira_create as c  # noqa: E402
import jira_form  # noqa: E402
from jira_comment_mcp import env_jira  # noqa: E402
from jira_tasks import one_line  # noqa: E402

RECENT = 100
WRITE_TOOLS = ("comment_send", "bulk_comment_send", "issue_create", "split_create", "issue_edit")
KNOWN = {"string", "number", "date", "datetime", "user", "option", "option-with-child", "version", "component",
         "priority", "issuelinks", "timetracking"}


def how(fid, meta, special) -> str:
    """Как поле спрашивает анкета; «!» — тип, который скрипт может не уметь записывать."""
    s = meta["schema"]
    if fid in c.SKIP_REQUIRED:
        return "свой аргумент"
    if jira_form.not_asked(fid, meta):
        return "не спрашивает"
    text = jira_form.kind_text(fid, meta, special)
    item = s.get("items") if s.get("type") == "array" else s.get("type")
    if fid in special.values() or c.is_picker(meta) or item in KNOWN:
        return text
    return "! " + text


def config_part(home=None) -> list:
    """Конфиг OpenCode: только нужные признаки. Сам файл не печатаем — в нём бывают ключи."""
    out = []
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path(home or Path.home()) / ".config") / "opencode"
    files = [base / n for n in ("opencode.jsonc", "opencode.json") if (base / n).is_file()]
    if not files:
        return ["конфиг OpenCode в обычном месте не найден"]
    for f in files:
        text = re.sub(r"^\s*//.*$", "", f.read_text(encoding="utf-8-sig", errors="replace"), flags=re.M)
        m = re.search(r'"([^"]*jira_comment_mcp\.py)"', text)
        if m:
            path = Path(m.group(1).replace("\\\\", "\\"))
            same = path.is_file() and path.resolve() == Path(__file__).with_name("jira_comment_mcp.py").resolve()
            where = "ЭТА копия скрипта" if same else "ДРУГАЯ копия скрипта" if path.is_file() else "файла по этому пути НЕТ"
        else:
            where = "jira не подключена"
        direct = re.search(r'"codemode"\s*:\s*false', text)
        asks = [t for t in WRITE_TOOLS if re.search(rf'"jira_jira_{t}"\s*:\s*"ask"', text)]
        out.append(f"{f.name}: {where}; codemode=false: {'да' if direct else 'нет'}; "
                   f"разрешение ask: {len(asks)} из {len(WRITE_TOOLS)}"
                   + ("" if len(asks) == len(WRITE_TOOLS) else " — нет для: "
                      + ", ".join(t for t in WRITE_TOOLS if t not in asks)))
    return out


def safe_err(e) -> str:
    """Текст ошибки для отчёта: без адресов, имени сервера Jira и группы команды."""
    text = re.sub(r"https?://\S+", "<адрес>", str(e))
    host = urllib.parse.urlsplit(os.getenv("JIRA_URL", "")).hostname
    for secret in (host, os.getenv("JIRA_TEAM_GROUP", "").strip(), os.getenv("JIRA_TOKEN", "").strip()):
        if secret:
            text = re.sub(re.escape(secret), "<скрыто>", text, flags=re.I)
    return one_line(text, 120)


def learned_lines(project) -> list:
    """Запомненное по проекту: id полей; сам фильтр поля-ссылки не печатаем."""
    out = []
    for k, v in c.load_required().items():
        if re.split("[/:]", k)[0] == project:
            ids = [x.partition("\t")[0] for x in v]
            out.append(f"{k}: {', '.join(ids)}" + (" (фильтр есть)" if k.endswith(c.FILTER_SUFFIX) else ""))
    return out or ["ничего"]


def attempt(title, fn) -> str:
    try:
        return f"{title}: {fn()}"
    except Exception as e:
        return f"{title}: ОШИБКА {safe_err(e)}"


def filled(v) -> bool:
    return v not in (None, "", [], {})


def report(jira, project, home=None) -> str:
    out = [f"# Проверка {project}, {datetime.date.today()}", "", "## Скрипт и OpenCode"]
    code = max((p.stat().st_mtime for p in Path(__file__).parent.glob("jira_*.py")), default=0)
    out.append(f"код обновлён: {datetime.datetime.fromtimestamp(code):%Y-%m-%d %H:%M}; "
               f"Python {sys.version.split()[0]}")
    out += config_part(home)
    for k in ("JIRA_WRITE_PROJECTS", "JIRA_CREATE_PROJECT", "JIRA_CREATE_TYPE", "JIRA_CREATE_PRIORITY", "JIRA_BOARD",
              "JIRA_EPIC_FIELD", "JIRA_SPRINT_FIELD", "JIRA_SP_FIELD"):
        if os.getenv(k):
            out.append(f"{k}={os.getenv(k)}")
    out.append(f"JIRA_TEAM_GROUP: {'задана' if os.getenv('JIRA_TEAM_GROUP') else 'нет'}")

    out += ["", "## Что скрипт запомнил из отказов Jira"] + learned_lines(project)
    # дальше форма нужна как есть, без запомненного
    old = os.environ.get("JIRA_REQUIRED_FILE")
    os.environ["JIRA_REQUIRED_FILE"] = str(Path(__file__).with_name("нет-такого-файла.json"))
    try:
        out += jira_part(jira, project)
    finally:
        os.environ.pop("JIRA_REQUIRED_FILE") if old is None else os.environ.update(JIRA_REQUIRED_FILE=old)
    return "\n".join(out)


def jira_part(jira, project) -> list:
    cr = c.Creator(lambda: jira)
    out = ["", "## Jira"]
    out.append(attempt("версия", lambda: jira.request("GET", "/rest/api/2/serverInfo").get("version")))
    special = {}
    for k in ("epic", "sprint", "sp"):
        try:
            special[k] = cr.field_id(jira, k)
        except Exception:
            special[k] = ""
    out.append("поля: " + ", ".join(f"{k}={v or 'НЕ НАЙДЕНО'}" for k, v in special.items()))
    out.append(attempt("спринтов", lambda: len(cr.sprint_list(jira, project))))
    out.append(attempt("невыпущенных версий", lambda: len(cr.version_list(jira, project))))

    def epics():
        text = cr.team_epics()
        return len(cr.last["epic"]) or safe_err(text.split(":")[0])
    out.append(attempt("эпиков команды", epics))

    types = []
    for sub in (False, True):
        try:
            types += [dict(t, sub=sub) for t in cr.type_list(jira, project, subtask=sub)]
        except Exception as e:
            out.append(f"типы не прочитаны: {safe_err(e)}")
    forms = {}
    for t in types:
        try:
            forms[t["id"]] = cr.form(jira, project, t["id"])
        except Exception as e:
            out.append(f"форма «{t['name']}» не прочитана: {safe_err(e)}")
    out += ["", "## Типы задач"] + [
        f"T{n}. {one_line(t['name'], 40)}{' (подзадача)' if t['sub'] else ''} — полей: {len(forms.get(t['id']) or {})}"
        for n, t in enumerate(types, 1)]

    fields = {}
    for f in forms.values():
        for fid, m in f.items():
            fields.setdefault(fid, m)
    out += ["", "## Поля форм", "О — обязательное, о — обязательное с умолчанием, + — есть, . — нет в форме.",
            f"поле | {' '.join(f'T{n}' for n in range(1, len(types) + 1))} | название | тип | вариантов | анкета"]
    for fid, m in sorted(fields.items(), key=lambda x: (x[0].startswith("customfield_"), x[0])):
        marks = []
        for t in types:
            x = (forms.get(t["id"]) or {}).get(fid)
            marks.append("." if x is None else ("о" if x["default"] else "О") if x["required"] else "+")
        s = m["schema"]
        typ = "/".join(str(v) for v in (s.get("type"), s.get("items")) if v)
        custom = str(s.get("custom") or "").rsplit(":", 1)[-1]
        out.append(f"{fid} | {' '.join(marks)} | {one_line(m['name'], 40)} | {typ}{' ' + custom if custom else ''} | "
                   f"{len(m['allowed']) or '-'} | {how(fid, m, special)}")

    out += ["", f"## Как заполняют на деле (последние {RECENT} задач)", "поле: заполнено у скольких задач этого типа"]
    for who, extra in (("ваши", "AND reporter = currentUser() "), ("все", "")):
        try:
            res = jira.request("GET", "/rest/api/2/search", maxResults=RECENT, fields=",".join(["issuetype", *fields]),
                               jql=f"project = {c.jql_str(project)} {extra}ORDER BY created DESC")
        except Exception as e:
            out.append(f"{who}: не прочитано ({safe_err(e)})")
            continue
        by: dict = {}
        for i in res.get("issues") or []:
            f = (i or {}).get("fields") or {}
            by.setdefault(str((f.get("issuetype") or {}).get("name") or "?"), []).append(f)
        out.append(f"{who}: " + (", ".join(f"{one_line(k, 30)} {len(v)}" for k, v in by.items()) or "задач нет"))
        for name, items in by.items():
            stat = [(fid, sum(filled(f.get(fid)) for f in items)) for fid in fields if fid not in c.SKIP_REQUIRED]
            got = [f"{fid} {n}" for fid, n in sorted(stat, key=lambda x: -x[1]) if n]
            out.append(f"  {one_line(name, 30)} ({len(items)}): " + (", ".join(got) or "ничего"))
    return out


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    key = (sys.argv[1] if len(sys.argv) > 1 else input("Проект (ключ): ")).strip().upper()
    if not c.PROJECT_RE.match(key):
        sys.exit("Нужен ключ проекта, например CPS09")
    try:
        client = env_jira()
        client.request("GET", "/rest/api/2/myself")
    except Exception as err:
        sys.exit(f"Jira не открылась: {safe_err(err)}")
    text = report(client, key)
    target = Path(__file__).with_name(f"jira_audit_{key}.txt")
    target.write_text(text + "\n", encoding="utf-8-sig")
    print(text)
    print(f"\nОтчёт сохранён: {target}")
