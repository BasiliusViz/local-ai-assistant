"""Нарезка кода на функции и классы для языков кроме Python — через tree-sitter.

Python режется в code_index.py стандартным `ast`, он проверен и остаётся как
был. Здесь — всё остальное: Go, Java, Kotlin, Groovy, JS/TS, C#, C/C++, PHP,
Ruby, Rust, Scala, Swift, Bash, PowerShell, Lua, Julia, Zig.

Разборщики — те же пакеты и версии, что ставит Graphify в образ code-graph:
раз тот образ собрался в контуре, зеркало PyPI их отдаёт.

Принцип тот же, что для Python: функция или метод — один чанк целиком, класс
(структура, интерфейс, impl) — отдельный чанк плюс его методы по отдельности.
Что не покрыто функциями (скрипты Jenkins, bash, верхний уровень Groovy), не
теряется — уходит кусками текста. Если разборщика нет или он споткнулся,
возвращается None, и файл индексируется кусками текста, как раньше.

Зовут code_index.py и code_survey.py.
"""

from __future__ import annotations

import importlib
import logging
import re
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

# Расширение -> (модуль tree_sitter_*, функция языка)
LANGUAGES: dict[str, tuple[str, str]] = {
    ".go": ("go", "language"),
    ".java": ("java", "language"),
    ".kt": ("kotlin", "language"),
    ".kts": ("kotlin", "language"),
    ".groovy": ("groovy", "language"),
    ".gvy": ("groovy", "language"),
    ".gradle": ("groovy", "language"),
    ".js": ("javascript", "language"),
    ".jsx": ("javascript", "language"),
    ".mjs": ("javascript", "language"),
    ".cjs": ("javascript", "language"),
    ".ts": ("typescript", "language_typescript"),
    ".mts": ("typescript", "language_typescript"),
    ".cts": ("typescript", "language_typescript"),
    ".tsx": ("typescript", "language_tsx"),
    ".cs": ("c_sharp", "language"),
    ".c": ("c", "language"),
    # .h бывает и C, и C++; разборщик C++ читает C почти без потерь, наоборот — нет
    ".h": ("cpp", "language"),
    ".cpp": ("cpp", "language"),
    ".cc": ("cpp", "language"),
    ".cxx": ("cpp", "language"),
    ".hpp": ("cpp", "language"),
    ".hh": ("cpp", "language"),
    ".php": ("php", "language_php"),
    ".rb": ("ruby", "language"),
    ".rake": ("ruby", "language"),
    ".rs": ("rust", "language"),
    ".scala": ("scala", "language"),
    ".sc": ("scala", "language"),
    ".swift": ("swift", "language"),
    ".sh": ("bash", "language"),
    ".bash": ("bash", "language"),
    ".ps1": ("powershell", "language"),
    ".psm1": ("powershell", "language"),
    ".lua": ("lua", "language"),
    ".jl": ("julia", "language"),
    ".zig": ("zig", "language"),
}

# Файлы без расширения, у которых язык понятен по имени
NAMED_FILES: dict[str, tuple[str, str]] = {
    "Jenkinsfile": ("groovy", "language"),
    "Rakefile": ("ruby", "language"),
    "Gemfile": ("ruby", "language"),
}

# Функции и методы: чанк целиком, внутрь не спускаемся (вложенные лямбды и
# локальные функции — часть родителя)
FUNCTIONS = {
    "function_declaration",  # Go, JS/TS, Kotlin, Swift, Lua, Scala (без тела)
    "method_declaration",  # Go, Java, C#, PHP, Groovy
    "constructor_declaration",  # Java, C#
    "function_definition",  # C/C++, PHP, Bash, Scala, Groovy, Julia
    "method_definition",  # JS/TS
    "function_item",  # Rust
    "method",  # Ruby
    "singleton_method",  # Ruby
    "function_statement",  # PowerShell
    "class_method_definition",  # PowerShell
    "function_signature_item",  # Rust, в трейтах
}

