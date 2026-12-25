"""Модель пишет README репозиториев по коду — снизу вверх по папкам.

Зачем: по описаниям kb_search находит «что делает этот сервис». Запускают ночью server/export/repos/cron.sh (через server/update/update-code.sh) и человек:

    python summarize.py prepare [<каталог с клонами>] --repo svc   # выжимки без модели
    python summarize.py run     [<каталог с клонами>] --repo svc   # пробный прогон на одном
    python summarize.py run                                         # все репозитории

Каталог по умолчанию — CODE_DIR. Модель — VLLM_MODEL на VLLM_URL (пусто — первая из
/v1/models), ключ и заголовок — VLLM_API_KEY, VLLM_AUTH_HEADER, VLLM_AUTH_PREFIX.
Переменные берутся из окружения, недостающие — из .env рядом с репозиторием (--env).

Что видит модель:
  - файл до --small байт — целиком; больше — скелет: строки узлов графа с диска
    (сигнатуры) плюс докстринги/комментарии под ними и шапка файла; нет узлов —
    первые HEAD_CHARS символов;
  - пересказ на каждую папку с файлами; папка, где только подпапки, своего не
    получает; с --threshold N папка меньше N тыс. токенов сливается в родительскую
    (её файлы читаются в вызове родителя); корень — всегда отдельный вызов;
  - вызов на папку: её файлы + пересказы подпапок -> JSON {"summary", "tags"};
  - вызов на README: пересказы папок + точки входа, манифесты, конфиги целиком
    + подсказка из .summaries/hints.txt («репо: что это»).

Результат: CODE_DIR/.summaries/<репо>/README.md (обзор) и <репо>/<папка>/README.md
(пересказ папки, теги, файлы, ссылки на подпапки), state.json (хеш входа -> пересказ):
повторный прогон зовёт модель только там, где вход изменился. Смена модели сама по себе
готовое не трогает: переписать написанное другой моделью — run --rewrite (это часы). prepare кладёт
входы вызовов в .summaries/_prep/<репо>/ — посмотреть глазами, что увидит модель.

Только стандартная библиотека.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath

from graph_store import find_graphs
from summary_survey import (CHARS_PER_TOKEN, HEAD_CHARS, disk_files, nodes_from_graph_json,
                            parent_of, rel_path)

MAX_FAILS = 5               # столько отказов модели подряд — она лежит, прогон останавливается
PROMPT_VERSION = "1"        # правка промптов или выжимок -> увеличить, иначе возьмутся старые пересказы
OUT_DIR = ".summaries"
TRUST_KEY = "_trust_old"     # в state.json рядом с репозиториями: верить ли записям прежнего вида
SKEL_LINES = 200            # строк скелета на файл, не больше
DOC_LINES = 2               # строк докстринга/комментария под сигнатурой
HEAD_COMMENT_LINES = 8      # строк комментария в шапке файла
KEY_FILE_CHARS = 4000       # точка входа/манифест в вызове README — не больше стольких символов
KEY_TOTAL_CHARS = 24000     # и всех вместе
COMMENT = re.compile(r'^\s*(#|//|/\*|\*|"""|\'\'\'|--|;|<!--)')
KEY_FILES = re.compile(
    r"(^|/)(dockerfile[^/]*|docker-compose[^/]*\.ya?ml|jenkinsfile[^/]*|makefile|requirements[^/]*\.txt|"
    r"pyproject\.toml|setup\.py|go\.mod|pom\.xml|build\.gradle(\.kts)?|package\.json|cargo\.toml|"
    r"__main__\.py|main\.go|main\.py|app\.py|[^/]*application\.java|[^/]*\.env\.example|"
    r"application[^/]*\.(ya?ml|properties)|crontab|[^/]*\.service|readme(\.md|\.txt|\.rst)?)$", re.I)

