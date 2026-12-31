"""Scripted pages: read and change their code, bring the shared code in them up to date, and make new ones.

A page is a render note that shows a published note, or a widget. There are these kinds:
  script   an HTML note with the style sheet, and under it a script: settings line, library, the page's own code
  jsx      one JSX note: settings line, own code
  widget   a script that draws on other notes: settings line, style sheet, library, own code
  jsx-widget  a widget written in JSX: one JSX note with settings line and own code, like a jsx page
The manifest, a JSON note, says which notes belong to which page. The settings line (const CFG = {...};) exists only
in the published note, so it stays as it is. Only refresh_fields changes it, and only the list of fields in it.

These commands may write in the system area, which every other command protects. Desk.put is the only way they change
the text of a note, and it takes only the shared code, the published notes the manifest lists, and the manifest.
"""
import json
import re

from ..etapi import EtapiError
from .revisions import keep_current
from .rules import labels_of, within
from .tree import Stop, Tree, definition, digest, reads, version, writable
from .upkeep import back_up_first
from .writing import pair

SCRIPT, JSX = "application/javascript;env=frontend", "text/jsx"
SETTINGS = re.compile(r"const CFG = (\{.*\});")
STYLE_LINE = re.compile(r"const CSS = (\".*\");")
WIDGET_HEAD, WIDGET_TAIL = "function library(api) {\n", re.compile(r"^return \{ [\w$, ]+ \};\n\}\n", re.M)
RUNS = ("run", "widget", "appCss")  # labels that make Trilium run or apply a note
NAME = re.compile(r"[A-Za-z][\w:-]*")
CONFIRM = "Ask the user, then rerun with --confirm PLAN."
ALONE = ("jsx", "jsx-widget")  # kinds that get no shared code
WIDGETS = ("widget", "jsx-widget")


def exact(client, note_id):
    """The text of a note, or a refusal if it can't be put back exactly as it is."""
    try:
        return client.get_note_content(note_id).decode("utf-8")
    except UnicodeDecodeError:
        raise Stop(f"The text of {note_id} is not valid UTF-8.")


def code_file(path, old=""):
    """The code in a file. Line ends and the like would change without anyone asking, so those are refused."""
    try:
        with open(path, "rb") as f:
            text = f.read().decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(f"Can't read {path}: {e}")
    if text.startswith("\ufeff"):
        raise Stop(f"{path} starts with a byte order mark. Save it as UTF-8 without one.")
    if "\r" in text and "\r" not in old:
        raise Stop(f"{path} has Windows line ends (CRLF). Save it with LF.")
    if not text.strip():
        raise Stop(f"{path} is empty.")
    return text


def own_code(path, old=""):
    text = code_file(path, old)
    if re.search(r"(?m)^\s*(const|let|var)\s+CFG\b", text):
        raise Stop(f"{path} has a CFG line of its own. Leave it out: the page keeps the one it has.")
    return text


def settings_of(text, name):
    """(the settings line, what is in it). Everything after it can be replaced; the line can't."""
    line = text.split("\n", 1)[0]
    m = SETTINGS.fullmatch(line)
    try:
        values = json.loads(m[1]) if m else None
    except ValueError:
        values = None
    if not values or "\n" not in text:
        raise Stop(f"{name}: its first line is not the settings line, const CFG = {{...}};")
    return line, values


class Page:
    def __init__(self, name, kind, title, script, html=None):
        self.name, self.kind, self.title, self.script, self.html = name, kind, title, script, html


