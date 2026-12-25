"""Проверка summarize.py на выдуманных репозиториях и заглушке модели: python -m pytest server/graph -q"""

import json
import os
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import summarize as S


class FakeModel:
    model = "fake"

    def __init__(self):
        self.prompts = []
        self.fails = 0

    def chat(self, prompt, as_json):
        self.prompts.append(prompt)
        if as_json:
            return json.dumps({"summary": f"папка {len(self.prompts)}", "tags": ["Тег"]})
        return "## Назначение\nчто-то"


def make_repo(root: Path) -> Path:
    r = root / "svc"
    (r / "src" / "deep").mkdir(parents=True)
    (r / "big").mkdir()
    (r / "Dockerfile").write_text("FROM python:3.12\nCMD python -m svc\n")
    (r / "src" / "a.py").write_text("def a():\n    return 1\n")
    (r / "src" / "deep" / "b.py").write_text("x = 1\n")
    big = ['"""Модуль большой."""'] + [f"def f{i}(x):\n    # делает {i}\n    return x" for i in range(400)]
    (r / "big" / "huge.py").write_text("\n".join(big))
    g = r / "graphify-out"
    g.mkdir()
    nodes = [{"id": f"n{i}", "label": f"f{i}()", "source_file": "svc/big/huge.py",
              "source_location": f"L{2 + i * 3}"} for i in range(3)]
    (g / "graph.json").write_text(json.dumps({"nodes": nodes, "links": []}))
    return r


