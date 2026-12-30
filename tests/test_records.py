"""Dated records, field definitions, the tree and the list of types, against an in-memory Trilium."""
import argparse
import json
from datetime import datetime

import pytest

from fake_trilium import EXAMPLE, library
from trilium_ai_toolkit.etapi import EtapiClient
from trilium_ai_toolkit.notes import cli as notes_cli
from trilium_ai_toolkit.notes import version, writing

PARSER = argparse.ArgumentParser()
notes_cli.register(PARSER.add_subparsers())


@pytest.fixture
def lib(rules_path, monkeypatch):
    f = library()
    rules_path.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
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
def change(lib, go):
    return lambda i, *argv: go("update", i, "--version", version(lib.get_note(i)), *argv)


def log(go, *argv):
    return go("create", "--type", "diary", *argv)


# -- records ----------------------------------------------------------------------------------------------

def test_a_day_can_have_several_records(lib, go):
    first = log(go, "--set", "rain=2", "--set", "warmth=14")["created"]
    assert first["title"] == "2026-03-04 07:05" and first["fields"] == {"day": "2026-03-04", "hour": "07:05", "rain": "2", "warmth": "14"}
    assert first["path"] == "Library > Diaries > 2026-03-04 07:05" and lib.text[first["id"]] == ""  # the values are only in the fields
    assert log(go, "--time", "21:30", "--set", "rain=0")["created"]["title"] == "2026-03-04 21:30"
    assert log(go, "--date", "2026-03-04", "--set", "rain=0")["created"]["fields"] == {"day": "2026-03-04", "rain": "0"}  # no time is made up
    assert go("find", "--type", "diary", "--where", "day=2026-03-04", "--where", "rain<1")["count"] == 2


def test_records_refuse(lib, refused, change):
    make = ["create", "--type", "diary", "--set", "rain=1"]
    refused("give the --date and --time", *make, "--date", "2026-01-06", "--time", "07:45")
    refused("leave out --title", *make, "--title", "X")
    refused("--date and --time instead", *make, "--set", "hour=08:00")
    refused("not a valid date", *make, "--date", "2026-1-6")
    for time in ("7:45", "24:00", "07:60", "07:45:00"):
        refused("not a valid time (use HH:MM", *make, "--time", time)
    refused("at least one of rain, warmth", "create", "--type", "diary", "--set", "tag=x")
    refused("isn't one", "create", "--type", "poem", "--title", "X", "--time", "08:00")
    refused("Give a --title", "create", "--type", "poem")
    assert "needs day" in change("day2", "--unset", "day")["stopped"]
    assert "at least one of" in change("day1", "--unset", "rain")["stopped"]
    assert "of the same moment" in change("day1", "--set", "day=2026-01-06", "--set", "hour=07:45")["stopped"]


def test_the_title_follows_the_date_and_time(lib, change):
    assert change("day1", "--set", "hour=22:10")["note"]["title"] == "2026-01-05 22:10"
    assert change("day1", "--set", "day=2026-01-04", "--unset", "hour")["note"]["title"] == "2026-01-04"
    assert "title" not in str(change("day2", "--set", "rain=5", "--unset", "warmth")["changed"])
    lib.add("byHand", "diary", "new note", ("relation", "template", "tDiary"), ("label", "rain", "1"))  # a row the user added
    assert "needs day" in change("byHand", "--set", "rain=2")["stopped"]
    assert change("byHand", "--set", "day=2026-02-01")["note"]["title"] == "2026-02-01"


def test_a_title_can_name_a_field(lib, go, rules_path, change):
    rules_path.write_text(EXAMPLE.read_text(encoding="utf-8").replace('title = "{date} {time}" ', 'title = "{date} {time} at {warmth}" '), encoding="utf-8")
    made = log(go, "--set", "warmth=9")["created"]
    assert made["title"] == "2026-03-04 07:05 at 9" and "needs warmth" in log(go, "--set", "rain=9")["stopped"]
    assert change(made["id"], "--set", "warmth=8")["note"]["title"] == "2026-03-04 07:05 at 8"


def test_records_can_go_under_a_note_of_another_kind(lib, go):
    """As sets go under a workout: the place gives out the type one level further down."""
    lib.attach("series", "relation", "child:child:template", "tDiary")
    lib.n["series"]["attributes"] = [a for a in lib.n["series"]["attributes"] if a["value"] != "tChapter"]
    for name, rule in (("day", "single,date"), ("hour", "single,time"), ("rain", "single,number")):
        lib.attach("series", "label", f"label:{name}", rule, True)
    trip = lib.create_note("series", "Trip")["note"]["noteId"]
    assert log(go, "--parent", trip, "--set", "rain=1")["created"]["path"] == "Library > Series > Trip > 2026-03-04 07:05"


# -- field set ----------------------------------------------------------------------------------------------

