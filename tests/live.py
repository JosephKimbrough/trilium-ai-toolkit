"""Try every guarded command on a real Trilium server, in a throwaway note.

    python tests/live.py                  one run
    python tests/live.py --clean          show what an interrupted run left behind
    python tests/live.py --clean --yes    remove it

Two things keep it away from your notes. The commands get rules of their own, in which the throwaway note is the top note,
so they see nothing else; your trilium-rules.toml is never opened. And Fence refuses every write to a note that this run
didn't make. Your notes are compared before and after. Only their IDs are ever printed.

Many commands back up the whole database first. Here only one backup is made, always with the same name. The others are counted.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from trilium_ai_toolkit import cli  # noqa: E402
from trilium_ai_toolkit.etapi import ConfigError, EtapiClient, EtapiError  # noqa: E402
from trilium_ai_toolkit.notes import cli as notes_cli  # noqa: E402
from trilium_ai_toolkit.notes import rules_file, version  # noqa: E402
from trilium_ai_toolkit.notes.tree import Tree  # noqa: E402

TITLE = "Toolkit live test"
TEXT = "<p>Made by tests/live.py of trilium-ai-toolkit, which removes it when it is done.</p>"
BACKUP = "toolkit-live-test"
FRONT = "application/javascript;env=frontend"
LIB, CSS = "const el = x => `é ${x}`;\n", ".page { color: red; }\n"
OLD_PAGE = """<html><head><title>x</title></head><body><div itemscope itemtype="http://schema.org/Recipe"><h1 itemprop="name">Old Soup</h1>
<span itemprop="recipeYield">4 servings</span><ul><li itemprop="recipeIngredient">2 cups stock</li><li itemprop="recipeIngredient">1 leek</li></ul>
<div itemprop="recipeInstructions">Chop the leek. Simmer it in the stock.</div></div></body></html>"""


class Outside(Exception):
    """A write to a note that this run didn't make. Nothing was sent."""


class Fence:
    """A client that reads anything, and writes only to notes that were made through it. What it doesn't know, it refuses."""

    READS = ("search_notes", "app_info", "get_note", "get_note_content", "get_note_revisions", "get_note_attachments", "get_note_history", "get_revision", "get_revision_content",
             "get_branch", "get_attribute", "get_attachment", "get_attachment_content")

    def __init__(self, client):
        self._client, self.made, self.backups = client, set(), 0

    def __getattr__(self, name):
        if name in Fence.READS:
            return getattr(self._client, name)
        raise Outside(f"{name} is not allowed in the live test")

    @property
    def can_write(self):
        return self._client.can_write

    @can_write.setter
    def can_write(self, value):
        self._client.can_write = value

    def _own(self, *ids):
        for i in ids:
            if i not in self.made:
                raise Outside(f"{i} was not made by this run")

    def start(self):
        """The throwaway note. Its text comes with it in one request, so it can always be recognized."""
        note = self._client.create_note("root", TITLE, type="text", content=TEXT)["note"]["noteId"]
        self.made.add(note)
        return note

    def create_note(self, parent, title, **kw):
        self._own(parent)
        out = self._client.create_note(parent, title, **kw)
        self.made.add(out["note"]["noteId"])
        return out

    def patch_note(self, i, **kw):
        self._own(i)
        return self._client.patch_note(i, **kw)

    def put_note_content(self, i, content):
        self._own(i)
        return self._client.put_note_content(i, content)

    def create_revision(self, i):
        self._own(i)
        return self._client.create_revision(i)

    def delete_note(self, i):
        todo = [i]
        while todo:  # what is under it goes too
            n = todo.pop()
            self._own(n)
            todo += self._client.get_note(n)["childNoteIds"]
        return self._client.delete_note(i)

    def undelete_note(self, i):
        self._own(i)
        return self._client.undelete_note(i)

    def create_branch(self, i, parent, **kw):
        self._own(i, parent)
        return self._client.create_branch(i, parent, **kw)

    def delete_branch(self, b):
        branch = self._client.get_branch(b)
        self._own(branch["noteId"], branch["parentNoteId"])
        return self._client.delete_branch(b)

    def create_attribute(self, i, kind, name, value="", **kw):
        self._own(i, *([value] if kind == "relation" else []))
        return self._client.create_attribute(i, kind, name, value, **kw)

    def patch_attribute(self, a, **kw):
        self._own(self._client.get_attribute(a)["noteId"])
        return self._client.patch_attribute(a, **kw)

    def delete_attribute(self, a):
        self._own(self._client.get_attribute(a)["noteId"])
        return self._client.delete_attribute(a)

    def create_attachment(self, i, *args, **kw):
        self._own(i)
        return self._client.create_attachment(i, *args, **kw)

    def put_attachment_content(self, x, content, binary=False):
        self._own(self._client.get_attachment(x)["ownerId"])
        return self._client.put_attachment_content(x, content, binary)

    def delete_attachment(self, x):
        self._own(self._client.get_attachment(x)["ownerId"])
        return self._client.delete_attachment(x)

    def create_backup(self, name):
        self.backups += 1  # counted, not sent: run() makes the only one


