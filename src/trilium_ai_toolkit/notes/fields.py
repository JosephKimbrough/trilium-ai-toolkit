"""Define fields on the notes that give them to the notes under them, such as a collection.

This is the only command that changes such a note, whatever protects its text. The rules can block it with the operation "fields".
"""
import copy

from .templates import check_field_name
from .tree import FIELD_TYPES, Stop, Tree, definition, digest, save, writable
from .upkeep import back_up_first

LINK = "note"  # the type to give for a field that links to a note
MANAGED = ("template", "inherit")


def set_arguments(p):
    p.add_argument("id", help="the note that defines the field, such as a collection")
    p.add_argument("name", help="field name, in camelCase")
    p.add_argument("--type", choices=[*FIELD_TYPES, LINK], help=f"needed for a new field; {LINK} is a link to a note")
    p.add_argument("--alias", metavar="TEXT", help="the name Trilium shows")
    p.add_argument("--options", metavar="A;B;C", help="the choices of a select field")
    p.add_argument("--decimals", type=int, metavar="N", help="for a number")
    several = p.add_mutually_exclusive_group()
    several.add_argument("--several", action="store_true", help="a note can have several values")
    several.add_argument("--single", action="store_true", help="a note has one value (default for a new field)")
    shown = p.add_mutually_exclusive_group()
    shown.add_argument("--show", action="store_true", help="show the field under the title (default for a new field)")
    shown.add_argument("--hide", action="store_true", help="don't show it there")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to this definition")


def escape(text):
    """As Trilium writes these signs inside a definition. A ; can't come up in a choice, because --options splits on it."""
    return text.replace("%", "%25").replace(",", "%2C")


def compose(old, a):
    """The new value of the definition. Parts that aren't asked about, or that the toolkit doesn't know, stay."""
    was, parts = definition("label", old or ""), [p.strip() for p in (old or "").split(",") if p.strip()]
    kind = a.type or was["type"]
    keep = lambda name: next((p for p in reversed(parts) if p.startswith(name + "=")), None)
    options = f"options={';'.join(escape(o) for o in dict.fromkeys(x.strip() for x in a.options.split(';')) if o)}" if a.options is not None else keep("options")
    if kind == "select" and options in (None, "options="):
        raise Stop("A select field needs its choices: --options 'one;two'.")
    if a.options is not None and kind != "select":
        raise Stop("--options is only for a select field: add --type select.")
    if a.decimals is not None and (kind != "number" or a.decimals < 0):
        raise Stop("--decimals is only for a number field, and can't be negative.")
    if a.alias is not None and not a.alias.strip():
        raise Stop("The alias can't be empty.")
    known = ("promoted", "single", "multi", *FIELD_TYPES)
    out = ["promoted"] if a.show or not a.hide and (was["promoted"] or old is None) else []
    out += [f"alias={escape(a.alias.strip())}"] if a.alias else [keep("alias")]
    out += ["multi" if a.several or was["multi"] and not a.single else "single"]
    out += [kind] if kind != LINK and (a.type or any(p in FIELD_TYPES for p in parts)) else []
    out += [f"precision={a.decimals}" if a.decimals is not None else keep("precision")] if kind == "number" else []
    out += [options] if kind == "select" else []
    out += [p for p in parts if p not in known and not p.startswith(("alias=", "precision=", "options="))]
    return ",".join(filter(None, out))


def set_field(client, a, rules):
    """Add a field for the notes under a note, or change one. Values that exist have to fit. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    n, why = tree.get(a.id), rules.why(tree, a.id, "fields")
    if why:
        raise Stop(f"The fields of {n['title']!r} can't be changed: {why}.")
    itself = a.id in rules.own_fields
    if not itself and not tree.types_given(a.id):
        raise Stop(f"Fields are defined on a note that gives out a note type, or on one the rules list, and {n['title']!r} is neither (rule fields.defined_on).")
    check_field_name(a.name)
    if a.name in (*MANAGED, *rules.taxonomy_labels):
        raise Stop(f"{a.name!r} has a meaning of its own, so it can't be a field.")
    mine = {x["name"].partition(":")[0]: x for x in tree.own(n) if x["type"] == "label" and x["name"] in (f"label:{a.name}", f"relation:{a.name}")}
    if len(mine) > 1:
        raise Stop(f"{a.name} is defined twice here, as a value and as a link. Ask the user to remove one in Trilium.")
    kind, old = next(iter(mine.items()), (None, None))
    if not old:
        if a.name in tree.definitions(a.id):
            raise Stop(f"{n['title']!r} already gets the field {a.name} from another note. Change it there.")
        if not a.type:
            raise Stop(f"{n['title']!r} doesn't define {a.name} yet. A new field needs --type.")
        kind = "relation" if a.type == LINK else "label"
    elif a.type and (a.type == LINK) != (kind == "relation"):
        raise Stop(f"{a.name} is {'a link' if kind == 'relation' else 'a value'}, and can't become the other. Use another name.")
    text = compose(old and old["value"], a)
    if old and text == old["value"]:
        return {"unchanged": "The field is already defined like that."}

    # The notes that have the field: those under it, the note itself, and the templates it gives out, which can hold default values.
    reach = {i for i in tree.notes if old and any(x["attributeId"] == old["attributeId"] for x in tree.notes[i]["attributes"])}
    if not old:
        reach = {a.id} if itself else set(tree.below(a.id))
    new, used, wrong = definition(kind, text), 0, []
    for i in sorted(reach | set(tree.types_given(a.id))):
        have = [x["value"] for x in tree.own(tree.notes[i]) if x["name"] == a.name and x["type"] == kind and x["value"]]
        used += bool(have)
        if len(have) > 1 and not new["multi"]:
            wrong.append(f"{tree.notes[i]['title']!r} has {len(have)} values")
        for v in have if kind == "label" else ():
            try:
                tree.check({a.name: new}, a.name, v)
            except Stop:
                wrong.append(f"{tree.notes[i]['title']!r} has a value that doesn't fit")  # not which: it may be private
    if wrong:
        raise Stop(f"{len(wrong)} existing value(s) don't fit this definition, so change those first: {'; '.join(wrong[:10])}.")
    if old:
        later = copy.copy(tree)
        later.notes = {i: {**m, "attributes": [{**x, "value": text} if x["attributeId"] == old["attributeId"] else x for x in m["attributes"]]} for i, m in tree.notes.items()}
        problems = rules.problems(later)
        if problems:
            raise Stop(f"The rules would no longer hold, so every change would be blocked: {'; '.join(problems)}.")

    plan = digest([a.id, a.name, old and old["value"], text, used])
    report = {"field": a.name, "on": tree.path(a.id), "from": old["value"] if old else None, "to": text, "notesWithAValue": used}
    if not a.confirm:
        return {"nothingChanged": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    report["backup"] = back_up_first(client, rules, "field")
    if old:
        save([(a.name, lambda: client.patch_attribute(old["attributeId"], value=text))])
    else:
        save([(a.name, lambda: client.create_attribute(a.id, "label", f"{kind}:{a.name}", text, isInheritable=not itself))])
    return {"changed": a.name, **report}