def test_field_set(lib, go):
    argv = ["field", "set", "novels", "state", "--options", "wanted;owned;50% off, lent", "--alias", "State, now"]
    before = lib.state()
    preview = go(*argv)
    assert lib.state() == before and not lib.backups and preview["notesWithAValue"] == 3
    assert preview["to"] == "promoted,alias=State%2C now,single,select,options=wanted;owned;50%25 off%2C lent"
    out = go(*argv, "--confirm", preview["plan"])
    assert "before-field" in out["backup"] and go("types")["types"]["book"]["fields"]["state"] == ["wanted", "owned", "50% off, lent"]
    assert go("update", "sea", "--version", version(lib.get_note("sea")), "--set", "state=50% off, lent")["changed"]

    argv = ["field", "set", "novels", "pages", "--type", "number", "--decimals", "1"]
    go(*argv, "--confirm", go(*argv)["plan"])
    new = lib.n["novels"]["attributes"][-1]
    assert (new["name"], new["value"], new["isInheritable"]) == ("label:pages", "promoted,single,number,precision=1", True)
    argv = ["field", "set", "novels", "pages", "--hide"]
    assert go(*argv, "--confirm", go(*argv)["plan"])["to"] == "single,number,precision=1" and "unchanged" in go(*argv)
    argv = ["field", "set", "novels", "author", "--type", "note", "--several"]
    go(*argv, "--confirm", go(*argv)["plan"])
    assert go("types")["types"]["book"]["fields"]["author"] == "note, several values" and lib.n["novels"]["attributes"][-1]["name"] == "relation:author"


def test_field_set_refuses(lib, go, refused):
    for why, *argv in (("3 existing value(s) don't fit", "novels", "state", "--options", "lost"), ("don't fit", "novels", "rating", "--type", "date"), ("neither", "sea", "x", "--type", "text"),
                       ("areas.top", "root", "x", "--type", "text"), ("areas.system", "tBase", "tag", "--single"), ("camelCase", "novels", "Page-count", "--type", "number"),
                       ("meaning of its own", "novels", "shelf", "--type", "text"), ("needs --type", "novels", "pages"), ("from another note", "poems", "tag", "--hide"),
                       ("can't become the other", "novels", "sequelTo", "--type", "text"), ("needs its choices", "novels", "kind", "--type", "select"),
                       ("only for a select", "novels", "rating", "--options", "a;b"), ("only for a number", "novels", "read", "--decimals", "1"),
                       ("rules would no longer hold", "diary", "hour", "--type", "text")):
        if argv[:2] == ["poems", "tag"]:
            lib.attach("fiction", "label", "label:tag", "multi,text", True)
        refused(why, "field", "set", *argv)
    lib.attach("novels", "label", "label:tag", "multi,text", True)
    refused("'The Sea Road' has 2 values", "field", "set", "novels", "tag", "--single")
    plan = go("field", "set", "novels", "rating", "--decimals", "2")["plan"]
    lib.attach("sea", "label", "read", "2026-01-01")
    lib.n["novels"]["attributes"] = [{**a, "value": "single,number"} if a["name"] == "label:rating" else a for a in lib.n["novels"]["attributes"]]
    refused("not what was previewed", "field", "set", "novels", "rating", "--decimals", "2", "--confirm", plan)


def test_field_refusal_never_shows_the_value(lib, go):
    lib.attach("lamp", "label", "read", "private words")
    assert "private" not in go("field", "set", "novels", "read", "--type", "date", "--alias", "Read on")["stopped"]


def test_fields_of_a_listed_note_stay_on_it(lib, go, rules_path):
    rules_path.write_text(EXAMPLE.read_text(encoding="utf-8").replace("defined_on = []", 'defined_on = ["club1"]'), encoding="utf-8")
    argv = ["field", "set", "club1", "founded", "--type", "date"]
    go(*argv, "--confirm", go(*argv)["plan"])
    assert not lib.n["club1"]["attributes"][-1]["isInheritable"]
    assert go("types")["notesWithOwnFields"] == [{"id": "club1", "path": "Library > Clubs > Tuesday Club", "fields": {"open": "boolean", "founded": "date"}}]


# -- tree and types -------------------------------------------------------------------------------------------

def test_tree(lib, go):
    lib.add("loose", "root", "Loose Page")
    lines = go("tree")["tree"]
    assert lines[0] == "Library [root] (render)" and "  Loose Page [loose]" in lines and not any("Machinery" in x or "2026-01" in x for x in lines)
    at = lines.index("    Novels [novels] (shelf, book, new notes are of type book)")
    assert lines[at + 1] == "      + 3 of type book" and "      + 2 of type poem" in lines and "    + 2 of type diary" in lines
    assert any("Moulds" in x for x in go("tree", "--system")["tree"])
    assert go("tree", "--under", "clubs")["tree"] == [
        "Clubs [clubs] (shelf, book)", "  Tuesday Club [club1] (shelf, new notes are of type memo)", "    + 1 of type memo", "  Sunday Club [club2] (shelf, new notes are of type memo)"]


def test_tree_shows_what_is_inside_a_note_of_a_type(lib, go):
    lib.add("inner", "ode", "Drafts", ("label", "shelf", "drafts"))
    assert "      Ode [ode]" in go("tree")["tree"] and "        Drafts [inner] (shelf)" in go("tree")["tree"]


def test_types_say_what_they_mean(lib, go):
    found = go("types")["types"]
    assert found["diary"]["meaning"] == "rain is in millimetres." and found["diary"]["record"] == {"title": "{date} {time}", "needsOneOf": ["rain", "warmth"]}
    assert found["diary"]["fields"]["hour"] == "time" and found["book"]["fetches"] == "Book" and "meaning" not in found["poem"]
    lib.attach("novels", "label", "label:price", "single,number,precision=2", True)
    assert go("types")["types"]["book"]["fields"]["price"] == "number, 2 decimals"
