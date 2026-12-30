"""The note tree, note types, field checks, and the fingerprint used to refuse stale edits."""
import functools
import hashlib
import json
import re
from datetime import date, datetime
from urllib.parse import unquote

from ..etapi import EtapiError

LINKS = ("internalLink", "includeNoteLink", "imageLink", "relationMapLink")  # Trilium maintains these itself
CHILD_TEMPLATE = re.compile(r"((?:child:)+)template")
MARKDOWN = "text/x-markdown"
FIELD_TYPES = ("text", "textarea", "number", "date", "datetime", "time", "boolean", "url", "email", "phone", "color", "select")


class Stop(Exception):
    """Something the user has to decide or fix. Nothing was changed, unless the message says so."""


class Tree:
    """All notes under one top note, read in a single request."""

    def __init__(self, client, top="root"):
        self.client, self.top = client, top
        found = client.search_notes(f"note.ancestors.noteId = '{top}' AND not(note.ancestors.noteId = '_hidden')")["results"]
        self.notes = {n["noteId"]: n for n in found}
        if top not in self.notes:
            raise Stop(f"There is no note {top!r}.")
        self._above = {}
        self.types = self._types()

    def _types(self):
        """A type is a template that some note hands to its children with ~child:template.

        homes: notes whose new children get it now, leaving out those that only inherit it from another home.
        later: (note, depth) for deeper forms: ~child:child:template reaches the children of new children, depth 2.
        Trilium applies these only when a note is created, so existing children say what they give themselves.
        """
        gives, later = {}, {}
        for i, n in self.notes.items():
            for a in self.given(i):
                depth = CHILD_TEMPLATE.fullmatch(a["name"])[1].count("child:")
                if depth == 1:
                    gives.setdefault(a["value"], []).append(i)
                elif a["noteId"] == i:
                    later.setdefault(a["value"], []).append((i, depth))
        out = {}
        for t in dict.fromkeys([*gives, *later]):
            name = slug(self.notes[t]["title"])
            homes = gives.get(t, [])
            out[f"{name}-{t}" if name in out else name] = {
                "template": t, "homes": [h for h in homes if not self.all_above(h) & set(homes)], "later": later.get(t, [])}
        return out

    def given(self, note_id):
        """The child:template relations in force on a note, its own or inherited. Templates themselves give out nothing."""
        n = self.notes[note_id]
        if any(a["type"] == "label" and a["name"] == "template" for a in self.own(n)):
            return []
        return [a for a in n["attributes"] if a["type"] == "relation" and CHILD_TEMPLATE.fullmatch(a["name"]) and a["value"] in self.notes]

    def gives(self, note_id):
        """The templates a new child of this note gets."""
        return list(dict.fromkeys(a["value"] for a in self.given(note_id) if a["name"] == "child:template"))

    def types_given(self, note_id):
        """The templates this note itself gives out, to its children or further down."""
        return list(dict.fromkeys(a["value"] for a in self.given(note_id) if a["noteId"] == note_id))

    def get(self, note_id):
        if note_id not in self.notes:
            raise Stop(f"There is no note {note_id!r} in this tree. Use find to look it up.")
        return self.notes[note_id]

    @staticmethod
    def own(n):
        return [a for a in n["attributes"] if a["noteId"] == n["noteId"]]

    def ancestors(self, note_id):
        """Nearest first, along the first parent that is in this tree."""
        out = []
        while note_id != self.top:
            note_id = next(p for p in self.notes[note_id]["parentNoteIds"] if p in self.notes)
            out.append(note_id)
        return out

    def all_above(self, note_id):
        """Every ancestor, through every place the note is in."""
        if note_id not in self._above:
            seen, todo = set(), [note_id]
            while todo:
                i = todo.pop()
                if i != self.top:
                    new = [p for p in self.notes[i]["parentNoteIds"] if p in self.notes and p not in seen]
                    seen.update(new)
                    todo += new
            self._above[note_id] = seen
        return self._above[note_id]

    def path(self, note_id):
        return " > ".join(self.notes[i]["title"] for i in [*reversed(self.ancestors(note_id)), note_id])

    def places(self, note_id):
        """The path of every place a note is in."""
        if note_id == self.top:
            return [self.path(note_id)]
        n = self.notes[note_id]
        return [f"{self.path(p)} > {n['title']}" for p in n["parentNoteIds"] if p in self.notes]

    def below(self, note_id):
        """The note and everything under it."""
        seen, todo = {}, [note_id]
        while todo:
            i = todo.pop()
            if i in self.notes and i not in seen:
                seen[i] = self.notes[i]
                todo += self.notes[i]["childNoteIds"]
        return seen

    def type_of(self, note_id):
        """The type given out by the nearest note above."""
        names = {t["template"]: name for name, t in self.types.items()}
        for up in self.ancestors(note_id):
            given = self.gives(up)
            if given:
                return names[given[0]]
        return None

    def templates_of(self, note_id):
        """The templates that make a note what it is: its own, and the one given out where it is."""
        kind = self.types.get(self.type_of(note_id))
        own = [a["value"] for a in self.own(self.notes[note_id]) if a["type"] == "relation" and a["name"] == "template"]
        return list(dict.fromkeys([*own, *([kind["template"]] if kind else [])]))

    def fields_of_type(self, template):
        """All fields a type can have, with their rules: from its template and the notes that give it out."""
        givers = [i for t in self.types.values() if t["template"] == template for i in (*t["homes"], *(i for i, _ in t["later"]))]
        return {f: d for i in (template, *givers) for f, d in self.definitions(i).items()}

    def kind(self, name):
        if name not in self.types:
            raise Stop(f"Unknown type {name!r}. Types: {', '.join(sorted(self.types)) or 'none'}.")
        return self.types[name]

    def definitions(self, note_id):
        """Field name -> rules, from the definitions this note has or inherits."""
        out = {}
        for a in self.notes[note_id]["attributes"]:
            kind, _, name = a["name"].partition(":")
            if a["type"] == "label" and kind in ("label", "relation") and name:
                out[name] = definition(kind, a["value"])
        return out

    def fields_for(self, template, parent):
        """The fields a new note will have: those the template brings itself, and those of the note it goes under."""
        return {**self.definitions(template), **self.definitions(parent)}

    def fields(self, note_id):
        out, defs = {}, self.definitions(note_id)
        for a in self.notes[note_id]["attributes"]:
            if a["name"] in defs and a["type"] == defs[a["name"]]["kind"]:
                own = a["noteId"] == note_id
                if defs[a["name"]]["multi"]:
                    out.setdefault(a["name"], []).append(a["value"])
                elif own or a["name"] not in out:  # the note's own value wins over a template default
                    out[a["name"]] = a["value"]
        return out

    def content(self, note_id):
        return self.client.get_note_content(note_id).decode("utf-8", "replace")

    def by_title(self, title):
        hits = [i for i, n in self.notes.items() if n["title"].lower() == title.lower()]
        if len(hits) != 1:
            raise Stop(f"{len(hits)} notes are titled {title!r}; " + ("give the note ID instead." if hits else "no note to link to."))
        return hits[0]

    def resolve(self, ref):
        """A note ID or an exact title -> (id, title). Used for [[links]] and link fields."""
        note_id = ref if ref in self.notes else self.by_title(ref)
        return note_id, self.notes[note_id]["title"]

    def html(self, markdown):
        try:
            from . import convert  # only when there is text to convert: the packages are optional

            return convert.to_html(markdown, self.resolve)[0]
        except ImportError as e:  # linkify-it-py is only looked for while converting
            raise Stop(f"Converting Markdown needs a package that isn't installed ({e}). Install the toolkit with its markdown extra: pip install -e .[markdown]")
        except ValueError as e:
            raise Stop(str(e))

    def check(self, defs, name, value):
        """Validate one field value and return it as Trilium should store it."""
        if name not in defs:
            raise Stop(f"{name!r} is not a field here. Fields: {', '.join(defs) or 'none'}. Adding one needs the user's OK.")
        d, value = defs[name], value.strip()
        if not value:
            raise Stop(f"{name}: empty value. Leave the field out, or unset it.")
        if d["kind"] == "relation":
            return self.resolve(value)[0]
        try:
            if d["type"] == "number" and not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", value):
                raise ValueError
            if d["type"] == "date" and date.fromisoformat(value).isoformat() != value:
                raise ValueError
            if d["type"] == "datetime":
                datetime.fromisoformat(value)
            if d["type"] == "time" and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                raise ValueError
        except ValueError:
            raise Stop(f"{name}: {value!r} is not a valid {d['type']}" + {"date": " (use YYYY-MM-DD).", "time": " (use HH:MM, such as 07:45)."}.get(d["type"], "."))
        if d["type"] == "boolean" and value not in ("true", "false"):
            raise Stop(f"{name}: use true or false.")
        if d["type"] == "url" and not re.fullmatch(r"https?://\S+", value):
            raise Stop(f"{name}: {value!r} is not a web address.")
        if d["options"] and value not in d["options"]:
            raise Stop(f"{name}: {value!r} is not one of {', '.join(d['options'])}.")
        return value


