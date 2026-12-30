"""What the user allows. Holds no names of its own: rules_file fills it in from trilium-rules.toml, with note IDs rather than titles.

Reasons and problems end with the setting they come from, spelled as in the file, so a refusal can be traced to its rule.
"""
from dataclasses import dataclass, field

OPERATIONS = ("create", "update", "title", "rename", "delete")  # create: put a note under it; title: change it with update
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
class DailyLog:
    """A type with one note per day, whose table is copied into its fields."""
    date_field: str
    heading: str  # above the table
    rows: dict  # field -> what its row is called, in order


@dataclass(frozen=True)
class TypeRules:
    required: tuple = ()  # fields a note must have
    nests: bool = False  # its notes may go under another note of the same type
    meaning: str = ""  # what an agent has to know to fill the fields in
    daily_log: DailyLog | None = None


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
        return self.why_log(tree, note_id) if operation in ("update", "title") else None

    def why_log(self, tree, note_id):
        return next((self.why_log_type(t) for t in tree.templates_of(note_id) if self.type(t).daily_log), None)

    def why_log_type(self, template):
        """Writing a daily log would leave its table and its fields different, until the toolkit handles both."""
        return f"the toolkit can't write daily logs with a table yet (rule types.{template}.daily_log)" if self.type(template).daily_log else None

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
            log, known = rule.daily_log, tree.fields_of_type(t)
            wanted = [("required", f) for f in rule.required]
            wanted += [("daily_log.date_field", log.date_field), *(("daily_log.rows", f) for f in log.rows)] if log else []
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
