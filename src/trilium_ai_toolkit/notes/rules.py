"""What the user allows. Holds no names of its own: rules_file fills it in from trilium-rules.toml, with note IDs rather than titles.

Reasons and problems end with the setting they come from, spelled as in the file, so a refusal can be traced to its rule.
"""
import re
from dataclasses import dataclass, field

from .tree import Stop

# create: put a note under it; title: change it with update; fields: change the fields it defines for the notes under it
OPERATIONS = ("create", "update", "title", "rename", "delete", "fields")
PLACEHOLDER = re.compile(r"\{(\w+)\}")
TOML = "text/x-toml"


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
    meaning: str = ""  # what an agent has to know to fill the fields in
    record: Record | None = None
    web: Web | None = None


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
    taxonomy_labels: tuple = ()  # labels whose value is the note's title as a slug; rename keeps them in step
    types: dict = field(default_factory=dict)  # template -> TypeRules
    own_fields: tuple = ()  # notes, besides the base template, that may define fields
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
            ("fields.base_template", self.base_template), *(("fields.defined_on", i) for i in self.own_fields),
            *((f"protect.{g.name}", i) for g in self.guards for i in (*g.notes, *g.subtrees)), *(("types", i) for i in self.types)) if i]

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
            out += [f"types.{t}.{name}: this type has no field {f!r}" for name, f in wanted if f not in known]
        if self.rules_copy in tree.notes:  # each backup replaces its text, so it must not be one of the user's notes
            n = tree.notes[self.rules_copy]
            if not self.in_system(tree, self.rules_copy) or n["type"] != "code" or n.get("mime") != TOML:
                out.append(f"areas.rules_copy: {n['title']!r} is not a TOML code note in the system area")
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
