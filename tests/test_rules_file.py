"""trilium-rules.toml: loading, checking, what it allows and its copy in Trilium. The same tests run on two unrelated sets of notes."""
import argparse
import importlib
import json
import re
from types import SimpleNamespace

import pytest

from fake_trilium import BAND_RULES, EXAMPLE, band, library
from trilium_ai_toolkit import cli, paths
from trilium_ai_toolkit.etapi import EtapiClient
from trilium_ai_toolkit.notes import Stop, rules_file
from trilium_ai_toolkit.notes import cli as notes_cli

PARSER = argparse.ArgumentParser()  # building it takes most of the time of a call, so only once
notes_cli.register(PARSER.add_subparsers())

LIBRARY = dict(
    notes=library, text=EXAMPLE.read_text(encoding="utf-8"), system="machinery", type="book", template="tBook", top_note="Library",
    make=["--type", "book", "--title", "Tide", "--set", "state=owned"], lacks=(["--type", "book", "--title", "Tide"], "types.tBook.required"),
    taken=["--type", "book", "--title", "LAMP", "--set", "state=owned"], free=("lamp", "rating=3"), required=("lamp", "state"),
    refused=[("poems", "update", "protect.drawn-pages"), ("novels", "delete", "protect.tables"), ("club1", "delete", "protect.shelves"), ("clubs", "update", "protect.shelf-text"),
             ("tBook", "update", "areas.system"), ("root", "delete", "areas.top")],
    record=("day1", "types.tDiary.record.title", "rain=4", "rain", "2026-01-05", "2026-01-07"))
BAND = dict(
    notes=band, text=BAND_RULES, system="backstage", type="gig", template="pGig", top_note="Band",
    make=["--type", "gig", "--title", "Tide", "--set", "venue=pier", "--set", "fee=9"], lacks=(["--type", "gig", "--title", "Tide", "--set", "fee=9"], "types.pGig.required"),
    taken=["--type", "gig", "--title", "ATTIC night", "--set", "venue=pier", "--set", "fee=9"], free=("attic", "fee=60"), required=("attic", "venue"),
    refused=[("deal", "update", "protect.contracts"), ("contracts", "delete", "protect.contracts"), ("gigs", "delete", "protect.sections"),
             ("pGig", "update", "areas.system"), ("root", "delete", "areas.top")],
    record=("p1", "types.pPractice.record.title", "drums=3", "drums", "2026-01-05 Practice", "2026-01-07 Practice"))


@pytest.fixture(params=[LIBRARY, BAND], ids=["library", "band"])
def world(request, rules_path, monkeypatch, capsys):
    """One set of notes with its rules in place, worked on through the command line."""
    w = SimpleNamespace(**request.param)
    w.trilium = w.notes()
    monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: w.trilium))
    w.use = lambda text: rules_path.write_text(text, encoding="utf-8")

    def go(*argv):
        code = notes_cli.run(PARSER.parse_args(["notes", *argv]))
        out = json.loads(capsys.readouterr().out)
        assert code == int("stopped" in out or out.get("holds") is False)
        return out

    w.go = go
    w.version = lambda i: go("read", i)["version"]
    w.use(w.text)
    return w


def blocked(w, why):
    """Every command that changes something refuses, and reading still works."""
    before = w.trilium.writes
    i, value = w.free
    for argv in (["create", *w.make], ["update", i, "--version", "x", "--set", value], ["rename", i, "a", "b"], ["delete", i, "--version", "x"],
                 ["template", "create", "--title", "X"], ["template", "update", w.template, "--version", "x"], ["template", "delete", w.template, "--version", "x"],
                 ["rules", "create-copy"]):
        out = w.go(*argv)
        assert why in out["stopped"] + out.get("rulesWarning", ""), argv
    for argv in (["find", "--type", w.type], ["read", i], ["types"]):
        out = w.go(*argv)
        assert "stopped" not in out and "read but not changed" in out["rulesWarning"] and why in out["rulesWarning"]
    assert w.trilium.writes == before


# -- rules that hold ------------------------------------------------------------------------------------