def definition(kind, text):
    """The rules in the value of a definition, such as promoted,alias=Rating,single,number,precision=1."""
    parts = [p.strip() for p in text.split(",")]
    rest = lambda name: next((p[len(name) + 1:] for p in reversed(parts) if p.startswith(name + "=")), None)
    options, types = rest("options"), [p for p in parts if p in FIELD_TYPES]
    return {"kind": kind, "type": types[-1] if types else "text", "multi": "multi" in parts, "promoted": "promoted" in parts, "alias": unquote(rest("alias") or ""),
            "precision": rest("precision"), "options": [unquote(o) for o in options.split(";") if o] if options is not None else None}


def slug(title):
    return title.lower().replace(" ", "-")


def is_markdown(n):
    return n["type"] == "code" and n.get("mime") == MARKDOWN


def version(n):
    """Changes whenever the note's title, text or own attributes change."""
    own = sorted([a["type"], a["name"], a["value"]] for a in Tree.own(n) if a["name"] not in LINKS)
    return digest([n["title"], n["blobId"], own])


def digest(value):
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:12]


def summary(tree, note_id):
    n = tree.notes[note_id]
    return {"id": note_id, "title": n["title"], "path": tree.path(note_id), "type": tree.type_of(note_id), "fields": tree.fields(note_id)}


