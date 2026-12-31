"""The skills, CLAUDE.md and the permission rules fit the commands that exist."""
import argparse
import fnmatch
import json
import re
import subprocess
from pathlib import Path

import pytest

from trilium_ai_toolkit import cli

ROOT = Path(__file__).resolve().parents[1]
SKILLS = sorted((ROOT / ".claude/skills").glob("*/SKILL.md"))
TEXTS = [*SKILLS, ROOT / "CLAUDE.md", ROOT / "README.md"]
PERMISSIONS = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]
read = lambda path: path.read_text(encoding="utf-8")


def leaves(parser, path=()):
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return {k: v for g in groups for name, p in g.choices.items() for k, v in leaves(p, (*path, name)).items()} if groups else {" ".join(path): parser}


COMMANDS = leaves(cli.build_parser())
GUARDED = [c for c in COMMANDS if c.startswith("notes ")]


def code(text):
    """Everything written as code: `inline`, and the lines of blocks."""
    blocks = re.findall(r"^```\w*\n(.*?)^```", text, re.M | re.S)
    return [line for b in blocks for line in b.splitlines()] + re.findall(r"`([^`\n]+)`", re.sub(r"^```.*?^```", "", text, flags=re.M | re.S))


def written(text):
    """(command, the rest) for each command written out in full, such as notes page check."""
    for piece in code(text):
        for m in re.finditer(r"(?:^|trilium_ai_toolkit )(?=(?:notes|etapi|llms) )([^#;]+)", piece):
            words = m[1].split()
            name = next((" ".join(words[:n]) for n in (3, 2) if " ".join(words[:n]) in COMMANDS), None)
            yield name, m[1]


def test_there_is_one_copy_of_each_skill():
    assert [p.parent.name for p in SKILLS] == ["google-calendar-scheduler", "trilium-llms", "trilium-notes", "trilium-pages", "trilium-rules"]
    assert not list((ROOT / ".github").glob("skills/*")), "skills belong in .claude/skills only, which Copilot reads too"


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_the_head_of_a_skill(path):
    head = dict(line.split(": ", 1) for line in read(path).split("---\n")[1].splitlines())
    about = head["description"]
    assert head["name"] == path.parent.name and 40 < len(about.strip('"')) < 1024
    assert ": " not in about or about[0] == about[-1] == '"' and '"' not in about[1:-1]  # else it isn't valid YAML


@pytest.mark.parametrize("path", TEXTS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_commands_and_options_exist(path):
    for name, text in written(read(path)):
        if re.match(r"(notes|etapi|llms) (<|\.\.\.|command|--help)", text):
            continue
        if any(c.startswith(" ".join(text.split()) + " ") for c in COMMANDS):  # a group, such as etapi calendar
            continue
        assert name, f"no such command: {text}"
        known = {o for a in COMMANDS[name]._actions for o in a.option_strings}
        for option in re.findall(r"(?<![\w-])--[a-z][a-z-]*", text):
            assert option in known, f"{name} has no {option}"


def test_every_guarded_command_is_in_one_skill():
    where = {c: [p.parent.name for p in SKILLS if any(line.startswith("|") and any(name == c for name, _ in written(line)) for line in read(p).splitlines())] for c in GUARDED}
    assert {c: w for c, w in where.items() if len(w) != 1} == {}


# -- permission rules -----------------------------------------------------------------------------------------

def hit(kind, tool, command):
    """As Claude Code matches it: * is any text. The other characters stand for themselves."""
    rules = [r[len(tool) + 1:-1] for r in PERMISSIONS[kind] if r.startswith(tool + "(")]
    return any(fnmatch.fnmatchcase(command, re.sub(r"([\[?])", r"[\1]", r)) for r in rules)


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_deleting_asks_but_a_preview_does_not(tool):
    deletes = [c for c in GUARDED if c.split()[-1] == "delete"]
    assert len(deletes) == 3
    for c in deletes:
        for start in (".venv/bin/python -m trilium_ai_toolkit", ".venv\\Scripts\\python -m trilium_ai_toolkit", "trilium-ai-toolkit"):
            assert hit("ask", tool, f"{start} {c} abc --version v --confirm plan") and hit("ask", tool, f"{start} {c} --confirm=plan abc --version v")
            assert not hit("ask", tool, f"{start} {c} abc --version v")
    assert not hit("ask", tool, "python -m trilium_ai_toolkit notes rename abc A B --confirm plan")


def test_an_option_has_to_be_written_in_full(capsys):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["notes", "delete", "abc", "--version", "v", "--conf", "plan"])
    assert "--conf" in capsys.readouterr().err


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_other_rules(tool):
    for c in ("TRILIUM_RAW_WRITES=1 python -m trilium_ai_toolkit etapi note delete abc", "cp draft.toml trilium-rules.toml", "python tests/live.py", "python tests\\live.py --clean"):
        assert hit("ask", tool, c), c
    for c in ("cat ../trilium-data/document.db", "ls ../trilium-data", "echo $TRILIUM_ETAPI_TOKEN"):
        assert hit("deny", tool, c), c
    for c in ("python -m pytest -q", "git diff src/trilium_ai_toolkit/etapi/client.py", "python -m trilium_ai_toolkit etapi app-info", "python -m trilium_ai_toolkit notes backup --name x"):
        assert not hit("ask", tool, c) and not hit("deny", tool, c), c
    assert hit("deny", "Bash", "curl -s $TRILIUM_URL/etapi/notes/root") and hit("deny", "PowerShell", "Invoke-RestMethod http://localhost:8080/etapi/notes/root")


def test_the_rules_name_no_folder_of_a_user():
    assert not re.search(r"/home/|/Users/|[A-Za-z]:[\\/]", read(ROOT / ".claude/settings.json"))


def test_the_users_rules_stay_out_of_git():
    if not (ROOT / ".git").exists():
        pytest.skip("not a git repository")
    try:
        listed = subprocess.run(["git", "ls-files", "trilium-rules.toml"], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        pytest.skip("git isn't installed")
    assert listed.stdout.strip() == ""
