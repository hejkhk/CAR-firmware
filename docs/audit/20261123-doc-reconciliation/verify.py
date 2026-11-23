"""Offline check for the 2026-11-23 documentation reconciliation."""
from pathlib import Path
import hashlib
import re
import subprocess
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[3]
BASE = "3ea9f6cdc5549eaf54c45df586550f798e945622"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def tracked(*args):
    return [p.decode("utf8") for p in git(*args).split(b"\0") if p]


docs = tracked("ls-files", "-z", "*.md")
checked = 0
errors = []
for name in docs:
    if (name.startswith(("docs/audit/", "docs/import/")) or
            any(p in Path(name).parts for p in ("Drivers", "Middlewares", "Third_Party"))):
        continue
    src = (ROOT / name).read_text("utf-8-sig")
    # Dated entries are immutable evidence; only the current handoff/front matter is live.
    if name == "修改.md":
        continue
    if name == "交接文档.md":
        src = src.split("## 2026-11-17 ", 1)[0]
    src = re.sub(r"(?ms)^ {0,3}\x60\x60\x60[^\n]*\n.*?^ {0,3}\x60\x60\x60[^\n]*", "", src)
    for m in re.finditer(r"\]\((<[^>]+>|[^()\n]+)\)", src):
        dest = m[1].strip("<>").split("#", 1)[0]
        if not dest or re.match(r"^(?:[a-z][\w+.-]*:|//)", dest, re.I):
            continue
        checked += 1
        if not (ROOT / name).parent.joinpath(unquote(dest)).exists():
            errors.append(f"{name}: {dest}")

payloads = tracked("ls-files", "-z", "固件/OTA/*.bin", "固件/STLink/*.hex")
if len(payloads) != 9:
    errors.append("Expected three OTA binaries and six ST-Link HEX files")
for name in payloads:
    actual = hashlib.sha256((ROOT / name).read_bytes()).digest()
    if actual != hashlib.sha256(git("show", BASE + ":" + name)).digest():
        errors.append("Flashable file changed: " + name)
print(f"Tracked Markdown: {len(docs)}; relative link paths checked: {checked}; release payloads compared: {len(payloads)}")
if errors:
    raise SystemExit("\n".join(errors))
