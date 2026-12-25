#!/usr/bin/env python3
"""Папка и архив проекта для показа: без истории git, доступов и внутренних записей.

    python make_showcase.py                       собрать showcase/local-ai.zip
    python make_showcase.py --check               только проверить, ничего не создавать
    python make_showcase.py --word "Моя Фирма"    искать ещё и это слово (можно несколько раз)

Запускает тот, кто отдаёт проект коллегам. Берёт только файлы под git, поэтому .env, jira.env и data/
попасть в архив не могут. До сборки проверяет каждый файл: ключи и токены, внутренние адреса, слова из
списка, ссылки в README на то, чего в архиве нет. Нашёл — печатает файл и строку и ничего не собирает.
Найденное значение целиком не показывает. Только стандартная библиотека и git.
"""

from __future__ import annotations

import argparse
import ipaddress
import posixpath
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "showcase"         # в .gitignore
NAME = "local-ai"

# Не показываем: устаревшее, свои планы и история, рабочая карта, презентация, сам этот скрипт
SKIP_DIRS = ("old/", "guides/internal/", "guides/presentation/")
SKIP_FILES = {"CLAUDE.md", "make_showcase.py", "test_make_showcase.py"}
# Таких файлов под git быть не должно; оказались — это ошибка, а не повод молча пропустить
SECRET_FILE = re.compile(r"(^|/)(\.env|[^/]*\.env|[^/]*\.(key|pem|p12|pfx|jks)|id_(rsa|ed25519))$", re.I)

