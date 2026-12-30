"""An in-memory Trilium that answers like EtapiClient, filled with a made-up library."""
import itertools
import re

from trilium_ai_toolkit.etapi import EtapiError
from trilium_ai_toolkit.notes import Guard, Rules

STAMP = {"dateCreated": "2026-01-01 00:00:00", "dateModified": "2026-01-01 00:00:00"}


class FakeTrilium:
    def __init__(self):
        self.count, self.n, self.text, self.fail_on, self.writes = itertools.count(), {}, {}, None, 0
        self.n["root"] = {"noteId": "root", "title": "Library", "type": "render", "mime": "", "parentNoteIds": [], "childNoteIds": [], "attributes": [], **STAMP}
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
    f.writes = 0
    return f


def rules(**changes):
    return Rules(**{**dict(
        system="machinery", templates="moulds", base_template="tBase", taxonomy_labels=("shelf",), nesting=("tPoem",), required={"tBook": ("state",)},
        guards=(Guard("it is a drawn page", ("update", "title", "delete"), types=("render",)),
                Guard("it is a table", ("update", "title", "delete"), labels=("collection",)),
                Guard("it is part of the shelving", ("title", "delete"), labels=("shelf",)),
                Guard("it is part of the shelving", ("update",), labels=("shelf",), unless_types=("text",)))), **changes})


def ids_in(text):
    return re.findall(r"#root/(\w+)", text)