class Desk:
    """The notes of the pages, and the only way to write to them."""

    def __init__(self, client, tree, rules):
        self.client, self.tree, self.rules, self.set = client, tree, rules, rules.pages if rules else None
        if not self.set:
            raise Stop("The rules don't say where the scripted pages are (rule pages).")
        self._versions, self._text = {}, {}
        self.manifest = exact(client, self.set.manifest)
        try:
            self.data = json.loads(self.manifest)
            self.ids = self.data["ids"]
            assert isinstance(self.ids, dict)
        except (ValueError, KeyError, TypeError, AssertionError):
            raise Stop(f"{tree.path(self.set.manifest)!r} is not a manifest: JSON with a table \"ids\".")
        self.pages, self.missing = {}, []
        for key, i in self.ids.items():
            kind, _, name = key.partition(":")
            if kind == "js":
                self.add(name, "script", i, self.ids.get(f"html:{name}"))
            elif kind in ("jsx", "widget"):
                self.add(name, kind, i)

    # -- finding -----------------------------------------------------------------------------------------

    def published(self, i):
        return i in self.tree.notes and i != self.set.published and within(self.tree, i, (self.set.published,)) and self.tree.notes[i]["type"] == "code"

    def add(self, name, kind, script, html=None):
        if not self.published(script) or kind == "script" and not self.published(html):
            self.missing.append(f"{name}: a note of this page is missing, or is not a code note in the folder of pages.published")
        elif name in self.pages:
            self.missing.append(f"{name}: two pages have this name")
        else:
            if kind == "widget" and self.tree.notes[script]["mime"] == JSX:  # the manifest lists both kinds of widget alike
                kind = "jsx-widget"
            title = self.tree.notes[html or script]["title"]
            self.pages[name] = Page(name, kind, title.removesuffix(" Page") if html else title, script, html)

    def shown_by(self, page):
        return [i for i in self.tree.notes if (page.html or page.script) in [x["value"] for x in relations(self.tree, i)]]

    def find(self, ref):
        """A page by its name in the manifest, its title, or the ID of one of its notes or of the note that shows it."""
        if ref in self.pages:
            return self.pages[ref]
        hits = [p for p in self.pages.values() if ref in (p.script, p.html) or p.title.lower() == ref.lower()] \
            or [p for p in self.pages.values() if ref in self.shown_by(p)]
        if len(hits) != 1:
            why = next((m for m in self.missing if m.startswith(f"{ref}: ")), None)
            raise Stop(why or (f"{len(hits)} pages fit {ref!r}: {', '.join(p.name for p in hits)}." if hits else f"There is no page {ref!r}. The page list command shows them."))
        return hits[0]

    # -- the parts of a page -------------------------------------------------------------------------------

    def text(self, i):
        if i not in self._text:
            self._text[i] = exact(self.client, i)
        return self._text[i]

    def source(self, setting):
        i = getattr(self.set, setting)
        if not i:
            raise Stop(f"The rules don't say which note holds this shared code (rule pages.{setting}).")
        bad = labels_of(self.tree, self.tree.notes[i]) & set(RUNS)
        if bad:
            raise Stop(f"{self.tree.path(i)!r} has the label {', '.join(sorted(bad))}, so Trilium runs or applies it. Ask the user to remove that.")
        return self.text(i)

    def versions(self, setting):
        """The shared code as it is now and as it was before, so that it can be recognized in a page that is behind."""
        if setting not in self._versions:
            now, i = self.source(setting), getattr(self.set, setting)
            old = [self.client.get_revision_content(r["revisionId"]).decode("utf-8", "replace") for r in self.client.get_note_revisions(i)]
            self._versions[setting] = sorted({t for t in (now, *old) if t}, key=len, reverse=True)
        return self._versions[setting]

    def known(self, setting, text):
        return text == self.source(setting) or text in self.versions(setting)

    def shared_code(self, page):
        """The setting of the source that holds this page's own code, if it isn't only here."""
        kind = page.name.partition(":")[0]
        return kind if page.kind == "script" and ":" in page.name and kind in ("list", "folder") and getattr(self.set, kind) else None

    def split(self, page):
        """(settings line, own code, what is between them)."""
        text = self.text(page.script)
        line, _ = settings_of(text, page.name)
        rest = text[len(line) + 1:]
        if page.kind in ALONE:
            return line, rest, ""
        if page.kind == "widget":
            css, _, rest = rest.partition("\n")
            end = WIDGET_TAIL.search(rest)
            if not STYLE_LINE.fullmatch(css) or not rest.startswith(WIDGET_HEAD) or not end:
                raise Stop(f"{page.name}: it is not built like a widget, so its own code can't be told apart.")
            return line, rest[end.end():], f"{css}\n{rest[:end.end()]}"
        library = self.source("library")
        if not rest.startswith(library + "\n"):
            library = next((v for v in self.versions("library") if rest.startswith(v + "\n")), None)
            if library is None:
                raise Stop(f"{page.name}: the library in it is not a version of the shared one. Someone may have edited it there.")
        return line, rest[len(library) + 1:], library + "\n"

    def join(self, page, line, code, uses=None):
        """The text that the page's script should have."""
        if page.kind in ALONE:
            return f"{line}\n{code}"
        library = self.source("library")
        if page.kind == "script":
            return f"{line}\n{library}\n{code}"
        return f"{line}\nconst CSS = {json.dumps(self.source('style'))};\n{WIDGET_HEAD}{library}\n{uses}{code}"

    def html(self):
        return f'<style>\n{self.source("style")}</style>\n<div class="{self.set.container}"></div>\n'

    def wanted(self, page):
        """[(part, note, text it has, text it should have)] for the notes of a page that are behind."""
        line, code, between = self.split(page)
        if self.shared_code(page) and not self.known(self.shared_code(page), code):
            raise Stop(f"{page.name}: its code is not a version of the shared one (rule pages.{self.shared_code(page)}). Someone may have edited it there.")
        code = self.source(self.shared_code(page)) if self.shared_code(page) else code
        parts = [("script", page.script, self.join(page, line, code, WIDGET_TAIL.search(between)[0] if page.kind == "widget" else None))]
        if page.kind == "script":
            before, after = self.html().split(self.source("style"), 1) if self.source("style") else (None, None)
            have = self.text(page.html)
            if before is None or not (have.startswith(before) and have.endswith(after) and self.known("style", have[len(before):len(have) - len(after)])):
                raise Stop(f"{page.name}: its HTML note is not a version of the shared style sheet and nothing else. Someone may have edited it there.")
            parts.append(("style", page.html, self.html()))
        return [(part, i, self.text(i), new) for part, i, new in parts if self.text(i) != new]

    def off(self, page):
        return page.kind in WIDGETS and "widget" not in labels_of(self.tree, self.tree.notes[page.script])

    def look(self, chosen):
        """(what differs, problems) for these pages."""
        differ, problems = [], []
        for p in chosen:
            try:
                parts = self.wanted(p)
            except Stop as e:
                problems.append(str(e))
                continue
            if parts:
                differ.append((p, parts))
        return differ, problems

    def using(self, setting):
        """The pages that contain this shared code."""
        if setting in ("list", "folder"):
            return [p for p in self.pages.values() if self.shared_code(p) == setting]
        return [p for p in self.pages.values() if p.kind not in ALONE]

    # -- writing -----------------------------------------------------------------------------------------

    def put(self, i, text, line=None):
        """Replace the text of a note that belongs to the pages, and make sure that it arrived. Raises EtapiError if that can't be said.

        line: the new settings line, for the one command that changes it."""
        s = self.set
        source = s.sources and s.sources in self.tree.notes[i]["parentNoteIds"] and self.tree.notes[i]["type"] == "code"
        listed = self.published(i) and i in self.ids.values()
        if i != s.manifest and not source and not listed:
            raise Stop(f"{self.tree.path(i)!r} doesn't belong to the scripted pages, so it was not changed.")
        if any(i in (p.script,) for p in self.pages.values()) and text.split("\n", 1)[0] != (line or self.text(i).split("\n", 1)[0]):
            raise Stop(f"{self.tree.path(i)!r} was not changed, because its settings line would be another one.")
        send(self.client, i, text)
        self._text[i] = text

    def save_manifest(self, **changes):
        """Change entries, or take out those set to None. Everything else in it stays, in the same format."""
        ids = {**self.ids, **changes}
        data = {**self.data, "ids": {k: v for k, v in ids.items() if v is not None}}
        self.put(self.set.manifest, json.dumps(data))
        self.data, self.ids = data, data["ids"]

    def new_note(self, parent, title, mime, text):
        """Make a published note and check its text. If that fails, nothing is left behind."""
        i = self.client.create_note(parent, title, type="code", mime=mime, content=text)["note"]["noteId"]
        try:
            if exact(self.client, i) != text:
                raise Stop(f"Trilium didn't store {title!r} exactly.")
        except (EtapiError, Stop) as e:
            raise Stop(f"{e} {self.remove(i)}")
        return i

    def remove(self, i):
        """Take back a note made by this command, with what is under it, and the manifest entries that point to it."""
        try:
            now = exact(self.client, self.set.manifest)
            if now != self.manifest:
                send(self.client, self.set.manifest, self.manifest)
            self.client.delete_note(i)
        except EtapiError as e:
            return f"The half-made note {i} may still be there, because removing it failed too: {e}"
        return "The new note was removed."

    def check_title(self, title):
        same = [c for c in self.tree.below(self.set.published) if self.tree.notes[c]["title"].lower() == title.lower()]
        if not title or same:
            raise Stop(f"There is already a note titled {title!r} with the published pages: {same[0]}." if same else "The title can't be empty.")


