"""The guarded note commands against an in-memory Trilium."""
import argparse
import json
import socket
import sys

import pytest

from fake_trilium import FakeTrilium, ids_in, library, rules
from trilium_ai_toolkit import cli
from trilium_ai_toolkit.etapi import EtapiClient, EtapiError
from trilium_ai_toolkit.notes import Guard, Stop, Tree, reading, templates, version, writing

COMMANDS = {(m, n): (getattr(m, f"{n}_arguments"), getattr(m, "list_templates" if n == "list" else n)) for m, names in (
    (reading, ("types", "find", "read")), (writing, ("create", "update", "rename", "delete")), (templates, ("list", "read", "create", "update", "delete"))) for n in names}


@pytest.fixture
def lib():
    return library()


@pytest.fixture
def md(tmp_path):
    def write(text):
        pytest.importorskip("markdown_it")
        pytest.importorskip("linkify_it")
        f = tmp_path / "body.md"
        f.write_text(text, encoding="utf-8")
        return f
    return write


def go(client, module, name, *argv, rules=rules()):
    arguments, action = COMMANDS[module, name]
    p = argparse.ArgumentParser()
    arguments(p)
    return action(client, p.parse_args([str(a) for a in argv]), rules)


def note(client, name, *argv, **kw):
    return go(client, reading if name in ("types", "find", "read") else writing, name, *argv, **kw)


def ver(client, i):
    return version(client.get_note(i))


def change(client, i, *argv, **kw):
    return note(client, "update", i, "--version", ver(client, i), *argv, **kw)


def remove(client, i, *argv, **kw):
    """Preview, then confirm with the plan."""
    v = ver(client, i)
    plan = note(client, "delete", i, "--version", v, **kw)["plan"]
    return note(client, "delete", i, "--version", v, "--confirm", plan, *argv, **kw)


def refused(client, call, match=None):
    before = client.writes
    with pytest.raises(Stop, match=match):
        call()
    assert client.writes == before


# -- rules ----------------------------------------------------------------------------------------------

def test_nothing_is_written_without_rules_that_hold(lib):
    calls = [("create", ["--type", "book", "--title", "X"]), ("update", ["sea", "--version", "x"]), ("rename", ["sea", "a", "b"]), ("delete", ["sea", "--version", "x"])]
    for bad, match in ((None, "No rules"), (rules(system="gone"), "system: there is no note 'gone'"), (rules(guards=(Guard("x", subtrees=("gone",)),)), "gone")):
        for name, argv in calls:
            refused(lib, lambda: note(lib, name, *argv, rules=bad), match)
        refused(lib, lambda: go(lib, templates, "create", "--title", "X", rules=bad), match)
    assert note(lib, "find", "--type", "book", rules=None)["count"] == 3  # reading still works
    with pytest.raises(ValueError):
        Guard("x", ("updaet",))


def test_protection_is_per_operation(lib):
    can = lambda i: [note(lib, "read", i)[k] is None for k in ("cantUpdate", "cantRename", "cantDelete")]
    assert can("sea") == [True, True, True]
    assert can("club1") == [True, True, False]  # a text note in the taxonomy
    assert can("novels") == can("poems") == can("clubs") == [False, True, False]
    assert can("tBook") == can("machinery") == can("root") == [False, False, False]


def test_a_note_also_placed_in_the_system_area_is_protected(lib):
    lib.place("lamp", "machinery")
    refused(lib, lambda: change(lib, "lamp", "--set", "rating=1"), "system area")


# -- templates given to children ------------------------------------------------------------------------

def test_types_come_from_child_templates_at_any_depth(lib):
    found = note(lib, "types")["types"]
    assert set(found) == {"book", "poem", "memo", "chapter"}
    assert found["book"]["homes"] == [{"id": "novels", "path": "Library > Fiction > Novels"}] and found["book"]["required"] == ["state"]
    assert found["book"]["fields"]["state"] == ["wanted", "owned"] and found["book"]["fields"]["sequelTo"] == "note" and "tag" in found["book"]["fields"]
    assert found["chapter"] == {"homes": [], "fields": {"tag": "text"}, "givenDeeper": [{"id": "series", "path": "Library > Series", "levelsDown": 2}]}


def test_deeper_template_applies_to_new_children_only(lib):
    refused(lib, lambda: note(lib, "create", "--type", "chapter", "--title", "One"), "2 levels below")
    refused(lib, lambda: note(lib, "create", "--type", "chapter", "--title", "One", "--parent", "oldSeries"), "doesn't belong")
    new = lib.create_note("series", "New Series")["note"]["noteId"]
    made = note(lib, "create", "--type", "chapter", "--title", "One")["created"]
    assert made["path"] == "Library > Series > New Series > One" and made["type"] == "chapter"
    assert not any(a["name"] == "child:template" for a in lib.n["oldSeries"]["attributes"]) and lib.n[new]["childNoteIds"] == [made["id"]]


