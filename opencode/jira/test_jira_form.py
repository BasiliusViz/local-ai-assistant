"""Тесты анкеты задачи кнопками (jira_issue_fields) на фейковой Jira:
python -m pytest opencode/jira -q -p no:anyio"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import jira_comment_mcp as m  # noqa: E402
import jira_create as c  # noqa: E402
from test_jira_create import EF, FORM, SF, SPF, draft_id, env, meta  # noqa: E402,F401  (env — фикстура)
from test_jira_like import LikeJira, posts  # noqa: E402

STREAM = meta("customfield_7", "Стрим", schema={"type": "option"},
              allowed=[{"id": "71", "value": "Ядро"}, {"id": "72", "value": "Сеть"}])
MODS = meta("customfield_8", "Модули", schema={"type": "array", "items": "option"},
            allowed=[{"id": "81", "value": "Вход, выход"}, {"id": "82", "value": "API"}])
NOTE = meta("customfield_9", "Заметка")
OPTIONAL_VERSION = [dict(f, required=False) if f["fieldId"] == "fixVersions" else f for f in FORM]
WIDE = OPTIONAL_VERSION + [STREAM, MODS, NOTE]


def make(form=WIDE, sample=None):
    fake = LikeJira(form=form, sample=sample)
    return fake, m.Tools(lambda: fake)


def run(tools, name, **args):
    res = m.handle({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, tools)["result"]
    return res["content"][0]["text"]


def asked(out):
    """Все вопросы из готовых аргументов question; заодно проверка схемы инструмента."""
    qs = [q for line in out.splitlines() if line.startswith('{"questions"') for q in json.loads(line)["questions"]]
    for q in qs:
        assert q["question"] and len(q["header"]) <= 30 and q["options"], q
        names = [o["label"] for o in q["options"]]
        assert len(set(names)) == len(names) and all(o["description"] for o in q["options"]), q
    return qs


def by_header(qs):
    return {q["header"]: [o["label"] for o in q["options"]] for q in qs}


def test_new_issue_fields_then_values_then_draft(env):
    fake, tools = make()
    out = run(tools, "jira_issue_fields")
    q, = asked(out)
    opts = [o["label"] for o in q["options"]]
    assert q["multiple"] and opts[0] == "Только обязательные"
    assert {"Epic Link", "Sprint", "Story Points", "Стрим", "Модули", "Заметка"} <= set(opts)
    assert "Priority" not in opts and "Обязательные: Название, Описание, Priority" in out

    out = run(tools, "jira_issue_fields", fields=["Epic Link", "Стрим", "Заметка", "Чужое"])
    qs = by_header(asked(out))
    assert list(qs) == ["Название", "Описание", "Priority", "Epic Link", "Черновик", "Стрим", "Заметка"]
    assert qs["Стрим"] == ["Ядро", "Сеть", "Нет"] and qs["Priority"] == ["Medium", "High"]
    assert qs["Epic Link"] == ["DEVSEC-2", "DEVSEC-1", "Нет"] and qs["Заметка"] == ["Нет"]
    assert "2 раза подряд" in out and "Таких полей в форме нет: Чужое" in out

    # образец из разговора не подмешивается, невыбранные поля не спрашиваются
    tools.creator.recent = "DEVSEC-40"
    out = run(tools, "jira_issue_draft", summary="Новая", description="Текст",
              extra="Priority=High; Epic Link=DEVSEC-2; Стрим=Сеть; Заметка=раз; два")
    assert out.startswith("ЧЕРНОВИК ЗАДАЧИ") and "Образец" not in out, out
    assert "Версия: нет" in out and "Спринт: нет" in out and "Story Points: нет" in out
    assert by_header(asked(out))["Черновик"] == ["Создать", "Показать черновик", "Изменить поля", "Отмена"]
    assert not posts(fake)
    run(tools, "jira_issue_create", draft_id=draft_id(out), project="DEVSEC", summary="Новая")
    f, = posts(fake)
    assert f["priority"] == {"id": "2"} and f[EF] == "DEVSEC-2" and f["customfield_7"] == {"id": "72"}
    assert f["customfield_9"] == "раз; два" and not {SF, SPF, "fixVersions"} & set(f)
    assert tools.creator.picked is None


def test_required_always_asked_and_known_text_not(env):
    form = FORM + [dict(STREAM, required=True)]
    _, tools = make(form)
    out = run(tools, "jira_issue_fields", fields=["Только обязательные"], summary="Есть", description="Есть")
    qs = by_header(asked(out))
    assert list(qs) == ["Priority", "Fix Version/s", "Стрим"]
    assert qs["Fix Version/s"] == ["18.5", "18.6"] and "Нет" not in qs["Стрим"]


def test_type_choice(env):
    fake, tools = make()
    assert by_header(asked(run(tools, "jira_issue_fields", type="Баг")))["Тип задачи"] == ["Task", "Story"]
    out = run(tools, "jira_issue_fields", fields=["Тип"], summary="а", description="б")
    assert by_header(asked(out))["Тип"] == ["Task", "Story"]
    out = run(tools, "jira_issue_draft", summary="а", description="б", extra="Тип=Story")
    assert "Тип: Story" in out


def test_copy_change_and_drop_fields(env):
    fake, tools = make(sample={"customfield_7": {"id": "71", "value": "Ядро"}, "customfield_9": "старое"})
    q, = asked(run(tools, "jira_issue_fields", like="DEVSEC-40"))
    now = {o["label"]: o["description"] for o in q["options"]}
    assert now["Sprint"] == "сейчас: Спринт 13" and now["Стрим"] == "сейчас: Ядро"
    assert now["Epic Link"] == "сейчас: DEVSEC-2" and now["Модули"] == "сейчас пусто"
    assert list(now)[-1] == "Модули"  # заполненные сверху

    out = run(tools, "jira_issue_fields", like="DEVSEC-40", fields="Стрим, Sprint, Заметка")
    assert list(by_header(asked(out))) == ["Стрим", "Sprint", "Заметка"]
    assert "Стрим (сейчас: Ядро)?" in out and "jira_issue_like с like=DEVSEC-40" in out

    out = run(tools, "jira_issue_like", like="DEVSEC-40", summaries=["Копия"],
              extra="Стрим=Сеть; Sprint=Нет; Заметка=Нет")
    assert "как в DEVSEC-40" in out and "Заметка: нет" in out
    run(tools, "jira_issue_create", draft_id=draft_id(out), project="DEVSEC", summary="Копия")
    f, = posts(fake)
    assert f["customfield_7"] == {"id": "72"} and f[EF] == "DEVSEC-2"
    assert SF not in f and "customfield_9" not in f


def test_twenty_same_issues_one_choice(env):
    fake, tools = make()
    out = run(tools, "jira_issue_like", like="DEVSEC-40", summaries=["Проверка узла {1-20}"])
    assert "Задач: 20" in out and "20. Проверка узла 20" in out
    assert by_header(asked(out))["Черновик"][0] == "Создать 20"
    assert sum("text ~" in str(x[2].get("jql")) for x in fake.calls) == 1  # похожие — одним поиском
    res = run(tools, "jira_issue_create", draft_id=draft_id(out), project="DEVSEC", count="20")
    assert "Создано задач: 20 из 20" in res
    got = posts(fake)
    assert [x["summary"] for x in got] == [f"Проверка узла {n}" for n in range(1, 21)]
    assert len({json.dumps(dict(x, summary=""), sort_keys=True) for x in got}) == 1


def test_expand_range():
    assert c.expand_range("узел {08-10} сеть") == ["узел 08 сеть", "узел 09 сеть", "узел 10 сеть"]
    assert c.expand_range("без диапазона {x}") == ["без диапазона {x}"]
    for bad in ("x {5-1}", "x {1-31}"):
        with pytest.raises(c.CreateError, match="диапазон"):
            c.expand_range(bad)


def test_values_with_separators():
    mods = c.norm_meta(MODS)
    assert c.extra_value(mods, "API, Вход, выход") == [{"id": "81"}, {"id": "82"}]
    no = c.norm_meta(dict(STREAM, allowedValues=[{"id": "1", "value": "Нет"}]))
    assert c.has_option(no, "нет")  # «Нет» — настоящий вариант, а не пропуск поля


def test_odd_and_same_names_go_by_id(env):
    _, tools = make(WIDE + [meta("customfield_20", "Стрим"), meta("customfield_21", "Кто, где")])
    q, = asked(run(tools, "jira_issue_fields"))
    now = {o["label"]: o["description"] for o in q["options"]}
    assert "Стрим" not in now and "Стрим (customfield_7)" in now and "Кто где (customfield_21)" in now


def test_write_projects_checked(env, monkeypatch):
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "PLAT")
    assert "не разрешено" in run(make()[1], "jira_issue_fields")


@pytest.mark.parametrize("value", ["", "*"])
def test_project_not_set_is_asked(env, monkeypatch, value):
    monkeypatch.setenv("JIRA_CREATE_PROJECT", value)
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "*")

    class Many(LikeJira):
        def request(self, method, path, body=None, **params):
            if path == "/rest/api/2/project":
                return [{"key": k, "name": f"Имя {k}"} for k in ["PLAT", "DEVSEC"] + [f"P{n}X" for n in range(15)]]
            if path == "/rest/api/2/search" and "reporter = currentUser() OR" in params["jql"]:
                return {"issues": [{"fields": {"project": {"key": "DEVSEC", "name": "Безопасность"}}}]}
            return super().request(method, path, body, **params)

    fake = Many(form=WIDE)
    tools = m.Tools(lambda: fake)
    out = run(tools, "jira_issue_fields", project=value)
    q, = asked(out)
    assert q["header"] == "Проект" and [o["label"] for o in q["options"]][:2] == ["DEVSEC", "PLAT"]
    assert "P14X" in out.split("Сначала проект")[0]  # лишние — текстом
    assert asked(run(tools, "jira_issue_fields", project="DEVSEC"))[0]["header"] == "Поля задачи"
    run(tools, "jira_issue_fields", project="DEVSEC", fields=["Только обязательные"], summary="а", description="б")
    assert "Проект: DEVSEC" in run(tools, "jira_issue_draft", project=value, summary="а", description="б")
    assert asked(run(tools, "jira_issue_fields", like="DEVSEC-40"))[0]["header"] == "Поля задачи"
    monkeypatch.setenv("JIRA_WRITE_PROJECTS", "PLAT")
    assert [o["label"] for o in asked(run(tools, "jira_issue_fields"))[0]["options"]] == ["PLAT"]


def test_issue_picker_named_project(env, monkeypatch, tmp_path):
    """Поле «Проект» — ссылка на задачу, в jira_required.json помечено текстовым: ключ проекта не годится."""
    monkeypatch.setenv("JIRA_REQUIRED_FILE", str(tmp_path / "req.json"))
    c.save_required("DEVSEC" + c.TEXT_SUFFIX, ["customfield_11801"])
    pick = meta("customfield_11801", "Проект", True, schema={
        "type": "issuelinks", "custom": "com.onresolve.jira.groovy.groovyrunner:single-issue-picker-cf"})

    class Picker(LikeJira):
        def request(self, method, path, body=None, **params):
            if path == "/rest/api/2/search" and params.get("fields") == "customfield_11801":
                return {"issues": [{"fields": {"customfield_11801": v}} for v in ("DEVSEC-2", None, {"key": "DEVSEC-1"})]}
            return super().request(method, path, body, **params)

    fake = Picker(form=OPTIONAL_VERSION + [pick])
    tools = m.Tools(lambda: fake)
    out = run(tools, "jira_issue_fields", fields=["Только обязательные"], summary="а", description="б")
    q = asked(out)[-1]
    assert [o["label"] for o in q["options"]] == ["DEVSEC-2", "DEVSEC-1"]
    assert q["options"][0]["description"] == "Шлюз API" and "НЕ проект DEVSEC" in q["question"]
    out = run(tools, "jira_issue_draft", summary="а", description="б", extra="Проект=Сеть")
    assert out.startswith("ЧЕРНОВИК НЕ СОБРАН") and "нужен ключ задачи" in out
    out = run(tools, "jira_issue_draft", summary="а", description="б", extra="Проект=DEVSEC")
    assert "Проект: DEVSEC-2 (как в" in out  # ключ проекта не карточка: обязательное поле — из прошлой задачи
    out = run(tools, "jira_issue_draft", summary="а", description="б", extra="Проект=devsec-2")
    run(tools, "jira_issue_create", draft_id=draft_id(out), project="DEVSEC", summary="а")
    assert posts(fake)[0]["customfield_11801"] == "DEVSEC-2"


def test_issue_picker_filter_from_refusal(env, monkeypatch, tmp_path):
    """Jira: «does not fit filter query» -> фильтр запомнен, варианты — из него, можно назвать словами."""
    monkeypatch.setenv("JIRA_REQUIRED_FILE", str(tmp_path / "req.json"))
    fid, jql = "customfield_11801", "project = proj and type = Project and status != Done"
    pick = meta(fid, "Проект", True, schema={"type": "any", "custom": "x:single-issue-picker-cf"})
    reg = [("PROJ-7", "Платформа CPS"), ("PROJ-8", "Сеть CPS")]

    class Reg(LikeJira):
        def request(self, method, path, body=None, **params):
            if method == "POST" and body["fields"][fid] == "DEVSEC-2":
                raise m.JiraError("400", {fid: f"Issue DEVSEC-2 does not fit filter query: {jql}"})
            q = params.get("jql", "")
            if path == "/rest/api/2/search" and params.get("fields") == fid:
                return {"issues": [{"fields": {fid: "DEVSEC-2"}}, {"fields": {fid: "PROJ-8"}}]}
            if path == "/rest/api/2/search" and f"({jql})" in q:
                hit = [r for r in reg if ("key in" not in q or r[0] in q)
                       and ("summary ~" not in q or q.split('"')[1].split()[0] in r[1])]
                return {"issues": [{"key": k, "fields": {"summary": s}} for k, s in hit]}
            return super().request(method, path, body, **params)

    fake = Reg(form=OPTIONAL_VERSION + [pick])
    tools = m.Tools(lambda: fake)
    args = dict(summary="а", description="б", epic="нет", story_points="нет", version="нет")
    out = run(tools, "jira_issue_draft", extra="Проект=DEVSEC-2", **args)
    out = run(tools, "jira_issue_create", draft_id=draft_id(out), project="DEVSEC", summary="а")
    assert "НЕ создана" in out and jql in out and "в браузере" not in out
    assert [o["label"] for o in asked(out)[0]["options"]] == ["PROJ-8", "PROJ-7"]  # бывшее в ходу — сверху
    assert c.load_filter("DEVSEC", fid) == jql

    out = run(tools, "jira_issue_fields", fields=["Только обязательные"], summary="а", description="б")
    assert [o["label"] for o in asked(out)[-1]["options"]] == ["PROJ-8", "PROJ-7"]
    out = run(tools, "jira_issue_draft", **args)  # поле забыли: прошлое значение, но только из фильтра
    assert "Проект: PROJ-8 (как в" in out
    out = run(tools, "jira_issue_draft", extra="Проект=CPS", **args)
    assert out.startswith("ЧЕРНОВИК НЕ СОБРАН") and "подходят: PROJ-7" in out and "PROJ-8" in out
    out = run(tools, "jira_issue_draft", extra="Проект=Платформа", **args)
    run(tools, "jira_issue_create", draft_id=draft_id(out), project="DEVSEC", summary="а")
    assert posts(fake)[-1][fid] == "PROJ-7"


def test_refused_filter():
    assert c.refused_filter("x does not fit filter query: 'project = A order by key'.") == "project = A"
    assert c.refused_filter("x does not fit filter query: project = A AND type = \"B C\"") == 'project = A AND type = "B C"'
    assert c.refused_filter("No issue with the key: CPS09") == ""


def test_learned_required_only_for_its_type(env, monkeypatch, tmp_path):
    monkeypatch.setenv("JIRA_REQUIRED_FILE", str(tmp_path / "req.json"))
    c.save_required("DEVSEC", ["customfield_9"])  # старая запись на весь проект — не действует
    c.save_required("DEVSEC/10", ["customfield_7"])
    _, tools = make()
    must = [run(tools, "jira_issue_fields", type=t).split("Обязательные:")[1].split("\n")[0] for t in ("Task", "Story")]
    assert "Стрим" in must[0] and "Стрим" not in must[1] and "Заметка" not in must[0]


def test_own_project_field_is_not_jira_project(env):
    """Необязательная карточка «Проект» не путается с проектом Jira."""
    fid = "customfield_11801"
    pick = meta(fid, "Проект", schema={"type": "issuelinks", "custom": "x:single-issue-picker-cf"})
    form = [dict(f, name="Проект") if f["fieldId"] == "project" else f for f in OPTIONAL_VERSION] + [pick]
    fake, tools = make(form)
    q, = asked(run(tools, "jira_issue_fields", project="DEVSEC"))
    opts = [o["label"] for o in q["options"]]
    assert f"Проект ({fid})" in opts and "Проект" not in opts
    known = dict(project="DEVSEC", summary="а", description="б")
    assert fid not in run(tools, "jira_issue_fields", fields=["Проект"], **known)
    assert f"Проект ({fid})" in str(asked(run(tools, "jira_issue_fields", fields=[f"Проект ({fid})"], **known)))
    out = run(tools, "jira_issue_draft", extra="Проект=devsec; Priority=High", **known)
    assert out.startswith("ЧЕРНОВИК ЗАДАЧИ"), out
    assert fid not in tools.creator.drafts[draft_id(out)]["fields"]
    out = run(tools, "jira_issue_draft", extra=f"Проект ({fid})=PROJ-7", **known)
    assert tools.creator.drafts[draft_id(out)]["fields"][fid] == "PROJ-7"
