"""Тесты jira_edit (правка задачи и смена статуса) на фейковой Jira:
python -m pytest opencode/jira -q -p no:anyio"""

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import jira_comment_mcp as m  # noqa: E402
import jira_create as c  # noqa: E402
from test_jira_create import EF, SF, SPF, FakeJira, env  # noqa: E402,F401  (env — фикстура)

ISSUE = {
    "summary": "Ротация секретов", "description": "Старое описание",
    "status": {"id": "1", "name": "Открыта"},
    "assignee": {"name": "petr", "displayName": "Пётр"},
    "priority": {"id": "3", "name": "Medium"},
    "fixVersions": [{"id": "2", "name": "18.5"}],
    "labels": ["secrets"], "components": [{"id": "31", "name": "api"}],
    EF: "DEVSEC-1",
    SF: ["com.atlassian.greenhopper.service.sprint.Sprint@1a[id=77,rapidViewId=5,state=ACTIVE,name=Спринт 12]"],
    SPF: 3.0, "customfield_1": 1.5, "reporter": {"name": "anna"},
}
EDITMETA = {f: {"name": n, "required": r, "schema": s, "allowedValues": a} for f, n, r, s, a in [
    ("summary", "Summary", True, {"type": "string"}, []),
    ("description", "Description", False, {"type": "string"}, []),
    ("assignee", "Assignee", False, {"type": "user"}, []),
    ("priority", "Priority", False, {"type": "priority"}, [{"id": "2", "name": "High"}, {"id": "3", "name": "Medium"}]),
    ("fixVersions", "Fix Version/s", False, {"type": "array", "items": "version"}, []),
    ("labels", "Labels", False, {"type": "array", "items": "string"}, []),
    ("components", "Component/s", False, {"type": "array", "items": "component"},
     [{"id": "31", "name": "api"}, {"id": "32", "name": "ui"}]),
    (EF, "Epic Link", False, {"type": "any"}, []),
    (SF, "Sprint", False, {"type": "array", "items": "string"}, []),
    (SPF, "Story Points", False, {"type": "number"}, []),
    ("customfield_1", "SpToHCoefficient", False, {"type": "number"}, []),
]}
TRANSITIONS = [{"id": "11", "name": "В работу", "to": {"id": "3", "name": "В работе"}, "fields": {}},
               {"id": "31", "name": "Закрыть", "to": {"id": "6", "name": "Закрыта"},
                "fields": {"resolution": {"name": "Resolution", "required": True}}}]


class EditJira(FakeJira):
    def __init__(self):
        super().__init__()
        self.issue = copy.deepcopy(ISSUE)
        self.editmeta = copy.deepcopy(EDITMETA)
        self.fail_transition = False

    def request(self, method, path, body=None, **params):
        if path == "/rest/api/2/issue/DEVSEC-5":
            self.calls.append((method, path, params, body))
            if method == "PUT":
                self.issue.update(body["fields"])
                return {}
            return {"key": "DEVSEC-5", "fields": copy.deepcopy(self.issue)}
        if path == "/rest/api/2/issue/DEVSEC-5/editmeta":
            return {"fields": self.editmeta}
        if path == "/rest/api/2/issue/DEVSEC-5/transitions":
            self.calls.append((method, path, params, body))
            if method == "POST":
                if self.fail_transition:
                    raise m.JiraError("Jira ответила 400: переход недоступен")
                t = next(t for t in TRANSITIONS if t["id"] == body["transition"]["id"])
                self.issue["status"] = dict(t["to"])
                return {}
            return {"transitions": TRANSITIONS}
        if path == "/rest/api/2/user/search":
            return [{"name": "olga", "displayName": "Ольга"}]
        if path == "/rest/api/2/issue/DEVSEC-9":
            return {"key": "DEVSEC-9", "fields": {"summary": "Не эпик", "issuetype": {"name": "Task"}}}
        if path in ("/rest/api/2/issue/DEVSEC-2", "/rest/api/2/issue/DEVSEC-1"):
            return {"key": path[-8:], "fields": {"summary": "Эпик", "issuetype": {"name": "Epic"}}}
        return super().request(method, path, body, **params)

    def puts(self):
        return [x[3]["fields"] for x in self.calls if x[0] == "PUT"]

    def posts(self):
        return [x for x in self.calls if x[0] == "POST"]


@pytest.fixture
def ed(env, monkeypatch):
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "DEVSEC")
    fake = EditJira()
    return fake, m.Tools(lambda: fake), env[2]


