"""Undelete, places, revisions, attachments and automatic backups, against an in-memory Trilium."""
import argparse
import json
import re

import pytest

from fake_trilium import EXAMPLE, library
from trilium_ai_toolkit.etapi import EtapiClient
from trilium_ai_toolkit.notes import cli as notes_cli
from trilium_ai_toolkit.notes import version

PARSER = argparse.ArgumentParser()
notes_cli.register(PARSER.add_subparsers())


@pytest.fixture
def lib(rules_path, monkeypatch):
    f = library()
    rules_path.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: f))
    return f


@pytest.fixture
def go(lib, capsys):
    def run(*argv):
        notes_cli.run(PARSER.parse_args(["notes", *map(str, argv)]))
        return json.loads(capsys.readouterr().out)

    return run


@pytest.fixture
def confirm(lib, go):
    """Preview, which changes nothing, then confirm."""
    def run(*argv):
        before = lib.state(), len(lib.backups)
        out = go(*argv)
        assert (lib.state(), len(lib.backups)) == before
        return go(*argv, "--confirm", out["plan"]) if "plan" in out else out

    return run


@pytest.fixture
def refused(lib, go):
    def check(why, *argv):
        before = lib.state(), len(lib.backups)
        out = go(*argv)
        assert why in out.get("stopped", ""), out
        assert (lib.state(), len(lib.backups)) == before

    return check


def v(lib, i):
    return "--version", version(lib.get_note(i))


def second_shelf(lib):
    """Another place that gives out books, with the same fields but state."""
    lib.add("attic", "root", "Attic", ("label", "label:rating", "promoted,single,number", True), ("label", "label:sequelTo", "x"), ("relation", "child:template", "tBook"), type="book")


# -- places -----------------------------------------------------------------------------------------------

def test_move_keeps_the_template_and_the_prefix(lib, go, confirm):
    lib.prefixes["club1_memo"] = "old"
    lib.attach("club2", "label", "child:mark")  # only for new notes
    before = lib.state()["memo"]
    out = confirm("move", "memo", "--to", "club2", *v(lib, "memo"))
    assert out["places"] == ["Library > Clubs > Sunday Club > Tuesday Club Plan"] and lib.prefixes["club2_memo"] == "old"
    now = lib.state()["memo"]
    assert now[3] == ["club2"] and (*now[:3], *now[4:]) == (*before[:3], *before[4:]) and not lib.backups


def test_move_takes_the_notes_under_it_along(lib, confirm):
    lib.add("ode3", "poems", "Hymn", ("relation", "template", "tPoem"))
    out = confirm("move", "ode", "--to", "ode3", *v(lib, "ode"))
    assert lib.n["ode2"]["parentNoteIds"] == ["ode"] and lib.n["ode"]["parentNoteIds"] == ["ode3"]
    assert re.fullmatch(r"backup-before-move-[\d-]+\.db", out["backup"]) and len(lib.backups) == 1


def test_move_respects_the_rules_at_both_ends(lib, refused):
    lib.add("deep", "ode2", "Loose", ("label", "shelf", "x"))
    for why, i, to in (("protect.tables", "novels", "clubs"), ("protect.shelves", "club1", "fiction"), ("areas.system", "tBook", "novels"), ("areas.top", "root", "novels"),
                       ("'Loose' is under it", "ode", "poems"), ("doesn't belong", "lamp", "poems"), ("nests", "lamp", "sea"), ("doesn't belong", "lamp", "machinery"),
                       ("already under", "lamp", "novels"), ("no note", "lamp", "gone")):
        refused(why, "move", i, "--to", to, *v(lib, i))
    refused("changed since", "move", "memo", "--to", "club2", "--version", "old")
    refused("not what was previewed", "move", "memo", "--to", "club2", *v(lib, "memo"), "--confirm", "x")
    lib.add("hymn", "poems", "Hymn", ("relation", "template", "tPoem"))
    lib.add("verse", "hymn", "Verse", ("relation", "template", "tPoem"))
    refused("under itself", "move", "hymn", "--to", "verse", *v(lib, "hymn"))
    lib.add("plain", "root", "Plain")
    refused("no note type", "move", "plain", "--to", "clubs", *v(lib, "plain"))