WORDS = ("claude", "anthropic", "chatgpt", "copilot")
KEYS = (
    ("закрытый ключ", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("токен известного вида", re.compile(
        r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|xox[abprs]-[\w-]{10,}|"
        r"(?:AKIA|ASIA)[A-Z0-9]{16}|sk-[\w-]{20,}|hf_[A-Za-z0-9]{20,}|ATATT[\w-]{20,}|"
        r"eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]+)")),
    ("длинная случайная строка", re.compile(r"\b[0-9a-f]{32,}\b", re.I)),
)
# "password": "значение", TOKEN = 'значение': в кавычках — от 6 знаков, любых
SECRET_NAME = r"[\w.-]*(?:token|secret|passw(?:or)?d|pwd|(?:api|secret|access|private|encryption)_?key|пароль|токен)"
QUOTED = re.compile(SECRET_NAME + r"[\"']?\s*[:=]\s*[rbuf]*(?P<q>[\"'])(?P<value>(?:(?!(?P=q)).){6,})(?P=q)", re.I)
# ИМЯ_TOKEN=значение, как в .env и в командах: тоже любые знаки до пробела
ENV_VALUE = re.compile(r"\b(?P<name>[A-Z][A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|PWD|_KEY|APIKEY)\w*)="
                       r"(?P<value>[^\s\"'`]{4,})")
# password: значение — строка настроек целиком (yaml, ini), имя любое, знаки любые
CONF_VALUE = re.compile(r"^\s*(?:-\s*)?" + SECRET_NAME + r"\s*[:=]\s*(?P<value>[^\s\"'`]{4,}),?\s*(?:#.*)?$", re.I)
# ?token=значение, "password=значение", "token": значение — внутри другой строки
BARE = re.compile(SECRET_NAME + r"[\"']?\s*[:=]\s*(?P<value>[^\s\"'`,;&)}\]]{12,})(?=[\s\"'`,;&)}\]]|$)", re.I)
# Логин или токен в адресе: https://логин:пароль@сервер, https://токен@сервер
URL_LOGIN = re.compile(r"\b[a-z][a-z0-9+.-]*://(?P<value>[^\s/@\"'`]+)@", re.I)
BEARER = re.compile(r"\b(?:Bearer|Basic)\s+(?P<value>[A-Za-z0-9_\-+/=.]{16,})")
IP = re.compile(r"(?<!\d)(?<!\d\.)\d{1,3}(?:\.\d{1,3}){3}(?!\.?\d)")
HOST = re.compile(r"(?:\b[a-z][a-z0-9+.-]*://(?:[^\s/@\"'<>]+@)?|(?<![\w.])git@(?=[\w.-]+:))([\w.-]+)", re.I)
# Адреса из примеров и тестов, все выдуманные, и общедоступные сайты. Любой другой, даже короткое
# имя без точки, — возможно, настоящий сервер компании: сборка остановится
# Имя сервера без https:// и домен почты: jira.firma.ru:8443, ivanov@firma.ru
BARE_HOST = re.compile(r"(?<![\w./-])(?:[\w.+-]+@)?((?:[a-z0-9-]+\.)+(?:ru|su|рф|local|corp|lan|internal|intra|com|net|org|io))"
                       r"(?![\w-]|\.\w|\()", re.I)
FAKE_HOST = re.compile(r"(^|\.)(company\.local|test|localhost|example\.com|example\.org)$", re.I)
KNOWN_HOSTS = {
    "github.com", "python.org", "www.python.org", "opencode.ai", "deb.debian.org", "atlassian.com", "maven.apache.org", "pypi.org",
    # контейнеры и заглушки в примерах
    "qdrant", "alert-manager", "host", "llm", "gw", "jev", "wiki", "jira", "dojo", "git", "ci", "srv", "a", "j", "w", "x",
    "bb.local", "git.local", "jira.local", "dojo.local", "x.local", "elsewhere.local", "jira.corp.local",
    "bitbucket.company.local.evil.com", "corp.local", "host.docker.internal", "telemetry.qdrant.io", "golang.org",
    # "\\tgithub.com" в строке теста
    "tgithub.com",
    # threading.local() и переменные с ним
    "self.local", "threading.local", "t.g.local", "cls.t.g.local",
}
# Проверено глазами: выдуманные значения в тестах и примерах. (файл, строка-значение)
ALLOWED = {("server/export/repos/test_sync.py", v)
           for v in ("svc:secret99", "git", "tok12345", "from_file\\n", "from_env",
                     "Ab@c:d/e#f%g$h'i", "Ab$c#d/e@f")}
# Слова-подсказки вместо значения
EXAMPLES = {"oauth2", "токен", "token", "personal-access-token", "test-token", "ваш-pat-токен", "секрет",
            "токен как есть, со всеми спецсимволами"}
LINK = re.compile(r"\]\((?!https?://|#|mailto:)([^)\s#]+)(?:#[^)]*)?\)")
# заглушки в инструкции: человек заменяет их своими значениями
ALLOWED |= {("pc/INSTALL-FULL.md", v) for v in ("КЛЮЧ-МОДЕЛИ", "МОЙ-ТОКЕН-JIRA")}


def tracked(root: Path) -> list[str]:
    """Файлы под git без того, что не показываем."""
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout
    names = [n for n in out.decode("utf-8").split("\0") if n]
    return [n for n in names if n not in SKIP_FILES and not n.startswith(SKIP_DIRS)]


def looks_random(value: str) -> bool:
    """Похоже на настоящий ключ: и буквы, и цифры, и мало повторов. my_token_name — нет."""
    return (bool(re.search(r"\d", value)) and bool(re.search(r"[A-Za-z]", value))
            and len(set(value)) >= 9 and not re.fullmatch(r"[a-z_.]+\d{0,3}", value))


# ${VAR}, ${VAR:-}, ${VAR:?нет значения}, $(команда), $var, {token}, <токен>, вызов функции m.group(0)
PLACEHOLDER = re.compile(r"\$\{\w+(?::?-)?\}|\$\{\w+:\?[^}]*\}?|\$\([^)]*\)|\$[A-Z_]+|\$[a-z_]+|\{(?:env:)?[a-z_][\w.]*\}|"
                         r"<[^<>]*>|\.{3}|…|"
                         r"(?-i:[a-z_]+(?:\.[a-z_]+)*\([\w\s.,'\"]*\))", re.I)


def is_example(value: str) -> bool:
    """Значение ЦЕЛИКОМ — подстановка или известная подсказка: ${VAR}, {token}, <токен>, personal-access-token."""
    while value != (inner := re.sub(r"\$\{\w+:?-(\$\{\w+(?::?-)?\})\}", r"\1", value)):    # ${A-${B-}} -> ${B-}
        value = inner
    return bool(PLACEHOLDER.fullmatch(value)) or value.lower() in EXAMPLES


def masked(value: str) -> str:
    return value[:4] + "…" if len(value) > 6 else "…"


def private_ip(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    return ip.is_private and not ip.is_loopback and not ip.is_unspecified and text != "255.255.255.255"


def check_line(name: str, line: str, words: list[str]) -> list[str]:
    """Что не так в одной строке."""
    bad = []
    for title, rx in KEYS:
        bad += [f"{title}: {masked(m.group())}" for m in rx.finditer(line) if (name, m.group()) not in ALLOWED]
    bad += [f"доступ в адресе: {masked(m['value'])}" for m in URL_LOGIN.finditer(line)
            if not all(is_example(v) for v in m["value"].split(":", 1)) and (name, m["value"]) not in ALLOWED]
    values = [m["value"] for rx in (QUOTED, ENV_VALUE, CONF_VALUE) for m in rx.finditer(line) if not is_example(m["value"])]
    values += [m["value"] for rx in (BARE, BEARER) for m in rx.finditer(line) if looks_random(m["value"])]
    bad += [f"похоже на ключ: {masked(v)}" for v in dict.fromkeys(values) if (name, v) not in ALLOWED]
    bad += [f"внутренний адрес: {ip}" for ip in IP.findall(line)
            if private_ip(ip) and (name, ip) not in ALLOWED]
    for host in dict.fromkeys(HOST.findall(line) + BARE_HOST.findall(line)):
        host = host.strip(".").lower()
        if re.search(r"[a-z]", host) and not FAKE_HOST.search(host) and host not in KNOWN_HOSTS:
            bad.append(f"незнакомый адрес: {host}")
    low = line.lower()
    bad += [f"слово из списка: {w}" for w in words if w.lower() in low]
    return bad


def check(root: Path, names: list[str], words: list[str]) -> list[str]:
    """Все находки строками «файл:строка: что не так»."""
    found, have = [], set(names)
    folders = {posixpath.dirname(n) for n in names}
    folders |= {p for f in list(folders) for p in [f[:i] for i, c in enumerate(f) if c == "/"]}
    for name in names:
        if SECRET_FILE.search(name):
            found.append(f"{name}: файл с доступами под git")
        found += [f"{name}: слово из списка в имени: {w}" for w in words if w.lower() in name.lower()]
        path = root / name
        if path.is_symlink() or not path.is_file():
            found.append(f"{name}: не обычный файл (ссылка или удалён)")
            continue
        try:
            text = path.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            found.append(f"{name}: не текст, проверить нечем")
            continue
        for i, line in enumerate(text.splitlines(), 1):
            found += [f"{name}:{i}: {b}" for b in check_line(name, line, words)]
            if not name.endswith(".md"):
                continue
            for link in LINK.findall(line):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), link))
                if target not in have and target not in folders:
                    found.append(f"{name}:{i}: ссылки нет в архиве: {link}")
    return found


