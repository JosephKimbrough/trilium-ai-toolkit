"""What the user allows. Holds no names of its own: rules_file fills it in from trilium-rules.toml, with note IDs rather than titles.

Reasons and problems end with the setting they come from, spelled as in the file, so a refusal can be traced to its rule.
"""
import re
from dataclasses import dataclass, field

from .tree import Stop

# create: put a note under it; title: change it with update; fields: change the fields it defines for the notes under it;
# page: change which scripted page it shows
OPERATIONS = ("create", "update", "title", "rename", "delete", "fields", "page")
PLACEHOLDER = re.compile(r"\{(\w+)\}")
TOML = "text/x-toml"
TAXONOMY_TYPES = ("render", "book", "text")  # what a new note of the taxonomy can be


@dataclass(frozen=True)
class Guard:
    """Blocks some operations on the notes it matches: any of notes, subtrees, types or labels, minus the unless_ ones."""
    reason: str  # completes "can't be deleted: ..."
    blocks: tuple = OPERATIONS
    notes: tuple = ()
    subtrees: tuple = ()  # the note and everything under it
    types: tuple = ()
    labels: tuple = ()  # on the note itself, not inherited
    unless_types: tuple = ()
    unless_labels: tuple = ()
    name: str = ""

    def __post_init__(self):
        unknown = set(self.blocks) - set(OPERATIONS)
        if unknown:
            raise ValueError(f"unknown operation: {', '.join(sorted(unknown))}")

    def matches(self, tree, note_id):
        n = tree.notes[note_id]
        labels = labels_of(tree, n)
        if n["type"] in self.unless_types or labels & set(self.unless_labels):
            return False
        return bool(note_id in self.notes or n["type"] in self.types or labels & set(self.labels) or within(tree, note_id, self.subtrees))


@dataclass(frozen=True)
class Record:
    """A type with one note per reading, set, visit or the like. Its values are fields, and its title is made from them."""
    date_field: str
    title: str  # such as "{date} {time}"; a field can be named too
    time_field: str = ""  # without it, the title allows one record a day
    needs_one_of: tuple = ()  # fields of which a record has at least one
    day_type: str = ""  # its records go under the note of this type (a template) that has the same date

    def names(self):
        """The fields the title is made from."""
        return [{"date": self.date_field, "time": self.time_field}.get(x, x) for x in PLACEHOLDER.findall(self.title)]

    def title_of(self, values, rule):
        """The title these field values make. Only the time may be missing."""
        def value(m):
            name = {"date": self.date_field, "time": self.time_field}.get(m[1], m[1])
            if not values.get(name) and name != self.time_field:
                raise Stop(f"This needs {name}, because its title is made from it (rule {rule}.record.title).")
            return values.get(name) or ""
        return " ".join(PLACEHOLDER.sub(value, self.title).split())


@dataclass(frozen=True)
class Web:
    """What fetch looks for on a web page about something of this type."""
    kind: str  # as schema.org calls it, such as Recipe
    fields: dict  # field -> what the page calls it, such as author.name; "url" is the address of the page


@dataclass(frozen=True)
class TypeRules:
    required: tuple = ()  # fields a note must have
    nests: bool = False  # its notes may go under another note of the same type
    unique_in_parent: bool = False  # a title may come up again under another parent
    meaning: str = ""  # what an agent has to know to fill the fields in
    record: Record | None = None
    web: Web | None = None


@dataclass(frozen=True)
class Pages:
    """Scripted pages: where their notes are, and the code they share. All but the names are note IDs."""
    published: str  # the folder with the notes that run
    manifest: str  # the JSON note that says which note belongs to which page
    sources: str = ""  # the folder with the shared code, as plain text that doesn't run
    library: str = ""  # goes before the code of each page
    style: str = ""  # the style sheet of each page
    list: str = ""  # the code of a new page for a place that gives out a note type
    folder: str = ""  # the code of a new page for any other place
    container: str = "page"  # the class of the element that a page draws in
    date_field: str = ""  # a list page of notes with this field gets dated = true

    def shared(self):
        """(setting, note ID) of the shared code that is there."""
        return [(k, i) for k in ("library", "style", "list", "folder") if (i := getattr(self, k))]


