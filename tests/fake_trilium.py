"""An in-memory Trilium that answers like EtapiClient, filled with a made-up library."""
import dataclasses
import itertools
import re
from pathlib import Path

from trilium_ai_toolkit.etapi import EtapiError
from trilium_ai_toolkit.notes import rules_file

EXAMPLE = Path(__file__).resolve().parents[1] / "trilium-rules.example.toml"  # written for the library below

STAMP = {"dateCreated": "2026-01-01 00:00:00", "dateModified": "2026-01-01 00:00:00"}


class FakeTrilium:
    def __init__(self, title="Library"):
        self.count, self.n, self.text, self.fail_on, self.writes, self.backups = itertools.count(), {}, {}, None, 0, []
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

    # -- the client
    def _write(self, name=None):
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
            if p not in seen:
                seen.add(p)
                out += [a for a in self.n[p]["attributes"] if a["isInheritable"]]
                todo += self.n[p]["parentNoteIds"]
        return {**self.n[i], "attributes": out, "blobId": self.text[i]}

    def search_notes(self, q):
        if q.startswith("note.ancestors"):
            return {"results": [self.get_note(i) for i in self.n]}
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
        for c in list(self.n[i]["childNoteIds"]):
            self.delete_note(c)
        for p in self.n[i]["parentNoteIds"]:
            self.n[p]["childNoteIds"].remove(i)
        del self.n[i], self.text[i]

    def create_attribute(self, i, kind, name, value="", isInheritable=False):
        self._write(name)
        self.attach(i, kind, name, value, isInheritable)

    def patch_attribute(self, attribute_id, value):
        self._write("patch")
        next(a for n in self.n.values() for a in n["attributes"] if a["attributeId"] == attribute_id)["value"] = value

    def create_backup(self, name):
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

    f.add("tDiary", "moulds", "Diary", ("label", "template"), base, type="code", mime="text/x-markdown", content="## Readings")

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
    f.add("diary", "root", "Diaries", ("label", "collection"), field("day", "single,date"), field("rain", "single,number"), field("warmth", "single,number"),
          ("relation", "child:template", "tDiary"), type="book")
    f.add("day1", "diary", "2026-01-05", ("relation", "template", "tDiary"), ("label", "day", "2026-01-05"), ("label", "rain", "3"),
          type="code", mime="text/x-markdown", content="## Readings\n\n| Field | Value |\n| --- | --- |\n| Rain (mm) | 3 |\n| Warmth |  |")
    f.writes = 0
    return f


def rules(**changes):
    """The example rules, which fit the library."""
    return dataclasses.replace(rules_file.load(EXAMPLE), **changes)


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

[types.pPractice.daily_log]
date_field = "on"
heading = "Hours"
rows = { drums = "Drums", voice = "Voice" }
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
    f.add("p1", "practice", "2026-01-05", ("relation", "template", "pPractice"), ("label", "on", "2026-01-05"), type="code", mime="text/x-markdown")
    f.add("contracts", "root", "Contracts", ("relation", "child:template", "pSong"))
    f.add("deal", "contracts", "Deal", content="<p>Signed</p>")
    f.writes = 0
    return f


def ids_in(text):
    return re.findall(r"#root/(\w+)", text)
