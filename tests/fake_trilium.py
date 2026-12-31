"""An in-memory Trilium that answers like EtapiClient, filled with a made-up library."""
import dataclasses
import itertools
import json
import re
from pathlib import Path

from trilium_ai_toolkit.etapi import EtapiError, WritesOff
from trilium_ai_toolkit.notes import rules_file

EXAMPLE = Path(__file__).resolve().parents[1] / "trilium-rules.example.toml"  # written for the library below

STAMP = {"dateCreated": "2026-01-01 00:00:00", "dateModified": "2026-01-01 00:00:00"}


class FakeTrilium:
    def __init__(self, title="Library"):
        self.count, self.n, self.text, self.fail_on, self.writes, self.backups = itertools.count(), {}, {}, None, 0, []
        self.can_write, self.files, self.revisions, self.prefixes, self.gone, self.history, self.left = True, {}, {}, {}, {}, [], {}
        self.n["root"] = {"noteId": "root", "title": title, "type": "render", "mime": "", "parentNoteIds": [], "childNoteIds": [], "attributes": [], **STAMP}
        self.text["root"] = ""

    # -- building the sample, without Trilium's side effects
    def add(self, note_id, parent, title, *attributes, type="text", mime="text/html", content=""):
        self.n[note_id] = {"noteId": note_id, "title": title, "type": type, "mime": mime, "parentNoteIds": [parent], "childNoteIds": [], "attributes": [], **STAMP}
        self.text[note_id] = content
        self.n[parent]["childNoteIds"].append(note_id)
        for a in attributes:
            self.attach(note_id, *a)

    def attach(self, note_id, kind, name, value="", inheritable=False):
        self.n[note_id]["attributes"].append({"attributeId": f"a{next(self.count)}", "noteId": note_id, "type": kind, "name": name,
                                              "value": str(value), "isInheritable": inheritable})

    def place(self, note_id, parent):
        self.n[note_id]["parentNoteIds"].append(parent)
        self.n[parent]["childNoteIds"].append(note_id)

    def state(self):
        """Everything a user would notice, per note."""
        return {i: (n["title"], n["type"], self.text[i], sorted(n["parentNoteIds"]), sorted((a["type"], a["name"], a["value"]) for a in n["attributes"]),
                    sorted((x["title"], x["content"]) for x in self.files.values() if x["ownerId"] == i)) for i, n in self.n.items()}

    # -- the client
    def _write(self, name=None):
        if not self.can_write:
            raise WritesOff("POST", "/")
        if name is not None and name == self.fail_on:
            raise EtapiError(500, "BROKEN", "server error")
        self.writes += 1

    def get_note(self, i):
        seen, out, todo = set(), list(self.n[i]["attributes"]), list(self.n[i]["parentNoteIds"])
        linked = [a["value"] for a in out if a["type"] == "relation" and a["name"] in ("template", "inherit")]
        while linked:  # like Trilium, take everything a template or base carries
            t = self.n.get(linked.pop(), {}).get("attributes", [])
            out += [a for a in t if not (a["type"] == "label" and a["name"] == "template")]
            linked += [a["value"] for a in t if a["type"] == "relation" and a["name"] == "inherit"]
        while todo:
            p = todo.pop()
            if p in self.n and p not in seen:
                seen.add(p)
                out += [a for a in self.n[p]["attributes"] if a["isInheritable"]]
                todo += self.n[p]["parentNoteIds"]
        return {**self.n[i], "parentNoteIds": list(self.n[i]["parentNoteIds"]), "attributes": out, "blobId": self.text[i],
                "parentBranchIds": [f"{p}_{i}" for p in self.n[i]["parentNoteIds"]]}

    def search_notes(self, q):
        if q.startswith("note.ancestors"):
            top = q.split("'")[1]
            under = lambda i: i == top or any(under(p) for p in self.n[i]["parentNoteIds"])
            return {"results": [self.get_note(i) for i in self.n if under(i)]}
        q = q.strip('"').lower()
        return {"results": [self.get_note(i) for i in self.n if q in (self.n[i]["title"] + self.text[i]).lower()]}

    def get_note_content(self, i):
        return self.text[i].encode()

    def create_note(self, parent, title, type="text", content="", mime="text/html"):
        self._write()
        i = f"new{next(self.count)}"
        self.add(i, parent, title, type=type, mime=mime, content=content)
        for a in self.n[parent]["attributes"]:
            if a["name"].startswith("child:"):  # Trilium removes one prefix, once, when the note is created
                self.attach(i, a["type"], a["name"][6:], a["value"], a["isInheritable"])
                if a["name"] == "child:template" and not content:
                    self.text[i] = self.text[a["value"]]
        return {"note": self.get_note(i)}

    def put_note_content(self, i, content):
        self._write("content")
        self.text[i] = content

    def patch_note(self, i, **fields):
        self._write("title")
        self.n[i].update(fields)

    def delete_note(self, i):
        self._write("delete")
        self._remove(i, f"d{next(self.count)}")

    def _remove(self, i, delete_id):
        """Like Trilium: takes along the notes under it that have no other place, and every relation to what is gone."""
        self.history.append({"noteId": i, "title": self.n[i]["title"], "current_title": self.n[i]["title"], "current_isDeleted": True, "current_deleteId": delete_id,
                             "current_isProtected": False, "date": STAMP["dateModified"]})
        self.gone[i] = self.n[i], self.text[i], delete_id, list(self.n[i]["parentNoteIds"])
        for p in self.n[i]["parentNoteIds"]:
            self.n[p]["childNoteIds"].remove(i)
        for c in list(self.n[i]["childNoteIds"]):
            self.n[c]["parentNoteIds"].remove(i)
            if not self.n[c]["parentNoteIds"]:
                self._remove(c, delete_id)
                self.gone[c][3].append(i)
        del self.n[i], self.text[i]
        for n in self.n.values():
            n["attributes"] = [a for a in n["attributes"] if not (a["type"] == "relation" and a["value"] == i)]

    def get_note_history(self, ancestor="root"):
        def under(i):
            return i == ancestor or any(under(p) for p in (self.n[i]["parentNoteIds"] if i in self.n else [*self.gone[i][3], *self.left.get(i, ())]))  # a deleted note also counts under the places it had left before

        # only a note under one that still exists can come back
        return [{**x, "canBeUndeleted": any(p in self.n for p in self.gone[x["noteId"]][3])} for x in reversed(self.history) if x["noteId"] in self.gone and under(x["noteId"])]

    def undelete_note(self, i):
        self._write("undelete")
        note, text, delete_id, old = self.gone.pop(i)
        self.n[i], self.text[i] = {**note, "parentNoteIds": [p for p in old if p in self.n], "childNoteIds": []}, text
        for p in self.n[i]["parentNoteIds"]:
            self.n[p]["childNoteIds"].append(i)
        for c in [c for c, g in self.gone.items() if i in g[3] and g[2] == delete_id]:
            self.undelete_note(c)

    # places
    def get_branch(self, b):
        parent, _, note = b.partition("_")
        return {"branchId": b, "noteId": note, "parentNoteId": parent, "prefix": self.prefixes.get(b)}

    def create_branch(self, i, parent, prefix=None):
        self._write("place")
        self.place(i, parent)
        if prefix:
            self.prefixes[f"{parent}_{i}"] = prefix

    def delete_branch(self, b):
        self._write("unplace")
        parent, _, i = b.partition("_")
        if self.n[i]["parentNoteIds"] == [parent]:  # its last place: Trilium deletes the note
            return self._remove(i, f"d{next(self.count)}")
        self.n[i]["parentNoteIds"].remove(parent)
        self.n[parent]["childNoteIds"].remove(i)
        self.left.setdefault(i, []).append(parent)

    # revisions
    def create_revision(self, i):
        self._write("revision")
        r, n = f"r{next(self.count)}", self.n[i]
        self.revisions[r] = {"revisionId": r, "noteId": i, "type": n["type"], "mime": n["mime"], "title": n["title"], "blobId": self.text[i], "isProtected": False, "source": "etapi",
                             "contentLength": len(self.text[i]), "dateLastEdited": STAMP["dateModified"], "dateCreated": STAMP["dateCreated"], "utcDateCreated": f"{next(self.count):06}"}

    def get_note_revisions(self, i):
        return [r for r in self.revisions.values() if r["noteId"] == i]

    def get_revision(self, r):
        if r not in self.revisions:
            raise EtapiError(404, "REVISION_NOT_FOUND", "no such revision")
        return self.revisions[r]

    def get_revision_content(self, r):
        return self.revisions[r]["blobId"].encode()

    # attachments
    def create_attachment(self, i, role, mime, title, content=""):
        self._write("attachment")
        x = f"f{next(self.count)}"
        self.files[x] = {"attachmentId": x, "ownerId": i, "role": role, "mime": mime, "title": title, "content": content.encode(), "blobId": content, "contentLength": len(content)}
        return self.files[x]

    def put_attachment_content(self, x, content, binary=False):
        self._write("upload")
        self.files[x].update(content=content, blobId=content.hex(), contentLength=len(content))

    def get_attachment(self, x):
        if x not in self.files:
            raise EtapiError(404, "ATTACHMENT_NOT_FOUND", "no such attachment")
        return self.files[x]

    def get_note_attachments(self, i):
        return [x for x in self.files.values() if x["ownerId"] == i]

    def get_attachment_content(self, x):
        return self.files[x]["content"]

    def delete_attachment(self, x):
        self._write("drop")
        del self.files[x]

    def create_attribute(self, i, kind, name, value="", isInheritable=False):
        self._write(name)
        self.attach(i, kind, name, value, isInheritable)

    def patch_attribute(self, attribute_id, value=""):
        self._write("patch")
        next(a for n in self.n.values() for a in n["attributes"] if a["attributeId"] == attribute_id)["value"] = value

    def get_attribute(self, attribute_id):
        return next(a for n in self.n.values() for a in n["attributes"] if a["attributeId"] == attribute_id)

    def create_backup(self, name):
        if not self.can_write:
            raise WritesOff("PUT", "/backup")
        if self.fail_on == "backup":
            raise EtapiError(500, "BROKEN", "server error")
        self.backups.append((name, dict(self.text)))

    def delete_attribute(self, attribute_id):
        self._write()
        for n in self.n.values():
            n["attributes"] = [a for a in n["attributes"] if a["attributeId"] != attribute_id]