FOLDER_PROMPT = """Ты читаешь код репозитория «{repo}», папку «{folder}».
Ниже — её файлы (маленькие целиком, большие скелетом: сигнатуры и комментарии) и пересказы её подпапок.
{hint}
Напиши по-русски, что делает эта папка: 3–5 фраз — назначение, главные части, с чем она взаимодействует
(сервисы, базы, очереди, файлы). Не выдумывай: только то, что видно из кода. Если назначение угадано
лишь по именам — так и пиши: «предположительно».
Теги: 2–6 коротких тегов строчными (тема, технология, роль).
Верни только JSON: {{"summary": "...", "tags": ["...", "..."]}}

{body}"""

README_PROMPT = """Ты пишешь README репозитория «{repo}» для разработчика, который видит его впервые.
Ниже — пересказы папок (их написала модель по коду), точки входа, манифесты и конфиги.
{hint}
Напиши README по-русски в Markdown, разделы:
## Назначение — 2–4 фразы: что это и зачем;
## Части — по строке на главную папку;
## Вход и выход — API, порты, очереди/топики, файлы, расписание — что видно из кода и конфигов;
## Зависимости — внешние сервисы, базы, библиотеки, другие репозитории;
## Как запускается — точки входа, сборка, деплой.
Не выдумывай: чего нет во входе — не пиши, раздел без сведений опусти. Угаданное по именам —
«предположительно». Только Markdown, без вступлений.

{body}"""


# --- выжимки (без модели) ---------------------------------------------------

def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _loc_line(loc) -> int | None:
    m = re.match(r"L(\d+)", str(loc or ""))
    return int(m.group(1)) if m else None


def skeleton(lines: list[str], locs: list[int]) -> str:
    """Шапка-комментарий файла + строки узлов с диска и докстринги/комментарии под ними."""
    out = []
    shown = set()                          # номера строк, уже попавших в скелет
    in_doc = False                         # шапка — многострочный докстринг
    for i, ln in enumerate(lines[:HEAD_COMMENT_LINES], 1):
        if not (in_doc or COMMENT.match(ln)):
            break
        out.append(ln.rstrip())
        shown.add(i)
        s = ln.strip()
        if s.startswith(('"""', "'''")) and not (len(s) > 3 and s.endswith(s[:3])):
            in_doc = not in_doc
        elif in_doc and s.endswith(('"""', "'''")):
            in_doc = False
    for n in sorted(set(locs))[:SKEL_LINES]:
        if not 1 <= n <= len(lines) or n in shown:
            continue
        out.append(f"L{n}: {lines[n - 1].strip()[:200]}")
        shown.add(n)
        doc = 0
        for k in range(n, min(n + 4, len(lines))):   # декораторы/скобки бывают до докстринга
            if doc >= DOC_LINES:
                break
            if COMMENT.match(lines[k]):
                out.append("      " + lines[k].strip()[:200])
                shown.add(k + 1)
                doc += 1
            elif doc:
                break
    return "\n".join(out)


def file_blocks(repo_dir: Path, repo: str, graph: Path | None, small: int) -> dict[str, str]:
    """{путь от корня: текст для модели} — целиком, скелет или начало файла."""
    locs: dict[str, list[int]] = {}
    if graph:
        for sf, _label, loc in nodes_from_graph_json(graph):
            n = _loc_line(loc)
            if sf and n:
                locs.setdefault(rel_path(str(sf), repo), []).append(n)
    out = {}
    for path, size in sorted(disk_files(repo_dir).items()):
        lines = _lines(repo_dir / path)
        if size <= small:
            text, kind = "\n".join(lines), "целиком"
        elif locs.get(path):
            text, kind = skeleton(lines, locs[path]), "скелет"
        else:
            text, kind = "\n".join(lines)[:HEAD_CHARS], "начало"
        out[path] = f"### {path} ({kind})\n{text}"
    return out


def ktok(text: str) -> float:
    return len(text) / CHARS_PER_TOKEN / 1000