# Контейнеры: сам — отдельным чанком (шапка), плюс спускаемся за методами
CONTAINERS = {
    "class_declaration",  # Java, C#, Kotlin, JS/TS, PHP, Swift, Groovy
    "class_definition",  # Scala
    "class_specifier",  # C++
    "struct_specifier",  # C/C++
    "interface_declaration",  # Java, C#, TS
    "enum_declaration",
    "record_declaration",  # Java, C#
    "struct_declaration",  # C#
    "object_declaration",  # Kotlin
    "object_definition",  # Scala
    "trait_definition",  # Scala
    "trait_item",  # Rust
    "struct_item",  # Rust
    "enum_item",  # Rust
    "impl_item",  # Rust
    "protocol_declaration",  # Swift
    "class",  # Ruby
    "module",  # Ruby
    "type_spec",  # Go: type X struct / interface
    "class_statement",  # PowerShell
}

# Значения, которые делают переменную функцией: const handler = () => {}
FUNCTION_VALUES = {"arrow_function", "function_expression", "function"}

# Тело функции — признак того, что это реализация, а не объявление в
# интерфейсе. Объявления без тела мелкие и уже есть в чанке интерфейса
BODY_TYPES = {
    "block", "body", "function_body", "compound_statement", "closure",
    "constructor_body", "statement_block", "declaration_list", "script_block",
    "do_block", "body_statement",
}

# Шапка класса короче, чем чанк функции: методы и так идут отдельно, а
# дублировать весь класс значит вдвое раздуть индекс и ночной прогон
CONTAINER_CHARS = 1500
TEXT_STEP = 120


def is_jenkinsfile(path: Path) -> bool:
    """Jenkinsfile, Jenkinsfile.deploy, Jenkinsfile-prod, deploy.jenkinsfile.

    Точное имя «Jenkinsfile» — лишь один из вариантов. Остальные по
    расширению (.deploy, .prod) ни на что не похожи и молча выпадали из
    индекса — так на живых репозиториях не нашлось ни одного пайплайна
    """
    return path.name.startswith("Jenkinsfile") or path.name.lower().endswith(".jenkinsfile")


def language_for(path: Path) -> tuple[str, str] | None:
    """Каким разборщиком резать файл; None — такого нет, резать по строкам."""
    if is_jenkinsfile(path):
        return ("groovy", "language")
    return NAMED_FILES.get(path.name) or LANGUAGES.get(path.suffix.lower())


@lru_cache(maxsize=None)
def _parser(module: str, func: str):
    """Разборщик языка или None, если пакета нет — тогда нарезка текстом."""
    try:
        from tree_sitter import Language, Parser

        mod = importlib.import_module(f"tree_sitter_{module}")
        return Parser(Language(getattr(mod, func)()))
    except Exception as e:  # нет пакета, несовместимая версия
        log.warning("разборщик %s недоступен (%s) — такие файлы пойдут текстом", module, e)
        return None


def _text(node) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None else ""


def _has_body(node) -> bool:
    if node.child_by_field_name("body") is not None:
        return True
    return any(c.type in BODY_TYPES for c in node.named_children)


def _declarator_name(node) -> str:
    """C/C++: имя спрятано в цепочке declarator -> function_declarator -> ..."""
    cur = node
    for _ in range(10):
        nxt = cur.child_by_field_name("declarator")
        if nxt is None:
            break
        cur = nxt
    return _text(cur)


def _name(node) -> str:
    name = node.child_by_field_name("name")
    if name is not None:
        return _text(name)
    if node.type == "impl_item":  # Rust: impl Shape for Point -> Point
        return _text(node.child_by_field_name("type"))
    if node.child_by_field_name("declarator") is not None:
        return _declarator_name(node)
    for child in node.named_children:  # PowerShell и подобные: имя — первый простой узел
        if child.type in ("function_name", "simple_name", "identifier", "type_identifier",
                          "simple_identifier", "constant"):
            return _text(child)
    return ""