def field(name, rule, kind="label"):
    return "label", f"{kind}:{name}", f"promoted,{rule}", True


def shelf(value):
    return "label", "shelf", value, True


def library():
    f = FakeTrilium()
    f.add("machinery", "root", "Machinery")
    f.add("moulds", "machinery", "Moulds")
    f.add("widget", "machinery", "Widget", type="code", mime="application/javascript;env=frontend")
    f.add("tBase", "moulds", "Common", ("label", "template"), ("label", "label:tag", "multi,text"))
    base = ("relation", "inherit", "tBase")
    f.add("tBook", "moulds", "Book", ("label", "template"), base, content="<h2>Plot</h2>")
    f.add("tPoem", "moulds", "Poem", ("label", "template"), base)
    f.add("tMemo", "moulds", "Memo", ("label", "template"), base, type="code", mime="text/x-markdown", content="# Memo")
    f.add("tChapter", "moulds", "Chapter", ("label", "template"), base)
    f.add("tSpare", "moulds", "Spare", ("label", "template"), base)

    f.add("tDiary", "moulds", "Diary", ("label", "template"), base)

    f.add("fiction", "root", "Fiction", shelf("fiction"), type="book")
    f.add("novels", "fiction", "Novels", shelf("novels"), ("label", "collection"), field("rating", "single,number"), field("read", "single,date"),
          field("lent", "single,boolean"), field("site", "single,url"), field("state", "single,select,options=wanted;owned"),
          field("sequelTo", "single", "relation"), ("relation", "child:template", "tBook"), type="book")
    f.add("poems", "fiction", "Poems", shelf("poems"), field("mood", "single,text"), ("relation", "child:template", "tPoem"), type="render")
    f.add("clubs", "root", "Clubs", shelf("clubs"), type="book")
    for club, title in (("club1", "Tuesday Club"), ("club2", "Sunday Club")):
        f.add(club, "clubs", title, shelf(title.lower().replace(" ", "-")), field("open", "single,boolean"), ("relation", "child:template", "tMemo"), content="<p>About</p>")
    f.add("series", "root", "Series", ("relation", "child:child:template", "tChapter"), type="book")
    f.add("oldSeries", "series", "Old Series")  # made before Series handed out a template

    book = ("relation", "template", "tBook")
    f.add("sea", "novels", "The Sea Road", book, ("label", "rating", "4"), ("label", "state", "owned"), ("label", "tag", "blue"), ("label", "tag", "old"),
          content='<p>A road.</p><img src="api/images/pic1/map.png">')
    f.add("hill", "novels", "The Hill Road", book, ("label", "rating", "2"), ("label", "state", "wanted"), ("relation", "sequelTo", "sea"), content="<p>After The Sea Road</p>")
    f.add("lamp", "novels", "Lamp", book, ("label", "rating", "10"), ("label", "state", "wanted"))
    f.add("ode", "poems", "Ode", ("relation", "template", "tPoem"))
    f.add("ode2", "ode", "Ode Part Two", ("relation", "template", "tPoem"))
    f.add("memo", "club1", "Tuesday Club Plan", ("relation", "template", "tMemo"), type="code", mime="text/x-markdown", content="# Plan")
    f.add("diary", "root", "Diaries", ("label", "collection"), field("day", "single,date"), field("hour", "single,time"), field("rain", "single,number"), field("warmth", "single,number"),
          ("relation", "child:template", "tDiary"), type="book")
    f.add("day1", "diary", "2026-01-05", ("relation", "template", "tDiary"), ("label", "day", "2026-01-05"), ("label", "rain", "3"))  # no time
    f.add("day2", "diary", "2026-01-06 07:45", ("relation", "template", "tDiary"), ("label", "day", "2026-01-06"), ("label", "hour", "07:45"), ("label", "rain", "1"), ("label", "warmth", "12"))
    f.writes = 0
    return f


