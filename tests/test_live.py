"""The live test itself, in memory: it stays inside its own note, cleans up, and removes nothing that it didn't make."""
import inspect
import json
import re
import shlex

import pytest

pytest.importorskip("markdown_it")
pytest.importorskip("linkify_it")
import live  # noqa: E402
from fake_trilium import EXAMPLE, PAGE_RULES, FakeTrilium, paged  # noqa: E402
from test_every_command import GUARDED, READS, TRIES  # noqa: E402
from trilium_ai_toolkit.etapi import EtapiClient, EtapiError  # noqa: E402
from trilium_ai_toolkit.notes import cli as notes_cli  # noqa: E402
from trilium_ai_toolkit.notes import rules_file, version  # noqa: E402


class Linking(FakeTrilium):
    """Also registers the links in a text when it is saved to an existing note, as Trilium does."""

    def put_note_content(self, i, content):
        super().put_note_content(i, content)
        text = content if isinstance(content, str) else content.decode()
        self.n[i]["attributes"] = [a for a in self.n[i]["attributes"] if a["name"] != "internalLink"]
        for to in re.findall(r"#root/(\w+)", text):
            self.attach(i, "relation", "internalLink", to)


@pytest.fixture
def mine():
    """A user's own notes, with scripted pages, a deleted note, and titles that the live test uses too."""
    f = paged()
    f.__class__ = Linking
    f.add("clash", "root", "The Sea Road Again", content="<p>Ode</p>")
    f.add("lost", "novels", "Lost")
    f.delete_note("lost")
    f.can_write, f.writes = False, 0
    return f


def own(f):
    return f.state(), {i: g[:3] for i, g in f.gone.items() if i == "lost"}


def test_the_whole_run(mine, rules_path):
    before, said = own(mine), []
    run = live.Run(mine, said.append)
    assert run.run(), [x for x in said if x.startswith("FAIL")]
    assert own(mine) == before and [name for name, _ in mine.backups] == [live.BACKUP] and run.fence.backups > 15
    assert rules_file.PATH == rules_path and not rules_path.exists() and not mine.can_write
    assert run.used == set(GUARDED), "try the new command in tests/live.py too"
    assert not any("Library" in x or "clash" in x for x in said)  # nothing of the user's is printed


@pytest.mark.parametrize("step", ["title", "content", "renderNote", "unplace", "undelete", "upload", "revision", "widget", "child:template"])
def test_a_failure_is_reported_and_cleaned_up(mine, step):
    before, said = own(mine), []
    real = mine.delete_note

    def delete(i):  # the server recovers by the time of the cleaning up
        if mine.n[i]["title"] == live.TITLE:
            mine.fail_on = None
        return real(i)

    mine.fail_on, mine.delete_note = step, delete
    assert not live.Run(mine, said.append).run()
    assert own(mine) == before and any(x.startswith("FAIL") for x in said)


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_an_interruption_is_cleaned_up(mine, stop, monkeypatch):
    before = own(mine)
    monkeypatch.setattr(live.Run, "places", lambda self: (_ for _ in ()).throw(stop()))
    with pytest.raises(stop):
        live.Run(mine, lambda x: None).run()
    assert own(mine) == before


def test_no_backup_no_run(mine):
    before = own(mine)
    mine.fail_on = "backup"
    assert not live.Run(mine, lambda x: None).run()
    assert own(mine) == before and not mine.writes


def test_a_change_to_your_notes_is_noticed(mine):
    said, real = [], mine.create_revision
    mine.create_revision = lambda i: (mine.n["sea"].update(title="Changed"), real(i))[1]
    assert not live.Run(mine, said.append).run()
    assert any("your own notes are unchanged: 1 differ" in x and "['sea']" in x and "Changed" not in x for x in said)


# -- the fence ---------------------------------------------------------------------------------------------------

def test_the_fence_refuses_every_write_outside(mine):
    """For each method of the real client: a read goes through, a write to a note of the user's is refused, and so is what the fence doesn't know."""
    mine.can_write = True
    rev, att = mine.create_revision("sea"), mine.create_attachment("sea", "file", "text/plain", "x", "x")["attachmentId"]
    label = mine.n["sea"]["attributes"][1]["attributeId"]
    fence = live.Fence(mine)
    top, before = fence.start(), own(mine)
    calls = {"create_note": ("sea", "X"), "patch_note": ("sea",), "delete_note": ("sea",), "undelete_note": ("lost",), "put_note_content": ("sea", "x"), "create_revision": ("sea",),
             "create_branch": ("sea", top), "delete_branch": ("novels_sea",), "create_attribute": ("sea", "label", "x"), "patch_attribute": (label,), "delete_attribute": (label,),
             "create_attachment": ("sea", "file", "text/plain", "x"), "put_attachment_content": (att, b"x"), "delete_attachment": (att,)}
    methods = {n for n, _ in inspect.getmembers(EtapiClient, inspect.isfunction) if not n.startswith("_")}
    for name in methods - set(live.Fence.READS) - {"create_backup"}:
        with pytest.raises(live.Outside):
            getattr(fence, name)(*calls.get(name, ("sea",)))
    assert set(live.Fence.READS) <= methods and not any(n.startswith(("create", "put", "patch", "delete", "import", "undelete", "refresh")) or "inbox" in n or "day" in n for n in live.Fence.READS)
    for name, args in (("create_branch", (top, "sea")), ("create_attribute", (top, "relation", "x", "sea"))):
        with pytest.raises(live.Outside):
            getattr(fence, name)(*args)
    mine.place("lamp", top)  # the user puts a note of their own in it
    with pytest.raises(live.Outside):
        fence.delete_note(top)
    assert "lamp" in mine.n and top in mine.n
    mine.n["lamp"]["parentNoteIds"].remove(top)
    mine.n[top]["childNoteIds"].remove("lamp")
    assert own(mine) == before and rev is None