def _go_receiver(node) -> str:
    """Go: func (s *Server) Start() -> Server."""
    recv = node.child_by_field_name("receiver")
    if recv is None:
        return ""
    found = ""

    def walk(n):
        nonlocal found
        if n.type == "type_identifier":
            found = _text(n)
        for c in n.named_children:
            walk(c)

    walk(recv)
    return found


def _signature(node) -> str:
    """Первая строка объявления без тела — то, что человек читает первым."""
    first = _text(node).splitlines()[0] if node.text else ""
    return first.split("{")[0].strip()[:200]


def _doc(node) -> str:
    """Комментарии прямо над объявлением: в Go и Java там описание."""
    lines = []
    prev = node.prev_named_sibling
    expect = node.start_point[0]
    while prev is not None and "comment" in prev.type and prev.end_point[0] >= expect - 1:
        lines.insert(0, _text(prev))
        expect = prev.start_point[0]
        prev = prev.prev_named_sibling
    cleaned = []
    for line in "\n".join(lines).splitlines():
        line = line.strip().lstrip("/*#-").rstrip("*/").strip()
        if line:
            cleaned.append(line)
    return " ".join(cleaned)[:300]


def _chunk(node, symbol: str, kind: str, limit: int) -> dict:
    return {
        "symbol": symbol,
        "kind": kind,
        "signature": _signature(node),
        "doc": _doc(node),
        "line_start": node.start_point[0] + 1,
        "line_end": node.end_point[0] + 1,
        "text": _text(node)[:limit],
    }


# Job DSL: описание джобы Jenkins. Функций там нет — только вызовы DSL, поэтому
# режется не по функциям, а по джобам: одна джоба — один чанк целиком
JOB_DSL = re.compile(
    r"^[ \t]*(pipelineJob|multibranchPipelineJob|freeStyleJob|matrixJob|job|folder)"
    r"\s*\(\s*(?P<q>['\"])(?P<name>.*?)(?P=q)",
    re.M,
)
JOB_PARAMS = re.compile(
    r"\b(?:string|boolean|choice|text|password|file|credentials|run|label|node|"
    r"activeChoice|activeChoiceReactive|validatingString|git)Param\w*\s*\(\s*"
    r"(?:name\s*:\s*)?['\"]([^'\"]+)['\"]"
)
JOB_DESCRIPTION = re.compile(r"\bdescription\s*\(?\s*(['\"]{1,3})(.*?)\1", re.S)
JOB_SCRIPT = re.compile(r"\bscriptPath\s*\(?\s*['\"]([^'\"]+)['\"]")


def job_chunks(path: Path, source: str, limit: int) -> list[dict] | None:
    """Джобы из файла Job DSL. None — в файле нет ни одной джобы.

    Имя — из pipelineJob('AA/access-server'); если собрано из переменных
    (${...}), берётся путь к каталогу файла: jobs/AA/access-server/job.groovy
    -> AA/access-server. В doc — описание, параметры и scriptPath: по ним и
    спрашивают («какие параметры у сборки X», «какая джоба с DEPLOY»).
    """
    found = [m for m in JOB_DSL.finditer(source) if m.group(1) != "folder"]
    if not found:
        return None
    lines_before = [source.count("\n", 0, m.start()) for m in found]
    out = []
    for idx, m in enumerate(found):
        end = found[idx + 1].start() if idx + 1 < len(found) else len(source)
        text = source[m.start() : end].rstrip()
        name = m.group("name")
        if "$" in name or not name.strip():
            parts = path.parent.parts
            name = "/".join(parts[parts.index("jobs") + 1 :]) if "jobs" in parts else path.parent.name
        params = list(dict.fromkeys(JOB_PARAMS.findall(text)))
        doc = []
        desc = JOB_DESCRIPTION.search(text)
        if desc:
            doc.append(" ".join(desc.group(2).split())[:200])
        if params:
            doc.append("параметры: " + ", ".join(params))
        script = JOB_SCRIPT.search(text)
        if script:
            doc.append("скрипт: " + script.group(1))
        neighbours = sorted(p.name for p in path.parent.glob("*") if is_jenkinsfile(p))
        if neighbours:
            doc.append("пайплайн рядом: " + ", ".join(neighbours))
        start = lines_before[idx] + 1
        out.append({
            "symbol": name,
            "kind": "job",
            "signature": text.splitlines()[0].split("{")[0].strip()[:200],
            "doc": "; ".join(doc)[:300],
            "line_start": start,
            "line_end": start + text.count("\n"),
            "text": text[:limit],
        })
    return out


