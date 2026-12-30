"""Records that go under a day, making notes of the taxonomy, and templates given out one level further down."""
import argparse
import json
from datetime import datetime

import pytest

from fake_trilium import DAY_RULES, EXAMPLE, watched
from trilium_ai_toolkit.etapi import EtapiClient
from trilium_ai_toolkit.notes import cli as notes_cli
from trilium_ai_toolkit.notes import version, writing

PARSER = argparse.ArgumentParser()
notes_cli.register(PARSER.add_subparsers())
RULES = EXAMPLE.read_text(encoding="utf-8") + DAY_RULES


@pytest.fixture
def lib(rules_path, monkeypatch):
    f = watched()
    rules_path.write_text(RULES, encoding="utf-8")
    monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: f))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 3, 4, 7, 5, 59)

    monkeypatch.setattr(writing, "datetime", Clock)
    return f


@pytest.fixture
def go(lib, capsys):
    def run(*argv):
        notes_cli.run(PARSER.parse_args(["notes", *map(str, argv)]))
        return json.loads(capsys.readouterr().out)

    return run


@pytest.fixture
def refused(lib, go):
    def check(why, *argv):
        before = lib.state(), len(lib.backups)
        out = go(*argv)
        assert why in out.get("stopped", ""), out
        assert (lib.state(), len(lib.backups)) == before

    return check


@pytest.fixture
def on(lib, go):
    """A command on an existing note, with its version."""
    return lambda command, i, *argv: go(command, i, "--version", version(lib.get_note(i)), *argv)


SEE = ["create", "--type", "sighting", "--set", "heads=1", "--set"]


# -- records under a day ----------------------------------------------------------------------------------

def test_a_record_goes_under_its_day(lib, go):
    out = go(*SEE, "bird=Crane", "--date", "2026-02-02", "--time", "09:10")
    assert out["created"]["path"] == "Library > Birds > 2026-02-02 Birds > Crane 09:10" and "alsoCreated" not in out
    assert out["created"]["fields"] == {"seen": "2026-02-02", "at": "09:10", "heads": "1", "bird": "Crane"}
    assert go(*SEE, "bird=Crane", "--date", "2026-02-01", "--parent", "01")["created"]["title"] == "Crane"  # no time is made up


def test_a_missing_day_is_made_once(lib, go):
    before = lib.state()
    preview = go(*SEE, "bird=Wren", "--dry-run")
    assert preview["wouldAlsoCreate"] == preview["in"] == "Library > Birds > 2026-03-04 Birds" and lib.state() == before
    out = go(*SEE, "bird=Wren")
    day = out["alsoCreated"]
    assert day["title"] == "2026-03-04 Birds" and day["fields"] == {"seen": "2026-03-04"} and out["created"]["path"].endswith("2026-03-04 Birds > Wren 07:05")
    assert [a["value"] for a in lib.n[out["created"]["id"]]["attributes"] if a["name"] == "template"] == ["tSighting"]
    assert "alsoCreated" not in go(*SEE, "bird=Crane") and lib.n[day["id"]]["childNoteIds"] and len(lib.n[day["id"]]["childNoteIds"]) == 2
    assert go("find", "--type", "sighting", "--where", "bird=Wren")["count"] == 3  # across days


@pytest.mark.parametrize("step", ["heads", "bird", "at"])
def test_a_failure_leaves_neither_record_nor_day(lib, go, step):
    before = lib.state()
    lib.fail_on = step
    assert "stopped" in go(*SEE, "bird=Wren") and lib.state() == before


def test_a_day_is_not_made_when_the_record_is_refused(lib, refused, rules_path):
    refused("at least one of heads, minutes", "create", "--type", "sighting", "--set", "bird=Wren")
    refused("needs bird", "create", "--type", "sighting", "--set", "heads=1")
    refused("is not one of", *SEE, "bird=Dodo")
    refused("not a valid date", *SEE, "bird=Wren", "--date", "2026-2-1")
    refused("doesn't belong", *SEE, "bird=Wren", "--parent", "birds")
    refused("has the date 2026-02-01", *SEE, "bird=Wren", "--parent", "01")
    rules_path.write_text(RULES + "\n[protect.birds]\nreason = 'closed'\nsubtrees = ['birds']\nblocks = ['create']\n", encoding="utf-8")
    refused("protect.birds", *SEE, "bird=Wren")
    refused("protect.birds", *SEE, "bird=Wren", "--date", "2026-02-01")


def test_two_notes_for_one_day_need_a_choice(lib, go, refused):
    lib.add("again", "birds", "Second", ("relation", "template", "tWatch"), ("relation", "child:template", "tSighting"), ("label", "seen", "2026-02-01"))
    refused("There are 2 notes for 2026-02-01", *SEE, "bird=Crane", "--date", "2026-02-01")
    assert go(*SEE, "bird=Crane", "--date", "2026-02-01", "--parent", "again")["created"]