def plan_units(weights: dict[str, float], threshold: float) -> dict[str, str | None]:
    """{папка-пересказ: родительская папка-пересказ} — мелкие папки слиты в предков.

    То же правило, что в summary_survey.folder_units; "" — корень, всегда пересказ.
    Куда ушла слитая папка — unit_of.
    """
    total = dict(weights)
    for folder in list(weights):
        while folder:
            folder = parent_of(folder)
            total.setdefault(folder, 0)
    units = set()
    for folder in sorted(total, key=lambda f: -f.count("/") if f else 1):
        if folder and (total[folder] < threshold or not total[folder]):   # пустая — только подпапки
            total[parent_of(folder)] += total[folder]
            continue
        units.add(folder)
    return {u: (None if u == "" else unit_of(parent_of(u), units)) for u in units}


def unit_of(folder: str, units) -> str:
    """Ближайшая папка-пересказ, в которую попадает folder (сама или предок)."""
    while folder not in units:
        folder = parent_of(folder)
    return folder


def prepare_repo(repo_dir: Path, repo: str, graph: Path | None, threshold: float, small: int) -> dict:
    blocks = file_blocks(repo_dir, repo, graph, small)
    weights: dict[str, float] = {}
    for path, text in blocks.items():
        f = parent_of(path)
        weights[f] = weights.get(f, 0) + ktok(text)
    parents = plan_units(weights or {"": 0}, threshold)
    files: dict[str, list[str]] = {u: [] for u in parents}
    for path in blocks:
        files[unit_of(parent_of(path), parents)].append(path)
    key = [p for p in blocks if KEY_FILES.search(p)]
    key.sort(key=lambda p: (p.count("/"), p))           # корневые манифесты первыми
    return {"blocks": blocks, "parents": parents, "files": files, "key": key}


def folder_body(prep: dict, unit: str, child_summaries: dict[str, str], max_ktok: float) -> str:
    """Вход вызова на папку: пересказы подпапок, затем файлы — пока влезают в max_ktok."""
    parts = [f"## Подпапка {c or '/'}\n{s}" for c, s in sorted(child_summaries.items())]
    budget = max_ktok - sum(ktok(p) for p in parts)
    skipped = []
    for path in sorted(prep["files"][unit]):
        text = prep["blocks"][path]
        if ktok(text) <= budget:
            parts.append(text)
            budget -= ktok(text)
        else:
            skipped.append(path)
    if skipped:     # не влезли — хотя бы имена: по ним видно, что ещё есть в папке
        parts.append(f"## Не показаны (не влезли), {len(skipped)} файлов\n" + "\n".join(skipped[:200]))
    return "\n\n".join(parts)


def readme_body(prep: dict, repo_dir: Path, summaries: dict[str, str]) -> str:
    parts = [f"## Папка {u or '/ (корень)'}\n{s}" for u, s in sorted(summaries.items())]
    left = KEY_TOTAL_CHARS
    for path in prep["key"]:
        text = "\n".join(_lines(repo_dir / path))[:KEY_FILE_CHARS]
        if len(text) > left:
            break
        parts.append(f"### {path}\n{text}")
        left -= len(text)
    return "\n\n".join(parts)


def order(parents: dict[str, str | None]) -> list[str]:
    """Глубокие первыми: к вызову родителя пересказы подпапок уже готовы."""
    return sorted(parents, key=lambda u: (-(u.count("/") + 1) if u else 1, u))


def load_hints(out: Path) -> dict[str, str]:
    hints = {}
    for ln in _lines(out / "hints.txt"):
        if ":" in ln and not ln.lstrip().startswith("#"):
            k, v = ln.split(":", 1)
            hints[k.strip()] = v.strip()
    return hints


def hint_line(hint: str | None) -> str:
    return f"Подсказка владельца (это факт): {hint}\n" if hint else ""


def jenkins_first(repos: list[str], root: Path) -> list[str]:
    """Репозитории-библиотеки Jenkins (vars/*.groovy) — первыми (пока только порядок)."""
    return sorted(repos, key=lambda r: (not any((root / r / "vars").glob("*.groovy")), r))


# --- модель ------------------------------------------------------------------

