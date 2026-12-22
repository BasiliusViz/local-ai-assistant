"""Папка и архив для коллег: только то, что нужно для работы Jira в OpenCode.

    py -3 opencode\\make_package.py

Результат: opencode/dist/jira-opencode/ и opencode/dist/jira-opencode.zip (в .gitignore).
Файлы берутся по списку, поэтому jira.env с токеном, отчёты и тесты попасть туда не могут.
"""

import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "jira-opencode"
SCRIPTS = ("jira_comment_mcp.py", "jira_tasks.py", "jira_create.py", "jira_form.py", "jira_edit.py", "jira_bulk.py")
FILES = {**{f"jira/{s}": f"jira/{s}" for s in SCRIPTS},
         "package/jira.env.example": "jira/jira.env.example",
         "package/README.md": "README.md",
         "package/opencode.example.jsonc": "opencode.example.jsonc"}


def build(dist=HERE / "dist") -> Path:
    out = Path(dist) / NAME
    if out.exists():
        # вдруг папку уже настроили под себя: токен молча не удаляем
        if (out / "jira" / "jira.env").exists():
            raise SystemExit(f"В {out} лежит jira.env с вашим токеном — уберите его оттуда и повторите.")
        shutil.rmtree(out)
    for src, dst in FILES.items():
        (out / dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / src, out / dst)
    shutil.make_archive(str(out), "zip", root_dir=dist, base_dir=NAME)
    return out


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    folder = build()
    print(f"Папка: {folder}\nАрхив: {folder}.zip\nФайлов: {len(FILES)}")