def others(client, note=None):
    """A fingerprint of every note outside the throwaway one."""
    tree = Tree(client)
    inside = tree.below(note) if note else {}
    return {i: (version(n), sorted(n["parentNoteIds"])) for i, n in tree.notes.items() if i not in inside}


def leftovers(client):
    return [i for i in Tree(client).notes["root"]["childNoteIds"] if client.get_note(i)["title"] == TITLE]


class Run:
    def __init__(self, client, say=print):
        self.client, self.fence, self.say = client, Fence(client), say
        self.failed, self.used, self.parts, self.top = [], set(), {}, None
        self.parser = cli.build_parser()

    def check(self, name, ok, detail=""):
        self.say(("ok    " if ok else "FAIL  ") + name + ("" if ok else f": {str(detail)[:600]}"))
        if not ok:
            self.failed.append(name)
        return ok

    # -- commands ------------------------------------------------------------------------------------------

    def go(self, *argv):
        """Run a command as the command line does, on the fenced client."""
        args = self.parser.parse_args(["notes", *map(str, argv)])
        self.used.add(" ".join(getattr(args, k) for k in ("cmd", "category_cmd", "field_cmd", "template_cmd", "revision_cmd", "attachment_cmd", "page_cmd", "source_cmd", "rules_cmd") if hasattr(args, k)))
        real, out = EtapiClient.__dict__["from_env"], io.StringIO()
        EtapiClient.from_env = classmethod(lambda cls, timeout=60: self.fence)
        try:
            with contextlib.redirect_stdout(out):
                notes_cli.run(args)
        finally:
            EtapiClient.from_env = real
        return json.loads(out.getvalue())

    def confirm(self, *argv):
        first = self.go(*argv)
        return self.go(*argv, "--confirm", first["plan"]) if "plan" in first else first

    def made(self, *argv):
        """The ID of what a create command made."""
        out = (self.confirm if argv[0] in ("category", "page") else self.go)(*argv)
        new = out.get("created")
        if not new:
            raise EtapiError(0, "LIVE_TEST", f"{' '.join(map(str, argv[:2]))} made nothing: {out.get('stopped') or out}")
        return new["id"] if isinstance(new, dict) else new

    def direct(self, method, *args, **kw):
        """A write that no command does, such as a page made by hand. Fenced like the others."""
        self.client.can_write = True
        try:
            return getattr(self.fence, method)(*args, **kw)
        finally:
            self.client.can_write = False

    def v(self, i):
        return "--version", version(self.fence.get_note(i))

    # -- rules ---------------------------------------------------------------------------------------------

    def rules(self, **parts):
        """Write the rules of this run. parts: more settings for a table, or more tables, as text."""
        self.parts.update(parts)
        p = self.parts
        rules_file.PATH.write_text(f"""
[areas]
top = "{self.top}"
system = "{p['system']}"
templates = "{p['templates']}"
{p.get('copy', '')}
[titles]
unique = true
exempt = ["{p['system']}"]
taxonomy_labels = ["shelf"]
[taxonomy]
note_type = "book"
[fields]
base_template = "{p['base']}"
[protect.shelves]
reason = "it is part of the shelving"
blocks = ["title", "delete"]
labels = ["shelf"]
{p.get('types', '')}
{p.get('pages', '')}
""", encoding="utf-8")

    # -- the test ------------------------------------------------------------------------------------------

    def run(self):
        """Set up, try everything, and clean up whatever happens. Returns whether all went well."""
        if leftovers(self.client):
            self.say(f"There is already a note titled {TITLE!r} at the top. Run this with --clean first.")
            return False
        before, path = others(self.client), rules_file.PATH
        with tempfile.TemporaryDirectory() as tmp:
            self.tmp = Path(tmp)
            try:
                rules_file.PATH = self.tmp / "trilium-rules.toml"
                self.client.can_write = True
                self.client.create_backup(BACKUP)
                self.top = self.fence.start()
                self.client.can_write = False
                self.scenario()
            except Exception as e:  # whatever it was, clean up and say so
                self.check("the run got to its end", False, f"{type(e).__name__}: {e}")
            finally:
                rules_file.PATH = path
                self.clean_up(before)
        self.say(f"Backups the commands asked for, not made: {self.fence.backups}")
        return not self.failed

    def clean_up(self, before):
        try:
            if self.top:
                self.client.can_write = True
                self.fence.delete_note(self.top)
            left = leftovers(self.client)
            self.check("the throwaway note is removed", not left, left)
            after = others(self.client)
            changed = [i for i in {*before, *after} if before.get(i) != after.get(i) and i not in left]
            self.check("your own notes are unchanged", not changed, f"{len(changed)} differ, unless you changed them yourself meanwhile: {changed[:5]}")
        except (EtapiError, Outside) as e:
            self.check("cleaning up", False, f"{e}. Look at the note {TITLE!r}, then run this with --clean")
        finally:
            self.client.can_write = False

    def file(self, name, data):
        path = self.tmp / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def scenario(self):
        self.set_up()
        self.notes()
        self.records()
        self.places()
        self.versions_and_files()
        self.web_pages()
        self.pages()
        self.templates()

    def set_up(self):
        f, go, confirm, check, made = self.fence, self.go, self.confirm, self.check, self.made
        note = lambda parent, title, **kw: self.direct("create_note", parent, title, **{"content": "", **kw})["note"]["noteId"]
        system = note(self.top, "Machinery")
        self.press, self.ledger = note(system, "Press"), note(system, "Ledger", type="code", mime="application/json", content='{"ids": {}}')
        templates = note(system, "Moulds")
        base = note(templates, "Common")
        self.direct("create_attribute", base, "label", "template", "")
        self.direct("create_attribute", base, "label", "label:tag", "multi,text")
        self.rules(system=system, templates=templates, base=base)
        check("rules show", go("rules", "show").get("holds") is True)
        copy = confirm("rules", "create-copy")
        self.rules(copy=f'rules_copy = "{copy["created"]}"')
        out = go("backup", "--name", "live")
        check("backup saves the rules to their note", out.get("rulesCopy") == "saved" and f.get_note_content(copy["created"]).decode() == rules_file.PATH.read_text(encoding="utf-8"), out)

        shelf = lambda title, under=self.top: made("category", "create", "--title", title, "--level", "shelf", "--under", under)
        self.fiction = shelf("Fiction")
        self.novels, self.poems, self.diaries, self.birds, self.recipes = shelf("Novels", self.fiction), shelf("Poems", self.fiction), shelf("Diaries"), shelf("Birds"), shelf("Recipes")
        check("category create", f.get_note(self.novels)["type"] == "book", self.novels)
        mould = lambda title, *more: made("template", "create", "--title", title, *more)
        self.book = mould("Book", "--home", self.novels, "--body", self.file("plot.md", "## Plot"))
        poem, diary = mould("Poem", "--home", self.poems), mould("Diary", "--home", self.diaries)
        watch, sighting = mould("Watch", "--home", self.birds), mould("Sighting", "--home-below", self.birds)
        recipe = mould("Recipe", "--home", self.recipes)
        fields = {self.novels: (("rating", "number", "--decimals", 1), ("state", "select", "--options", "wanted;owned"), ("sequelTo", "note")),
                  self.diaries: (("day", "date"), ("hour", "time"), ("rain", "number")), self.birds: (("seen", "date"), ("at", "time"), ("bird", "text"), ("heads", "number")),
                  self.recipes: (("source", "url"), ("servings", "number"))}
        done = [confirm("field", "set", home, name, "--type", *rest) for home, found in fields.items() for name, *rest in found]
        check("field set", all("changed" in x for x in done), done)
        self.rules(types=f"""
[types.{self.book}]
required = ["state"]
[types.{poem}]
nests = true
[types.{diary}.record]
date_field = "day"
time_field = "hour"
title = "{{date}} {{time}}"
needs_one_of = ["rain"]
[types.{watch}.record]
date_field = "seen"
title = "{{date}} Birds"
[types.{sighting}]
unique_in_parent = true
[types.{sighting}.record]
date_field = "seen"
time_field = "at"
title = "{{bird}} {{time}}"
needs_one_of = ["heads"]
day_type = "{watch}"
[types.{recipe}.web]
kind = "Recipe"
[types.{recipe}.web.fields]
source = "url"
servings = "recipeYield"
""")
        out = go("types")
        check("types", set(out.get("types", ())) == {"book", "poem", "diary", "watch", "sighting", "recipe"}, out)
        check("tree", "Novels" in json.dumps(go("tree")))

    def notes(self):
        f, go, confirm, check, made = self.fence, self.go, self.confirm, self.check, self.made
        text = self.file("sea.md", "## Notes\n\n- [ ] read\n- [x] buy\n\nSee [[Lamp]].")
        self.lamp = made("create", "--type", "book", "--title", "Lamp", "--set", "state=wanted", "--set", "rating=2")
        self.sea = made("create", "--type", "book", "--title", "The Sea Road", "--set", "state=owned", "--set", "rating=4", "--set", "tag=blue", "--set", "tag=old", "--body", text)
        n = go("read", self.sea)
        check("create: text and fields", n.get("fields") == {"rating": "4", "state": "owned", "tag": ["blue", "old"]} and "[ ] read" in n["text"] and "[x] buy" in n["text"], n)
        check("create: Trilium registers the link", self.sea in [x["id"] for x in go("read", self.lamp)["linkedFrom"]])
        check("create: without text, the template's", "Plot" in go("read", self.lamp)["text"])
        check("create: refuses a value that doesn't fit", "not a valid number" in go("create", "--type", "book", "--title", "Bad", "--set", "state=owned", "--set", "rating=lots").get("stopped", ""))
        check("create: refuses a title that is taken", "already a note titled" in go("create", "--type", "book", "--title", "lamp", "--set", "state=owned").get("stopped", ""))
        check("find: by field", [x["id"] for x in go("find", "--type", "book", "--where", "rating>3")["notes"]] == [self.sea])
        check("find: by text", self.sea in [x["id"] for x in go("find", "--text", "Lamp")["notes"]])

        old = self.v(self.sea)
        up = go("update", self.sea, *old, "--set", "rating=4.5", "--set", "sequelTo=Lamp", "--add", "tag=new", "--unset", "tag=old", "--append", self.file("more.md", "## More"))
        check("update: fields, link and text", up.get("note", {}).get("fields") == {"rating": "4.5", "state": "owned", "tag": ["blue", "new"], "sequelTo": self.lamp} and "More" in go("read", self.sea)["text"], up)
        check("update: gives the version of now", up.get("version") == self.v(self.sea)[1])
        check("update: refuses an old version", "changed since" in go("update", self.sea, *old, "--set", "rating=1").get("stopped", ""))
        check("update: swaps one piece", "changed" in go("update", self.sea, *self.v(self.sea), "--replace", "More", "Less") and "Less" in go("read", self.sea)["text"])

        self.ode = made("create", "--type", "poem", "--title", "Ode")
        self.ode2 = made("create", "--type", "poem", "--title", "Ode Part Two", "--parent", self.ode)
        confirm("rename", self.poems, "Ode", "Hymn")
        check("rename: a name in several titles", [f.get_note(i)["title"] for i in (self.ode, self.ode2)] == ["Hymn", "Hymn Part Two"])
        check("delete: refuses while something links to it", "--break-links" in confirm("delete", self.lamp, *self.v(self.lamp)).get("stopped", ""))
        check("delete: refuses what the rules protect", "protect.shelves" in go("delete", self.novels, *self.v(self.novels)).get("stopped", ""))

    def records(self):
        f, go, check, made = self.fence, self.go, self.check, self.made
        day = made("create", "--type", "diary", "--date", "2026-01-31", "--time", "07:45", "--set", "rain=2")
        check("record: titled by its moment", f.get_note(day)["title"] == "2026-01-31 07:45")
        go("update", day, *self.v(day), "--set", "hour=21:10")
        check("record: the title follows the time", f.get_note(day)["title"] == "2026-01-31 21:10")
        out = go("create", "--type", "sighting", "--date", "2026-02-01", "--time", "08:00", "--set", "bird=Wren", "--set", "heads=2")
        check("record: makes the note for its day", out.get("alsoCreated", {}).get("title") == "2026-02-01 Birds", out)
        other = go("create", "--type", "sighting", "--date", "2026-02-02", "--time", "08:00", "--set", "bird=Crane", "--set", "heads=1")["alsoCreated"]["id"]
        wren = out["created"]["id"]
        self.confirm("move", wren, "--to", other, *self.v(wren))
        n = go("read", wren)
        check("move: a record gets the date of its new day", n.get("fields", {}).get("seen") == "2026-02-02" and f.get_note(wren)["parentNoteIds"] == [other], n)

    def places(self):
        f, go, confirm, check = self.fence, self.go, self.confirm, self.check
        elegies = self.made("category", "create", "--title", "Elegies", "--level", "shelf", "--under", self.fiction)
        out = go("template", "update", "Poem", "--version", go("template", "read", "Poem")["version"], "--home", elegies)
        check("template update: another place gives it out", "changed" in out, out)
        out = go("clone", self.ode, "--to", elegies, *self.v(self.ode))
        check("clone", len(out.get("places", ())) == 2, out)
        out = confirm("remove-place", self.ode, "--from", self.poems, *self.v(self.ode))
        check("remove-place", f.get_note(self.ode)["parentNoteIds"] == [elegies], out)
        out = confirm("move", self.ode, "--to", self.poems, *self.v(self.ode))
        check("move: with what is under it", f.get_note(self.ode)["parentNoteIds"] == [self.poems] and f.get_note(self.ode2)["parentNoteIds"] == [self.ode], out)
        first = go("delete", self.ode, *self.v(self.ode))
        check("delete: a preview deletes nothing", "nothingDeleted" in first and f.get_note(self.ode)["title"] == "Hymn", first)
        go("delete", self.ode, *self.v(self.ode), "--with-children", "--confirm", first.get("plan", "none"))
        check("delete: with what is under it", "stopped" in go("read", self.ode) and "stopped" in go("read", self.ode2))
        check("undelete: lists it", self.ode in [x["id"] for x in go("undelete").get("canBeRestored", ())])
        out = confirm("undelete", self.ode)
        check("undelete: with what was under it", out.get("notes") == 2 and "id" in go("read", self.ode2), out)

    def versions_and_files(self):
        f, go, confirm, check = self.fence, self.go, self.confirm, self.check
        self.direct("create_revision", self.lamp)
        old = f.get_note_content(self.lamp)
        go("update", self.lamp, *self.v(self.lamp), "--body", self.file("new.md", "Other text"))
        revisions = go("revision", "list", self.lamp)["revisions"]
        first = revisions[-1]["id"]
        check("revision: list and read", "Plot" in go("revision", "read", first).get("text", ""), revisions)
        out = confirm("revision", "restore", first, *self.v(self.lamp))
        check("revision restore", f.get_note_content(self.lamp) == old and len(go("revision", "list", self.lamp)["revisions"]) > len(revisions), out)

        data = bytes(range(256))
        out = go("attachment", "add", self.lamp, "--file", self.file("map.bin", data), *self.v(self.lamp))
        found = go("attachment", "list", self.lamp)["attachments"]
        check("attachment: add and list", [x["title"] for x in found] == ["map.bin"], out)
        copy = self.tmp / "copy.bin"
        go("attachment", "download", found[0]["id"], "--out", copy)
        check("attachment download: every byte", copy.exists() and copy.read_bytes() == data)
        check("attachment delete: refuses while the text shows it", "still shows" in go("attachment", "delete", found[0]["id"], *self.v(self.lamp)).get("stopped", ""))
        go("update", self.lamp, *self.v(self.lamp), "--body", self.file("plain.md", "No file here"), "--drop-embeds")
        confirm("attachment", "delete", found[0]["id"], *self.v(self.lamp))
        check("attachment delete", go("attachment", "list", self.lamp)["attachments"] == [])

    def web_pages(self):
        go, check = self.go, self.check
        data = {"@type": "Recipe", "name": "Leek Soup", "recipeYield": "4 servings", "recipeIngredient": ["1 leek", "2 [[Lamp]]"], "recipeInstructions": "Chop.\nBoil."}
        pages = {"page data": f'<script type="application/ld+json">{json.dumps(data)}</script>'}
        if importlib.util.find_spec("recipe_scrapers"):
            pages["recipe-scrapers"] = OLD_PAGE
        else:
            self.say("skip  fetch with recipe-scrapers, which isn't installed")
        for how, html in pages.items():
            got = go("fetch", "https://example.com/soup", "--type", "recipe", "--html", self.file("page.html", html), "--out", self.tmp / f"{how}.md")
            check(f"fetch: {how}", got.get("readFrom") == how and got["fields"].get("servings") == "4", got)
            i = self.made("create", "--type", "recipe", "--title", got["title"], "--body", got["body"], *[x for k, v in got["fields"].items() for x in ("--set", f"{k}={v}")])
            n = go("read", i)
            check(f"fetch: saved from {how}", n.get("fields") == got["fields"] and "leek" in n["text"] and not n.get("linksTo"), n)

    def pages(self):
        f, go, confirm, check, made = self.fence, self.go, self.confirm, self.check, self.made
        code = {"lib.js": LIB, "style.css": CSS, "listing.js": "el(CFG.fields);\n", "folder.js": "el(CFG.source);\n"}
        out = confirm("source", "add", *[self.file(n, t) for n, t in code.items()], "--folder", "Inks")
        ink = out["created"]
        self.rules(pages=f"""
[pages]
published = "{self.press}"
manifest = "{self.ledger}"
sources = "{out['folder']}"
library = "{ink['lib.js']}"
style = "{ink['style.css']}"
list = "{ink['listing.js']}"
folder = "{ink['folder.js']}"
""")
        check("source: add, list and read", len(go("source", "list")["sources"]) == 4 and go("source", "read", "lib.js").get("version") == self.v(ink["lib.js"])[1])
        fine = lambda n: (c := go("page", "check")).get("upToDate") == n and not c["differ"] and not c["problems"]
        out = confirm("page", "create", self.novels)
        check("page create", f.get_note(self.novels)["type"] == "render" and fine(1), out)
        shown = lambda i: [a["value"] for a in f.get_note(i)["attributes"] if a["name"] == "renderNote" and a["noteId"] == i]
        confirm("page", "create", self.novels, "--off")
        check("page create: off, and on again", f.get_note(self.novels)["type"] == "book" and not shown(self.novels) and "turnedOn" in confirm("page", "create", self.novels))
        confirm("field", "set", self.novels, "pages", "--type", "number")
        check("page refresh-fields", go("page", "check").get("fieldsBehind") and confirm("page", "refresh-fields", self.novels).get("adds") == ["pages"] and "fieldsBehind" not in go("page", "check"))

        settings = f'const CFG = {json.dumps({"shelf": self.fiction})};'
        html = self.direct("create_note", self.press, "Late Page", type="code", mime="text/html", content=f'<style>\n{CSS}</style>\n<div class="page"></div>\n')["note"]["noteId"]
        script = self.direct("create_note", html, "Late Script", type="code", mime=FRONT, content=f"{settings}\n{LIB}\nel('late');\n")["note"]["noteId"]
        out = confirm("page", "register", "late", "--note", html)
        check("page register", fine(2) and len(go("page", "list")["pages"]) == 2, out)
        path = self.tmp / "late.js"
        go("page", "read", "late", "--out", path)
        check("page read", path.exists() and path.read_bytes() == b"el('late');\n")
        out = confirm("page", "update", "late", *self.v(script), "--file", self.file("late2.js", "el('later');\n"))
        check("page update", f.get_note_content(script).decode() == f"{settings}\n{LIB}\nel('later');\n", out)

        poems = confirm("page", "create", self.poems)
        before = shown(self.poems)
        out = confirm("page", "render", "Verses", "--file", self.file("verses.jsx", "export default () => <p/>;\n"), "--title", "Verses", "--set", f"poems={self.poems}", "--on", self.poems)
        check("page render: a new JSX page", shown(self.poems) == [out.get("note")] and f.get_note(out["note"])["mime"] == "text/jsx", (poems, out))
        confirm("page", "render", "Verses", "--off")
        check("page render: off", shown(self.poems) == before)
        labels = lambda i: [a["name"] for a in f.get_note(i)["attributes"] if a["noteId"] == i and a["type"] == "label"]
        card = confirm("page", "widget", "Card", "--file", self.file("card.js", "class Card {}\n"), "--title", "Card", "--set", f"template={self.book}", "--uses", "el").get("note")
        on = labels(card)
        confirm("page", "widget", "Card", "--off")  # soon after: Trilium loads a widget that is on when it starts
        check("page widget: on and off", on == ["widget"] and labels(card) == [])
        source = self.file("panel.jsx", 'import { defineWidget } from "trilium:preact";\nexport default defineWidget({ parent: "right-pane", render: () => null });\n')
        panel = confirm("page", "widget", "Panel", "--file", source, "--title", "Panel", "--set", f"template={self.book}").get("note")
        mime = f.get_note(panel)["mime"]
        confirm("page", "widget", "Panel", "--off")
        check("page widget: a JSX widget", mime == "text/jsx" and labels(panel) == [])

        out = confirm("source", "update", "lib.js", *self.v(ink["lib.js"]), "--replace", "é", "è")
        check("source update: changes no page", len(go("page", "check")["differ"]) >= 3 and "è" not in f.get_note_content(script).decode(), out)
        out = confirm("page", "publish")
        check("page publish", "è" in f.get_note_content(script).decode() and {x["page"] for x in go("page", "check")["differ"]} <= {"Card"}, out)  # a widget that is off is left alone

    def templates(self):
        go, confirm, check = self.go, self.confirm, self.check
        self.made("template", "create", "--title", "Essay", "--label", "iconClass=bx bx-pen")
        read = lambda t: go("template", "read", t)
        go("template", "update", "Essay", "--version", read("Essay")["version"], "--title", "Article", "--remove-label", "iconClass")
        now = read("Article")
        check("template: create, update and read", now.get("labels") == {} and now.get("inherits") == "Common", now)
        check("template delete: refuses one in use", "can't be deleted" in go("template", "delete", "Book", "--version", read("Book")["version"]).get("stopped", ""))
        go("template", "update", "Article", "--version", now["version"], "--page", "Verses")
        now = read("Article")
        out = go("template", "update", "Article", "--version", now["version"], "--no-page")
        check("template: shows a page, and text again", now.get("format") == "render" and read("Article").get("format") == "text", (now, out))
        now = read("Article")
        confirm("template", "delete", "Article", "--version", now["version"])
        check("template: delete and list", "Article" not in [t["title"] for t in go("template", "list")["templates"]])