def body_file(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(f"Can't read {path}: {e}")


def writable(client, rules):
    """The tree to change, once the rules are known to hold. Every writing command starts here: until then the client only reads."""
    if rules is None:
        raise Stop("No rules are loaded, so notes can be read but not changed.")
    tree, problems = open_tree(client, rules)
    if problems:
        raise Stop(f"The rules don't match this Trilium, so nothing can be changed. {'; '.join(problems)}.")
    client.can_write = True
    return tree


def open_tree(client, rules):
    """The tree, and what keeps the rules from being applied to it."""
    if rules is None:
        return Tree(client), []
    try:
        tree = Tree(client, rules.top)
    except Stop:
        return Tree(client), [f"areas.top: there is no note {rules.top!r}"]
    return tree, rules.problems(tree)


def reads(action):
    """For a command that only reads. It gets the tree, works even when the rules don't hold, and then says so."""
    @functools.wraps(action)
    def run(client, a, rules):
        tree, problems = open_tree(client, rules)
        result = action(tree, a, rules)
        return {"rulesWarning": f"Notes can be read but not changed, because the rules don't match this Trilium. {'; '.join(problems)}.", **result} if problems else result
    return run


def save(steps):
    """Carry out (description, function) steps in order, and say what was saved if one fails."""
    done = []
    for what, do in steps:
        try:
            do()
        except EtapiError as e:
            raise Stop(f"Only part was saved. Saved: {done or 'nothing'}. Failed at {what!r}: {e}")
        done.append(what)
    return done