def test_inherited_child_template_counts(lib):
    lib.attach("fiction", "relation", "child:template", "tSpare", True)
    lib.add("essays", "fiction", "Essays")
    assert Tree(lib).gives("essays") == ["tSpare"] and Tree(lib).types["spare"]["homes"] == ["fiction"]
    r = note(lib, "create", "--type", "spare", "--title", "On Lamps", "--parent", "essays")
    assert [a["value"] for a in lib.n[r["created"]["id"]]["attributes"] if a["name"] == "template"] == ["tSpare"]


# -- find and read --------------------------------------------------------------------------------------

def test_find(lib):
    titles = lambda *argv: [n["title"] for n in note(lib, "find", *argv)["notes"]]
    assert titles("--type", "book", "--where", "rating>3", "--sort=-rating") == ["Lamp", "The Sea Road"]
    assert titles("--where", "tag=blue") == ["The Sea Road"] and titles("--where", "state!=wanted", "--type", "book") == ["The Sea Road"]
    assert titles("--title", "book") == [] and titles("--title", "book", "--system") == ["Book"]
    assert titles("--type", "poem", "--under", "ode") == ["Ode Part Two"] and titles("--text", "a road.") == ["The Sea Road"]
    assert note(lib, "find", "--type", "book", "--limit", 1)["shown"] == 1
    for argv in (["--type", "x"], ["--where", "nope=1"], ["--where", "rating"], ["--under", "x"], ["--text", "''"], ["--sort", "nope"]):
        refused(lib, lambda: note(lib, "find", *argv))


def test_read(lib):
    r = note(lib, "read", "sea")
    assert r["text"] == "A road." and r["fields"]["tag"] == ["blue", "old"] and r["linkedFrom"] == [{"id": "hill", "title": "The Hill Road", "as": "sequelTo"}]
    assert "<p>" in note(lib, "read", "sea", "--html")["text"] and r["version"] == ver(lib, "sea")


# -- create ---------------------------------------------------------------------------------------------

def test_create(lib, md):
    r = note(lib, "create", "--type", "book", "--title", "Tide", "--set", "state=owned", "--set", "tag=a", "--set", "tag=b", "--set", "sequelTo=Lamp",
             "--body", md("See [[The Sea Road]]\n\n- [ ] read\n- [x] buy"))["created"]
    assert r["fields"] == {"state": "owned", "tag": ["a", "b"], "sequelTo": "lamp"} and r["type"] == "book"
    assert ids_in(lib.text[r["id"]]) == ["sea"] and lib.text[r["id"]].count('checked="checked"') == 1


def test_missing_markdown_package_is_explained(lib, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "markdown_it", None)
    monkeypatch.delitem(sys.modules, "trilium_ai_toolkit.notes.convert", raising=False)
    monkeypatch.delattr("trilium_ai_toolkit.notes.convert", raising=False)
    (tmp_path / "body.md").write_text("x")
    refused(lib, lambda: change(lib, "sea", "--append", tmp_path / "body.md"), "markdown extra")


def test_create_uses_the_template(lib, md):
    r = note(lib, "create", "--type", "book", "--title", "Tide", "--set", "state=owned")["created"]
    assert lib.text[r["id"]] == "<h2>Plot</h2>"
    memo = note(lib, "create", "--type", "memo", "--title", "Minutes", "--parent", "club2", "--body", md("# Hi [x]"))["created"]["id"]
    assert (lib.n[memo]["type"], lib.n[memo]["mime"], lib.text[memo]) == ("code", "text/x-markdown", "# Hi [x]")


def test_only_listed_types_nest(lib):
    r = note(lib, "create", "--type", "poem", "--title", "Ode Part Three", "--parent", "ode")["created"]
    assert [a["value"] for a in lib.n[r["id"]]["attributes"] if a["name"] == "template"] == ["tPoem"]
    refused(lib, lambda: note(lib, "create", "--type", "book", "--title", "X", "--set", "state=owned", "--parent", "sea"), "doesn't belong")