def test_rules_in_the_file_are_enforced(world):
    made = world.go("create", *world.make)["created"]
    assert world.trilium.n[made["id"]]["title"] == "Tide" and "rulesWarning" not in world.go("types")
    i, value = world.free
    assert world.go("update", i, "--version", world.version(i), "--set", value)["changed"]
    argv, rule = world.lacks
    assert rule in world.go("create", *argv[:3], "Other", *argv[4:])["stopped"]
    assert "titles.unique" in world.go("create", *world.taken)["stopped"]
    i, name = world.required
    assert f"types.{world.template}.required" in world.go("update", i, "--version", world.version(i), "--unset", name)["stopped"]
    for i, operation, rule in world.refused:
        assert f"(rule {rule})" in world.go("read", i)[f"cant{operation.title()}"]
        argv = ["--title", "X"] if operation == "update" else []
        assert f"(rule {rule})" in world.go(operation, i, "--version", world.version(i), *argv)["stopped"]


def test_records_are_titled_by_the_rules(world):
    old, rule, value, name, title, new = world.record
    kind, field = world.go("read", old)["type"], next(f for f, v in world.go("read", old)["fields"].items() if v == "2026-01-05")
    assert "already" in world.go("create", "--type", kind, "--date", "2026-01-05", "--set", value)["stopped"]
    made = world.go("create", "--type", kind, "--date", "2026-01-07", "--set", value)["created"]
    assert made["title"] == new and made["fields"] == {field: "2026-01-07", name: value.split("=")[1]}
    for argv in (["update", old, "--version", world.version(old), "--title", "X"], ["rename", old, "2026-01-05", "2026-01-08"], ["create", "--type", kind, "--title", "X"]):
        assert rule in world.go(*argv)["stopped"], argv
    assert "record.needs_one_of" in world.go("update", old, "--version", world.version(old), "--unset", name)["stopped"]
    assert "record.needs_one_of" in world.go("create", "--type", kind, "--date", "2026-01-09")["stopped"]
    assert world.go("update", old, "--version", world.version(old), "--set", f"{field}=2026-01-08")["note"]["title"] == title.replace("05", "08")


def test_show(world):
    out = world.go("rules", "show")
    assert out["holds"] and out["problems"] == [] and out["areas"]["top"] == f"{world.top_note} (root)"
    assert all(g["matches"] for g in out["protect"].values()) and out["warnings"] == []
    assert any(t["meaning"] for t in out["types"].values()) and any("record" in t for t in out["types"].values())


def test_titles_may_repeat_in_exempt_areas(world):
    w = world
    if w.system == "backstage":  # exempt, but not protected
        assert w.go("create", "--type", "song", "--title", "Attic Night", "--parent", "demos")["created"]
        assert "titles.unique" in w.go("create", "--type", "song", "--title", "Gigs", "--parent", "songs")["stopped"]
    assert w.go("create", *w.make[:3], w.trilium.n[w.template]["title"], *w.make[4:])["created"]  # only a template has this title


# -- rules that don't hold --------------------------------------------------------------------------------

def test_missing_file_blocks_every_change(world, rules_path):
    rules_path.unlink()
    blocked(world, "no rules file")