# Jenkinsfile до этого размера — одним куском. ~200-250 строк; больше модель
# всё равно не прочтёт целиком (ответ code_search ограничен бюджетом символов)
JENKINSFILE_WHOLE = 8000


def leads_out(path: Path, root: Path) -> bool:
    """Символическая ссылка на файл вне клона или в его .git.

    Содержимое клона — чужое: ссылка на /etc/passwd или на .git/config (там бывает
    токен) увела бы текст этого файла в поиск по коду. Копия есть в server/graph/jenkins_graph.py: образы разные."""
    if not path.is_symlink():
        return False
    try:
        inside = path.resolve().relative_to(root.resolve())
    except (OSError, RuntimeError, ValueError):     # наружу, в никуда или по кругу
        return True
    return ".git" in inside.parts


def sibling_job(path: Path) -> str:
    """Имя джобы из job.groovy в той же папке: jobs/AA/asan/{Jenkinsfile,job.groovy}.

    Так пайплайн находится по имени джобы, а джоба и пайплайн — вместе.
    """
    job = path.parent / "job.groovy"
    if job.is_symlink():      # корень клона здесь неизвестен, поэтому без ссылок совсем
        return ""
    try:
        text = job.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    found = job_chunks(job, text, 100)
    return found[0]["symbol"] if found else ""


def whole_pipeline(path: Path, source: str) -> dict:
    job = sibling_job(path)
    summary = pipeline_summary(source, KNOWN_STEPS)
    doc = "; ".join(p for p in (f"джоба: {job}" if job else "", summary) if p)
    first = next((line.strip() for line in source.splitlines() if line.strip()), "")
    return {
        "symbol": f"{job} / {path.name}" if job else path.name,
        "kind": "pipeline",
        "signature": first[:200],
        "doc": doc,
        "line_start": 1,
        "line_end": source.count("\n") + (0 if source.endswith("\n") else 1),
        "text": source,
    }


def jenkins_step(path: Path) -> str:
    """Имя шага общей библиотеки Jenkins: vars/abActions.groovy -> abActions.

    Jenkins превращает каждый файл vars/*.groovy в глобальный шаг с именем
    файла: в пайплайне пишут `abActions(...)`, а выполняется `call()` из
    этого файла. Пусто — файл не из vars/.
    """
    if path.suffix == ".groovy" and path.parent.name == "vars":
        return path.stem
    return ""


def _name_jenkins_step(out: list[dict], step: str) -> None:
    """call -> abActions, прочие функции файла -> abActions.helper.

    Без этого в индексе десятки одинаковых `call`, а спрашивают люди именем
    шага, которое видят в пайплайне. Прочие функции Jenkins и вызывает так:
    `abActions.helper(...)`.
    """
    for c in out:
        if c["kind"] == "text":
            c["symbol"] = step
        elif c["symbol"] == "call":
            c["symbol"] = step
        elif "." not in c["symbol"]:
            c["symbol"] = f"{step}.{c['symbol']}"


def text_pieces(path: Path, lines: list[str], ranges: list[tuple[int, int]], limit: int) -> list[dict]:
    """Куски по TEXT_STEP строк из указанных диапазонов (0-based, конец не включён)."""
    out = []
    for lo, hi in ranges:
        for start in range(lo, hi, TEXT_STEP):
            stop = min(start + TEXT_STEP, hi)
            piece = "\n".join(lines[start:stop])
            if not piece.strip():
                continue
            out.append({
                "symbol": path.name,
                "kind": "text",
                "signature": "",
                "doc": "",
                "line_start": start + 1,
                "line_end": stop,
                "text": piece[:limit],
            })
    return out