def send(client, i, text):
    """Write a text and read it back. After a lost answer, what is there now decides."""
    try:
        client.put_note_content(i, text)
    except EtapiError as e:
        try:
            if exact(client, i) == text:
                return
        except EtapiError:
            pass
        raise e
    if exact(client, i) != text:
        raise EtapiError(0, "NOT_STORED", f"{i} doesn't have the text that was sent")


def relations(tree, i):
    return [x for x in tree.own(tree.notes[i]) if x["type"] == "relation" and x["name"] == "renderNote"]


def confirmed(a, plan):
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")


def can_show(tree, rules, i):
    """A note outside the system area gets or loses a page. The rules decide that separately from its text."""
    why = rules.why(tree, i, "page")
    if why:
        raise Stop(f"The page of {tree.get(i)['title']!r} can't be changed: {why}.")


def point(client, tree, i, to):
    """Show another page on a note. The new relation comes first, so the note always shows one."""
    shown = relations(tree, i)
    if to not in [x["value"] for x in shown]:
        client.create_attribute(i, "relation", "renderNote", to)
    for x in shown:
        if x["value"] != to:
            client.delete_attribute(x["attributeId"])


def confirm_option(p):
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to these changes")


def page_option(p):
    p.add_argument("--page", action="append", default=[], help="only this page: its name, title or note ID; repeatable")