@pytest.mark.parametrize("change, why", [
    (lambda t: t + "\n[oops", "not valid TOML"),
    (lambda t: re.sub(r'(?m)^note_type = .*$', "", re.sub(r"(?m)^\[taxonomy\]$", "", t)) + "\n[taxonomy]\nnote_type = 'canvas'\n", "taxonomy.note_type: should be one of render"),
    (lambda t: t + "\n[taxonomy.under]\nroot = 'canvas'\n", "taxonomy.under.root: should be one of render"),
    (lambda t: t + "\n[taxonomy.under]\nnowhere = 'text'\n", "taxonomy.under: there is no note 'nowhere'"),
    (lambda t: "", "areas: missing"),
    (lambda t: t.replace("[areas]", "[area]"), "area: unknown setting"),
    (lambda t: re.sub(r"(?m)^system = .*$", "", t), "areas.system: missing"),
    (lambda t: re.sub(r"(?m)^unique = .*$", 'unique = "yes"', t), "titles.unique: should be true or false"),
    (lambda t: t + "\n[protect.x]\nreason = 'r'\nblocks = ['updaet']\nnotes = ['root']\n", "protect.x.blocks: unknown operation updaet"),
    (lambda t: t + "\n[protect.x]\nreason = 'r'\nblocks = []\nnotes = ['root']\n", "protect.x.blocks: empty"),
    (lambda t: t + "\n[protect.x]\nreason = 'r'\nblocks = ['delete']\nunless_types = ['text']\n", "protect.x: protects nothing"),
    (lambda t: t + "\n[protect.x]\nblocks = ['delete']\nnotes = 'root'\n", "protect.x.reason: missing"),
    (lambda t: t + "\n[types.x]\nrequire = ['a']\n", "types.x.require: unknown setting"),
    (lambda t: t + "\n[types.x.daily_log]\n", "types.x.daily_log: unknown setting"),
    (lambda t: t + "\n[types.x.record]\ndate_field = 'd'\ntitle = 'Log'\n", "types.x.record.title: should hold {date}"),
    (lambda t: t + "\n[types.x.record]\ndate_field = 'd'\ntitle = '{date} {'\n", "types.x.record.title: should hold {date}"),
    (lambda t: t + "\n[types.x.record]\ndate_field = 'd'\ntitle = '{date} {time}'\n", "types.x.record: time_field and {time}"),
    (lambda t: t + "\n[types.x.web]\nkind = 'Book'\nfields = {a = 1}\n", "types.x.web.fields"),
    (lambda t: t + "\n[types.x.web]\nkind = 'Book'\nfields = {}\n", "types.x.web.fields"),
    # these are valid, but don't fit the notes
    (lambda t: re.sub(r'(?m)^top = "root"', 'top = "gone"', t), "areas.top: there is no note 'gone'"),
    (lambda t: re.sub(r'(?m)^system = "\w+"', 'system = "gone"', t), "areas.system: there is no note 'gone'"),
    (lambda t: t + "\n[protect.x]\nreason = 'r'\nblocks = ['delete']\nsubtrees = ['gone']\n", "protect.x: there is no note 'gone'"),
    (lambda t: t + "\n[types.gone]\n", "types: there is no note 'gone'"),
    (lambda t: t + "\n[types.root]\n", "is not a template"),
])
def test_broken_rules_block_every_change(world, change, why):
    world.use(change(world.text))
    blocked(world, why)


def test_fields_named_in_the_rules_have_to_exist(world):
    world.use(world.text.replace(f"[types.{world.template}]\nrequired = [", f'[types.{world.template}]\nrequired = ["nope", '))
    blocked(world, f"types.{world.template}.required: this type has no field 'nope'")
    world.use(re.sub(r"(?m)^date_field = .*$", 'date_field = "nope"', world.text))
    blocked(world, "record.date_field: this type has no field 'nope'")
    world.use(re.sub(r"(?m)^date_field = .*$", f'date_field = "{world.record[3]}"', world.text))
    blocked(world, f"record.date_field: '{world.record[3]}' is not a field for one date")


def test_every_problem_is_listed_at_once():
    with pytest.raises(Stop) as e:
        rules_file.parse("[areas]\ntop = ''\n[titles]\nunique = 1\n")
    assert all(p in str(e.value) for p in ("areas.top", "areas.system: missing", "titles.unique", "fields: missing", "protect: missing"))


def test_show_reports_problems_and_checks_drafts(world, tmp_path):
    draft = tmp_path / "draft.toml"
    draft.write_text(world.text + "\n[protect.x]\nreason = 'r'\nblocks = ['delete']\nlabels = ['nobody']\ntypes = ['mindMap']\n", encoding="utf-8-sig")
    out = world.go("rules", "show", "--file", str(draft))
    assert out["holds"] and out["warnings"] == ["protect.x: no note has the label 'nobody'", "protect.x: no note is of type 'mindMap'"]
    draft.write_text(world.text + "\n[types.gone]\n", encoding="utf-8")
    out = world.go("rules", "show", "--file", str(draft))
    assert not out["holds"] and out["problems"] == ["types: there is no note 'gone'"]
    assert world.go("rules", "show")["holds"]  # the file in use is not affected