def test_no_value_loses_its_field(lib, refused, confirm):
    second_shelf(lib)
    refused("state, which is not a field there", "move", "lamp", "--to", "attic", *v(lib, "lamp"))
    lib.attach("attic", "label", "label:state", "single,select,options=lost", True)
    refused("not one of lost", "move", "lamp", "--to", "attic", *v(lib, "lamp"))
    lib.n["attic"]["attributes"][-1]["value"] = "single,select,options=lost;wanted"
    assert confirm("move", "lamp", "--to", "attic", *v(lib, "lamp"))["changed"]


def test_a_failed_move_leaves_the_note_in_a_place(lib, go):
    argv = ["move", "memo", "--to", "club2", *v(lib, "memo")]
    plan = go(*argv)["plan"]
    lib.fail_on = "unplace"
    assert "Saved: ['placed under" in go(*argv, "--confirm", plan)["stopped"] and lib.n["memo"]["parentNoteIds"] == ["club1", "club2"]


def test_clone_and_remove_place(lib, go, confirm, refused):
    assert go("clone", "memo", "--to", "club2", *v(lib, "memo"), "--dry-run")["wouldPlace"] and not lib.writes
    assert len(go("clone", "memo", "--to", "club2", *v(lib, "memo"))["places"]) == 2
    refused("several places", "move", "memo", "--to", "club2", *v(lib, "memo"))
    refused("protect.tables", "clone", "novels", "--to", "clubs", *v(lib, "novels"))
    refused("not directly under", "remove-place", "memo", "--from", "novels", *v(lib, "memo"))
    out = confirm("remove-place", "memo", "--from", "club1", *v(lib, "memo"))
    assert out["places"] == ["Library > Clubs > Sunday Club > Tuesday Club Plan"] and "memo" in lib.n


def test_the_last_place_is_never_removed(lib, go, refused):
    refused("only place", "remove-place", "memo", "--from", "club1", *v(lib, "memo"))
    lib.n["memo"]["parentNoteIds"].append("_bookmarks")  # Trilium keeps bookmarks as a hidden place
    refused("only place", "remove-place", "memo", "--from", "club1", *v(lib, "memo"))
    lib.n["memo"]["parentNoteIds"].remove("_bookmarks")
    lib.place("memo", "club2")
    argv = ["remove-place", "memo", "--from", "club1", *v(lib, "memo")]
    plan, load = go(*argv)["plan"], lib.search_notes

    def then_gone(q):  # someone removes the other place right after the notes were read
        found = load(q)
        lib.n["memo"]["parentNoteIds"] = ["club1"]
        return found

    lib.search_notes = then_gone
    assert "no other place now" in go(*argv, "--confirm", plan)["stopped"] and lib.n["memo"]["parentNoteIds"] == ["club1"]


# -- undelete ---------------------------------------------------------------------------------------------

def test_undelete(lib, go, confirm):
    before = lib.state()
    lib.delete_note("ode")
    assert [x["id"] for x in go("undelete")["canBeRestored"]] == ["ode"]  # what was under it comes along
    preview = go("undelete", "ode")
    assert preview["under"] == ["Library > Fiction > Poems"] and preview["deletedWithIt"] == ["Ode Part Two"]
    out = confirm("undelete", "ode")
    assert out["notes"] == 2 and lib.state() == before and "before-undelete" in out["backup"]


def moved_and_deleted(lib, confirm, to):
    """The poem, with the one under it, is moved to another place and then deleted."""
    lib.attach(to, "relation", "child:template", "tPoem")
    assert "stopped" not in confirm("move", "ode", "--to", to, *v(lib, "ode"))
    lib.delete_note("ode")


def test_undelete_a_note_that_was_moved_before(lib, go, confirm):
    """Trilium still lists a deleted note under the place it was moved from. It comes back only where it was last."""
    moved_and_deleted(lib, confirm, "clubs")
    shown = go("undelete", "ode")
    assert len(shown["under"]) == 2 and "Library > Fiction > Poems" in shown["under"] and "only where it was" in shown["underNote"]
    out = confirm("undelete", "ode")
    assert out["notes"] == 2 and lib.n["ode"]["parentNoteIds"] == ["clubs"] and lib.n["ode2"]["parentNoteIds"] == ["ode"]