@pytest.mark.parametrize("argv", [
    ["--title", "LAMP"], ["--title", " "], ["--title", "X", "--set", "pages=5"], ["--title", "X", "--set", "rating=5 stars"], ["--title", "X", "--set", "rating="],
    ["--title", "X", "--set", "read=2026-2-3"], ["--title", "X", "--set", "lent=yes"], ["--title", "X", "--set", "site=example.com"],
    ["--title", "X", "--set", "rating=1", "--set", "rating=2"], ["--title", "X", "--set", "sequelTo=Nothing"], ["--title", "X", "--body", "missing.md"]])
def test_create_refuses(lib, argv):
    refused(lib, lambda: note(lib, "create", "--type", "book", "--set", "state=owned", *argv))


def test_create_needs_required_fields_and_a_clear_home(lib):
    refused(lib, lambda: note(lib, "create", "--type", "book", "--title", "X"), "needs state")
    refused(lib, lambda: note(lib, "create", "--type", "book", "--title", "X", "--set", "state=lost"), "not one of")
    refused(lib, lambda: note(lib, "create", "--type", "memo", "--title", "X"), "several homes")
    refused(lib, lambda: note(lib, "create", "--type", "tome", "--title", "X"), "Unknown type")
    closed = rules(guards=(Guard("it is closed", ("create",), notes=("novels",)),))
    refused(lib, lambda: note(lib, "create", "--type", "book", "--title", "X", "--set", "state=owned", rules=closed), "it is closed")


def test_titles_may_repeat_where_the_rules_say_so(lib):
    assert note(lib, "create", "--type", "book", "--title", "Widget", "--set", "state=owned", "--dry-run")["wouldCreate"] == "Widget"  # only the system area has it
    assert note(lib, "create", "--type", "book", "--title", "Lamp", "--set", "state=owned", "--dry-run", rules=rules(unique_titles=False))


def test_failed_create_leaves_nothing_behind(lib):
    before = set(lib.n)
    lib.fail_on = "rating"
    argv = ["--type", "book", "--title", "Tide", "--set", "state=owned", "--set", "rating=3"]
    with pytest.raises(EtapiError):
        note(lib, "create", *argv)
    assert set(lib.n) == before

    def broken(_):
        raise EtapiError(500, "BROKEN", "no")

    lib.delete_note = broken
    with pytest.raises(Stop, match="half-made note new"):
        note(lib, "create", *argv)


# -- update ---------------------------------------------------------------------------------------------

def test_update_fields(lib):
    r = change(lib, "sea", "--set", "state=wanted", "--set", "read=2026-01-02", "--add", "tag=new", "--unset", "tag=old", "--unset", "rating")
    assert r["note"]["fields"] == {"state": "wanted", "read": "2026-01-02", "tag": ["blue", "new"]} and r["version"] == ver(lib, "sea")
    assert "unchanged" in change(lib, "sea", "--set", "state=wanted")
    change(lib, "hill", "--set", "sequelTo=Lamp")
    assert [a["value"] for a in lib.n["hill"]["attributes"] if a["name"] == "sequelTo"] == ["lamp"]
    assert change(lib, "club1", "--set", "open=true")["changed"]


def test_update_text(lib, md):
    change(lib, "hill", "--append", md("## More"))
    assert lib.text["hill"] == "<p>After The Sea Road</p>\n<h2>More</h2>"
    change(lib, "hill", "--replace", "<h2>More</h2>", "")
    change(lib, "hill", "--body", md("New"))
    assert lib.text["hill"] == "<p>New</p>"
    change(lib, "memo", "--append", md("- *raw*"))
    assert lib.text["memo"] == "# Plan\n\n- *raw*"


@pytest.mark.parametrize("embed", ['<img src="api/images/pic1/map.png">', '<section class="include-note" data-note-id="lamp"></section>',
                                   '<a href="#root/sea?viewMode=attachments&amp;attachmentId=att1">file</a>'])
def test_embeds_are_not_dropped_by_accident(lib, md, embed):
    lib.text["hill"] = f"<p>x</p>{embed}"
    refused(lib, lambda: change(lib, "hill", "--body", md("gone")), "would remove 1")
    refused(lib, lambda: change(lib, "hill", "--replace", embed, ""), "would remove 1")
    change(lib, "hill", "--append", md("more"))
    change(lib, "hill", "--body", md("gone"), "--drop-embeds")
    assert lib.text["hill"] == "<p>gone</p>"