def test_no_setting_moves_the_file(monkeypatch, tmp_path):
    with monkeypatch.context() as m:
        m.setenv("TRILIUM_WORKSPACE", str(tmp_path))
        importlib.reload(paths)
        importlib.reload(rules_file)
        moved, path = paths.ROOT, rules_file.PATH
    importlib.reload(paths)
    assert moved == tmp_path and path == EXAMPLE.with_name("trilium-rules.toml")


def test_whole_command_line(world, rules_path, capsys):
    assert cli.main(["notes", "rules", "show"]) == 0 and json.loads(capsys.readouterr().out)["holds"]
    rules_path.unlink()
    assert cli.main(["notes", "create", *world.make]) == 1
    out = json.loads(capsys.readouterr().out)
    assert "No rules are loaded" in out["stopped"] and "no rules file" in out["rulesWarning"] and world.trilium.writes == 0


# -- the copy in Trilium ----------------------------------------------------------------------------------

def with_copy(text, note_id):
    text = re.sub(r"(?m)^# rules_copy.*\n", "", text)
    return text.replace("[areas]\n", f'[areas]\nrules_copy = "{note_id}"\n')


def test_backup_saves_the_rules_to_their_note(world):
    w = world
    out = w.go("backup", "--name", "before-x")
    assert re.fullmatch(r"backup-before-x-\d{4}-\d\d-\d\d-\d{6}\.db", out["backup"]) and "create-copy" in out["rulesCopy"] and w.trilium.writes == 0

    preview = w.go("rules", "create-copy")
    assert w.trilium.writes == 0 and "not what was previewed" in w.go("rules", "create-copy", "--confirm", "x")["stopped"]
    made = w.go("rules", "create-copy", "--confirm", preview["plan"])["created"]
    note = w.trilium.n[made]
    assert note["parentNoteIds"] == [w.system] and note["type"] == "code" and w.trilium.text[made] == w.text
    assert made in w.go("rules", "create-copy")["stopped"]  # not a second one

    text = with_copy(w.text, made)
    w.use(text)
    assert w.go("backup")["rulesCopy"] == "saved" and w.trilium.text[made] == text
    assert w.trilium.backups[-1][1][made] == text  # the backup already holds it
    assert w.go("backup")["rulesCopy"] == "already up to date"
    assert "already a note" in w.go("rules", "create-copy")["stopped"]
    assert "areas.system" in w.go("read", made)["cantUpdate"]


def test_backup_works_without_valid_rules_and_keeps_the_good_copy(world, rules_path):
    w = world
    w.trilium.add("copy", w.system, "Copy", type="code", mime="text/x-toml", content="good")
    w.use(with_copy(w.text, "copy") + "\n[types.gone]\n")
    assert "gone" in w.go("backup")["rulesCopy"]
    rules_path.unlink()
    out = w.go("backup")
    assert out["rulesCopy"].startswith("not saved") and out["rulesWarning"]
    assert w.trilium.text["copy"] == "good" and len(w.trilium.backups) == 2


def test_the_copy_never_overwrites_an_ordinary_note(world):
    i = world.free[0]
    old = world.trilium.text[i]
    for place in (i, world.template):
        world.use(with_copy(world.text, place))
        assert "rules_copy" in world.go("backup")["rulesCopy"]
        blocked(world, "areas.rules_copy")
    assert world.trilium.text[i] == old


def test_failed_copy_or_backup_is_reported(world):
    w = world
    w.trilium.add("copy", w.system, "Copy", type="code", mime="text/x-toml", content="old")
    w.use(with_copy(w.text, "copy"))
    w.trilium.fail_on = "content"
    assert "server error" in w.go("backup")["rulesCopy"] and len(w.trilium.backups) == 1
    w.trilium.fail_on = "backup"
    assert "The backup failed" in w.go("backup")["stopped"]
    assert "lowercase" in w.go("backup", "--name", "Not OK")["stopped"]