def load_env(path: Path) -> None:
    """KEY=VALUE из .env — только тех, что не заданы в окружении."""
    for ln in _lines(path):
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class Model:
    """Модель в vLLM через OpenAI-совместимый /v1."""

    def __init__(self, timeout: float):
        def e(name: str, default: str = "") -> str:
            # OLLAMA_* — прежние имена в старых .env, те же запасные, что в docker-compose.yml
            return os.environ.get(f"VLLM_{name}", os.environ.get(f"OLLAMA_{name}", default))

        url = os.environ.get("VLLM_URL", "").strip().rstrip("/")
        if not url:
            raise SystemExit("Адрес модели не задан: впишите VLLM_URL в .env")
        self.url = url if url.endswith("/v1") else url + "/v1"
        self.timeout = timeout
        self.headers = {"Content-Type": "application/json"}
        key = e("API_KEY").strip()
        if key:
            self.headers[e("AUTH_HEADER", "Authorization").strip()] = e("AUTH_PREFIX", "Bearer ") + key
        self.fails = 0          # отказов подряд
        self.model = os.environ.get("VLLM_MODEL", "").strip() or self._call("/models")["data"][0]["id"]

    def _call(self, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data, self.headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)

    def chat(self, prompt: str, as_json: bool) -> str:
        body = {"model": self.model, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False}}
        if as_json:
            body["response_format"] = {"type": "json_object"}
        return self._call("/chat/completions", body)["choices"][0]["message"]["content"]


def parse_folder(raw: str) -> dict:
    """JSON модели -> {"summary", "tags"}; не JSON — весь текст как пересказ."""
    try:
        d = json.loads(raw)
        summary = str(d.get("summary") or "").strip()
        tags = [str(t).strip().lower() for t in d.get("tags") or [] if str(t).strip()][:6]
        if summary:
            return {"summary": summary, "tags": tags}
    except (json.JSONDecodeError, AttributeError):
        pass
    return {"summary": raw.strip(), "tags": []}


# --- прогон ------------------------------------------------------------------

MODEL_ERRORS = (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, KeyError, ValueError)


class ModelDown(Exception):
    """Модель не отвечает MAX_FAILS раз подряд — дальше гнать бессмысленно."""

def digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def old_hashes(prompt: str, model_name: str) -> set[str]:
    """Отметки прежнего вида: в них входило имя модели (GEN_MODEL, без него qwen3:8b)."""
    names = {model_name, "qwen3:8b", os.environ.get("GEN_MODEL", "").strip()}
    return {digest(PROMPT_VERSION, n, prompt) for n in names if n}


def make_folder_prompt(repo: str, prep: dict, unit: str, ready: dict, hint: str | None, max_ktok: float) -> str:
    """Вход вызова на папку: её файлы и готовые пересказы подпапок."""
    children = {c: ready[c]["summary"] for c, p in prep["parents"].items() if p == unit and c in ready}
    return FOLDER_PROMPT.format(repo=repo, folder=unit or "/ (корень)", hint=hint_line(hint),
                                body=folder_body(prep, unit, children, max_ktok))


def old_model_unknown(state: dict, preps, name: str, hints: dict, max_ktok: float) -> bool:
    """Есть записи прежнего вида, и ни в одном репозитории отметка не сошлась с известными именами моделей.

    Тогда отличить изменённое нечем, и готовое берётся как есть: иначе всё переписывалось бы часами.
    Смотрим все репозитории сразу: в одном могли измениться все папки. preps — пары (имя, prep)."""
    old = False
    for repo, prep in preps:
        folders = state[repo]["folders"]
        for unit, f in folders.items():
            if "model" in f or unit not in prep["parents"]:
                continue
            old = True
            prompt = make_folder_prompt(repo, prep, unit, folders, hints.get(repo), max_ktok)
            if f.get("hash") in old_hashes(prompt, name):
                return False
    return old