@dataclass(frozen=True)
class Rules:
    top: str = "root"  # work only under this note
    system: str = ""  # templates, scripts and the like: protected and hidden from searches
    templates: str = ""  # the folder that holds the templates
    rules_copy: str = ""  # the note that each backup saves the rules file to
    base_template: str = ""  # new templates inherit it, and it holds the fields every type has
    guards: tuple = ()
    unique_titles: bool = True
    exempt_titles: tuple = ()  # areas where titles may repeat
    taxonomy_labels: tuple = ()  # labels whose value is the note's title as a slug, highest level first; rename keeps them in step
    taxonomy_type: str = "book"  # what a new note of the taxonomy starts as
    taxonomy_under: dict = field(default_factory=dict)  # note -> what a new one starts as under that note
    types: dict = field(default_factory=dict)  # template -> TypeRules
    own_fields: tuple = ()  # notes, besides the base template, that may define fields
    pages: Pages | None = None
    guidance: tuple = ()  # rules that need judgment, for the agent to read
    text: str = field(default="", repr=False)  # the file itself

    def type(self, template):
        return self.types.get(template) or TypeRules()

    def why(self, tree, note_id, operation):
        """Why this operation is not allowed on this note, or None."""
        tree.get(note_id)
        if note_id == self.top and operation != "create":
            return "it is the top note (rule areas.top)"
        if self.in_system(tree, note_id):
            return "it is part of the system area (rule areas.system)"
        guard = next((g for g in self.guards if operation in g.blocks and g.matches(tree, note_id)), None)
        if guard:
            return guard.reason + (f" (rule protect.{guard.name})" if guard.name else "")
        return self.why_record(tree, note_id) if operation == "title" else None

    def record(self, tree, note_id):
        """(rule, Record) for a note that is a record, else (None, None)."""
        return next(((f"types.{t}", self.type(t).record) for t in tree.templates_of(note_id) if self.type(t).record), (None, None))

    def title_scope(self, tree, note_id):
        """(rule, parents) if the note's title only has to be unique under its parents, else None."""
        t = next((t for t in tree.templates_of(note_id) if self.type(t).unique_in_parent), None)
        return (f"types.{t}.unique_in_parent", [p for p in tree.notes[note_id]["parentNoteIds"] if p in tree.notes]) if t else None

    def day(self, tree, note_id, record):
        """(field, date) if this note is a day that the records of another type go under, else None."""
        if not record.day_type or record.day_type not in tree.templates_of(note_id):
            return None
        name = self.type(record.day_type).record.date_field
        return name, tree.fields(note_id).get(name)

    def why_wrong_day(self, tree, note_id, date=None):
        """A record under a day has the date of that day. date: the one it is about to get."""
        rule, record = self.record(tree, note_id)
        if not record or not record.day_type:
            return None
        date = date or tree.fields(note_id).get(record.date_field)
        for p in tree.notes[note_id]["parentNoteIds"]:
            day = self.day(tree, p, record) if p in tree.notes else None
            if day and day[1] != date:
                return f"{record.date_field} has to be the date of the note it is under, {day[1]} (rule {rule}.record.day_type)"
        return None

    def why_record(self, tree, note_id):
        """A record's title says when it was, so it changes only together with the fields it is made from."""
        rule, record = self.record(tree, note_id)
        return f"its title is made from {', '.join(filter(None, record.names()))}; change those with update --set (rule {rule}.record.title)" if record else None

    def in_system(self, tree, note_id):
        return within(tree, note_id, (self.system,))

    def title_exempt(self, tree, note_id):
        return within(tree, note_id, self.exempt_titles)

    def named(self):
        """(setting, note ID) for every note the rules name."""
        return [(name, i) for name, i in (
            ("areas.top", self.top), ("areas.system", self.system), ("areas.templates", self.templates), ("areas.rules_copy", self.rules_copy),
            *(("titles.exempt", i) for i in self.exempt_titles),
            *(("taxonomy.under", i) for i in self.taxonomy_under),
            ("fields.base_template", self.base_template), *(("fields.defined_on", i) for i in self.own_fields),
            *((f"protect.{g.name}", i) for g in self.guards for i in (*g.notes, *g.subtrees)), *(("types", i) for i in self.types),
            *((f"pages.{k}", getattr(self.pages, k)) for k in ("published", "manifest", "sources") if self.pages), *((f"pages.{k}", i) for k, i in (self.pages.shared() if self.pages else ()))) if i]

    def problems(self, tree):
        """Rules that can't be applied to these notes. They would protect nothing without anyone noticing, so they block every change."""
        out = [f"{name}: there is no note {i!r}" for name, i in self.named() if i not in tree.notes]
        templates = [("fields.base_template", self.base_template), *((f"types.{t}", t) for t in self.types)]
        out += [f"{name}: {tree.notes[i]['title']!r} is not a template" for name, i in templates
                if i in tree.notes and "template" not in labels_of(tree, tree.notes[i])]
        for t, rule in self.types.items():
            if t not in tree.notes:
                continue
            rec, known = rule.record, tree.fields_of_type(t)
            wanted = [("required", f) for f in rule.required] + [("web.fields", f) for f in (rule.web.fields if rule.web else ())]
            if rec:
                wanted += [("record.needs_one_of", f) for f in rec.needs_one_of] + [("record.title", f) for f in rec.names() if f not in (rec.date_field, rec.time_field)]
                for name, f, kind in (("date_field", rec.date_field, "date"), ("time_field", rec.time_field, "time")):
                    if f and f not in known:
                        wanted.append((f"record.{name}", f))
                    elif f and (known[f]["type"], known[f]["multi"]) != (kind, False):
                        out.append(f"types.{t}.record.{name}: {f!r} is not a field for one {kind}")
                out += [f"types.{t}.record.title: {f!r} is a link or can have several values" for f in rec.names()
                        if f in known and (known[f]["multi"] or known[f]["kind"] == "relation")]
                day = self.type(rec.day_type).record if rec.day_type and rec.day_type != t else None
                if rec.day_type and (not day or day.time_field):
                    out.append(f"types.{t}.record.day_type: {rec.day_type!r} is not another type in these rules with one record a day")
            out += [f"types.{t}.{name}: this type has no field {f!r}" for name, f in wanted if f not in known]
        if self.rules_copy in tree.notes:  # each backup replaces its text, so it must not be one of the user's notes
            n = tree.notes[self.rules_copy]
            if not self.in_system(tree, self.rules_copy) or n["type"] != "code" or n.get("mime") != TOML:
                out.append(f"areas.rules_copy: {n['title']!r} is not a TOML code note in the system area")
        return out + self.page_problems(tree)

    def page_problems(self, tree):
        """The page commands may write in these places, so nothing else of the system area can be in them."""
        p = self.pages
        if not p or any(i not in tree.notes for name, i in self.named() if name.startswith("pages.")):
            return []  # what is missing is reported already
        out = [f"pages.{k}: {tree.notes[i]['title']!r} is not below the system area (areas.system)"
               for k in ("published", "manifest", "sources") if (i := getattr(p, k)) and (i == self.system or not self.in_system(tree, i))]
        others = {"areas.templates": self.templates, "areas.rules_copy": self.rules_copy, **{f"pages.{k}": getattr(p, k) for k in ("published", "manifest", "sources")}}
        for k in ("published", "sources"):
            area = getattr(p, k)
            out += [f"pages.{k}: holds the note of {name}, which has to be elsewhere" for name, i in others.items()
                    if area and i in tree.notes and name != f"pages.{k}" and within(tree, i, (area,))]
        n = tree.notes[p.manifest]
        if (n["type"], n.get("mime")) != ("code", "application/json"):
            out.append(f"pages.manifest: {n['title']!r} is not a JSON code note")
        for k, i in p.shared():
            if tree.notes[i]["type"] != "code" or p.sources not in tree.notes[i]["parentNoteIds"]:
                out.append(f"pages.{k}: {tree.notes[i]['title']!r} is not a code note directly in the folder of pages.sources")
        return out

    def warnings(self, tree):
        """Labels and note types that no note has: a typing mistake, or just not used yet."""
        labels = {name for n in tree.notes.values() for name in labels_of(tree, n)}
        types = {n["type"] for n in tree.notes.values()}
        out = [f"titles.taxonomy_labels: no note has the label {x!r}" for x in self.taxonomy_labels if x not in labels]
        for g in self.guards:
            out += [f"protect.{g.name}: no note has the label {x!r}" for x in (*g.labels, *g.unless_labels) if x not in labels]
            out += [f"protect.{g.name}: no note is of type {x!r}" for x in (*g.types, *g.unless_types) if x not in types]
        return out


def labels_of(tree, n):
    return {a["name"] for a in tree.own(n) if a["type"] == "label"}


def within(tree, note_id, areas):
    areas = set(filter(None, areas))
    return bool(areas and ({note_id} | tree.all_above(note_id)) & areas)
