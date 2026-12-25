# УСТАРЕЛО: клиент теперь OpenCode, а не Continue. Вместо него — pc/
"""guides/JIRA-CONTINUE.md -> Confluence wiki + config.yaml отдельным файлом."""
import re
import sys
from pathlib import Path

src, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
md = src.read_text(encoding="utf-8")

# конфиг — отдельным файлом-вложением, на странице вместо него ссылка
head, rest = md.split("```yaml\n", 1)
yaml_text, tail = rest.split("\n```", 1)
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / "config.yaml").write_text(yaml_text + "\n", encoding="utf-8", newline="\n")
md = (head + "@@CONFIG@@" + tail).replace("на конфиг из раздела «Конфиг целиком» ниже", "на файл config.yaml из вложений к этой странице")


def inline(s: str) -> str:
    parts = re.split(r"(`[^`]+`)", s)
    res = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 1:
            res.append("{{" + p[1:-1].replace("\\", "/") + "}}")
        else:
            p = p.replace("[", r"\[").replace("{", r"\{")
            p = re.sub(r"\*\*(.+?)\*\*", r"*\1*", p)
            res.append(p)
    return "".join(res)


lines = md.split("\n")
out, i, prev_plain = [], 0, False
while i < len(lines):
    ln = lines[i]
    if ln.startswith("```"):
        lang = ln[3:].strip()
        body = []
        i += 1
        while not lines[i].startswith("```"):
            body.append(lines[i])
            i += 1
        if lang == "powershell":
            out.append("{code:language=powershell}")
            out += body
            out.append("{code}")
        else:
            out.append("{noformat}")
            out += body
            out.append("{noformat}")
    elif ln == "@@CONFIG@@" or "@@CONFIG@@" in ln:
        out.append("{noformat}")
        out.append("config.yaml — во вложении к этой странице")
        out.append("{noformat}")
    elif m := re.match(r"(#+) (.*)", ln):
        out.append(f"h{len(m.group(1))}. {inline(m.group(2))}")
    elif ln.startswith("|"):
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", c) for c in cells):
            pass
        elif i + 1 < len(lines) and re.fullmatch(r"\|[\s|:-]+\|", lines[i + 1].strip()):
            out.append("||" + "||".join(inline(c) for c in cells) + "||")
        else:
            out.append("|" + "|".join(inline(c) or " " for c in cells) + "|")
    elif m := re.match(r"- (.*)", ln):
        out.append("* " + inline(m.group(1)))
    elif m := re.match(r"(\d+)\. (.*)", ln):
        out.append("# " + inline(m.group(2)))
    elif ln and prev_plain:
        out[-1] += " " + inline(ln)
    else:
        out.append(inline(ln))
    prev_plain = bool(ln) and not re.match(r"(```|#|\||- |\d+\. |@@)", ln)
    i += 1

(out_dir / "JIRA-CONTINUE.wiki.txt").write_text("\n".join(out), encoding="utf-8", newline="\n")
print("ok", len(out))