def clean(client, yes, say=print):
    """Remove what an interrupted run left behind, if it is certain that a run made it. Returns whether nothing is left."""
    found = leftovers(client)
    if not found:
        say("Nothing was left behind.")
        return True
    fine = True
    for i in found:
        tree, top = Tree(client), client.get_note(i)
        born = lambda n: n.get("utcDateCreated") or n["dateCreated"]
        inside = tree.below(i)
        why = "it is in another place too" if top["parentNoteIds"] != ["root"] else \
            "its text is not that of the live test" if client.get_note_content(i).decode("utf-8", "replace").strip() != TEXT else \
            "a note under it is older, so the test didn't make that one" if any(born(n) < born(top) for n in inside.values()) else \
            "a note under it is somewhere else too" if any(set(n["parentNoteIds"]) - set(inside) for j, n in inside.items() if j != i) else None
        if why:
            say(f"{i} was left alone: {why}. Look at it in Trilium.")
            fine = False
        elif not yes:
            say(f"Would remove {i} and the {len(inside) - 1} note(s) under it. Add --yes to do it.")
            fine = False
        else:
            client.can_write = True
            client.delete_note(i)
            client.can_write = False
            say(f"Removed {i} and the {len(inside) - 1} note(s) under it.")
    return fine


def main():
    p = argparse.ArgumentParser(description="Try the guarded commands on your real server, in a throwaway note.")
    p.add_argument("--clean", action="store_true", help="only look for what an interrupted run left behind")
    p.add_argument("--yes", action="store_true", help="with --clean: remove it")
    a = p.parse_args()
    if a.yes and not a.clean:
        p.error("--yes goes with --clean")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        client = EtapiClient.from_env()
        client.can_write = False
        if a.clean:
            return 0 if clean(client, a.yes) else 1
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # so that it cleans up then too
        if not all(map(importlib.util.find_spec, ("markdown_it", "linkify_it"))):
            print("This needs the optional packages: pip install -e .[markdown,web]")
            return 1
        run = Run(client)
        started = subprocess.run([sys.executable, "-m", "trilium_ai_toolkit", "etapi", "app-info"], cwd=ROOT / "src", capture_output=True, timeout=60)
        run.check("a command starts and reaches the server", started.returncode == 0)
        ok = not run.failed and run.run()
    except (ConfigError, EtapiError) as e:
        print(f"Stopped: {e}")
        return 1
    print("All passed." if ok else f"{len(run.failed)} failed.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