def chunks(path: Path, source: str, limit: int) -> list[dict] | None:
    """Функции и классы файла. None — языка нет или разбор не удался."""
    lang = language_for(path)
    if lang is None:
        return None
    # Описание джоб Jenkins: функций нет, режем по джобам. vars/ — это шаги,
    # у них свои правила ниже
    if path.suffix == ".groovy" and not jenkins_step(path):
        jobs = job_chunks(path, source, limit)
        if jobs is not None:
            return jobs
    # Пайплайн читают целиком, как один сценарий: резать на функции и куски
    # по 120 строк — значит разлучить стадии с тем, что они делают. Длинный
    # (больше JENKINSFILE_WHOLE) режется как прежде, со сводкой в каждом куске
    if is_jenkinsfile(path) and len(source) <= JENKINSFILE_WHOLE:
        return [whole_pipeline(path, source)]
    parser = _parser(*lang)
    if parser is None:
        return None
    try:
        tree = parser.parse(source.encode("utf-8", errors="replace"))
    except Exception as e:
        log.warning("не разобрался %s: %s", path.name, e)
        return None

    out: list[dict] = []

    # Обход без рекурсии: стек итераторов по детям, порядок тот же, что у
    # рекурсивного. Рекурсия падала с «maximum recursion depth exceeded» на
    # сгенерированном коде с глубокой вложенностью (длинные цепочки вызовов,
    # огромные вложенные массивы) — и роняла индексацию всего кода
    stack = [(iter(tree.root_node.named_children), tree.root_node, "")]
    while stack:
        children, node, owner = stack[-1]
        child = next(children, None)
        if child is None:
            stack.pop()
            continue

        t = child.type
        if t in FUNCTIONS:
            if not _has_body(child):
                continue
            name = _name(child)
            if not name:
                continue
            recv = _go_receiver(child) if t == "method_declaration" else ""
            prefix = recv or owner
            symbol = f"{prefix}.{name}" if prefix else name
            out.append(_chunk(child, symbol, "method" if prefix else "function", limit))
        elif t in CONTAINERS:
            name = _name(child)
            symbol = f"{owner}.{name}" if owner and name else (name or owner)
            if name:
                out.append(_chunk(child, symbol, "class", CONTAINER_CHARS))
            stack.append((iter(child.named_children), child, symbol))
        elif t == "variable_declarator":
            value = child.child_by_field_name("value")
            name = child.child_by_field_name("name")
            if value is not None and name is not None and value.type in FUNCTION_VALUES:
                symbol = f"{owner}.{_text(name)}" if owner else _text(name)
                # диапазон — весь оператор (const ... = () => {}), а не
                # только правая часть: так видно, как функция объявлена
                out.append(_chunk(node, symbol, "function", limit))
            else:
                stack.append((iter(child.named_children), child, owner))
        else:
            stack.append((iter(child.named_children), child, owner))
    out.extend(_uncovered(path, source, out, limit))

    step = jenkins_step(path)
    if step:
        _name_jenkins_step(out, step)
    if is_jenkinsfile(path):
        summary = pipeline_summary(source, KNOWN_STEPS)
        if summary:
            for c in out:
                c["doc"] = f"{summary}; {c['doc']}" if c["doc"] else summary
    return out


# Имена шагов общей библиотеки (vars/*.groovy во всех репозиториях).
# Заполняет code_index.collect перед обходом: Jenkinsfile проекта и шаг
# библиотеки лежат в разных репозиториях, по одному файлу шаг не опознать
KNOWN_STEPS: set[str] = set()