# -- reading --------------------------------------------------------------------------------------------

def about(desk, p):
    return {"page": p.name, "title": p.title, "kind": p.kind, "note": p.script, "shownBy": [desk.tree.path(i) for i in desk.shown_by(p)],
            **({"codeFrom": desk.tree.notes[getattr(desk.set, desk.shared_code(p))]["title"]} if desk.shared_code(p) else {}), **({"switchedOff": True} if desk.off(p) else {})}


def list_arguments(p):
    pass


@reads
def list_pages(tree, a, rules):
    """List the scripted pages and widgets, and the notes that show them."""
    desk = Desk(tree.client, tree, rules)
    return {"pages": [about(desk, p) for p in desk.pages.values()], "problems": desk.missing}


def read_arguments(p):
    p.add_argument("page", help="its name, title or note ID")
    p.add_argument("--out", metavar="FILE", help="save the exact code to a new file instead of printing it")


@reads
def read(tree, a, rules):
    """Read a page's own code, without the settings line and the shared library."""
    desk = Desk(tree.client, tree, rules)
    p = desk.find(a.page)
    line, code, _ = desk.split(p)
    return {**about(desk, p), "version": version(tree.notes[p.script]), "settings": settings_of(line + "\n", p.name)[1], **give(a.out, code)}


def give(out, text):
    """The text, or the exact text in a new file."""
    if not out:
        return {"text": text}
    try:
        with open(out, "xb") as f:
            f.write(text.encode("utf-8"))
    except OSError as e:
        raise Stop(f"Can't write {out}: {e}")
    return {"written": out, "bytes": len(text.encode("utf-8"))}


def chosen(desk, wanted):
    return list({p.name: p for p in map(desk.find, wanted)}.values()) if wanted else list(desk.pages.values())


def describe(desk, differ):
    return [{"page": p.name, "title": p.title, "parts": [part for part, *_ in parts], **({"switchedOff": True} if desk.off(p) else {})} for p, parts in differ]


def check_arguments(p):
    page_option(p)


@reads
def check(tree, a, rules):
    """Find pages in which the shared code or the list of fields is behind. Changes nothing."""
    desk = Desk(tree.client, tree, rules)
    pages = chosen(desk, a.page)
    differ, problems = desk.look(pages)
    behind = fields_behind(desk, pages)
    fine = len(pages) - len(differ) - len(problems)
    return {"pages": len(pages), "upToDate": fine, "differ": describe(desk, differ), "problems": problems + ([] if a.page else desk.missing),
            **({"fieldsBehind": behind, "next": "page refresh-fields updates the list of fields on those."} if behind else {})}


# -- changing a page's own code -----------------------------------------------------------------------------

def update_arguments(p):
    p.add_argument("page", help="its name, title or note ID")
    p.add_argument("--version", required=True, help="the version page read printed")
    p.add_argument("--file", required=True, help="the new code, as page read --out saved it: without the settings line and the library")
    p.add_argument("--with-same", action="store_true", help="also change the other pages that have exactly the same code")
    confirm_option(p)