def rules(**changes):
    """The example rules, which fit the library."""
    return dataclasses.replace(rules_file.load(EXAMPLE), **changes)


# Records under a day, added to the library: a day of bird watching holds one note per sighting.
DAY_RULES = """
[types.tWatch.record]
date_field = "seen"
title = "{date} Birds"

[types.tSighting]
unique_in_parent = true

[types.tSighting.record]
date_field = "seen"
time_field = "at"
title = "{bird} {time}"
needs_one_of = ["heads", "minutes"]
day_type = "tWatch"
"""


def watched():
    f = library()
    f.add("tWatch", "moulds", "Watch", ("label", "template"), ("relation", "inherit", "tBase"))
    f.add("tSighting", "moulds", "Sighting", ("label", "template"), ("relation", "inherit", "tBase"))
    f.add("birds", "root", "Birds", shelf("birds"), field("seen", "single,date"), field("at", "single,time"), field("bird", "single,select,options=Wren;Crane"),
          field("heads", "single,number"), field("minutes", "single,number"), ("relation", "child:template", "tWatch"), ("relation", "child:child:template", "tSighting"), type="render")
    for day in ("2026-02-01", "2026-02-02"):
        f.add(day[-2:], "birds", f"{day} Birds", ("relation", "template", "tWatch"), ("relation", "child:template", "tSighting"), ("label", "seen", day))
        f.add(f"wren{day[-2:]}", day[-2:], "Wren 08:00", ("relation", "template", "tSighting"), ("label", "seen", day), ("label", "at", "08:00"), ("label", "bird", "Wren"), ("label", "heads", "2"))
    f.writes = 0
    return f