PIPELINE_STAGE = re.compile(r"\bstage\s*\(\s*['\"]([^'\"]+)['\"]")
PIPELINE_LIBRARY = re.compile(r"@Library\s*\(\s*\[?([^)\]]*)")
PIPELINE_AGENT = re.compile(r"\b(?:label|node)\s*\(?\s*['\"]([^'\"]+)['\"]")
PIPELINE_DOCKER = re.compile(r"\bimage\s*\(?\s*['\"]([^'\"]+)['\"]")
PIPELINE_CRON = re.compile(r"\b(?:cron|pollSCM)\s*\(\s*['\"]([^'\"]+)['\"]")
PIPELINE_UPSTREAM = re.compile(r"\bupstream\s*\(\s*(?:upstreamProjects\s*:\s*)?['\"]([^'\"]+)['\"]")
LINE_COMMENT = re.compile(r"(?m)^\s*//.*$")


def _unique(items) -> list[str]:
    return list(dict.fromkeys(i.strip() for i in items if i.strip()))


def pipeline_summary(source: str, steps: set[str]) -> str:
    """Сводка пайплайна для шапки: стадии, шаги библиотеки, агент, триггеры.

    Jenkinsfile-ы похожи друг на друга (pipeline, stages, те же шаги), и без
    сводки у фрагмента шапка «…/Jenkinsfile :: Jenkinsfile» — поиск находил
    пайплайн, только если в вопросе назван проект. Со сводкой «где деплой в
    прод» цепляется за стадию Deploy to prod, «кто бампает компоненты» — за
    шаг abBumpComponents.
    """
    text = LINE_COMMENT.sub("", source)
    parts = []
    stages = _unique(PIPELINE_STAGE.findall(text))
    if stages:
        parts.append("стадии: " + ", ".join(stages))
    if steps:
        called = [
            name for name in sorted(steps)
            if re.search(rf"(?<![\w.$]){re.escape(name)}\s*(?:\(|\{{|\.\w+\s*\(|[ \t]+[\w\"'\[])", text)
        ]
        if called:
            parts.append("шаги библиотеки: " + ", ".join(called))
    libraries = []
    for group in PIPELINE_LIBRARY.findall(text):
        libraries += [lib.split("@")[0] for lib in re.findall(r"['\"]([^'\"]+)['\"]", group)]
    if libraries:
        parts.append("библиотеки: " + ", ".join(_unique(libraries)))
    agents = _unique(PIPELINE_AGENT.findall(text) + PIPELINE_DOCKER.findall(text))
    if agents:
        parts.append("агент: " + ", ".join(agents[:5]))
    params = _unique(JOB_PARAMS.findall(text))
    if params:
        parts.append("параметры: " + ", ".join(params))
    triggers = [f"cron {c}" for c in _unique(PIPELINE_CRON.findall(text))]
    triggers += [f"после {u}" for u in _unique(PIPELINE_UPSTREAM.findall(text))]
    if triggers:
        parts.append("триггеры: " + ", ".join(triggers))
    return ("пайплайн; " + "; ".join(parts))[:600] if parts else ""


def _uncovered(path: Path, source: str, out: list[dict], limit: int) -> list[dict]:
    # Что функциями не покрыто, не теряем. Для классов на Java это пустяки
    # (импорты), а в Jenkinsfile, bash и groovy-скриптах там почти весь смысл.
    # Порог — половина непустых строк: меньше — отдаём непокрытое текстом
    lines = source.splitlines()
    covered = [False] * len(lines)
    for c in out:
        for i in range(c["line_start"] - 1, min(c["line_end"], len(lines))):
            covered[i] = True
    meaningful = [i for i, line in enumerate(lines) if line.strip()]
    if not meaningful:
        return []
    share = sum(covered[i] for i in meaningful) / len(meaningful)
    # У Jenkinsfile главное — сам pipeline { stages }, а он функцией не
    # считается. Порог здесь не годится: большая вспомогательная def занимала
    # больше половины файла, и пайплайн в индекс не попадал вовсе
    if share >= 0.5 and not is_jenkinsfile(path):
        return []
    ranges: list[tuple[int, int]] = []
    start = None
    for i, is_covered in enumerate(covered + [True]):
        if not is_covered and start is None:
            start = i
        elif is_covered and start is not None:
            ranges.append((start, i))
            start = None
    return text_pieces(path, lines, ranges, limit)