def update(client, a, rules):
    """Replace a page's own code. The settings line stays, and the code of now is kept as a revision. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    desk = Desk(client, tree, rules)
    p = desk.find(a.page)
    if version(tree.notes[p.script]) != a.version:
        raise Stop("The page changed since you read it. Read it again.")
    if desk.shared_code(p):
        raise Stop(f"{p.title!r} has the same code as every page of its kind. Change that with source update {getattr(desk.set, desk.shared_code(p))}, then page publish.")
    _, old, _ = desk.split(p)
    new = own_code(a.file, old)
    if new == old:
        return {"unchanged": "The page already has this code."}
    same = []
    for q in desk.pages.values():
        if q is not p and q.kind == p.kind and not desk.shared_code(q):
            try:
                same += [q] if desk.split(q)[1] == old else []
            except Stop:  # not readable, so not known to be the same
                pass
    going, writes = [p, *(same if a.with_same else [])], []
    for q in going:
        text = desk.text(q.script)
        writes.append((q, text[:len(text) - len(old)] + new))  # only what comes after the shared code
    plan = digest([[q.script, version(tree.notes[q.script]), text] for q, text in writes])
    report = {"pages": [about(desk, q) for q in going], "lines": f"{len(old.splitlines())} -> {len(new.splitlines())}",
              **({"sameCodeNotChanged": [q.name for q in same]} if same and not a.with_same else {})}
    if not a.confirm:
        return {"nothingChanged": CONFIRM, "plan": plan, **report}
    confirmed(a, plan)
    if len(going) > 1:
        report["backup"] = back_up_first(client, rules, "page")
    done = []
    for q, text in writes:
        try:
            keep_current(client, tree.notes[q.script], "changed")
            desk.put(q.script, text)
        except (EtapiError, Stop) as e:
            raise Stop(f"{q.name} was not saved, as far as can be told: {e} Saved: {', '.join(done) or 'nothing'}.")
        done.append(q.name)
    return {"changed": done, **report, **after(client, rules, p.script)}


def after(client, rules, i):
    try:
        return {"version": version(Tree(client, rules.top).get(i))}
    except EtapiError as e:
        return {"problem": f"Everything was saved, but the note couldn't be read back: {e}"}


# -- publishing the shared code ------------------------------------------------------------------------------

def publish_arguments(p):
    page_option(p)
    confirm_option(p)


def publish(client, a, rules):
    """Bring the shared code in the pages up to date. Switched-off widgets are left alone unless named. Shows the pages unless --confirm is given."""
    tree = writable(client, rules)
    desk = Desk(client, tree, rules)
    pages = chosen(desk, a.page)
    left = [] if a.page else [p for p in pages if desk.off(p)]
    differ, problems = desk.look([p for p in pages if p not in left])
    if problems:
        raise Stop(f"Nothing was published. {' '.join(problems)}")
    skipped = {"leftOut": describe(desk, desk.look(left)[0])} if left and desk.look(left)[0] else {}
    if desk.missing and not a.page:
        skipped["problems"] = desk.missing
    if not differ:
        return {"unchanged": "Every page is up to date.", **skipped}
    plan = digest([[i, old, new] for _, parts in differ for _, i, old, new in parts])
    report = {"count": len(differ), **skipped}
    if not a.confirm:
        return {"nothingPublished": CONFIRM, "plan": plan, "wouldUpdate": describe(desk, differ), **report}
    confirmed(a, plan)
    report["backup"] = back_up_first(client, rules, "publish")
    done, updated = [], describe(desk, differ)
    for p, parts in differ:
        for part, i, _, new in parts:
            try:
                desk.put(i, new)
            except (EtapiError, Stop) as e:
                raise Stop(f"Only part was published. Saved: {', '.join(done) or 'nothing'}. Failed at {p.name} {part}: {e} Running page publish again is safe. Backup: {report['backup']}")
            done.append(f"{p.name} {part}")
    return {"updated": updated, **report}


# -- a page for a place that holds notes ---------------------------------------------------------------------

def create_arguments(p):
    p.add_argument("id", help="the place, such as a category: a book, or a render note without a page")
    p.add_argument("--off", action="store_true", help="show its notes as a table or folder again; the notes of the page are kept")
    confirm_option(p)


def new_settings(desk, i):
    """Which shared code a new page gets, and its settings."""
    tree, n = desk.tree, desk.tree.notes[i]
    if not any(x["type"] == "relation" and x["name"] == "child:template" for x in tree.own(n)):
        return "folder", {"source": i}
    fields = fields_of(n)
    return "list", {"source": i, "fields": fields, "dated": dated(desk, fields)}


def fields_of(n):
    """[[name, the name Trilium shows]] for the fields that a list page of this note can show. Its own definition of a field wins over an inherited one."""
    out = {}
    for x in sorted(n["attributes"], key=lambda x: x["noteId"] != n["noteId"]):
        if x["type"] == "label" and x["name"].startswith("label:"):
            out.setdefault(x["name"][6:], definition("label", x["value"])["alias"] or x["name"][6:])
    return [[name, shown] for name, shown in out.items()]


def dated(desk, fields):
    return any(name == desk.set.date_field for name, _ in fields)


def renewed(desk, p):
    """(settings as they are, settings with the fields of now) of a list page, or None for any other page."""
    kind, _, i = p.name.partition(":")
    if p.kind != "script" or kind != "list" or i not in desk.tree.notes:
        return None
    _, have = settings_of(desk.text(p.script), p.name)
    old = have.get("fields")
    if have.get("source") != i or not isinstance(old, list) or not all(isinstance(f, list) and len(f) == 2 for f in old):
        raise Stop(f"{p.name}: its settings line doesn't list the fields of the note it is for.")
    now = dict(map(tuple, fields_of(desk.tree.notes[i])))
    order = [name for name, _ in old if name in now]  # as they are on the page, then the new ones
    fields = [[name, now[name]] for name in dict.fromkeys([*order, *now])]
    return have, {**have, "fields": fields, "dated": dated(desk, fields)}


# -- the fields of a list page ---------------------------------------------------------------------------------

def refresh_fields_arguments(p):
    p.add_argument("page", help="a list page: its name, title, or the ID of the category it is for")
    confirm_option(p)


def refresh_fields(client, a, rules):
    """Have a list page show the fields its category has now, after field set. Nothing else on its settings line changes. Shows the fields unless --confirm is given."""
    tree = writable(client, rules)
    desk = Desk(client, tree, rules)
    p = desk.pages.get(f"list:{a.page}") or desk.find(a.page)
    both = renewed(desk, p)
    if not both:
        raise Stop(f"{p.title!r} is not a list page, so its settings line has no fields to bring up to date.")
    have, want = both
    if have == want:
        return {"unchanged": f"{p.title!r} already shows the fields of now."}
    old, new, text = dict(map(tuple, have["fields"])), dict(map(tuple, want["fields"])), desk.text(p.script)
    line = f"const CFG = {json.dumps(want)};"
    report = {"page": p.name, "title": p.title, "adds": [f for f in new if f not in old], "removes": [f for f in old if f not in new],
              "renames": [f"{f}: {old[f]} -> {new[f]}" for f in new if f in old and old[f] != new[f]]}
    names = [f for f, _ in have["fields"]]
    if len(set(names)) < len(names):
        report["listedTwice"] = sorted({f for f in names if names.count(f) > 1})
    plan = digest([p.script, text, line])
    if not a.confirm:
        return {"nothingChanged": CONFIRM, "plan": plan, **report}
    confirmed(a, plan)
    keep_current(client, tree.notes[p.script], "changed")
    try:
        desk.put(p.script, line + text[len(text.split("\n", 1)[0]):], line)
    except EtapiError as e:
        raise Stop(f"{p.title!r} was not changed, as far as can be told: {e} Read it before trying again.")
    return {"changed": p.title, **report, **after(client, rules, p.script)}


def fields_behind(desk, pages):
    out = []
    for p in pages:
        try:
            both = renewed(desk, p)
        except Stop:  # not made like the others, so there is nothing to compare
            continue
        out += [p.name] if both and both[0] != both[1] else []
    return out


def create(client, a, rules):
    """Give a category or other place a scripted page that lists its notes, or switch that page off or on. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    desk = Desk(client, tree, rules)
    n = tree.get(a.id)
    title, own = n["title"], {x["name"]: x for x in tree.own(n)}
    can_show(tree, rules, a.id)
    if not set(rules.taxonomy_labels) & labels_of(tree, n) or n["type"] not in ("book", "render"):
        raise Stop(f"{title!r} is not a part of the taxonomy that shows a table, folder or page. A text note would lose its text.")
    mine = [p for p in desk.pages.values() if p.kind == "script" and p.name.endswith(f":{a.id}")]
    if len(mine) > 1:
        raise Stop(f"{title!r} has {len(mine)} pages: {', '.join(p.name for p in mine)}. Ask the user which one to keep.")
    shows = [x["value"] for x in relations(tree, a.id)]
    on = n["type"] == "render" and bool(shows)
    if on and not mine:
        raise Stop(f"{title!r} already has a scripted page that this command didn't make.")
    if on != a.off:
        return {"alreadyOff" if a.off else "unchanged": title, **({"shows": [tree.notes[i]["title"] for i in shows if i in tree.notes]} if on else {})}

    kind, values = (None, None) if mine or a.off else new_settings(desk, a.id)
    page_title, script_title = f"{title} Page", f"{title} Script"
    if kind:
        desk.check_title(page_title)
        html, script = desk.html(), desk.join(Page("", "script", "", ""), f"const CFG = {json.dumps(values)};", desk.source(kind))
    plan = digest([a.id, version(n), a.off, mine[0].html if mine else [html, script] if kind else None])
    report = {"on": tree.path(a.id), **({"kind": kind, "settings": values, "newNotes": [page_title, script_title]} if kind else {})}
    if not a.confirm:
        return {"nothingChanged": CONFIRM, "plan": plan, "wouldTurnOff" if a.off else "wouldTurnOn" if mine else "wouldCreate": title, **report}
    confirmed(a, plan)
    report["backup"] = back_up_first(client, rules, "page")
    if a.off:
        try:
            client.patch_note(a.id, type="book", mime="")
            for x in [*relations(tree, a.id), *filter(None, [own.get("hideChildrenOverview")])]:
                client.delete_attribute(x["attributeId"])
        except EtapiError as e:
            raise Stop(f"The page of {title!r} may be only partly switched off: {e} Look at the note, then run this again.")
        return {"turnedOff": title, **report}

    page = mine[0].html if mine else None
    if kind:
        page = desk.new_note(desk.set.published, page_title, "text/html", html)
        try:
            made = desk.new_note(page, script_title, SCRIPT, script)
            desk.save_manifest(**{f"html:{kind}:{a.id}": page, f"js:{kind}:{a.id}": made})
        except (EtapiError, Stop) as e:
            raise Stop(f"No page was made for {title!r}: {e} {desk.remove(page)}")
    try:  # the type comes last, so a failure leaves the note as it was
        point(client, tree, a.id, page)
        if "hideChildrenOverview" not in own:
            client.create_attribute(a.id, "label", "hideChildrenOverview")
        client.patch_note(a.id, type="render", mime="")
    except EtapiError as e:
        raise Stop(f"The page is saved, but {title!r} may not show it yet: {e} Running this again is safe.")
    return {"turnedOn" if mine else "created": title, **report}