def test_a_day_that_would_not_give_out_the_type_is_refused(lib, refused):
    lib.n["birds"]["attributes"] = [a for a in lib.n["birds"]["attributes"] if a["name"] != "child:child:template"]
    refused("--home-below", *SEE, "bird=Wren")
    lib.add("odd", "root", "2026-03-04 Birds")
    lib.attach("birds", "relation", "child:child:template", "tSighting")
    refused("look at it first", *SEE, "bird=Wren")


def test_titles_are_unique_in_the_day_only(lib, go, on, refused):
    refused("tSighting.unique_in_parent", *SEE, "bird=Wren", "--date", "2026-02-01", "--time", "08:00")
    made = go(*SEE, "bird=Wren", "--date", "2026-02-01", "--time", "08:01")["created"]
    assert "unique_in_parent" in on("update", made["id"], "--set", "at=08:00")["stopped"]
    assert on("update", made["id"], "--set", "bird=Crane")["note"]["title"] == "Crane 08:01"
    refused("titles.unique", "create", "--type", "poem", "--title", "Wren 08:00")  # every other title stays unique everywhere
    refused("titles.unique", "create", "--type", "watch", "--date", "2026-02-01")


def test_the_date_follows_the_day(lib, go, on):
    before = lib.state()
    assert "use move" in on("update", "wren01", "--set", "seen=2026-02-02")["stopped"]
    assert "1 note(s) under it" in on("update", "01", "--set", "seen=2026-02-05")["stopped"]
    assert "already a note titled" in on("move", "wren01", "--to", "02")["stopped"] and lib.state() == before
    assert on("update", "wren01", "--set", "at=08:30")["note"]["title"] == "Wren 08:30"
    assert "can't be under another day" in on("clone", "wren01", "--to", "02")["stopped"]

    preview = on("move", "wren01", "--to", "02")
    assert preview["alsoChanges"] == ["seen: 2026-02-01 -> 2026-02-02"]
    moved = on("move", "wren01", "--to", "02", "--confirm", preview["plan"])
    assert "stopped" not in moved and lib.n["wren01"]["parentNoteIds"] == ["02"]
    assert go("read", "wren01")["fields"]["seen"] == "2026-02-02" and lib.n["wren01"]["title"] == "Wren 08:30"
    assert on("update", "01", "--set", "seen=2026-02-05")["note"]["title"] == "2026-02-05 Birds"  # empty now


def test_a_wrong_date_can_be_put_right(lib, on):
    lib.add("byHand", "01", "new note", ("relation", "template", "tSighting"), ("label", "seen", "2026-01-31"), ("label", "bird", "Crane"), ("label", "heads", "1"))
    assert "2026-02-01" in on("update", "byHand", "--set", "heads=2")["stopped"]
    assert on("update", "byHand", "--set", "seen=2026-02-01")["note"]["title"] == "Crane"


def test_a_deleted_record_and_day_come_back(lib, go):
    for i, only in (("wren01", ()), ("02", ("--with-children",))):
        argv = ["delete", i, "--version", version(lib.get_note(i)), *only]
        before = lib.state()
        assert "stopped" not in go(*argv, "--confirm", go(*argv)["plan"]) and i not in lib.n
        out = go("undelete", i, "--confirm", go("undelete", i)["plan"])
        assert "stopped" not in out and lib.state() == before


def test_a_record_does_not_come_back_to_a_day_with_another_date(lib, go, on):
    argv = ["delete", "wren01", "--version", version(lib.get_note("wren01"))]
    go(*argv, "--confirm", go(*argv)["plan"])
    on("update", "01", "--set", "seen=2026-02-09")
    before = lib.state()
    assert "2026-02-09" in go("undelete", "wren01", "--confirm", go("undelete", "wren01")["plan"])["stopped"] and lib.state() == before


def test_rename_keeps_to_the_day(lib, go):
    lib.add("a", "01", "Note A", ("relation", "template", "tSighting"))
    assert "types.tSighting.record.title" in go("rename", "a", "Note A", "Wren 08:00")["stopped"]


def test_lists_stay_short(lib, go):
    kinds = go("types")["types"]
    assert kinds["sighting"]["homes"] == [] and kinds["sighting"]["homesOfType"] == {"watch": 2} and kinds["sighting"]["record"]["goesUnder"] == "watch"
    assert kinds["sighting"]["fields"]["bird"] == ["Wren", "Crane"] and kinds["watch"]["homes"][0]["id"] == "birds"
    lines = go("tree", "--under", "birds")["tree"]
    assert len(lines) == 3 and {x.strip() for x in lines[1:]} == {"+ 2 of type watch", "+ 2 of type sighting"}


