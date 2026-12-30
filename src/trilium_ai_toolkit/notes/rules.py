"""What the user allows. Holds no names of its own: the caller fills it in, with note IDs rather than titles."""
from dataclasses import dataclass, field

OPERATIONS = ("create", "update", "title", "rename", "delete")  # create: put a note under it; title: change it with update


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

    def __post_init__(self):
        unknown = set(self.blocks) - set(OPERATIONS)
        if unknown:
            raise ValueError(f"unknown operation: {', '.join(sorted(unknown))}")

    def matches(self, tree, note_id):
        n = tree.notes[note_id]
        labels = {a["name"] for a in tree.own(n) if a["type"] == "label"}
        if n["type"] in self.unless_types or labels & set(self.unless_labels):
            return False
        return bool(note_id in self.notes or n["type"] in self.types or labels & set(self.labels)
                    or self.subtrees and ({note_id} | tree.all_above(note_id)) & set(self.subtrees))


@dataclass(frozen=True)
class Rules:
    top: str = "root"  # work only under this note
    system: str = ""  # templates, scripts and the like: protected, hidden from searches, exempt from unique titles
    templates: str = ""  # the folder that holds the templates
    base_template: str = ""  # new templates inherit it, and it holds the fields every type has
    guards: tuple = ()
    unique_titles: bool = True
    taxonomy_labels: tuple = ()  # labels whose value is the note's title as a slug; rename keeps them in step
    nesting: tuple = ()  # templates whose notes may go under another note of the same type
    required: dict = field(default_factory=dict)  # template -> names of the fields a note must have
    own_fields: tuple = ()  # templates, besides the base, that may define fields

    def why(self, tree, note_id, operation):
        """Why this operation is not allowed on this note, or None."""
        tree.get(note_id)
        if note_id == self.top and operation != "create":
            return "it is the top note"
        if self.in_system(tree, note_id):
            return "it is part of the system area"
        return next((g.reason for g in self.guards if operation in g.blocks and g.matches(tree, note_id)), None)

    def in_system(self, tree, note_id):
        return bool(self.system) and self.system in {note_id} | tree.all_above(note_id)

    def problems(self, tree):
        """Rules that point at nothing. They would protect nothing without anyone noticing."""
        ids = [("system", self.system), ("templates", self.templates), ("base_template", self.base_template),
               *(("nesting", i) for i in self.nesting), *(("required", i) for i in self.required), *(("own_fields", i) for i in self.own_fields),
               *((f"guard ({g.reason})", i) for g in self.guards for i in (*g.notes, *g.subtrees))]
        return [f"{name}: there is no note {i!r}" for name, i in ids if i and i not in tree.notes]