# -- register -------------------------------------------------------------------------------------------------

def new_name(desk, name, kind):
    if not NAME.fullmatch(name):
        raise Stop(f"{name!r} is not a good name for a page: use letters, digits, : and -, starting with a letter.")
    if name in desk.pages or f"{kind}:{name}" in desk.ids:
        raise Stop(f"There is already a page {name!r} in the manifest.")


def register_arguments(p):
    p.add_argument("name", help="what the manifest will call it")
    p.add_argument("--note", required=True, metavar="ID", help="its HTML note, titled '<Name> Page', with the script under it")
    confirm_option(p)


def register(client, a, rules):
    """Add a page that already exists to the manifest, so that page publish looks after it. Shows the entry unless --confirm is given."""
    tree = writable(client, rules)
    desk = Desk(client, tree, rules)
    new_name(desk, a.name, "js")
    n = tree.get(a.note)
    if not desk.published(a.note) or not n["title"].endswith(" Page"):
        raise Stop("It has to be a code note in the folder of pages.published, titled '<Name> Page'.")
    kids = [i for i in n["childNoteIds"] if i in tree.notes and tree.notes[i]["type"] == "code"]
    if len(kids) != 1:
        raise Stop(f"The page needs exactly one script under it; it has {len(kids)}.")
    taken = [k for k, v in desk.ids.items() if v in (a.note, kids[0])]
    if taken:
        raise Stop(f"Already in the manifest: {', '.join(taken)}.")
    desk.wanted(Page(a.name, "script", "", kids[0], a.note))  # refuses a page that isn't built like the others
    add = {f"js:{a.name}": kids[0], f"html:{a.name}": a.note}
    plan = digest([desk.manifest, add])
    if not a.confirm:
        return {"nothingRegistered": CONFIRM, "plan": plan, "wouldAdd": add}
    confirmed(a, plan)
    saved = back_up_first(client, rules, "page")
    desk.save_manifest(**add)
    return {"registered": add, "backup": saved}