def test_update_refuses(lib, md):
    for i, argv in [("sea", ["--title", "Lamp"]), ("sea", ["--title", ""]), ("sea", ["--set", "rating=good"]), ("sea", ["--add", "rating=5"]), ("sea", ["--unset", "nope"]),
                    ("sea", ["--unset", "read"]), ("sea", ["--unset", "state"]), ("sea", ["--set", "rating=1", "--unset", "rating"]), ("sea", ["--replace", "", "x"]),
                    ("sea", ["--replace", "nowhere", "x"]), ("novels", ["--title", "X"]), ("poems", ["--title", "X"]), ("root", ["--title", "X"]), ("tBook", ["--title", "X"])]:
        refused(lib, lambda: change(lib, i, *argv))
    refused(lib, lambda: change(lib, "club1", "--title", "Monday Club"), "Use rename")
    refused(lib, lambda: note(lib, "update", "sea", "--version", "old", "--set", "rating=1"), "changed since")
    lib.add("script", "clubs", "Script", type="code", mime="text/x-python")
    refused(lib, lambda: change(lib, "script", "--append", md("x")), "Use --replace")


def test_update_says_what_was_saved(lib):
    lib.fail_on = "read"
    with pytest.raises(Stop, match=r"Saved: \['title: Lamp -> Lantern'\]. Failed at 'read"):
        change(lib, "lamp", "--title", "Lantern", "--set", "read=2026-01-01")
    lib.fail_on, real = None, lib.patch_attribute

    def then_break(*a, **k):
        real(*a, **k)
        lib.search_notes = lambda q: (_ for _ in ()).throw(EtapiError(0, "CONNECTION_FAILED", "gone"))

    lib.patch_attribute = then_break
    assert "Everything was saved" in change(lib, "lamp", "--set", "rating=1")["problem"]


# -- rename ---------------------------------------------------------------------------------------------

def test_rename_previews_then_renames_with_the_label(lib):
    lib.text["hill"] = "<p>Tuesday Club read this</p>"
    preview = note(lib, "rename", "club1", "Tuesday Club", "Friday Club")
    assert lib.writes == 0 and len(preview["wouldChange"]) == 3 and preview["textStillMentions"] == ["Library > Fiction > Novels > The Hill Road"]
    note(lib, "rename", "club1", "Tuesday Club", "Friday Club", "--confirm", preview["plan"])
    assert lib.n["club1"]["title"] == "Friday Club" and lib.n["memo"]["title"] == "Friday Club Plan"
    assert "friday-club" in [a["value"] for a in lib.n["club1"]["attributes"] if a["name"] == "shelf"]


def test_rename_refuses(lib):
    for i, old, new in [("club1", "Tuesday Club", "Tuesday Club"), ("club1", "Tuesday Club", ""), ("club1", "Tuesday Club", "Tuesday Club Two"),
                        ("club1", "Tuesday Club", "Sunday Club"), ("machinery", "Machinery", "Works"), ("root", "Library", "Archive")]:
        refused(lib, lambda: note(lib, "rename", i, old, new))
    assert "unchanged" in note(lib, "rename", "club1", "Tues", "X")  # whole words only
    plan = note(lib, "rename", "club1", "Tuesday Club", "Friday Club")["plan"]
    lib.n["memo"]["title"] = "Tuesday Club Agenda"
    refused(lib, lambda: note(lib, "rename", "club1", "Tuesday Club", "Friday Club", "--confirm", plan), "previewed")


# -- delete ---------------------------------------------------------------------------------------------

def test_delete_needs_the_plan_from_a_preview(lib):
    v = ver(lib, "lamp")
    refused(lib, lambda: note(lib, "delete", "lamp", "--version", v, "--confirm", "yes"), "not what was previewed")
    plan = note(lib, "delete", "lamp", "--version", v)["plan"]
    lib.attach("hill", "relation", "sequelTo", "lamp")  # a link that the user hasn't seen
    refused(lib, lambda: note(lib, "delete", "lamp", "--version", v, "--confirm", plan, "--break-links"), "not what was previewed")
    remove(lib, "lamp", "--break-links")
    assert "lamp" not in lib.n


def test_delete_refuses(lib):
    refused(lib, lambda: remove(lib, "ode"), "--with-children")
    refused(lib, lambda: remove(lib, "sea"), "--break-links")
    for i in ("club1", "novels", "poems", "machinery", "tBook", "root"):
        refused(lib, lambda: note(lib, "delete", i, "--version", ver(lib, i)), "can't be deleted")
    refused(lib, lambda: note(lib, "delete", "lamp", "--version", "old"), "changed since")
    lib.place("club2", "ode")
    refused(lib, lambda: note(lib, "delete", "ode", "--version", ver(lib, "ode")), "protected: Sunday Club")
    lib.place("lamp", "clubs")
    assert len(note(lib, "delete", "lamp", "--version", ver(lib, "lamp"))["places"]) == 2


# -- templates ------------------------------------------------------------------------------------------

