#!/usr/bin/env python3
"""Apply the Phase 15b.2 README update in the intended repository only."""
import ast
import re
from pathlib import Path

TITLE = 'Picture Frame'
PROJECT = 'picture-frame'
START = "<!-- phase-15b.2-verification:start -->"
END = "<!-- phase-15b.2-verification:end -->"
path = Path("README.md")
if path.is_symlink() or not path.is_file():
    raise SystemExit("Expected a regular README.md in the repository root")
original = path.read_text(encoding="utf-8")
if original.splitlines()[0] != "# " + TITLE:
    raise SystemExit("Wrong repository: expected README heading # " + TITLE)
text = original
if START in text or END in text:
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        raise SystemExit("Malformed managed README block; inspect manually")
    text = re.sub(re.escape(START) + r".*?" + re.escape(END) + r"\n*", "", text, flags=re.S)

# Remove only the stale recorded badges and historical result text we know about.
if PROJECT == "pushover":
    text = text.replace("Regression testing has been performed on Python 3.13; security auditing has also been performed on Python 3.14.", "Regression testing has been performed on Python 3.13 and 3.14.")
    text = text.replace("Phase 10a verified 37 passing tests and 100% statement and branch coverage on Python 3.13.5.", "The latest recorded local verification is summarized above.")
    text = text.replace("Pipeline badges will be added once the current repository URLs are confirmed.\n", "")
elif PROJECT == "holiday-display":
    text = re.sub(r"^!\[(?:Version|Python|Tests|Coverage)\]\(https://img\.shields\.io/badge/[^\n]*\)\n", "", text, flags=re.M)
    text = text.replace("Python 3.13 (the development baseline; other versions have not been verified here).", "Python 3.13 or 3.14 (regression-tested development versions).")
    text = re.sub(r"^### Latest recorded results \(v1\.0\.1\)\n.*?(?=^## Project structure)", "", text, flags=re.M | re.S)
    source = Path("holiday_display.py")
    tree = ast.parse(source.read_text(encoding="utf-8"))
    versions = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "__version__" for t in n.targets)
                and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)]
    if len(versions) != 1 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", versions[0]):
        raise SystemExit("Could not identify application version; inspect manually")
    version = versions[0]
    text = re.sub(r"The current version is \*\*[0-9.]+\*\*\.", "The current application version is **" + version + "**; Git release tags are maintained separately.", text, count=1)

block = '![Recorded Python tests](https://img.shields.io/badge/recorded%20Python%20tests-385%20passing-brightgreen)\n![Recorded Python coverage](https://img.shields.io/badge/recorded%20Python%20coverage-100%25-brightgreen)\n![Recorded JavaScript tests](https://img.shields.io/badge/recorded%20JavaScript%20tests-21%20passing-brightgreen)\n![Recorded JavaScript coverage](https://img.shields.io/badge/recorded%20JavaScript%20coverage-100%25-brightgreen)\n\nLatest recorded local verification (2026-11-30, Python 3.14.4): **385 Python tests passed**, 3,216 executable statements and 882 branches, all covered (100%). All 21 JavaScript tests passed with 100% line, branch and function coverage. These are recorded results, not live CI status. See the [changelog](documentation/CHANGELOG.md).'
if PROJECT == "holiday-display":
    block = "![Application version](https://img.shields.io/badge/application%20version-" + version + "-blue)\n" + block
# Insert after the existing introductory badge lines, preserving CI badges and all unrelated prose.
lines = text.splitlines(keepends=True)
i = 1
while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith(("![", "[!["))):
    i += 1
text = "".join(lines[:i]).rstrip() + "\n\n" + START + "\n" + block + "\n" + END + "\n\n" + "".join(lines[i:])
if text != original:
    path.write_text(text, encoding="utf-8")
    print("Updated README.md")
else:
    print("README.md already up to date")