# -- JSX pages and widgets -------------------------------------------------------------------------------------

def new_options(p, what):
    new = p.add_argument_group(f"for a new {what}")
    new.add_argument("--file", help="its code, without the settings line")
    new.add_argument("--title", help="the title of its note")
    new.add_argument("--set", action="append", default=[], type=pair, metavar="NAME=ID", help="a note its settings line names; repeatable")


def new_line(tree, a, what):
    """The settings line of something new."""
    if not a.file or not (a.title or "").strip() or not a.set:
        raise Stop(f"There is no {what} {a.name!r} yet. A new one needs --file, --title and --set.")
    values = {k: tree.get(i)["noteId"] for k, i in a.set}
    if len(values) != len(a.set):
        raise Stop("Name each setting once.")
    return f"const CFG = {json.dumps(values)};"


def existing(desk, a, kind):
    """The JSX page or widget with this name, or None if it is new."""
    p = desk.pages.get(a.name)
    if p and p.kind not in (WIDGETS if kind == "widget" else (kind,)):
        raise Stop(f"{a.name!r} is a page of another kind ({p.kind}).")
    if not p and f"{kind}:{a.name}" in desk.ids:
        raise Stop(next(m for m in desk.missing if m.startswith(f"{a.name}: ")))
    if p and (a.file or a.title or a.set):
        raise Stop(f"{a.name!r} exists already. Change its code with page update.")
    if not p and a.off:
        raise Stop(f"There is no {kind} {a.name!r}.")
    return p


def render_arguments(p):
    p.add_argument("name", help="what the manifest calls it")
    p.add_argument("--off", action="store_true", help="show what the note showed before; the JSX note is kept")
    p.add_argument("--on", metavar="ID", help="the render note to show it on; default: the note that shows it, or the only one its settings name")
    new_options(p, "page")
    confirm_option(p)