def template(client, name, *argv, **kw):
    return go(client, templates, name, *argv, **kw)


def edit(client, t, *argv, **kw):
    return template(client, "update", t, "--version", template(client, "read", t)["version"], *argv, **kw)


def test_template_list_shows_every_way_it_is_given(lib):
    found = {t["title"]: t for t in template(lib, "list")["templates"]}
    assert len(found) == 6 and found["Book"]["usedBy"] == 3 and found["Book"]["inherits"] == "Common" and found["Memo"]["format"] == "markdown"
    assert len(found["Memo"]["givenTo"]) == 2 and found["Chapter"]["givenDeeper"] == ["Library > Series (~child:child:template)"]
    with pytest.raises(Stop, match="which folder"):
        template(lib, "list", rules=None)


def test_template_life(lib, md):
    made = template(lib, "create", "--title", "Essay", "--label", "iconClass=bx bx-pen", "--home", "clubs")["created"]
    assert made["inherits"] == "Common" and made["givenTo"] == ["Library > Clubs"] and made["labels"] == {"iconClass": "bx bx-pen"}
    edit(lib, "Essay", "--remove-home", "clubs", "--label", "iconClass=x", "--body", md("Hello"))
    edit(lib, "Essay", "--title", "Article", "--remove-label", "iconClass")
    now = template(lib, "read", "article")
    assert now["text"] == "<p>Hello</p>" and now["labels"] == {} and now["givenTo"] == []
    plan = template(lib, "delete", "Article", "--version", now["version"])["plan"]
    template(lib, "delete", "Article", "--version", now["version"], "--confirm", plan)
    assert made["id"] not in lib.n


def test_template_refusals(lib):
    for argv in (["--title", "book"], ["--title", "X", "--label", "template="], ["--title", "X", "--home", "novels"], ["--title", "X", "--label", "label:pages=single,number"]):
        refused(lib, lambda: template(lib, "create", *argv))
    refused(lib, lambda: edit(lib, "Common", "--label", "label:Page-Count=single,number"), "camelCase")
    refused(lib, lambda: edit(lib, "Book", "--title", "Tome"), "note type")
    refused(lib, lambda: edit(lib, "Chapter", "--title", "Part"), "note type")  # given two levels down
    refused(lib, lambda: edit(lib, "Common", "--inherit", "Book"), "inherit itself")
    refused(lib, lambda: edit(lib, "Book", "--no-inherit"), "inherit the base")
    refused(lib, lambda: edit(lib, "Book", "--remove-label", "template"))
    refused(lib, lambda: template(lib, "update", "Book", "--version", "old", "--label", "a=b"), "changed since")
    for t, why in (("Book", "given out"), ("Chapter", "given out"), ("Common", "inherited by")):
        refused(lib, lambda: template(lib, "delete", t, "--version", template(lib, "read", t)["version"]), why)


def test_new_base_field_reaches_every_type(lib):
    edit(lib, "Common", "--label", "label:source=single,text")
    assert note(lib, "create", "--type", "poem", "--title", "Sonnet", "--set", "source=attic")["created"]["fields"] == {"source": "attic"}


# -- command line and client ----------------------------------------------------------------------------

def test_command_line_reads_but_does_not_write_yet(lib, monkeypatch, capsys):
    monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: lib))
    assert cli.main(["notes", "find", "--type", "book"]) == 0 and json.loads(capsys.readouterr().out)["count"] == 3
    assert cli.main(["notes", "create", "--type", "book", "--title", "X"]) == 1
    assert "No rules are loaded" in json.loads(capsys.readouterr().out)["stopped"] and lib.writes == 0


@pytest.mark.parametrize("error, warns", [(ConnectionRefusedError("refused"), False), (socket.gaierror("no host"), False), (TimeoutError("timed out"), True), (ConnectionResetError(), True)])
def test_lost_write_says_it_may_have_been_saved(monkeypatch, error, warns):
    def fail(*a, **k):
        raise error

    monkeypatch.setattr("urllib.request.urlopen", fail)
    client = EtapiClient("http://127.0.0.1:1", "secret")
    with pytest.raises(EtapiError) as e:
        client.delete_note("x")
    assert ("may have been saved" in str(e.value)) == warns and "secret" not in str(e.value)
    with pytest.raises(EtapiError) as e:
        client.get_note("x")
    assert "may have been saved" not in str(e.value)


def test_fake_client_has_the_real_method_names():
    names = [n for n in vars(FakeTrilium) if not n.startswith("_") and n not in ("add", "attach", "place")]
    assert all(hasattr(EtapiClient, n) for n in names)