# -- the rules, without the fence ------------------------------------------------------------------------------------

@pytest.mark.parametrize("command", [c for c in GUARDED if c not in READS])
def test_rules_with_another_top_note_keep_every_command_out(command, rules_path, monkeypatch, capsys, tmp_path):
    """The other lock on its own: with a note as areas.top, no command changes a note that isn't under it."""
    f = paged()
    f.add("live", "root", live.TITLE)
    f.add("sys", "live", "System")
    f.add("lt", "sys", "Templates")
    f.add("lb", "lt", "Base", ("label", "template"))
    f.add("lx", "lt", "Thing", ("label", "template"), ("relation", "inherit", "lb"))
    f.add("lp", "sys", "Pages")
    f.add("lm", "sys", "Manifest", type="code", mime="application/json", content='{"ids": {}}')
    f.add("li", "sys", "Inks")
    for i in ("lib", "css", "list", "folder"):
        f.add(f"l-{i}", "li", i, type="code", mime="text/plain", content="x\n")
    f.add("place", "live", "Place", ("label", "shelf", "place"), ("relation", "child:template", "lx"), type="book")
    f.add("thing", "place", "A Thing", ("relation", "template", "lx"))
    f.add("lost", "novels", "Lost")
    f.delete_note("lost")
    text = EXAMPLE.read_text(encoding="utf-8") + PAGE_RULES
    text = text[:text.index("# Note types, by the ID")] + PAGE_RULES
    names = {"root": "live", "machinery": "sys", "moulds": "lt", "tBase": "lb", "press": "lp", "ledger": "lm", "inks": "li", "ink-lib": "l-lib", "ink-css": "l-css", "ink-list": "l-list", "ink-folder": "l-folder"}
    text = re.sub(r'"([\w-]+)"', lambda m: f'"{names.get(m[1], m[1])}"', text)
    rules_path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: f))
    for name, data in (("file", "plain"), ("code", "el(1);\n")):
        (tmp_path / name).write_bytes(data.encode())
    f.can_write = True
    for i in list(f.n):
        f.create_revision(i)
        f.create_attachment(i, "file", "text/plain", "x", "x")
    users = [i for i in f.n if i != "live" and "live" not in above(f, i)]
    theirs = lambda: ({i: s for i, s in f.state().items() if i in users}, set(f.gone), [r["noteId"] for r in f.revisions.values() if r["noteId"] in users])
    before, parser = theirs(), live.cli.build_parser()

    def go(argv):
        notes_cli.run(parser.parse_args(["notes", *argv]))
        return json.loads(capsys.readouterr().out)

    assert go(["rules", "show"])["holds"] and "sea" in users and "thing" not in users
    for i in users:
        for t in TRIES[command]:
            argv = [*command.split(), *shlex.split(t.format(
                id=i, version=version(f.get_note(i)), file=shlex.quote((tmp_path / "file").as_posix()), code=shlex.quote((tmp_path / "code").as_posix()), title=shlex.quote(f.n[i]["title"]),
                rev=next(r["revisionId"] for r in f.get_note_revisions(i)), att=next(x["attachmentId"] for x in f.get_note_attachments(i))))]
            if "PLAN" in argv:
                argv[-1] = go(argv[:-2]).get("plan", "none")
            go(argv)
            assert theirs() == before, (t, i)


def above(f, i):
    return {p for q in f.n[i]["parentNoteIds"] for p in (q, *above(f, q))}


# -- cleaning up after an interruption ----------------------------------------------------------------------------------

@pytest.fixture
def left(mine):
    mine.can_write = True
    top = mine.create_note("root", live.TITLE, content=live.TEXT)["note"]["noteId"]
    mine.add("inner", top, "Inner")
    mine.can_write = False
    return top


def test_clean_previews_and_then_removes(mine, left):
    said = []
    assert not live.Run(mine, said.append).run() and "--clean" in said[0]  # a new run waits for it
    assert not live.clean(mine, False, said.append) and left in mine.n and "1 note(s) under it" in said[-1]
    assert live.clean(mine, True, said.append) and left not in mine.n and "inner" not in mine.n and not mine.can_write
    assert live.clean(mine, True, said.append) and "Nothing" in said[-1]


@pytest.mark.parametrize("change", [
    lambda f, i: f.text.update({i: "<p>My own note</p>"}),
    lambda f, i: f.place(i, "clubs"),
    lambda f, i: f.place("lamp", i),
    lambda f, i: (f.add("older", i, "Older"), f.n["older"].update(dateCreated="2020-01-01 00:00:00")),
], ids=["text", "place", "clone", "older"])
def test_clean_leaves_what_it_cannot_be_sure_of(mine, left, change):
    change(mine, left)
    before, said = mine.state(), []
    assert not live.clean(mine, True, said.append)
    assert mine.state() == before and "left alone" in said[0]


def test_clean_ignores_the_title_elsewhere(mine):
    mine.add("same", "clubs", live.TITLE)
    assert live.clean(mine, True, lambda x: None) and "same" in mine.n


def test_a_lost_answer_leaves_a_note_that_clean_recognizes(mine):
    """The note was made, but the answer never came: it carries its title and text from the start."""
    real = mine.create_note

    def lost(*a, **kw):
        real(*a, **kw)
        raise EtapiError(0, "CONNECTION_FAILED", "gone")

    mine.create_note = lost
    assert not live.Run(mine, lambda x: None).run()
    assert live.clean(mine, True, lambda x: None) and not live.leftovers(mine)