def render(client, a, rules):
    """Show a page written in JSX on a render note, or switch back. Makes the page if it is new. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    desk = Desk(client, tree, rules)
    p, script = existing(desk, a, "jsx"), None
    if p:
        named = [v for v in settings_of(desk.text(p.script), p.name)[1].values() if v in tree.notes]
        shown = desk.shown_by(p)
        target = a.on or (shown[0] if len(shown) == 1 else named[0] if len(named) == 1 else None)
    else:
        new_name(desk, a.name, "jsx")
        line, target = new_line(tree, a, "page"), a.on
        script = f"{line}\n{own_code(a.file)}"
        desk.check_title(a.title.strip())
    if not target:
        raise Stop("Say which note shows it: --on ID.")
    n = tree.get(target)
    can_show(tree, rules, target)
    if n["type"] != "render":
        raise Stop(f"{n['title']!r} doesn't show a page. Use page create on it first.")
    shows, was = [x["value"] for x in relations(tree, target)], f"was:{a.name}"
    before = next((i for i in shows if not p or i != p.script), None)  # what it shows besides this page
    title = p.title if p else a.title.strip()
    if a.off:
        if p.script not in shows:
            return {"alreadyOff": title}
        to = desk.ids.get(was)
        if to not in tree.notes:
            raise Stop(f"There is no earlier page to go back to for {n['title']!r}.")
    else:
        if p and shows == [p.script]:
            return {"unchanged": title}
        to = p and p.script
    plan = digest([target, version(n), a.off, to, script, title])
    report = {"on": tree.path(target), **({"showsThen": tree.notes[to]["title"]} if a.off else {}), **({"replaces": tree.notes[before]["title"]} if before in tree.notes and not a.off else {})}
    if not a.confirm:
        return {"nothingChanged": CONFIRM, "plan": plan, "wouldTurnOff" if a.off else "wouldShow" if p else "wouldCreate": title, **report}
    confirmed(a, plan)
    report["backup"] = back_up_first(client, rules, "page")
    if not p:
        to = desk.new_note(desk.set.published, title, JSX, script)
    if not a.off and (not p or before and desk.ids.get(was) != before):
        try:
            desk.save_manifest(**({} if p else {f"jsx:{a.name}": to}), **({was: before} if before else {}))
        except (EtapiError, Stop) as e:
            raise Stop(f"{n['title']!r} still shows what it did. {e} {'' if p else desk.remove(to)}".strip())
    try:
        point(client, tree, target, to)
    except EtapiError as e:
        raise Stop(f"{n['title']!r} may still show what it did: {e} Everything else is saved, and running this again is safe" + ("." if p else ", without --file, --title and --set."))
    return {"turnedOff" if a.off else "shown" if p else "created": title, "note": p.script if p else to, **report}


def widget_arguments(p):
    p.add_argument("name", help="what the manifest calls it")
    p.add_argument("--off", action="store_true", help="stop Trilium loading it; its note is kept")
    p.add_argument("--uses", metavar="A,B", help="for a new widget: what its code takes from the library; not for a .jsx file")
    new_options(p, "widget")
    confirm_option(p)


def widget(client, a, rules):
    """Switch a widget on or off: a script that draws on other notes. Makes it if it is new, in JSX from a .jsx file. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    desk = Desk(client, tree, rules)
    p, script = existing(desk, a, "widget"), None
    if p:
        if desk.off(p) == a.off:
            return {"alreadyOff" if a.off else "unchanged": p.title}
        title, behind = p.title, bool(desk.wanted(p)) if not a.off else False
    else:
        new_name(desk, a.name, "widget")
        line, behind = new_line(tree, a, "widget"), False
        jsx = a.file.lower().endswith(".jsx")
        uses = [u.strip() for u in (a.uses or "").split(",") if u.strip()]
        if jsx and a.uses is not None:
            raise Stop("A JSX widget gets no shared library. Leave out --uses.")
        if not jsx and (not uses or not all(re.fullmatch(r"[A-Za-z_$][\w$]*", u) for u in uses)):
            raise Stop("A new widget needs --uses: the names it takes from the library, such as el,link.")
        title = a.title.strip()
        desk.check_title(title)
        kind, tail = ("jsx-widget", None) if jsx else ("widget", f"return {{ {', '.join(uses)} }};\n}}\n")
        script = desk.join(Page(a.name, kind, "", ""), line, own_code(a.file), tail)
    plan = digest([a.name, a.off, p and version(tree.notes[p.script]), script, title])
    report = {"itsSharedCodeIsBehind": f"Update it with page publish --page {a.name}."} if behind else {}
    if not a.confirm:
        return {"nothingChanged": CONFIRM, "plan": plan, "wouldTurnOff" if a.off else "wouldTurnOn" if p else "wouldCreate": title, **report}
    confirmed(a, plan)
    report["backup"] = back_up_first(client, rules, "page")
    if p:
        if a.off:
            for x in tree.own(tree.notes[p.script]):
                if x["type"] == "label" and x["name"] == "widget":
                    client.delete_attribute(x["attributeId"])
        else:
            client.create_attribute(p.script, "label", "widget")
        return {"turnedOff" if a.off else "turnedOn": title, **report}
    made = desk.new_note(desk.set.published, title, JSX if jsx else SCRIPT, script)
    try:  # the label comes last, so Trilium never loads a widget that isn't in the manifest
        desk.save_manifest(**{f"widget:{a.name}": made})
        client.create_attribute(made, "label", "widget")
    except (EtapiError, Stop) as e:
        raise Stop(f"No widget was made: {e} {desk.remove(made)}")
    return {"created": title, "note": made, **report}
