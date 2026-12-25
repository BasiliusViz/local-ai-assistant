"""Сборка показа: подложенный ключ, адрес или слово её останавливают, лишнее в архив не идёт.

    python -m pytest test_make_showcase.py -q -p no:anyio
"""

import subprocess
import zipfile

import pytest

import make_showcase as M

# Собраны из частей, чтобы проверка секретов в git не приняла тест за утечку
KEY = "gl" + "pat-" + "a1B2c3D4e5F6g7H8i9J0"
RANDOM = "Zx9" + "kQ2mV7" + "pL4tR8wN1"


@pytest.fixture
def repo(tmp_path):
    """Маленький проект под git: два показываемых файла и всё, что показывать нельзя."""
    root = tmp_path / "p"
    files = {"README.md": "# Проект\n\n[сервер](server/README.md)\n", "server/README.md": "Сервер\n",
             "server/run.sh": "#!/bin/sh\r\necho ok\r\n", ".gitignore": ".env\n", ".env": f"JIRA_TOKEN={KEY}\n",
             "CLAUDE.md": "карта\n", "old/a.py": "x\n", "guides/internal/PLAN.md": f"{KEY}\n"}
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(text.encode("utf-8"))
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    add(root)
    return root


def add(root):
    subprocess.run(["git", "-C", str(root), "-c", "core.autocrlf=false", "add", "-A"], check=True, capture_output=True)


def test_clean_build(repo, tmp_path):
    assert M.main([], root=repo, out=tmp_path / "out") == 0
    with zipfile.ZipFile(tmp_path / "out" / "local-ai.zip") as z:
        assert sorted(z.namelist()) == [f"local-ai/{n}" for n in (
            ".gitignore", "README.md", "server/README.md", "server/run.sh")]
        assert z.read("local-ai/server/run.sh") == b"#!/bin/sh\necho ok\n"          # LF
        assert z.getinfo("local-ai/server/run.sh").external_attr >> 16 & 0o111      # запускается


@pytest.mark.parametrize("line, what", [
    (f"x = '{KEY}'", "токен известного вида"),
    (f"JIRA_TOKEN={RANDOM}", "похоже на ключ"),
    (f'"password": "{RANDOM}"', "похоже на ключ"),
    (f"Authorization: Bearer {RANDOM}", "похоже на ключ"),
    ("-----BEGIN RSA " + "PRIVATE KEY-----", "закрытый ключ"),
    ("git clone https://user:" + "qwerty@git.company.local/x.git", "доступ в адресе"),
    ("https://user@git.company.local/x.git", "доступ в адресе"),
    ("postgres://u:" + "p@db.company.local/x", "доступ в адресе"),
    ('password = "' + 'Qw!7#z"', "похоже на ключ"),
    ("DOJO_TOKEN=ab" + "%12", "похоже на ключ"),
    (f"curl 'http://127.0.0.1/x?token={RANDOM}'", "похоже на ключ"),
    (f'curl -d "password={RANDOM}"', "похоже на ключ"),
    ("password: " + "Qw!7", "похоже на ключ"),
    ('token = "' + 'correcthorsebattery"', "похоже на ключ"),
    ('token = "' + 'ab${x}Zq81"', "похоже на ключ"),
    ("https://u:" + "a{b}c@git.company.local", "доступ в адресе"),
    (f"https://{RANDOM}:token@git.company.local", "доступ в адресе"),
    ("DB_PASSWORD=${DB_PASSWORD:-" + "Qw!7#z}", "похоже на ключ"),
    ("DB_PASSWORD=${A-${B-" + "Qw!7#z}}", "похоже на ключ"),
    ("DB_PASSWORD=" + "Qwerty(7!x", "похоже на ключ"),
    ('"password": "' + 'Qwerty(7!x"', "похоже на ключ"),
    ("https://git:" + "Qwerty(7!x@git.company.local", "доступ в адресе"),
    ("mysql://db01.realbank.local/x", "незнакомый адрес"),
    ("mongodb://db01:27017", "незнакомый адрес"),
    ("wss://kb01.realbank.ru", "незнакомый адрес"),
    ("run --password=" + "Qw!7zX#92kLm -v", "похоже на ключ"),
    (f"SECRET_KEY={RANDOM}", "похоже на ключ"),
    ("jira.realbank.ru:8443", "незнакомый адрес"),
    ("host: 'kb01.realbank.local'", "незнакомый адрес"),
    ("ivan.petrov@realbank.ru", "незнакомый адрес"),
    ("сервер 10.20.30.40", "внутренний адрес"),
    ("Наш сервер — 10.20.30.40.", "внутренний адрес"),
    ("http://10.20.30.40:8010/mcp", "внутренний адрес"),
    ("https://confluence01/x", "незнакомый адрес"),
    ("https://git.realcompany.local/x", "незнакомый адрес"),
    ("git clone git@git.realcompany.ru:team/x.git", "незнакомый адрес"),
    ("сервер 192.168.1.5:8010", "внутренний адрес"),
    ("https://wiki.realcompany.ru/x", "незнакомый адрес"),
    ("написал Claude", "слово из списка"),
    ("[нет](нет.md)", "ссылки нет в архиве"),
])
def test_stops_with_file_and_line(repo, tmp_path, capsys, line, what):
    (repo / "server" / "README.md").write_text(f"Сервер\n\n{line}\n", encoding="utf-8")
    assert M.main([], root=repo, out=tmp_path / "out") == 1
    out = capsys.readouterr().out
    assert f"server/README.md:3: {what}" in out
    assert KEY not in out and RANDOM not in out        # сам ключ на экран не попадает
    assert not (tmp_path / "out").exists()


def test_env_under_git(repo, tmp_path, capsys):
    (repo / "server" / ".env").write_text("A=1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "-f", "server/.env"], check=True)
    assert M.main([], root=repo, out=tmp_path / "out") == 1
    assert "server/.env: файл с доступами" in capsys.readouterr().out


def test_extra_word(repo):
    (repo / "README.md").write_text("Моя Фирма\n", encoding="utf-8")
    assert M.main(["--check"], root=repo) == 0
    assert M.main(["--check", "--word", "моя фирма"], root=repo) == 1


@pytest.mark.parametrize("line", [
    "JIRA_TOKEN=", "JIRA_TOKEN=personal-access-token", "token = os.getenv('JIRA_TOKEN')", "JIRA_TOKEN=${JIRA_TOKEN:-}", '"JIRA_TOKEN": "<токен>"', "http://127.0.0.1:8010/mcp",
    "http://server.company.local:8010/mcp", "сеть 0.0.0.0", "версия 1.27.3", 'headers={"Authorization": f"Bearer {TOKEN}"}',
])
def test_examples_are_fine(line):
    assert M.check_line("a.md", line, list(M.WORDS)) == []


def test_configured_folder_is_kept(repo, tmp_path):
    out = tmp_path / "out"
    assert M.main([], root=repo, out=out) == 0
    assert M.main([], root=repo, out=out) == 0         # своё пересобирается
    (out / "local-ai" / "base.db").write_text("A=1\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        M.main([], root=repo, out=out)
    assert (out / "local-ai" / "base.db").exists()