def run_repo(repo: str, repo_dir: Path, prep: dict, state: dict, model: Model | None,
             hint: str | None, max_ktok: float, save, log=print, rewrite: bool = False,
             name: str = "", trust_old: bool = False) -> dict:
    """Пересказы папок снизу вверх и README. model=None — только посчитать, что пойдёт в модель.

    Готовое берётся, пока не изменился вход, какая бы модель его ни написала.
    rewrite — переписать то, что написала другая модель; прерванный прогон продолжается.
    name — имя модели, когда её самой нет (prepare). trust_old — см. old_model_unknown."""
    st = state.setdefault(repo, {"folders": {}})
    done: dict[str, dict] = {}
    calls = reused = failed = 0
    secs: list[float] = []
    mname = model.model if model else name

    def folder_prompt(unit: str, ready: dict) -> str:
        return make_folder_prompt(repo, prep, unit, ready, hint, max_ktok)

    def distrust(unit: str | None) -> None:
        """Папка изменилась: принятым на веру описаниям выше неё и README верить нельзя."""
        while unit is not None:
            f = st["folders"].get(unit)
            if f and "model" not in f:
                f["hash"] = ""
            unit = prep["parents"].get(unit)
        if "readme_model" not in st and "readme_hash" in st:
            st["readme_hash"] = ""

    for gone in set(st["folders"]) - set(prep["parents"]):     # папки, которых больше нет
        del st["folders"][gone]
        up = parent_of(gone)
        while up not in prep["parents"]:
            up = parent_of(up)
        distrust(up)

    def is_ready(old_hash: str | None, by: str | None, prompt: str) -> bool:
        if not old_hash or (rewrite and by != mname):
            return False
        if by is None:
            return trust_old or old_hash in old_hashes(prompt, mname)
        return old_hash == digest(PROMPT_VERSION, prompt)

    def ask(prompt: str, as_json: bool) -> str:
        assert model is not None
        t = time.monotonic()
        try:
            raw = model.chat(prompt, as_json)
        except MODEL_ERRORS:
            model.fails += 1
            if model.fails >= MAX_FAILS:
                raise ModelDown(f"{MAX_FAILS} отказов подряд")
            raise
        model.fails = 0
        secs.append(time.monotonic() - t)
        return raw

    for unit in order(prep["parents"]):
        prompt = folder_prompt(unit, done)
        h = digest(PROMPT_VERSION, prompt)
        old = st["folders"].get(unit)
        if old and is_ready(old.get("hash"), old.get("model"), prompt):
            done[unit] = st["folders"][unit] = {**old, "hash": h, "model": old.get("model", "")}
            reused += 1
            continue
        calls += 1
        distrust(prep["parents"][unit])
        if model is None:
            done[unit] = {"hash": h, "summary": f"(пересказ {unit or '/'})", "tags": []}
            log(f"    {unit or '/':<50} вход ~{ktok(prompt):.1f} ктк")
            continue
        try:
            res = parse_folder(ask(prompt, True))
        except MODEL_ERRORS as e:
            log(f"    {unit or '/'}: модель не ответила ({e}) — пропущено")
            failed += 1
            continue
        done[unit] = st["folders"][unit] = {"hash": h, "model": mname, **res}
        log(f"    {unit or '/':<50} вход ~{ktok(prompt):.1f} ктк, {secs[-1]:.0f} с")
        save()

    body = readme_body(prep, repo_dir, {u: d["summary"] for u, d in done.items()})
    prompt = README_PROMPT.format(repo=repo, hint=hint_line(hint), body=body)
    h = digest(PROMPT_VERSION, prompt)
    if failed and model is not None:    # README по неполным пересказам не писать — следующий прогон допишет
        log(f"    README отложен: не готово папок — {failed}")
    elif is_ready(st.get("readme_hash"), st.get("readme_model"), prompt):
        st["readme_hash"], st["readme_model"] = h, st.get("readme_model", "")
    else:
        calls += 1
        if model is None:
            log(f"    README вход ~{ktok(prompt):.1f} ктк")
        else:
            try:
                st["readme"] = ask(prompt, False).strip()
                st["readme_hash"], st["readme_model"] = h, mname
                log(f"    README вход ~{ktok(prompt):.1f} ктк, {secs[-1]:.0f} с")
                save()
            except MODEL_ERRORS as e:
                log(f"    README: модель не ответила ({e})")
    return {"calls": calls, "reused": reused, "secs": secs}


