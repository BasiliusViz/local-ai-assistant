"""Анкета и черновик на формах, как в живом CPS09 (отчёт jira_audit.py от 22.12.2026):
python -m pytest opencode/jira -q -p no:anyio"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import jira_create as c  # noqa: E402
from test_jira_create import EF, SF, SPF, draft_id, env, meta  # noqa: E402,F401  (env — фикстура)
from test_jira_form import asked, by_header, make, run  # noqa: E402
from test_jira_like import posts  # noqa: E402

PROJ = "customfield_11801"


def field(fid, name, typ, custom="", items="", req=False, default=False, allowed=()):
    schema = {"type": typ, **({"items": items} if items else {}), **({"custom": f"x:{custom}"} if custom else {})}
    return meta(fid, name, req, [{"id": str(n), "value": v} for n, v in enumerate(allowed, 1)], schema, default)


BASE = [
    field("summary", "Summary", "string", req=True), field("description", "Description", "string", req=True),
    field("issuetype", "Issue Type", "issuetype", req=True), field("project", "Project", "project", req=True),
    meta("priority", "Priority", True, [{"id": "3", "name": "Medium"}, {"id": "2", "name": "High"}],
         {"type": "priority"}, True),
    meta("fixVersions", "Fix Version/s", True, schema={"type": "array", "items": "version"}),
    field("assignee", "Assignee", "user"), field("attachment", "Attachment", "array", items="attachment"),
    field("issuelinks", "Linked Issues", "array", items="issuelinks"),
    field("worklog", "Log Work", "array", items="worklog"), field("duedate", "Due Date", "date"),
    dict(field("labels", "Labels", "array", items="string"), schema={"type": "array", "items": "string", "system": "labels"}),
    field("timetracking", "Time Tracking", "timetracking"),
    field("customfield_10403", "Reviewers", "array", "multiuserpicker", "user"),
    field("customfield_10413", "QA Engineer", "user", "userpicker"),
]
AGILE = [field(EF, "Epic Link", "any", "gh-epic-link"), field(SF, "Sprint", "array", "gh-sprint", "string")]
SP = [field(SPF, "Story Points", "number", "float"), field("customfield_12312", "SpToHCoefficient", "number", "float")]
DEV = BASE + AGILE + SP + [
    field(PROJ, "Проект", "issuelinks", "single-issue-picker-cf"),
    field("customfield_11112", "Стрим Заказчик", "option", "select", allowed=[f"Стрим {n}" for n in range(1, 15)]),
    field("customfield_11914", "Область проблемы", "any", "rlabs-customfield-default-object")]
BUG = BASE + AGILE + SP + [field("customfield_12305", "Дата обновления", "datetime", "datetime")]
EPIC = BASE + SP + [
    field("customfield_10102", "Epic Status", "option", "gh-epic-status", allowed=["To Do", "Done"]),
    field("customfield_10103", "Epic Name", "string", "gh-epic-label", req=True),
    field("customfield_12300", "Планирование эпика", "string", "scripted-field"),
    field("customfield_10538", "Total Project Budget (RUB)", "number", "scripted-field")]
RELEASE = [f for f in BASE if f["fieldId"] in ("summary", "description", "issuetype", "project", "fixVersions")] + [
    field("customfield_12321", "Завершение RTM (План)", "date", "datepicker", req=True),
    field("customfield_12323", "Завершение планирования (План)", "date", "datepicker", req=True),
    field("customfield_12333", "Тип релиза", "option", "select", req=True, default=True, allowed=["Мажор", "Патч"])]
TEXT = dict(summary="Проверка", description="Текст")


@pytest.fixture(autouse=True)
def req_file(monkeypatch, tmp_path):
    monkeypatch.setenv("JIRA_REQUIRED_FILE", str(tmp_path / "req.json"))


def sent(tools, fake, out, summary="Проверка"):
    assert out.startswith("ЧЕРНОВИК ЗАДАЧИ"), out
    run(tools, "jira_issue_create", draft_id=draft_id(out), project="DEVSEC", summary=summary)
    return posts(fake)[-1]


def must(out):
    return re.search(r"Обязательные: (.*)\.", out).group(1).split(", ")


def test_dev_task_with_old_refusals_asks_epic_not_project(env):
    """Живой случай: в файле отказов старые записи на весь проект — «Проект» и эпик."""
    c.save_required("DEVSEC", [EF, PROJ])
    c.save_required("DEVSEC" + c.TEXT_SUFFIX, [PROJ])
    fake, tools = make(DEV)
    first = run(tools, "jira_issue_fields")
    assert must(first) == ["Название", "Описание", "Fix Version/s", "Epic Link"]
    assert "Спрошу в любом случае: Название, Описание, Fix Version/s, Epic Link" in asked(first)[0]["question"]
    names = [o["label"] for o in asked(first)[0]["options"]]
    assert not {"Attachment", "Linked Issues", "Log Work", "Область проблемы"} & set(names)
    out = run(tools, "jira_issue_fields", fields=["Только обязательные"], **TEXT)
    qs = by_header(asked(out))
    assert list(qs) == ["Fix Version/s", "Epic Link"] and "Нет" in qs["Epic Link"]
    f = sent(tools, fake, run(tools, "jira_issue_draft", extra=f"Fix Version/s=18.5; {EF}=DEVSEC-2", **TEXT))
    assert set(f) == {"project", "issuetype", "summary", "description", "priority", "fixVersions", "assignee", EF}


def test_dev_task_every_kind_of_field(env):
    fake, tools = make(DEV)
    qs = by_header(asked(run(tools, "jira_issue_fields", **TEXT,
                             fields=["Стрим Заказчик", "Reviewers", "QA Engineer", "Time Tracking", "Due Date"])))
    assert len(qs["Стрим Заказчик"]) == 15 and qs["Reviewers"] == ["Я", "Нет"]  # все 14 вариантов видны
    f = sent(tools, fake, run(tools, "jira_issue_draft", **TEXT, extra=(
        "Fix Version/s=18.5; Стрим Заказчик=Стрим 14; Reviewers=Я, petrov; QA Engineer=petrov; "
        "Time Tracking=4ч 30м; Due Date=31.12.2026; SpToHCoefficient=1,5; Labels=a, b")))
    assert f["customfield_11112"] == {"id": "14"} and f["customfield_10413"] == {"name": "petrov"}
    assert f["customfield_10403"] == [{"name": "ivan"}, {"name": "petrov"}]
    assert f["timetracking"] == {"originalEstimate": "4h 30m"} and f["duedate"] == "2026-12-31"
    assert f["customfield_12312"] == 1.5 and f["labels"] == ["a", "b"] and PROJ not in f


@pytest.mark.parametrize("extra, say", [
    ("Due Date=завтра", "нужна дата ГГГГ-ММ-ДД"), ("Time Tracking=быстро", "нужна оценка вида 4h 30m"),
    ("Labels=две слова", "не бывает пробелов"), ("QA Engineer=nobody", "«QA Engineer»: «nobody» в Jira не найден")])
def test_bad_value_is_caught_before_jira(env, extra, say):
    fake, tools = make(DEV)
    run(tools, "jira_issue_fields", fields=["Только обязательные"], **TEXT)
    out = run(tools, "jira_issue_draft", extra="Fix Version/s=18.5; " + extra, **TEXT)
    assert out.startswith("ЧЕРНОВИК НЕ СОБРАН") and say in out, out


def test_bug_datetime(env):
    fake, tools = make(BUG)
    run(tools, "jira_issue_fields", fields=["Дата обновления"], **TEXT)
    f = sent(tools, fake, run(tools, "jira_issue_draft", **TEXT,
                              extra="Fix Version/s=18.5; Дата обновления=2026-12-22 14:30"))
    assert re.fullmatch(r"2026-12-22T14:30:00\.000[+-]\d{4}", f["customfield_12305"])


def test_epic_name_required_and_auto_fields_hidden(env):
    fake, tools = make(EPIC)
    out = run(tools, "jira_issue_fields")
    assert must(out) == ["Название", "Описание", "Fix Version/s", "Epic Name"]
    assert not re.search("Epic Status|Планирование эпика|Total Project", out)


def test_release_dates(env):
    fake, tools = make(RELEASE)
    assert must(run(tools, "jira_issue_fields"))[2:] == [
        "Fix Version/s", "Завершение RTM (План)", "Завершение планирования (План)"]
    run(tools, "jira_issue_fields", fields=["Только обязательные"], **TEXT)
    f = sent(tools, fake, run(tools, "jira_issue_draft", **TEXT, extra=(
        "Fix Version/s=18.5; Завершение RTM (План)=2027-01-15; Завершение планирования (План)=20.01.2027")))
    assert f["customfield_12321"] == "2027-01-15" and f["customfield_12323"] == "2027-01-20"


def test_copy_takes_estimate_but_not_auto_fields(env):
    form = DEV + [f for f in EPIC if f["fieldId"] in ("customfield_12300", "customfield_10102")]
    fake, tools = make(form, sample={
        "timetracking": {"originalEstimate": "2d", "remainingEstimate": "1d", "timeSpent": "1d"},
        "customfield_12312": 1.5, PROJ: {"id": 9, "key": "PROJ-161"}, "customfield_12300": "план",
        "customfield_10102": {"id": "2", "value": "Done"}, "worklog": {"worklogs": [{"id": "1"}]}})
    f = sent(tools, fake, run(tools, "jira_issue_like", like="DEVSEC-40", summaries=["Копия"]), "Копия")
    assert f["timetracking"] == {"originalEstimate": "2d"} and f[PROJ] == "PROJ-161"
    assert not {"customfield_12300", "customfield_10102", "worklog"} & set(f)


def test_draft_keeps_type_chosen_in_form(env):
    fake, tools = make(DEV)
    run(tools, "jira_issue_fields", type="Story", fields=["Только обязательные"], **TEXT)
    assert "Тип: Story" in run(tools, "jira_issue_draft", extra="Fix Version/s=18.5", **TEXT)


def test_epics_from_own_tasks_without_team_group(env, monkeypatch):
    monkeypatch.delenv("JIRA_TEAM_GROUP")
    fake, tools = make(DEV)
    old = fake.request
    mine = [{"key": "DEVSEC-10", "fields": {EF: "DEVSEC-1", "updated": "2026-12-20T10:00"}}]

    def request(method, path, body=None, **params):
        jql = str(params.get("jql"))
        if "is not EMPTY" in jql:
            assert "currentUser()" in jql and "membersOf" not in jql
            return {"issues": mine}
        if "issuetype = Epic" in jql:
            hit = [("DEVSEC-2", "Шлюз API"), ("DEVSEC-1", "Ротация секретов в Vault")]
            return {"issues": [{"key": k, "fields": {"summary": n}} for k, n in hit
                               if "summary ~" not in jql or n.split()[0] in jql]}
        return old(method, path, body, **params)

    fake.request = request
    qs = by_header(asked(run(tools, "jira_issue_fields", fields=["Epic Link"], **TEXT)))
    assert qs["Epic Link"] == ["DEVSEC-1", "DEVSEC-2", "Нет"]  # сначала из своих задач, потом проекта
    mine.clear()  # в своих задачах эпиков нет — остаются эпики проекта, а не голый «ключ эпика»
    qs = by_header(asked(run(tools, "jira_issue_fields", fields=["Epic Link"], **TEXT)))
    assert qs["Epic Link"] == ["DEVSEC-2", "DEVSEC-1", "Нет"]
    assert "2. DEVSEC-1 — Ротация" in run(tools, "jira_issue_draft", extra="Fix Version/s=18.5", **TEXT)
    for answer in ("Шлюз API", "Шлюз", "devsec-2", "DEVSEC-2 — Шлюз API", "1"):
        out = run(tools, "jira_issue_draft", extra=f"Fix Version/s=18.5; Epic Link={answer}", **TEXT)
        assert "Эпик: DEVSEC-2" in out, (answer, out)
    assert "открытых эпиков в проекте нет" in run(
        tools, "jira_issue_draft", extra="Fix Version/s=18.5; Epic Link=Чужое", **TEXT)


def test_all_fields_and_show_draft_between_windows(env):
    fake, tools = make(DEV)
    first = run(tools, "jira_issue_fields")
    options = [o["label"] for o in asked(first)[0]["options"]]
    assert options[:2] == ["Только обязательные", "Все поля"]
    out = run(tools, "jira_issue_fields", fields=["Все поля"], **TEXT)
    qs = asked(out)
    heads = [q["header"] for q in qs]
    assert set(options) - {"Только обязательные", "Все поля", "Тип"} <= {q["question"].split(":")[0].rstrip("?")
                                                                       for q in qs}
    windows = out.count('{"questions"')
    assert windows > 2 and heads.count("Черновик") == windows - 1 and heads[-1] != "Черновик"
    assert "Таких полей в форме нет" not in out and "сразу открой следующее окно" in out
    out = run(tools, "jira_issue_draft", extra="Fix Version/s=18.5; Черновик=Дальше; Epic Link=DEVSEC-2; "
              "Story Points=3; Due Date=Нет; Labels=a", **TEXT)
    lost = re.search(r"БЕЗ ОТВЕТА.*?\): ([^;\n]*)", out).group(1).split(", ")
    assert "Reviewers" in lost and not {"Due Date", "Labels", "Story Points", "Epic Link", "Sprint"} & set(lost)
    assert out.startswith("ЧЕРНОВИК ЗАДАЧИ") and "это НЕ «да»" in out and not posts(fake), out


def test_wide_form_drops_no_field_silently(env):
    extra = [field(f"customfield_2{n:04}", f"Поле {n}", "string") for n in range(60)]
    _, tools = make(DEV + extra)
    out = run(tools, "jira_issue_fields")
    shown = [o["label"] for o in asked(out)[0]["options"]]
    rest = re.search(r"можно вписать: (.*)\.", out).group(1).split(", ")
    assert len(shown) == 45 and {f"Поле {n}" for n in range(60)} <= set(shown) | set(rest)


def test_version_named_like_a_number(env):
    """Версия называется «1», а в списке она вторая: ответ «1» — это имя, а не номер строки."""
    fake, tools = make(DEV)
    old = fake.request
    fake.request = lambda method, path, body=None, **p: (
        [{"id": "7", "name": "18.5"}, {"id": "9", "name": "1"}] if path.endswith("/versions")
        else old(method, path, body, **p))
    assert by_header(asked(run(tools, "jira_issue_fields", fields=["Только обязательные"], **TEXT)))[
        "Fix Version/s"] == ["18.5", "1"]
    tools.creator.versions("DEVSEC")
    f = sent(tools, fake, run(tools, "jira_issue_draft", extra="Fix Version/s=1", **TEXT))
    assert f["fixVersions"] == [{"id": "9"}]