def build(root: Path, names: list[str], out: Path) -> Path:
    """Папка out/local-ai и out/local-ai.zip. Переводы строк — LF: скрипты уезжают на Linux."""
    folder = out / NAME
    if folder.exists():
        # Проект в этой папке могли настроить и запустить: своих файлов, а тем более базы, молча не удаляем
        old = out / f"{NAME}.zip"
        known = set(zipfile.ZipFile(old).namelist()) if old.is_file() else set()
        own = [p for p in folder.rglob("*") if p.is_file() and f"{NAME}/{p.relative_to(folder).as_posix()}" not in known]
        if own:
            raise SystemExit(f"В {folder} есть чужие файлы ({len(own)}), например {own[0].relative_to(folder)}. "
                             "Перенесите нужное, удалите папку сами и повторите.")
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    archive = out / f"{NAME}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            data = (root / name).read_bytes().replace(b"\r\n", b"\n")
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            info = zipfile.ZipInfo.from_file(target, f"{NAME}/{name}")
            info.create_system = 3      # иначе права на запуск .sh при распаковке в Linux пропадут
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return archive


def main(argv: list[str] | None = None, root: Path = ROOT, out: Path | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="только проверить")
    ap.add_argument("--word", action="append", default=[], help="ещё одно слово, которого быть не должно")
    a = ap.parse_args(argv)
    names = tracked(root)
    found = check(root, names, [*WORDS, *a.word])
    if found:
        print("\n".join(found))
        print(f"\nНайдено: {len(found)}. Архив не собран. Настоящее — убрать, выдуманное — "
              "дописать в ALLOWED или KNOWN_HOSTS в make_showcase.py.")
        return 1
    print(f"Проверено файлов: {len(names)}, лишнего не найдено.")
    if not a.check:
        archive = build(root, names, out or OUT)
        print(f"Архив: {archive} ({archive.stat().st_size // 1024} КБ)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