def write_md(out: Path, repo: str, st: dict, prep: dict) -> None:
    """Дерево README: <репо>/README.md — обзор, <репо>/<папка>/README.md — пересказ папки.

    Мелкие файлы — для поиска: находится нужная папка, а не середина огромного файла.
    """
    if not st.get("readme"):
        return
    base = out / repo
    for old in base.rglob("README.md") if base.is_dir() else []:   # папки, которых больше нет
        old.unlink()
    (out / f"{repo}.md").unlink(missing_ok=True)                    # прежний формат — один файл
    # Заголовок и дата — в шапке: kb.doc_index берёт из неё title, а хеш считает
    # только по тексту, так что новая дата не заставляет пересчитывать векторы
    today = time.strftime('%d.%m.%Y')
    note = "> Сгенерировано моделью по коду. Может ошибаться: проверяйте по коду."

    def head(title: str) -> list[str]:
        return ["---", f"title: {title} (описание кода)", f"generated: {today}", "---", f"# {title}"]
    kids: dict[str, list[str]] = {}
    for u, p in prep["parents"].items():
        if p is not None and u in st["folders"]:
            kids.setdefault(p, []).append(u)

    def tail(unit: str) -> list[str]:
        lines = []
        tags = st["folders"].get(unit, {}).get("tags") or []
        if tags:
            lines += ["Теги: " + ", ".join(tags), ""]
        if kids.get(unit):
            lines += ["## Подпапки", ""]
            for k in sorted(kids[unit]):
                rel = k[len(unit) + 1:] if unit else k
                summary = st["folders"][k]["summary"].split(". ")[0].rstrip(".")
                lines.append(f"- [{rel}]({rel}/README.md) — {summary}")
            lines.append("")
        files = sorted(prep["files"].get(unit, []))
        if files:
            lines += ["## Файлы", ""] + [f"- `{PurePosixPath(f).name}`" for f in files[:300]] + [""]
        return lines

    root = st["folders"].get("", {})
    lines = head(repo) + ["", note, "", st["readme"], ""]
    if root.get("summary"):
        lines += ["## Корень репозитория", "", root["summary"], ""]
    write_text(base / "README.md", lines + tail(""))
    for unit, d in st["folders"].items():
        if unit:
            write_text(base / unit / "README.md",
                       head(f"{repo}/{unit}") + ["", note, "", d["summary"], ""] + tail(unit))