def test_undelete_never_leaves_a_note_where_the_preview_did_not_show_it(lib, go, confirm):
    """Moved up a level: only the lower place can be found, so the note is deleted again."""
    moved_and_deleted(lib, confirm, "fiction")
    assert go("undelete", "ode")["under"] == ["Library > Fiction > Poems"]
    assert "the preview didn't show" in confirm("undelete", "ode")["stopped"] and "ode" not in lib.n and "ode2" not in lib.n


def test_undelete_respects_the_rules(lib, go, refused):
    lib.delete_note("lamp")
    lib.add("lamp2", "novels", "LAMP")
    refused("titles.unique", "undelete", "lamp")
    lib.delete_note("tSpare")
    refused("areas.system", "undelete", "tSpare")
    lib.delete_note("ode")
    refused("under is deleted too", "undelete", "ode2")
    refused("no deleted note", "undelete", "nope")
    refused("not deleted", "undelete", "sea")


def test_undelete_goes_back_when_the_result_breaks_a_rule(lib, go):
    lib.delete_note("lamp")
    plan, real = go("undelete", "lamp")["plan"], lib.undelete_note

    def surprise(i):
        real(i)
        lib.n[i]["title"] = "Ode"

    lib.undelete_note = surprise
    out = go("undelete", "lamp", "--confirm", plan)
    assert "deleted again" in out["stopped"] and "titles.unique" in out["stopped"] and "lamp" not in lib.n


# -- revisions --------------------------------------------------------------------------------------------

def revise(lib, i, old, now):
    lib.text[i] = old
    lib.create_revision(i)
    lib.text[i] = now
    return list(lib.revisions)[-1]


def test_revisions(lib, go, confirm):
    r = revise(lib, "hill", "<p>First</p>", "<p>Second</p>")
    assert [x["id"] for x in go("revision", "list", "hill")["revisions"]] == [r] and go("revision", "read", r)["text"] == "First"
    before = lib.state()["hill"]
    out = confirm("revision", "restore", r, *v(lib, "hill"))
    assert out["version"] == version(lib.get_note("hill")) and lib.text["hill"] == "<p>First</p>"
    assert lib.state()["hill"][3:] == before[3:] and [x["blobId"] for x in lib.get_note_revisions("hill")][-1] == "<p>Second</p>"
    assert "unchanged" in go("revision", "restore", r, *v(lib, "hill"))


def test_restore_refuses(lib, go, refused):
    r = revise(lib, "hill", '<p>x</p><img src="api/attachments/copy1/image/a.png">', "<p>Second</p>")
    refused("belong to the revision", "revision", "restore", r, *v(lib, "hill"))
    refused("changed since", "revision", "restore", r, "--version", "old")
    refused("protect.shelf-text", "revision", "restore", revise(lib, "clubs", "a", "b"), *v(lib, "clubs"))
    r = revise(lib, "sea", "<p>old</p>", '<p>A</p><img src="api/images/pic1/map.png">')
    argv = ["revision", "restore", r, *v(lib, "sea")]
    plan = go(*argv)["plan"]
    refused("Needs --drop-embeds", *argv, "--confirm", plan)
    lib.create_revision = lambda i: None  # a note set to keep no revisions
    refused("didn't keep the current text", *argv, "--drop-embeds", "--confirm", plan)


# -- attachments ------------------------------------------------------------------------------------------

def test_attachments(lib, go, confirm, refused, tmp_path):
    file = tmp_path / "Q&A [1].pdf"
    file.write_bytes(b"%PD\x00")
    assert go("attachment", "add", "hill", *v(lib, "hill"), "--file", file, "--dry-run")["mime"] == "application/pdf" and not lib.writes
    made = go("attachment", "add", "hill", *v(lib, "hill"), "--file", file)["attached"]["id"]
    assert lib.text["hill"].endswith(f'\n<p><a class="reference-link" href="#root/hill?viewMode=attachments&amp;attachmentId={made}">Q&amp;A [1].pdf</a></p>')
    assert lib.files[made]["content"] == b"%PD\x00" and lib.files[made]["role"] == "file"
    refused("already has an attachment", "attachment", "add", "hill", *v(lib, "hill"), "--file", file)
    out = tmp_path / "copy.pdf"
    assert go("attachment", "download", made, "--out", out)["bytes"] == 4 and out.read_bytes() == b"%PD\x00"
    refused("Can't write", "attachment", "download", made, "--out", out)

    argv = ["attachment", "delete", made]
    refused("still shows", *argv, *v(lib, "hill"))
    lib.text["hill"] = "<p>x</p>"
    assert "before-attachment" in confirm(*argv, *v(lib, "hill"))["backup"] and not lib.files