# Scripted pages, added to the library: a printing press publishes them, and the inks are the code they share.
PAGE_RULES = """
[pages]
published = "press"
manifest = "ledger"
sources = "inks"
library = "ink-lib"
style = "ink-css"
list = "ink-list"
folder = "ink-folder"
container = "sheet"
date_field = "day"
"""
LIB, CSS = "const el = x => `é ${x}`;\n", ".sheet { color: red; }\n"
FRONT = "application/javascript;env=frontend"


def script(settings, code, lib=LIB):
    return f"const CFG = {json.dumps(settings)};\n{lib}\n{code}"


def sheet(css=CSS):
    return f'<style>\n{css}</style>\n<div class="sheet"></div>\n'


def widget_code(settings, code, lib=LIB, css=CSS):
    return f"const CFG = {json.dumps(settings)};\nconst CSS = {json.dumps(css)};\nfunction library(api) {{\n{lib}\nreturn {{ el }};\n}}\n{code}"


def paged():
    f = library()
    f.add("inks", "machinery", "Inks")
    for i, title, text in (("ink-lib", "lib.js", LIB), ("ink-css", "style.css", CSS), ("ink-list", "listing.js", "el(CFG.fields);\n"), ("ink-folder", "folder.js", "el(CFG.source);\n")):
        f.add(i, "inks", title, type="code", mime="text/plain", content=text)
    f.add("press", "machinery", "Press")
    ids = {"old": "gone", "2026": "day1"}  # entries that have nothing to do with pages

    def page(name, title, settings, code, shown=None):
        f.add(f"h-{name}", "press", f"{title} Page", type="code", content=sheet())
        f.add(f"s-{name}", f"h-{name}", f"{title} Script", type="code", mime=FRONT, content=script(settings, code))
        ids.update({f"html:{name}": f"h-{name}", f"js:{name}": f"s-{name}"})
        if shown:
            f.attach(shown, "relation", "renderNote", f"h-{name}")

    page("top", "Library", {"links": [["fiction", "Fiction"]]}, "el('top');\n", "root")
    page("rhymes", "Poems", {"poems": "poems"}, "el('shelf');\n", "poems")
    page("spare", "Spare", {"poems": "poems"}, "el('shelf');\n")  # the same code as Poems
    page("late", "Late", {"clubs": "clubs"}, "el('late');\n")
    ids = {k: v for k, v in ids.items() if not k.endswith(":late")}  # not in the manifest yet
    f.add("rainPage", "press", "Rain Chart", type="code", mime="text/jsx", content='const CFG = {"diary": "rainy"};\nexport default () => <p/>;\n')
    f.add("rainy", "root", "Rainy Days", ("relation", "renderNote", "rainPage"), shelf("rainy-days"), type="render")
    f.add("card", "press", "Book Card", type="code", mime=FRONT, content=widget_code({"template": "tBook"}, "class Card {}\n"))
    ids.update({"jsx:Rain": "rainPage", "was:Rain": "h-spare", "widget:Card": "card"})
    f.add("ledger", "machinery", "Ledger", type="code", mime="application/json", content=json.dumps({"ids": ids, "prints": {"a": 1}}))
    f.writes = 0
    return f


