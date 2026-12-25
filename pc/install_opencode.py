#!/usr/bin/env python3
"""Агенты и поиск LOCAL-AI в OpenCode 2.x на машине пользователя.

    py -3 pc/install_opencode.py check   --server АДРЕС   только проверка
    py -3 pc/install_opencode.py install --server АДРЕС   поставить или обновить
    py -3 pc/install_opencode.py remove                   убрать своё

--dojo — ещё и агент по уязвимостям, только для AppSec.
Перед любой правкой делает копию. Ваши строки в opencode.jsonc не меняет: своё
дописывает в конец блоков "permission" и "mcp" между пометками.
Только стандартная библиотека.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Клиент MCP общий с проверками сервера, поэтому папка server/ нужна рядом
sys.path.insert(0, str(HERE.parent / "server" / "eval"))
from mcp_client import McpClient, McpError  # noqa: E402

START = "// >>> LOCAL-AI (ставит install_opencode.py, руками не править)"
END = "// <<< LOCAL-AI"
# Есть в каждом нашем файле: по ней отличаем их от чужих с тем же именем
OURS = "# LOCAL-AI: ставит install_opencode.py"
# имя в конфиге: порт. От имени зависят имена инструментов в agents/*.md
PORTS = {"kb": 8010, "code-graph": 8011, "dojo": 8012}
AGENTS = ("docs", "code", "jira-search", "analyst", "dojo")
SKILLS = ("task-plan",)
# Ставили раньше, больше не нужно: при установке и удалении убираем за собой
RETIRED = ("skills/cb-ladder/SKILL.md",)


class Stop(Exception):
    """Понятная причина, почему дальше нельзя."""


# --- opencode.jsonc --------------------------------------------------------
def tokens(text: str):
    """(начало, конец, вид) для строк и знаков; комментарии и пробелы пропускает."""
    i = 0
    while i < len(text):
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise Stop("незакрытый комментарий /* в конфиге")
            i = end + 2
        elif text[i] == '"':
            j = i + 1
            while j < len(text) and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            if j >= len(text):
                raise Stop("незакрытая кавычка в конфиге")
            yield i, j + 1, "string"
            i = j + 1
        elif text[i].isspace():
            i += 1
        else:
            yield i, i + 1, text[i]
            i += 1


def parse(text: str) -> dict:
    """JSON с комментариями и запятой перед скобкой."""
    out: list[str] = []
    last = 0
    for a, b, kind in tokens(text):
        if b > a + 1 or kind == "string":
            piece = text[a:b]
        else:
            piece = kind
        if piece in "}]" and out and out[-1] == ",":
            out.pop()
        # Пробел между знаками, только если он был: иначе 1 2 слилось бы в 12
        if a > last and out and out[-1] != ",":
            out.append(" ")
        out.append(piece)
        last = b
    try:
        value = json.loads("".join(out))
    except ValueError as e:
        raise Stop(f"конфиг не читается как JSON: {e}") from None
    if not isinstance(value, dict):
        raise Stop("в конфиге нет основного блока { }")
    return value


def strip_ours(text: str) -> str:
    """Убирает свои куски; чужое внутри них — повод остановиться, а не удалить."""
    clean = re.sub(rf"(?:    )?{re.escape(START)}.*?{re.escape(END)}[ \t]*\r?\n", "", text, flags=re.S)
    if clean == text:
        return text
    was = parse(text)
    try:
        now = parse(clean)
    except Stop:
        raise Stop("рядом с пометками LOCAL-AI в конфиге дописаны строки; перенесите их выше пометки >>>") from None
    for key, known in (("permission", {f"{n}_*" for n in PORTS}), ("mcp", set(PORTS))):
        inside = set(was.get(key, {})) - set(now.get(key, {})) - known
        if inside:
            raise Stop(f'между пометками LOCAL-AI в "{key}" ваши строки: {", ".join(sorted(inside))}; перенесите их выше пометки >>>')
    return clean


def add_to_block(text: str, key: str, body: str) -> str:
    """Дописывает body в конец блока верхнего уровня "key": { ... }."""
    depth, name, inside, last = 0, None, False, None
    prev: tuple[int, int, str] | None = None
    for a, b, kind in tokens(text):
        if kind in "{[" and kind != "string":
            if depth == 1 and kind == "{" and name == key and prev and prev[2] == ":":
                inside = True
            depth += 1
        elif kind in "}]" and kind != "string":
            depth -= 1
            if inside and depth == 1:
                # Запятая — внутри своего куска: убрали кусок, и файл как был
                comma = "" if prev[2] in ("{", ",") else ", "
                line = text.rfind("\n", 0, a) + 1
                alone = not text[line:a].strip()
                at = line if alone else a
                eol = "\r\n" if "\r\n" in text else "\n"
                start = f"    {START}" if alone else START
                block = eol.join([start, *(comma + body).split("\n"), f"    {END}", ""])
                return text[:at] + block + text[at:]
        elif kind == "string" and depth == 1:
            last = json.loads(text[a:b])
        if depth == 1 and kind == ":":
            name = last
        prev = (a, b, kind)
    raise Stop(f'в конфиге нет блока "{key}": {{ ... }}')


def find_config(folder: Path) -> Path:
    found, reasons = [], []
    for name in ("opencode.jsonc", "opencode.json"):
        path = folder / name
        if not path.is_file():
            continue
        data = parse(read(path))
        if isinstance(data.get("permission"), dict) and isinstance(data.get("mcp"), dict):
            found.append(path)
        else:
            reasons.append(name)
    if len(found) == 1:
        return found[0]
    if found:
        raise Stop(f"в {folder} два подходящих конфига; укажите нужный: --config ПУТЬ")
    if reasons:
        raise Stop(f'в {", ".join(reasons)} нет блоков "permission" и "mcp"; ждём рабочий конфиг с Jira')
    raise Stop(f"в {folder} нет opencode.jsonc; сначала настройте OpenCode с моделью и Jira")


def read(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Stop(f"{path.name} не в UTF-8; пересохраните его в UTF-8") from None


def new_config(text: str, server: str, names: list[str]) -> str:
    text = strip_ours(text)
    before = parse(text)
    if "permissions" in before or "servers" in before.get("mcp", {}):
        raise Stop("конфиг в новом виде (permissions / mcp.servers), а установщик знает старый; обратитесь к тому, кто ведёт проект")
    taken = [n for n in PORTS if n in before.get("mcp", {})]
    if taken:
        raise Stop(f'в "mcp" уже есть {", ".join(taken)}: уберите эти блоки и запустите снова')
    # Свой такой ключ остался бы на прежнем месте, и правило ниже его пересилило бы
    taken = [f"{n}_*" for n in PORTS if f"{n}_*" in before.get("permission", {})]
    if taken:
        raise Stop(f'в "permission" уже есть {", ".join(taken)}: уберите эти строки и запустите снова')
    # Основному агенту закрыты все четыре, даже не поставленные: права у субагентов
    rules = {f"{n}_*": "deny" for n in PORTS}
    servers = {
        n: {
            "type": "remote",
            "url": f"http://{server}:{PORTS[n]}/mcp",
            "oauth": False,
            "enabled": True,
            "timeout": 120000,
            "codemode": False,
        }
        for n in names
    }
    for key, extra in (("permission", rules), ("mcp", servers)):
        body = json.dumps(extra, ensure_ascii=False, indent=2)[1:-1].strip("\n")
        text = add_to_block(text, key, "\n".join("  " + s for s in body.split("\n")).strip())
    after = parse(text)
    want = json.loads(json.dumps(before))
    want.setdefault("permission", {}).update(rules)
    want.setdefault("mcp", {}).update(servers)
    if after != want:
        raise Stop("проверка правки не сошлась, конфиг не тронут")
    return text


# --- проверки --------------------------------------------------------------
def allowed_tools(name: str) -> list[str]:
    head = (HERE / "agents" / f"{name}.md").read_text(encoding="utf-8").split("---")[1]
    return [a for a in re.findall(r"- action: (\S+)", head) if a not in ('"*"', "skill")]


def check_servers(server: str, names: list[str]) -> list[str]:
    """Кто ответил. Заодно сверяет инструменты агентов с настоящими."""
    tools: dict[str, list[str]] = {}
    for name in names:
        client = McpClient(f"http://{server}:{PORTS[name]}/mcp", timeout=15)
        try:
            client.connect()
            tools[name] = list(client.tools())
            print(f"  [+] {name} :{PORTS[name]} — инструментов {len(tools[name])}")
        except McpError as e:
            print(f"  [-] {name} :{PORTS[name]} — {e}")
    for agent in AGENTS:
        for action in allowed_tools(agent):
            for name, have in tools.items():
                if action.startswith(name + "_") and not fnmatch.filter(have, action[len(name) + 1:]):
                    print(f"  [!] агент {agent}: на сервере нет инструмента {action}")
    return list(tools)


def check_version(anyway: bool = False) -> None:
    exe = shutil.which("opencode")
    version = ""
    if exe:
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30).stdout
            found = re.search(r"\d+\.\d+\.\d+", out)
            version = found.group() if found else ""
        except (OSError, subprocess.TimeoutExpired):
            pass
    if version and int(version.split(".")[0]) < 2:
        # 1.x не знает поля permissions: субагент получил бы все права
        raise Stop(f"OpenCode {version}, а агенты написаны для 2.x: в старом их запреты не сработают")
    if not version and not anyway:
        raise Stop("не узнал версию OpenCode, а нужна 2.x. У приложения она в «О программе»; там 2.x — добавьте --any-version")
    print(f"  [+] OpenCode {version or '— версия со слов пользователя'}")


# --- установка -------------------------------------------------------------
def targets(folder: Path) -> list[tuple[Path, Path]]:
    pairs = [(HERE / "agents" / f"{a}.md", folder / "agents" / f"{a}.md") for a in AGENTS]
    return pairs + [
        (HERE / "skills" / s / "SKILL.md", folder / "skills" / s / "SKILL.md") for s in SKILLS
    ]


def is_ours(path: Path) -> bool:
    return OURS in path.read_text(encoding="utf-8", errors="replace")


def drop_retired(folder: Path) -> None:
    for name in RETIRED:
        path = folder / name
        if path.is_file() and is_ours(path):
            path.unlink()
            if not any(path.parent.iterdir()):
                path.parent.rmdir()


def backup(folder: Path, config: Path) -> Path:
    base = folder / "local-ai-backup" / time.strftime("%Y%m%d-%H%M%S")
    home, n = base, 1
    while home.exists():
        n += 1
        home = base.with_name(f"{base.name}-{n}")
    home.parent.mkdir(mode=0o700, exist_ok=True)
    home.mkdir(mode=0o700)
    shutil.copy2(config, home / config.name)
    for _, path in targets(folder):
        if path.is_file():
            # .bak, чтобы OpenCode не принял копию за агента
            copy = home / (str(path.relative_to(folder)).replace("\\", "_").replace("/", "_") + ".bak")
            shutil.copy2(path, copy)
    return home


def write_config(path: Path, text: str) -> None:
    bom = path.read_bytes().startswith(b"\xef\xbb\xbf")
    temp = path.with_name(path.name + ".new")
    temp.unlink(missing_ok=True)
    # В конфиге может лежать ключ: файл сразу только для владельца
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    temp.replace(path)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("check", "install", "remove"))
    ap.add_argument("--server", help="имя или IP сервера, без http:// и порта")
    ap.add_argument("--dojo", action="store_true", help="ещё и уязвимости, только для AppSec")
    ap.add_argument("--any-version", action="store_true", help="версия точно 2.x, хотя узнать её не вышло")
    ap.add_argument("--config", type=Path, help="путь к opencode.jsonc, если он не в обычном месте")
    args = ap.parse_args(argv)
    try:
        return run(args)
    except Stop as e:
        print(f"Остановился: {e}")
        return 1


def run(args: argparse.Namespace) -> int:
    folder = args.config.resolve().parent if args.config else Path.home() / ".config" / "opencode"
    config = args.config.resolve() if args.config else find_config(folder)
    if not config.is_file():
        raise Stop(f"нет файла {config}")

    if args.action == "remove":
        text = strip_ours(read(config))
        parse(text)
        home = backup(folder, config)
        write_config(config, text)
        for _, path in targets(folder):
            if path.is_file() and is_ours(path):
                path.unlink()
        drop_retired(folder)
        print(f"Убрано. Копия: {home}\nПерезапустите OpenCode.")
        return 0

    if not args.server or not re.fullmatch(r"[A-Za-z0-9.-]+", args.server):
        raise Stop("нужен --server: имя или IP, без http:// и порта")
    check_version(args.any_version)
    names = [n for n in PORTS if n != "dojo" or args.dojo]
    alive = check_servers(args.server, names)
    if "kb" not in alive:
        raise Stop("kb не отвечает: порт закрыт сетью, VPN или прокси. Конфиг не тронут")
    text = new_config(read(config), args.server, alive)
    foreign = [str(p) for _, p in targets(folder) if p.is_file() and not is_ours(p)]
    if foreign:
        raise Stop("уже есть чужие файлы с такими именами, переименуйте или уберите: " + ", ".join(foreign))
    if folder != Path.home() / ".config" / "opencode":
        print(f"  [!] {folder} — не общая папка OpenCode; агентов там он может не увидеть")
    print(f"  [+] конфиг {config} читается, правка подходит")
    if args.action == "check":
        print("Всё готово к установке. Ничего не изменено.")
        return 0

    home = backup(folder, config)
    skip = set() if "dojo" in alive else {"dojo.md"}
    for source, path in targets(folder):
        if path.name in skip:
            path.unlink(missing_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
    drop_retired(folder)
    write_config(config, text)
    print(f"Поставлено: {', '.join(a for a in AGENTS if a + '.md' not in skip)}. Копия прежнего: {home}")
    missing = [n for n in names if n not in alive]
    if missing:
        print(f"Не подключены, потому что не ответили: {', '.join(missing)}. Поднимутся — запустите install ещё раз.")
    print("Перезапустите OpenCode.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