@pytest.mark.parametrize("old, new, why", [
    ("unique_in_parent = true", "", "should hold {date}"),
    ('day_type = "tWatch"', 'day_type = "tPoem"', "types.tSighting.record.day_type"),
    ('day_type = "tWatch"', 'day_type = "tSighting"', "types.tSighting.record.day_type"),
    ('day_type = "tWatch"', "day_type = 3", "types.tSighting.record.day_type"),
])
def test_day_rules_that_dont_hold(go, rules_path, old, new, why):
    assert old in RULES
    rules_path.write_text(RULES.replace(old, new), encoding="utf-8")
    out = go("rules", "show")
    assert not out.get("holds") and why in json.dumps(out), out


def test_show_names_the_day(go):
    shown = go("rules", "show")
    assert shown["holds"] and any(t.get("record", {}).get("dayType") == "Watch (tWatch)" and t["uniqueInParent"] for t in shown["types"].values())


# -- notes of the taxonomy ----------------------------------------------------------------------------------

LEVELS = RULES.replace('taxonomy_labels = ["shelf"]', 'taxonomy_labels = ["hall", "shelf", "tray"]') .replace('note_type = "book"', 'note_type = "render"') + "\n[taxonomy.under]\nclubs = 'text'\n"


def test_category_create(lib, go, rules_path):
    rules_path.write_text(LEVELS, encoding="utf-8")
    argv = ["category", "create", "--title", "Old Maps", "--level", "tray", "--under", "fiction", "--label", "iconClass=bx bx-map", "--label", "sorted="]
    before = lib.state()
    preview = go(*argv)
    assert lib.state() == before and preview["noteType"] == "render" and preview["in"] == "Library > Fiction"
    made = lib.n[go(*argv, "--confirm", preview["plan"])["created"]]
    assert made["type"] == "render" and made["parentNoteIds"] == ["fiction"]
    assert [(a["name"], a["value"], a["isInheritable"]) for a in made["attributes"]] == [("tray", "old-maps", True), ("iconClass", "bx bx-map", False), ("sorted", "", False)]
    argv = ["category", "create", "--title", "Monday Club", "--level", "tray", "--under", "clubs"]
    assert go(*argv)["noteType"] == "text"
    argv = ["category", "create", "--title", "West", "--level", "hall", "--under", "root"]
    assert "created" in go(*argv, "--confirm", go(*argv)["plan"])


def test_category_refuses(lib, go, refused, rules_path):
    rules_path.write_text(LEVELS, encoding="utf-8")
    make = lambda level, under, *more, title="New": ["category", "create", "--title", title, "--level", level, "--under", under, *more]
    refused("Only a hall", *make("shelf", "root"))
    refused("is a shelf, so a shelf", *make("shelf", "fiction"))
    refused("is a shelf, so a hall", *make("hall", "fiction"))
    refused("not a level", *make("drawer", "fiction"))
    refused("not part of the taxonomy", *make("tray", "sea"))
    refused("areas.system", *make("tray", "moulds"))
    refused("of type Book", *make("tray", "novels"))
    refused("titles.unique", *make("tray", "fiction", title="lamp"))
    refused("can't be empty", *make("tray", "fiction", title=" "))
    for label in ("shelf=x", "template=", "label:x=text", "child:template=x"):
        refused("can't be set here", *make("tray", "fiction", "--label", label))
    refused("not what was previewed", *make("tray", "fiction", "--confirm", "x"))
    argv = make("tray", "fiction", "--label", "color=red")
    plan, before = go(*argv)["plan"], lib.state()
    lib.fail_on = "color"
    assert "was removed" in go(*argv, "--confirm", plan)["stopped"] and lib.state() == before


# -- templates given out further down -------------------------------------------------------------------------

def test_home_below(lib, go, refused):
    out = go("template", "create", "--title", "Page", "--home-below", "clubs")
    assert "stopped" not in out
    assert ("relation", "child:child:template") in {(a["type"], a["name"]) for a in lib.n["clubs"]["attributes"]}
    refused("already gives out a template to the notes under", "template", "create", "--title", "Leaf", "--home-below", "clubs")
    new = next(i for i, n in lib.n.items() if n["title"] == "Page")
    changed = go("template", "update", new, "--version", version(lib.get_note(new)), "--remove-home-below", "clubs")
    assert "stopped" not in changed and not any(a["name"] == "child:child:template" for a in lib.n["clubs"]["attributes"])
    refused("doesn't give out", "template", "update", new, "--version", version(lib.get_note(new)), "--remove-home-below", "clubs")
