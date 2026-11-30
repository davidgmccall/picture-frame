#!/usr/bin/env python3
"""Prepare release candidate metadata; never stage, commit, tag or push."""
import ast
import re
import shutil
# Read-only Git metadata queries; never use a shell.
import subprocess  # nosec B404
from pathlib import Path

PROJECT, TITLE, PREVIOUS_TAG, TAG, OLD_APP = ('picture-frame', 'Picture Frame', 'v1.0.1', 'v1.0.2', None)
VERSION = TAG.removeprefix("v")

def fail(message):
    raise SystemExit(message)

def read(name):
    path = Path(name)
    if path.is_symlink() or not path.is_file():
        fail(f"Expected regular file: {name}")
    return path.read_text(encoding="utf-8")

def git(*args):
    executable = shutil.which("git")
    if executable is None:
        fail("Git executable not found")
    # Arguments originate solely from fixed metadata queries below.
    return subprocess.check_output([str(Path(executable).resolve()), *args], text=True).strip()  # nosec B603

if Path(git("rev-parse", "--show-toplevel")).resolve() != Path.cwd().resolve():
    fail("Run from the repository root")
readme = read("README.md")
if not readme.startswith("# " + TITLE + "\n"):
    fail("Wrong repository: expected # " + TITLE)
if readme.count("<!-- phase-15b.2-verification:start -->") != 1 or readme.count("<!-- phase-15b.2-verification:end -->") != 1:
    fail("Apply Phase 15b.2 README update first")
tags = git("tag", "--list").splitlines()
if PREVIOUS_TAG not in tags:
    fail(f"Expected previous local tag {PREVIOUS_TAG}; inspect tags before proceeding")
for tag in tags:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    if match and tuple(map(int, match.groups())) >= tuple(map(int, VERSION.split("."))):
        fail(f"Existing tag {tag} is at or above candidate {TAG}; inspect before proceeding")

updates = {}
changelog = read("documentation/CHANGELOG.md")
heading = f"## {VERSION} (release candidate)"
if changelog.count("## Unreleased\n") == 1 and heading not in changelog:
    changelog = changelog.replace("## Unreleased\n", heading + "\n", 1)
elif changelog.count(heading + "\n") != 1 or "## Unreleased\n" in changelog:
    fail("Unexpected documentation/CHANGELOG.md headings; inspect manually")
changelog = changelog.replace("Release tag selection, final staged-file review and publication remain pending.", f"Planned tag: `{TAG}`. Final staged-file review, hosted CI and publication remain pending.")
updates["documentation/CHANGELOG.md"] = changelog

start = "<!-- phase-15b.3-release:start -->"
end = "<!-- phase-15b.3-release:end -->"
if start in readme or end in readme:
    if readme.count(start) != 1 or readme.count(end) != 1 or readme.index(start) >= readme.index(end):
        fail("Malformed release metadata block")
    readme = re.sub(r"\n" + re.escape(start) + r".*?" + re.escape(end) + r"\n", "", readme, flags=re.S)
anchor = "<!-- phase-15b.2-verification:end -->"
readme = readme.replace(anchor + "\n", anchor + "\n\n" + start + "\n" + f"**Release candidate:** `{TAG}` (not yet published). See [release preparation](documentation/RELEASE-15b.3.md).\n" + end + "\n", 1)

if OLD_APP:
    source = read("holiday_display.py")
    def versions(text):
        return [n.value.value for n in ast.parse(text).body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "__version__" for t in n.targets)
                and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)]
    if versions(source) not in ([OLD_APP], [VERSION]):
        fail("Unexpected Holiday Display application version; inspect manually")
    if versions(source) == [OLD_APP]:
        pattern = r'(?m)^(__version__\s*=\s*)(["\'])' + re.escape(OLD_APP) + r'\2(?=\s*(?:#.*)?$)'
        source, count = re.subn(pattern, lambda m: m.group(1)+m.group(2)+VERSION+m.group(2), source)
        if count != 1 or versions(source) != [VERSION]:
            fail("Could not safely update application version")
    updates["holiday_display.py"] = source
    for old in (OLD_APP, VERSION):
        readme = readme.replace("application%20version-" + old + "-blue", "application%20version-" + VERSION + "-blue")
        readme = readme.replace("current application version is **" + old + "**", "current application version is **" + VERSION + "**")
    if "application%20version-" + VERSION + "-blue" not in readme:
        fail("Expected Phase 15b.2 application version badge")
updates["README.md"] = readme

if PROJECT == "picture-frame":
    root = read("CHANGELOG.md")
    marker = f"## [{VERSION}] - Pending release"
    if marker not in root:
        if root.count("## [Unreleased]\n") != 1 or "## [1.0.1]" not in root:
            fail("Unexpected root changelog; inspect manually")
        # Insert before previous release, preserving any independent Unreleased entries.
        index = root.index("## [1.0.1]")
        summary = changelog.split(heading + "\n", 1)[1].split("### Verification and release status", 1)[0].strip()
        root = root[:index] + marker + "\n\n" + summary + "\n\nSee [detailed release notes](documentation/CHANGELOG.md).\n\n" + root[index:]
    elif root.count(marker) != 1:
        fail("Duplicate release entry")
    root = root.replace("/compare/v1.0.0...main", "/compare/v1.0.1...main")
    updates["CHANGELOG.md"] = root

# Validate all inputs before changing any file. Avoid unnecessary rewrites.
for name, content in updates.items():
    path = Path(name)
    if path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")
        print(f"Updated {name}")
    else:
        print(f"Unchanged {name}")
print(f"Prepared {TAG}; no tag or commit created.")