def write_text(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["prepare", "run"])
    ap.add_argument("root", nargs="?", type=Path, help="каталог с клонами (по умолчанию CODE_DIR)")
    ap.add_argument("--repo", action="append", help="только этот репозиторий (можно несколько раз)")
    ap.add_argument("--threshold", type=float, default=0,
                    help="папка с входом меньше стольких тыс. токенов сливается в родительскую; 0 — пересказ на каждую папку с файлами (по умолчанию)")
    ap.add_argument("--small", type=int, default=8000, help="файл до стольких байт — целиком (8000)")
    ap.add_argument("--max-ktok", type=float, default=24, help="вход одного вызова, тыс. токенов (24)")
    ap.add_argument("--timeout", type=float, default=600, help="секунд на вызов")
    ap.add_argument("--rewrite", action="store_true",
                    help="run: переписать и готовое, если его писала другая модель (часы работы)")
    ap.add_argument("--env", type=Path, default=Path(__file__).resolve().parents[2] / ".env")
    a = ap.parse_args(argv)
    load_env(a.env)
    root = a.root or (Path(os.environ["CODE_DIR"]) if os.environ.get("CODE_DIR") else None)
    if not root or not root.is_dir():
        ap.error("нужен каталог с клонами или CODE_DIR")
    out = root / OUT_DIR
    out.mkdir(exist_ok=True)

    repos = [d.name for d in sorted(root.iterdir())
             if d.is_dir() and not d.name.startswith(".") and d.name != "graph"]
    if a.repo:
        missing = set(a.repo) - set(repos)
        if missing:
            ap.error(f"нет в {root}: {', '.join(sorted(missing))}")
        repos = [r for r in repos if r in a.repo]
    graphs = find_graphs(root)
    hints = load_hints(out)
    state_path = out / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}

    def save():
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(state_path)

    try:
        model = Model(a.timeout) if a.cmd == "run" else None
    except MODEL_ERRORS as e:
        ap.exit(1, f"Модель не отвечает: {e}\n")
    if model:
        print(f"Модель {model.model} на {model.url}")
    name = model.model if model else os.environ.get("VLLM_MODEL", "").strip()
    # Решается один раз и хранится: после прерванного прогона остались бы одни изменённые
    trust = state.pop(TRUST_KEY, None)
    if trust is None:
        old = [r for r, st in state.items() if (root / r).is_dir()
               and any("model" not in f for f in st["folders"].values())]
        preps = ((r, prepare_repo(root / r, r, graphs.get(r), a.threshold, a.small)) for r in old)
        trust = old_model_unknown(state, preps, name, hints, a.max_ktok)
        if trust:
            print("[!] Прежняя модель неизвестна: готовые описания оставлены как есть. Описать заново один "
                  "репозиторий: run --rewrite --repo <имя>. Репозитории: " + ", ".join(old), flush=True)
    state = {TRUST_KEY: trust, **state}
    total = {"calls": 0, "reused": 0, "secs": []}
    code = 0
    for i, repo in enumerate(jenkins_first(repos, root), 1):
        try:
            prep = prepare_repo(root / repo, repo, graphs.get(repo), a.threshold, a.small)
            print(f"[{i}/{len(repos)}] {repo}: файлов {len(prep['blocks'])}, пересказов папок "
                  f"{len(prep['parents'])}" + ("" if repo in graphs else " (графа нет — без скелетов)"),
                  flush=True)
            if a.cmd == "prepare":
                dump_prep(out / "_prep" / repo, root / repo, prep, a.max_ktok)
            r = run_repo(repo, root / repo, prep, state, model, hints.get(repo), a.max_ktok, save,
                         log=lambda *x: print(*x, flush=True), rewrite=a.rewrite, name=name, trust_old=trust)
            if model:
                write_md(out, repo, state[repo], prep)
        except ModelDown as e:
            print(f"\nМодель не отвечает ({e}) — остановлено на {repo}. Готовое сохранено, "
                  "повторный запуск продолжит.", flush=True)
            code = 2
            break
        except KeyboardInterrupt:
            print(f"\nПрервано на {repo}. Готовое сохранено, повторный запуск продолжит.", flush=True)
            code = 130
            break
        except Exception as e:      # испорченный граф или файл не должен ронять весь прогон
            print(f"  {repo}: ошибка, пропущен ({type(e).__name__}: {e})", flush=True)
            code = 1
            continue
        for k in total:
            total[k] += r[k]
    if a.cmd == "prepare":
        print(f"\nВызовов модели понадобится: {total['calls']} (уже готово и не изменилось: "
              f"{total['reused']}). Входы — в {out / '_prep'}")
    else:
        save()
        s = total["secs"]
        avg = sum(s) / len(s) if s else 0
        print(f"\nВызовов: {len(s)} из {total['calls']}, взято готовых: {total['reused']}; "
              f"в среднем {avg:.0f} с, макс {max(s, default=0):.0f} с. README — в {out}")
    return code


def dump_prep(d: Path, repo_dir: Path, prep: dict, max_ktok: float) -> None:
    """Входы вызовов на папки (без пересказов подпапок) — посмотреть, что увидит модель."""
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.txt"):
        old.unlink()
    for i, unit in enumerate(order(prep["parents"])):
        name = f"{i:03d}_{(unit or 'root').replace('/', '__')[:80]}.txt"
        (d / name).write_text(folder_body(prep, unit, {}, max_ktok), encoding="utf-8")
    (d / "zz_readme_key_files.txt").write_text(readme_body(prep, repo_dir, {}), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