def did(out):
    assert out.startswith("ЧЕРНОВИК ПРАВКИ"), out
    return out.split()[2]


def call(tools, name, **args):
    resp = m.handle({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, tools)
    return resp["result"]["content"][0]["text"], resp["result"].get("isError", False)


def test_tools_listed():
    names = {t["name"] for t in m.TOOL_DEFS}
    assert {"jira_issue_edit_draft", "jira_issue_edit"} <= names


def test_draft_shows_before_after_and_writes_only_changed(ed):
    fake, tools, tmp = ed
    out = tools.editor.draft("DEVSEC-5", assignee="olga", priority="High", story_points="5",
                             labels="+urgent", components="ui", extra="SpToHCoefficient=2")
    assert "«Пётр» -> «Ольга (olga)»" in out
    assert "«Medium» -> «High»" in out
    assert "«3» -> «5»" in out
    assert "«secrets» -> «secrets, urgent»" in out
    assert not fake.puts(), "черновик не пишет"
    res = tools.editor.edit(did(out), "devsec-5")
    assert "Изменено в DEVSEC-5" in res
    put = fake.puts()[0]
    assert put == {"assignee": {"name": "olga"}, "priority": {"id": "2"}, SPF: 5, "labels": ["secrets", "urgent"],
                   "components": [{"id": "32"}], "customfield_1": 2.0}
    rec = json.loads((tmp / "audit.log").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["kind"] == "edit" and rec["key"] == "DEVSEC-5"
    assert {"field": "Приоритет", "before": "Medium", "after": "High"} in rec["fields"]


def test_description_appended_by_default(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", description="Сделать **ротацию**")
    assert "дописать в конец" in out and "Сделать *ротацию*" in out
    tools.editor.edit(did(out), "DEVSEC-5")
    assert fake.puts()[0]["description"] == "Старое описание\n\nСделать *ротацию*"


def test_description_replace_shows_old_in_full(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", description="Новое", description_mode="replace")
    assert "заменить целиком" in out and "Старое описание целиком" in out and "Старое описание\n-----" in out
    tools.editor.edit(did(out), "DEVSEC-5")
    assert fake.puts()[0]["description"] == "Новое"


def test_sprint_epic_version_by_name_and_number(ed):
    fake, tools, _ = ed
    tools.creator.sprints("DEVSEC")  # список: 1 — Спринт 12, 2 — Спринт 13
    out = tools.editor.draft("DEVSEC-5", sprint="2", epic="DEVSEC-2", version="18.6")
    assert "Спринт 12» -> «Спринт 13" in out
    assert "«DEVSEC-1» -> «DEVSEC-2 — Эпик»" in out
    assert "«18.5» -> «18.6»" in out
    tools.editor.edit(did(out), "DEVSEC-5")
    assert fake.puts()[0] == {SF: 78, EF: "DEVSEC-2", "fixVersions": [{"id": "3"}]}


def test_clear_fields_with_no(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", assignee="нет", epic="нет", sprint="нет", labels="нет")
    tools.editor.edit(did(out), "DEVSEC-5")
    assert fake.puts()[0] == {"assignee": None, EF: None, SF: None, "labels": []}


def test_not_editable_field_refused_with_note(ed):
    fake, tools, _ = ed
    del fake.editmeta["priority"]
    out = tools.editor.draft("DEVSEC-5", priority="High", summary="Новое название")
    assert "нельзя менять (нет в форме правки Jira): Приоритет" in out
    tools.editor.edit(did(out), "DEVSEC-5")
    assert fake.puts()[0] == {"summary": "Новое название"}


def test_unknown_values_ask_instead_of_draft(ed):
    _, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", priority="Огонь", epic="DEVSEC-9", components="db", story_points="много")
    assert out.startswith("Черновик правки DEVSEC-5 НЕ готов")
    assert "Приоритет: «Огонь» нет. Есть: High, Medium" in out
    assert "DEVSEC-9 — не эпик" in out and "нет «db»" in out and "не число" in out
    assert not tools.editor.drafts


def test_same_value_is_nothing_to_change(ed):
    _, tools, _ = ed
    with pytest.raises(c.CreateError, match="менять нечего"):
        tools.editor.draft("DEVSEC-5", priority="Medium")
    with pytest.raises(c.CreateError, match="менять нечего"):
        tools.editor.draft("DEVSEC-5")


def test_changed_after_draft_refused(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", priority="High")
    fake.issue["priority"] = {"id": "1", "name": "Highest"}  # кто-то поменял в Jira
    with pytest.raises(c.CreateError, match="уже изменили после черновика"):
        tools.editor.edit(did(out), "DEVSEC-5")
    assert not fake.puts()
    with pytest.raises(c.CreateError, match="не найден"):  # повтор черновика не проходит
        tools.editor.edit(did(out), "DEVSEC-5")


def test_sprint_string_noise_is_not_a_change(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", sprint="нет")
    fake.issue[SF] = [fake.issue[SF][0].replace("@1a", "@9f")]  # Jira Server: другой хеш, тот же спринт
    assert "Изменено" in tools.editor.edit(did(out), "DEVSEC-5")


def test_draft_once_and_key_must_match(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", summary="Х")
    with pytest.raises(c.CreateError, match="не совпадает"):
        tools.editor.edit(did(out), "DEVSEC-6")
    tools.editor.edit(did(out), "DEVSEC-5")
    with pytest.raises(c.CreateError, match="не найден"):
        tools.editor.edit(did(out), "DEVSEC-5")
    assert len(fake.puts()) == 1


def test_write_projects_required(ed, monkeypatch):
    _, tools, _ = ed
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "PLAT")
    with pytest.raises(c.CreateError, match="писать не разрешено"):
        tools.editor.draft("DEVSEC-5", summary="Х")
    monkeypatch.delenv("JIRA_WRITE_PROJECTS")
    with pytest.raises(c.CreateError, match="задайте JIRA_WRITE_PROJECTS"):
        tools.editor.draft("DEVSEC-5", summary="Х")
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "*")
    assert tools.editor.draft("DEVSEC-5", summary="Х").startswith("ЧЕРНОВИК ПРАВКИ")


def test_status_transition(ed):
    fake, tools, tmp = ed
    out = tools.editor.draft("DEVSEC-5", status="в работе", summary="Новое")
    assert "Статус: «Открыта» -> «В работе»" in out
    res = tools.editor.edit(did(out), "DEVSEC-5")
    assert "Статус" in res
    assert fake.puts()[0] == {"summary": "Новое"}
    assert fake.posts()[-1][3] == {"transition": {"id": "11"}}
    rec = json.loads((tmp / "audit.log").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["status"] == "Открыта -> В работе"


def test_status_only_no_put(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", status="В работу")  # по имени перехода тоже
    tools.editor.edit(did(out), "DEVSEC-5")
    assert not fake.puts() and fake.issue["status"]["name"] == "В работе"


def test_status_unknown_or_needs_fields(ed):
    _, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", status="Готово")
    assert "перехода в «Готово»" in out and "Доступно: В работе, Закрыта" in out
    out = tools.editor.draft("DEVSEC-5", status="Закрыта")
    assert "требует полей (Resolution)" in out


def test_status_changed_after_draft(ed):
    fake, tools, _ = ed
    out = tools.editor.draft("DEVSEC-5", status="В работе")
    fake.issue["status"] = {"id": "6", "name": "Закрыта"}
    with pytest.raises(c.CreateError, match="Статус"):
        tools.editor.edit(did(out), "DEVSEC-5")
    assert not fake.posts()


def test_transition_failure_reported_after_fields(ed):
    fake, tools, _ = ed
    fake.fail_transition = True
    out = tools.editor.draft("DEVSEC-5", status="В работе", summary="Новое")
    res = tools.editor.edit(did(out), "DEVSEC-5")
    assert "Название" in res and "Статус НЕ сменён" in res


def test_via_mcp_handle(ed):
    fake, tools, _ = ed
    text, err = call(tools, "jira_issue_edit_draft", key="DEVSEC-5", priority="High")
    assert not err and text.startswith("ЧЕРНОВИК ПРАВКИ")
    text, err = call(tools, "jira_issue_edit", draft_id=did(text), key="DEVSEC-5")
    assert not err and "Изменено" in text
    text, err = call(tools, "jira_issue_edit", draft_id="nope", key="DEVSEC-5")
    assert err and "не найден" in text


def test_try_edit_console(ed, capsys):
    fake, tools, _ = ed
    answers = iter(["приоритет: High", "статус: В работе", "", "да"])
    m.try_edit("DEVSEC-5", answer=lambda _: next(answers), tools=tools)
    out = capsys.readouterr().out
    assert "«Medium» -> «High»" in out and "Изменено в DEVSEC-5" in out
    assert fake.puts()[0] == {"priority": {"id": "2"}}
