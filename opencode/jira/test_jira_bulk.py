"""Тесты jira_bulk (подзадачи, комментарий во много задач) на фейковой Jira:
python -m pytest opencode/jira -q -p no:anyio"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import jira_comment_mcp as m  # noqa: E402
import jira_create as c  # noqa: E402
from test_jira_create import SPF, FakeJira, env  # noqa: E402,F401  (env — фикстура)

TARGETS = [{"key": f"DEVSEC-{n}", "fields": {"summary": f"Задача {n}", "status": {"name": "Открыта"}}}
           for n in (21, 22)] + [{"key": "PLAT-5", "fields": {"summary": "Чужая", "status": {"name": "Открыта"}}}]


class BulkJira(FakeJira):
    def __init__(self, total=3, fail_on=()):
        super().__init__()
        self.total = total
        self.fail_on = fail_on

    def request(self, method, path, body=None, **params):
        if method == "POST":
            self.calls.append((method, path, params, body))
            if any(k in path for k in self.fail_on):
                raise m.JiraError("Jira ответила 403: нет прав")
            if path.endswith("/comment"):
                return {"id": "900"}
            n = sum(1 for x in self.calls if x[0] == "POST")
            return {"key": f"DEVSEC-{100 + n}"}
        if path == "/rest/api/2/issue/DEVSEC-7":
            self.calls.append((method, path, params, body))
            return {"key": "DEVSEC-7", "fields": {"summary": "Большая задача", "priority": {"id": "2", "name": "High"},
                                                  "fixVersions": [{"id": "2", "name": "18.5"}]}}
        if path == "/rest/api/2/search" and ("sprint" in params["jql"] or "cf[10008] = " in params["jql"]
                                              or params["jql"].startswith("key in (DEVSEC-21")):
            self.calls.append((method, path, params, body))
            return {"total": self.total, "issues": TARGETS[: self.total]}
        return super().request(method, path, body, **params)


@pytest.fixture(autouse=True)
def write_projects(monkeypatch, env):  # после env: он чистит переменные
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "DEVSEC,PLAT")


@pytest.fixture
def bulk(env, write_projects):
    fake = BulkJira()
    return fake, m.Tools(lambda: fake), env[2]


PARTS = [{"summary": "Сбор требований", "description": "Опросить **команду**", "story_points": "2"},
         {"summary": "Реализация", "description": "", "story_points": ""}]


def test_split_draft_and_create(bulk):
    fake, tools, tmp = bulk
    out = tools.bulk.split_draft("DEVSEC-7", PARTS)
    assert "ЧЕРНОВИК ПОДЗАДАЧ" in out and "НИЧЕГО не создано" in out and "Большая задача" in out
    assert "1. Сбор требований (оценка 2)" in out and "2. Реализация" in out
    assert not [x for x in fake.calls if x[0] == "POST"]
    did = out.split()[2]
    res = tools.bulk.split_create(did, "devsec-7", "2")
    assert "создано 2 из 2" in res and "DEVSEC-101" in res and "DEVSEC-102" in res
    posts = [x[3]["fields"] for x in fake.calls if x[0] == "POST"]
    assert posts[0]["parent"] == {"key": "DEVSEC-7"} and posts[0]["issuetype"] == {"id": "12"}
    assert posts[0]["description"] == "Опросить *команду*" and posts[0][SPF] == 2 and SPF not in posts[1]
    assert posts[0]["priority"] == {"id": "2"} and posts[0]["fixVersions"] == [{"id": "2"}]
    assert posts[0]["assignee"] == {"name": "ivan"}
    log = [json.loads(l) for l in (tmp / "audit.log").read_text(encoding="utf-8").splitlines()]
    assert [r["key"] for r in log] == ["DEVSEC-101", "DEVSEC-102"]
    with pytest.raises(c.CreateError):  # одно «да» — одна попытка
        tools.bulk.split_create(did, "DEVSEC-7", "2")


def test_split_text_parts_and_checks(bulk, monkeypatch):
    _, tools, _ = bulk
    out = tools.bulk.split_draft("DEVSEC-7", "1. Первая | описание | 3\n2. Вторая")
    did = out.split()[2]
    with pytest.raises(c.CreateError, match="не совпадают"):
        tools.bulk.split_create(did, "DEVSEC-7", "3")
    with pytest.raises(c.CreateError, match="не больше"):
        tools.bulk.split_draft("DEVSEC-7", [{"summary": f"ч{n}"} for n in range(11)])
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "PLAT")
    with pytest.raises(c.CreateError, match="не разрешено"):
        tools.bulk.split_draft("DEVSEC-7", PARTS)


def test_bulk_comment_epic(bulk, monkeypatch):
    fake, tools, tmp = bulk
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "DEVSEC")
    out = tools.bulk.bulk_draft("Релиз **завтра**", epic="DEVSEC-2")
    assert "ЧЕРНОВИК КОММЕНТАРИЯ В 2 ЗАДАЧ" in out and "1. DEVSEC-21 — Задача 21" in out
    assert "пропущены (проект не в JIRA_WRITE_PROJECTS): PLAT-5" in out
    jql = [x for x in fake.calls if x[0] == "GET" and "cf[10008] = " in x[2].get("jql", "")][0][2]["jql"]
    assert "cf[10008] = DEVSEC-2 AND statusCategory != Done" in jql
    did = out.split()[5]
    with pytest.raises(c.CreateError):  # список ключей подменён
        tools.bulk.bulk_send(did, "Релиз **завтра**", "DEVSEC-21,DEVSEC-99")
    res = tools.bulk.bulk_send(did, "Релиз **завтра**", "DEVSEC-21, DEVSEC-22")
    assert "в 2 из 2 задач" in res
    posts = [x for x in fake.calls if x[0] == "POST"]
    assert [p[1] for p in posts] == ["/rest/api/2/issue/DEVSEC-21/comment", "/rest/api/2/issue/DEVSEC-22/comment"]
    assert posts[0][3] == {"body": "Релиз *завтра*"}
    assert len((tmp / "audit.log").read_text(encoding="utf-8").splitlines()) == 2


def test_bulk_comment_sprint_number_and_report(env):
    fake = BulkJira(fail_on=("DEVSEC-22",))
    tools = m.Tools(lambda: fake)
    tools.creator.sprints()
    out = tools.bulk.bulk_draft("Текст", sprint="1")
    assert "спринта «Спринт 12»" in out
    jql = [x for x in fake.calls if "sprint" in x[2].get("jql", "")][0][2]["jql"]
    assert jql.startswith("sprint = 77 AND statusCategory != Done")
    did = out.split()[5]
    res = tools.bulk.bulk_send(did, "Текст", "DEVSEC-21,DEVSEC-22,PLAT-5")
    assert "в 2 из 3 задач" in res and "НЕ отправлено" in res and "DEVSEC-22: Jira ответила 403" in res
    with pytest.raises(c.CreateError, match="номера 77"):  # цифра — только номер из списка
        tools.bulk.bulk_draft("Текст", sprint="77")


def test_write_projects_required(bulk, monkeypatch):
    _, tools, _ = bulk
    monkeypatch.delenv("JIRA_WRITE_PROJECTS")
    with pytest.raises(c.CreateError, match="задайте JIRA_WRITE_PROJECTS"):
        tools.bulk.bulk_draft("Текст", keys="DEVSEC-21")
    with pytest.raises(c.CreateError, match="задайте JIRA_WRITE_PROJECTS"):
        tools.bulk.split_draft("DEVSEC-7", PARTS)


def test_split_parent_is_subtask(bulk):
    fake, tools, _ = bulk
    orig = BulkJira.request

    def sub(method, path, body=None, **params):
        if path == "/rest/api/2/issue/DEVSEC-7":
            return {"fields": {"summary": "x", "issuetype": {"name": "Sub-task", "subtask": True}}}
        return orig(fake, method, path, body, **params)

    fake.request = sub
    with pytest.raises(c.CreateError, match="сама подзадача"):
        tools.bulk.split_draft("DEVSEC-7", PARTS)


def test_bulk_comment_limits(env):
    fake = BulkJira(total=31)
    tools = m.Tools(lambda: fake)
    with pytest.raises(c.CreateError, match="больше 30"):
        tools.bulk.bulk_draft("Текст", epic="DEVSEC-2")
    with pytest.raises(c.CreateError, match="что-то одно"):
        tools.bulk.bulk_draft("Текст", epic="DEVSEC-2", sprint="1")
    with pytest.raises(c.CreateError, match="не больше 30"):
        tools.bulk.bulk_draft("Текст", keys=",".join(f"DEVSEC-{n}" for n in range(31)))
    out = tools.bulk.bulk_draft("Текст", keys="devsec-21 DEVSEC-22")
    assert "названные задачи" in out and "DEVSEC-21" in out
    assert not [x for x in fake.calls if x[0] == "POST"]


def test_write_projects_any(bulk, monkeypatch):
    """«*» — любой проект, куда пускает токен: черновик и «да» остаются."""
    fake, tools, _ = bulk
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "*")
    out = tools.bulk.bulk_draft("Релиз", epic="DEVSEC-2")
    assert "ЧЕРНОВИК КОММЕНТАРИЯ В 3 ЗАДАЧ" in out and "пропущены" not in out
    tools.bulk.split_draft("DEVSEC-7", PARTS)
    assert c.project_ok("ЛЮБОЙ", {"*"}) and not c.project_ok("PLAT", {"DEVSEC"})


def test_split_copies_required_parent_fields(bulk):
    """Обязательное своё поле формы подзадачи (коэффициент) берётся у родителя."""
    from test_jira_create import FORM, meta
    fake, tools, _ = bulk
    coef = "customfield_12001"
    fake.form = FORM + [meta(coef, "SpToHCoefficient", True, [], {"type": "number"})]
    with pytest.raises(c.CreateError, match="SpToHCoefficient"):  # у родителя пусто — отказ, как раньше
        tools.bulk.split_draft("DEVSEC-7", PARTS)
    orig = fake.request

    def with_coef(method, path, body=None, **params):
        res = orig(method, path, body, **params)
        if method == "GET" and path == "/rest/api/2/issue/DEVSEC-7":
            res["fields"][coef] = 2.0
        return res
    fake.request = with_coef
    out = tools.bulk.split_draft("DEVSEC-7", PARTS)
    assert "SpToHCoefficient: 2 (как у задачи)" in out
    tools.bulk.split_create(out.split()[2], "DEVSEC-7", "2")
    assert all(x[3]["fields"][coef] == 2.0 for x in fake.calls if x[0] == "POST")


def test_split_copies_parent_custom_fields_and_sp(bulk):
    """Необязательный коэффициент и оценка родителя — в подзадачи; своя оценка части важнее."""
    from test_jira_create import FORM, meta
    fake, tools, _ = bulk
    coef = "customfield_12001"
    fake.form = FORM + [meta(coef, "SpToHCoefficient", False, [], {"type": "number"})]
    orig = fake.request

    def with_parent(method, path, body=None, **params):
        res = orig(method, path, body, **params)
        if method == "GET" and path == "/rest/api/2/issue/DEVSEC-7":
            res["fields"].update({coef: 1.5, SPF: 3.0})
        return res
    fake.request = with_parent
    out = tools.bulk.split_draft("DEVSEC-7", PARTS)
    assert "SpToHCoefficient: 1.5 (как у задачи)" in out and "2. Реализация (оценка 3, как у задачи)" in out
    tools.bulk.split_create(out.split()[2], "DEVSEC-7", "2")
    p = [x[3]["fields"] for x in fake.calls if x[0] == "POST"]
    assert p[0][coef] == 1.5 and p[0][SPF] == 2 and p[1][SPF] == 3