def test_attachments_in_markdown_and_images(lib, go, tmp_path):
    file = tmp_path / "a b.png"
    file.write_bytes(b"x")
    made = go("attachment", "add", "memo", *v(lib, "memo"), "--file", file)["attached"]
    assert made["role"] == "image" and lib.text["memo"] == f"# Plan\n\n![a b.png](api/attachments/{made['id']}/image/a%20b.png)"
    made = go("attachment", "add", "hill", *v(lib, "hill"), "--file", file)["attached"]["id"]
    assert lib.text["hill"].endswith(f'<img src="api/attachments/{made}/image/a%20b.png"></figure>')


def test_attachments_refuse(lib, go, refused, tmp_path):
    file = tmp_path / "a.txt"
    file.write_text("x")
    for why, i in (("protect.drawn-pages", "poems"), ("areas.system", "widget")):
        refused(why, "attachment", "add", i, *v(lib, i), "--file", file)
    refused("changed since", "attachment", "add", "hill", "--version", "old", "--file", file)
    layout = lib.create_attachment("hill", "viewConfig", "application/json", "table.json", "{}")["attachmentId"]
    refused("keeps for itself", "attachment", "delete", layout, *v(lib, "hill"))
    lib.fail_on = "upload"
    assert "Nothing was attached" in go("attachment", "add", "hill", *v(lib, "hill"), "--file", file)["stopped"] and list(lib.files) == [layout]
    lib.fail_on = "content"
    assert "may not show it yet" in go("attachment", "add", "hill", *v(lib, "hill"), "--file", file)["stopped"]


# -- automatic backups --------------------------------------------------------------------------------------

def big_changes(lib):
    """Commands that change several notes, or a template in use."""
    lib.delete_note("ode")
    yield ["undelete", "ode"]
    yield ["rename", "club1", "Tuesday Club", "Friday Club"]
    yield ["delete", "sea", *v(lib, "sea"), "--break-links"]
    yield ["template", "update", "tBook", *v(lib, "tBook"), "--label", "a=b"]
    yield ["template", "update", "tBase", *v(lib, "tBase"), "--label", "a=b"]  # only inherited
    yield ["template", "update", "tSpare", *v(lib, "tSpare"), "--label", "a=b", "--home", "clubs"]
    yield ["template", "create", "--title", "Essay", "--home", "clubs", "--home", "fiction"]


@pytest.mark.parametrize("at", range(7))
def test_big_changes_back_up_first(lib, go, at):
    argv = list(big_changes(lib))[at]
    plan, before = go(*argv).get("plan") if argv[0] != "template" else None, None
    if plan is None:  # these have a dry run instead of a preview
        go(*argv, "--dry-run")
    assert not lib.backups
    argv += ["--confirm", plan] if plan else []
    lib.fail_on, before = "backup", lib.state()
    assert "Nothing was changed" in go(*argv)["stopped"] and lib.state() == before
    lib.fail_on = None
    old = dict(lib.text)
    out = go(*argv)
    assert out["backup"].startswith("backup-before-") and len(lib.backups) == 1 and lib.backups[0][1] == old and lib.state() != before


def test_small_changes_make_no_backup(lib, go, confirm):
    confirm("rename", "lamp", "Lamp", "Lantern")
    confirm("delete", "lamp", *v(lib, "lamp"))
    go("template", "update", "tSpare", *v(lib, "tSpare"), "--label", "a=b")
    confirm("undelete", "lamp")
    assert "lamp" in lib.n and not lib.backups


def test_embedded_attachments_are_not_dropped(lib, refused):
    embed = '<figure class="include-note" data-attachment-id="att1">&nbsp;</figure>'
    lib.text["hill"] = f"<p>x</p>{embed}"
    refused("would remove 1", "update", "hill", *v(lib, "hill"), "--replace", embed, "")


def test_lost_answer_is_reported(lib, go):
    lib.delete_note("lamp")
    plan = go("undelete", "lamp")["plan"]
    lib.fail_on = "undelete"
    assert "server error" in go("undelete", "lamp", "--confirm", plan)["stopped"] and "lamp" not in lib.n