class TestSummarize(unittest.TestCase):
    def test_plan_units_merges_small(self):
        p = S.plan_units({"": 0.1, "a": 0.5, "a/b": 0.5, "c": 3.0}, 1)
        self.assertEqual(p, {"": None, "a": "", "c": ""})
        self.assertEqual(S.unit_of("a/b", p), "a")
        self.assertEqual(S.plan_units({"x/y": 5}, 1), {"": None, "x/y": ""})   # пустая x — в корень
        # порог 0: каждая папка с файлами — свой пересказ, пустая a — нет
        self.assertEqual(S.plan_units({"": 0.1, "a/b": 0.01, "a/c": 0.2}, 0),
                         {"": None, "a/b": "", "a/c": ""})

    def test_skeleton_takes_lines_and_docs(self):
        lines = ["# шапка", "import os", "def f(x):", '    """Делает f."""', "    return x"]
        sk = S.skeleton(lines, [3, 3, 99])
        self.assertIn("# шапка", sk)
        self.assertIn("L3: def f(x):", sk)
        self.assertIn('"""Делает f."""', sk)
        self.assertNotIn("import os", sk)

    def test_prepare_blocks(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_repo(Path(t))
            prep = S.prepare_repo(r, "svc", r / "graphify-out" / "graph.json", 4, 8000)
            self.assertIn("(скелет)", prep["blocks"]["big/huge.py"])
            self.assertIn("L5: def f1(x):", prep["blocks"]["big/huge.py"])
            self.assertIn("(целиком)", prep["blocks"]["src/a.py"])
            self.assertEqual(set(prep["parents"]), {""})          # всё мелкое — в корень
            self.assertEqual(prep["key"], ["Dockerfile"])

    def test_budget_lists_skipped_files(self):
        prep = {"files": {"": ["a", "b"]}, "blocks": {"a": "x" * 3500, "b": "y" * 35000}}
        body = S.folder_body(prep, "", {}, max_ktok=2)
        self.assertIn("x" * 100, body)
        self.assertIn("Не показаны (не влезли), 1", body)

    def test_run_is_incremental(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_repo(Path(t))
            prep = S.prepare_repo(r, "svc", None, 0.001, 8000)     # каждая папка — свой вызов
            state, m = {}, FakeModel()
            res = S.run_repo("svc", r, prep, state, m, "платёжный сервис", 24, lambda: None, log=lambda *_: 0)
            self.assertEqual(res["calls"], len(prep["parents"]) + 1)
            self.assertIn("платёжный сервис", m.prompts[0])
            # родитель видит пересказ подпапки
            src = next(p for p in m.prompts if "папку «src»" in p)
            self.assertIn("## Подпапка src/deep", src)
            self.assertEqual(state["svc"]["folders"]["src"]["tags"], ["тег"])

            m2 = FakeModel()
            res = S.run_repo("svc", r, prep, state, m2, "платёжный сервис", 24, lambda: None, log=lambda *_: 0)
            self.assertEqual((res["calls"], len(m2.prompts)), (0, 0))

            (r / "src" / "deep" / "b.py").write_text("x = 2\n")
            prep = S.prepare_repo(r, "svc", None, 0.001, 8000)
            m3 = FakeModel()
            S.run_repo("svc", r, prep, state, m3, "платёжный сервис", 24, lambda: None, log=lambda *_: 0)
            # изменилась src/deep -> её пересказ и предки (их вход — новый пересказ); big — нет
            self.assertTrue(any("папку «src/deep»" in p for p in m3.prompts))
            self.assertFalse(any("папку «big»" in p for p in m3.prompts))

            (Path(t) / "svc.md").write_text("старый формат")
            S.write_md(Path(t), "svc", state["svc"], prep)
            self.assertFalse((Path(t) / "svc.md").exists())
            md = (Path(t) / "svc" / "README.md").read_text(encoding="utf-8")
            self.assertIn("Сгенерировано моделью", md)
            self.assertIn("[src](src/README.md)", md)
            self.assertIn("`Dockerfile`", md)
            sub = (Path(t) / "svc" / "src" / "deep" / "README.md").read_text(encoding="utf-8")
            self.assertIn("# svc/src/deep", sub)
            # шапка для kb.doc_index: заголовок оттуда, дата — вне хеша текста
            self.assertTrue(sub.startswith("---\ntitle: svc/src/deep (описание кода)\ngenerated: "))
            self.assertNotRegex(sub.split("\n---\n", 1)[1], r"\d\d\.\d\d\.\d{4}")
            self.assertIn("Теги: тег", sub)
            self.assertIn("`b.py`", sub)

    def run_with(self, r, state, name, **kw):
        """Прогон моделью с таким именем; сколько раз её позвали."""
        m = FakeModel()
        m.model = name
        prep = S.prepare_repo(r, "svc", None, 0.001, 8000)
        S.run_repo("svc", r, prep, state, m, None, 24, lambda: None, log=lambda *_: 0, **kw)
        return len(m.prompts)

    def old_state(self, r, name):
        """Готовые описания с отметками прежнего вида: имя модели внутри хеша, поля model нет."""
        state, digest = {}, S.digest
        with unittest.mock.patch.object(S, "digest", lambda v, *p: digest(v, name, *p)):
            self.run_with(r, state, name)
        for f in state["svc"]["folders"].values():
            del f["model"]
        del state["svc"]["readme_model"]
        return state

    def test_new_model_keeps_ready(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_repo(Path(t))
            state = {}
            total = self.run_with(r, state, "старая")
            self.assertEqual(self.run_with(r, state, "новая"), 0)
            # явный ключ переписывает всё, а второй раз — уже ничего: прерванный прогон продолжится
            self.assertEqual(self.run_with(r, state, "новая", rewrite=True), total)
            self.assertEqual(self.run_with(r, state, "новая", rewrite=True), 0)

    def test_old_state_known_model(self):
        with tempfile.TemporaryDirectory() as t, unittest.mock.patch.dict(os.environ, {"GEN_MODEL": "прежняя"}):
            r = make_repo(Path(t))
            state = self.old_state(r, "прежняя")
            (r / "src" / "deep" / "b.py").write_text("x = 2\n")
            changed = self.run_with(r, state, "новая")          # только изменённое и его предки
            self.assertTrue(0 < changed < len(state["svc"]["folders"]) + 1)
            self.assertEqual(self.run_with(r, state, "новая"), 0)

    def unknown(self, r, state):
        prep = S.prepare_repo(r, "svc", None, 0.001, 8000)
        return S.old_model_unknown(state, [("svc", prep)], "новая", {}, 24)

    def test_old_state_unknown_model(self):
        with tempfile.TemporaryDirectory() as t, unittest.mock.patch.dict(os.environ, {"GEN_MODEL": ""}):
            r = make_repo(Path(t))
            state = self.old_state(r, "никому не известная")
            self.assertTrue(self.unknown(r, state))
            self.assertEqual(self.run_with(r, state, "новая", trust_old=True), 0)
            (r / "big" / "huge.py").write_text("y = 1\n")        # дальше изменения видны как обычно
            self.assertGreater(self.run_with(r, state, "новая", trust_old=True), 0)

    def test_trusted_parent_follows_new_folder(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_repo(Path(t))
            state = self.old_state(r, "никому не известная")
            (r / "new").mkdir()
            (r / "new" / "n.py").write_text("n = 1\n")
            self.assertEqual(self.run_with(r, state, "новая", trust_old=True), 3)    # new, корень и README
            self.assertEqual(self.run_with(r, state, "новая", trust_old=True), 0)

    def test_known_model_everything_changed(self):
        """В одном репозитории изменилось всё, но имя модели видно по другому: старому не верим."""
        with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as t2, \
                unittest.mock.patch.dict(os.environ, {"GEN_MODEL": "прежняя"}):
            r, same = make_repo(Path(t)), make_repo(Path(t2))
            state = self.old_state(r, "прежняя")
            for f in r.rglob("*"):
                if f.is_file() and "graphify-out" not in f.parts:
                    f.write_text("z = 9\n")
            both = {"svc": state["svc"], "same": self.old_state(same, "прежняя")["svc"]}
            preps = [("svc", S.prepare_repo(r, "svc", None, 0.001, 8000))]
            self.assertTrue(S.old_model_unknown(both, preps, "новая", {}, 24))
            both = {"svc": both["same"]}
            preps = [("svc", S.prepare_repo(same, "svc", None, 0.001, 8000))]
            self.assertFalse(S.old_model_unknown(both, preps, "новая", {}, 24))
            self.assertGreater(self.run_with(r, state, "новая"), 3)

    def test_main_run_keeps_old_and_decides_once(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_repo(Path(t))
            args = [t, "--env", str(Path(t) / "none")]
            prep = S.prepare_repo(r, "svc", None, 0, 8000)
            state = {}
            m = FakeModel()
            S.run_repo("svc", r, prep, state, m, None, 24, lambda: None, log=lambda *_: 0)
            for f in state["svc"]["folders"].values():
                del f["model"]
                f["hash"] = "неизвестно"
            out = Path(t) / ".summaries"
            out.mkdir()
            (out / "state.json").write_text(json.dumps(state), encoding="utf-8")
            fake = FakeModel()
            fake.url = "x"
            with unittest.mock.patch.object(S, "Model", lambda timeout: fake), \
                    unittest.mock.patch.object(S, "find_graphs", lambda root: {}):
                self.assertEqual(S.main(["run", *args]), 0)
                self.assertEqual(fake.prompts, [])
                saved = json.loads((out / "state.json").read_text(encoding="utf-8"))
                self.assertTrue(saved[S.TRUST_KEY])
                self.assertEqual(S.main(["run", *args]), 0)
            self.assertEqual(fake.prompts, [])

    def test_model_errors(self):
        class Broken(FakeModel):
            def __init__(self, ok):
                super().__init__()
                self.ok = ok

            def chat(self, prompt, as_json):
                if "папку «src/deep»" not in prompt and self.ok:
                    return super().chat(prompt, as_json)
                raise TimeoutError("долго")

        with tempfile.TemporaryDirectory() as t:
            r = make_repo(Path(t))
            prep = S.prepare_repo(r, "svc", None, 0.001, 8000)
            state, logs = {}, []
            S.run_repo("svc", r, prep, state, Broken(True), None, 24, lambda: None, log=logs.append)
            self.assertNotIn("readme", state["svc"])               # одна папка не готова — README ждёт
            self.assertTrue(any("README отложен" in x for x in logs))
            with self.assertRaises(S.ModelDown), unittest.mock.patch.object(S, "MAX_FAILS", 2):
                # модель лежит — стоп, а не 2422 таймаута
                S.run_repo("svc", r, prep, {}, Broken(False), None, 24, lambda: None, log=logs.append)

    def test_parse_folder_fallback(self):
        self.assertEqual(S.parse_folder("просто текст"), {"summary": "просто текст", "tags": []})

    def test_main_prepare(self):
        with tempfile.TemporaryDirectory() as t:
            make_repo(Path(t))
            self.assertEqual(S.main(["prepare", t, "--repo", "svc", "--env", str(Path(t) / "none")]), 0)
            files = list((Path(t) / ".summaries" / "_prep" / "svc").glob("*.txt"))
            self.assertTrue(files)


class VllmModel(unittest.TestCase):
    """Адрес и ключ берутся из VLLM_*, модель — первая из /v1/models."""

    def test_settings_and_request(self):
        sent = []

        def call(model, path, body=None):
            sent.append((model.url + path, body))
            return {"data": [{"id": "qwen4:35b"}]} if body is None else {"choices": [{"message": {"content": "да"}}]}

        env = {"VLLM_URL": "http://llm:8000/", "VLLM_API_KEY": "k", "VLLM_AUTH_HEADER": "x-api-key", "VLLM_AUTH_PREFIX": ""}
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(S.Model, "_call", call):
            m = S.Model(5)
            self.assertEqual(m.chat("вопрос", True), "да")
        self.assertEqual(m.headers["x-api-key"], "k")
        self.assertEqual([u for u, _ in sent], ["http://llm:8000/v1/models", "http://llm:8000/v1/chat/completions"])
        self.assertEqual(sent[1][1]["model"], "qwen4:35b")

    def test_no_address(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(SystemExit):
            S.Model(5)


if __name__ == "__main__":
    unittest.main()