# A second set of notes that shares no names, labels, types or structure with the first.
BAND_RULES = """
[areas]
top = "root"
system = "backstage"
templates = "backstage"

[titles]
unique = true
exempt = ["backstage", "demos"]
taxonomy_labels = ["section"]

[fields]
base_template = ""
defined_on = ["pSong"]

[protect.contracts]
reason = "it is signed"
subtrees = ["contracts"]
blocks = ["create", "update", "title", "rename", "delete"]

[protect.sections]
reason = "it is a section"
labels = ["section"]
unless_labels = ["loose"]
blocks = ["title", "delete"]

[types.pGig]
required = ["venue", "fee"]
nests = true
meaning = "fee is before tax"

[types.pPractice.record]
date_field = "on"
title = "{date} Practice"
needs_one_of = ["drums", "voice"]
"""


def band():
    f = FakeTrilium("Band")
    f.add("backstage", "root", "Backstage")
    f.add("pGig", "backstage", "Gig", ("label", "template"))
    f.add("pSong", "backstage", "Song", ("label", "template"), ("label", "label:key", "single,text"))
    f.add("pPractice", "backstage", "Practice", ("label", "template"), type="code", mime="text/x-markdown")
    f.add("gigs", "root", "Gigs", ("label", "section", "gigs"), field("venue", "single,text"), field("fee", "single,number"), ("relation", "child:template", "pGig"))
    f.add("attic", "gigs", "Attic Night", ("relation", "template", "pGig"), ("label", "venue", "attic"), ("label", "fee", "50"))
    f.add("songs", "root", "Songs", ("label", "section", "songs"), ("label", "loose"), ("relation", "child:template", "pSong"), type="book")
    f.add("demos", "songs", "Demos", ("relation", "child:template", "pSong"))
    f.add("demo", "demos", "Slow Rain", ("relation", "template", "pSong"))
    f.add("practice", "root", "Practice Log", field("on", "single,date"), field("drums", "single,number"), field("voice", "single,number"),
          ("relation", "child:template", "pPractice"))
    f.add("p1", "practice", "2026-01-05 Practice", ("relation", "template", "pPractice"), ("label", "on", "2026-01-05"), ("label", "drums", "2"), type="code", mime="text/x-markdown")
    f.add("contracts", "root", "Contracts", ("relation", "child:template", "pSong"))
    f.add("deal", "contracts", "Deal", content="<p>Signed</p>")
    f.writes = 0
    return f


def ids_in(text):
    return re.findall(r"#root/(\w+)", text)
