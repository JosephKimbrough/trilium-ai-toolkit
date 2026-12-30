"""Make a note of the taxonomy, such as a category: a place for other notes, which the rules protect from then on."""
from ..etapi import EtapiError
from .templates import RESERVED
from .tree import Stop, Tree, digest, slug, writable
from .writing import pair, refuse_taken_title, undo


def create_arguments(p):
    p.add_argument("--title", required=True)
    p.add_argument("--level", required=True, help="its label in the taxonomy; the rules list them, highest first (titles.taxonomy_labels)")
    p.add_argument("--under", required=True, metavar="ID", help="the note to put it under: one of a higher level, or the top note")
    p.add_argument("--label", action="append", default=[], type=pair, metavar="NAME=VALUE", help="repeatable, e.g. iconClass='bx bx-folder' or sorted=")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to this note")


def check_level(tree, rules, level, under):
    levels = rules.taxonomy_labels
    if level not in levels:
        raise Stop(f"{level!r} is not a level. Levels: {', '.join(levels) or 'none'} (rule titles.taxonomy_labels).")
    if under == rules.top:
        if level != levels[0]:
            raise Stop(f"Only a {levels[0]} goes directly under {tree.path(under)!r}.")
        return
    above = [levels.index(x["name"]) for x in tree.own(tree.notes[under]) if x["type"] == "label" and x["name"] in levels]
    if not above:
        raise Stop(f"{tree.path(under)!r} is not part of the taxonomy, so nothing of it can go there.")
    at = levels.index(level)
    if max(above) >= at and len(levels) > 1:  # with a single level, its notes can go under each other
        raise Stop(f"{tree.path(under)!r} is a {levels[max(above)]}, so a {level} can't go under it.")


def create(client, a, rules):
    """Make a domain, category or other level of the taxonomy. Shows the note unless --confirm is given."""
    tree = writable(client, rules)
    title = a.title.strip()
    tree.get(a.under)
    why = rules.why(tree, a.under, "create")
    if why:
        raise Stop(f"Nothing can be added under {tree.path(a.under)!r}: {why}.")
    check_level(tree, rules, a.level, a.under)
    if tree.gives(a.under):
        raise Stop(f"New notes under {tree.path(a.under)!r} are of type {tree.notes[tree.gives(a.under)[0]]['title']}, so it can't hold a {a.level}.")
    if not title:
        raise Stop("The title can't be empty.")
    refuse_taken_title(tree, rules, title, a.under)
    names, labels, defs = [k for k, _ in a.label], [], tree.definitions(a.under)
    for k, v in a.label:
        if k in (*RESERVED, *rules.taxonomy_labels) or ":" in k or names.count(k) > 1:
            raise Stop(f"#{k} can't be set here" + (". Fields are defined with field set." if ":" in k else "."))
        labels.append((k, tree.check(defs, k, v) if k in defs else v))
    kind = rules.taxonomy_under.get(a.under, rules.taxonomy_type)
    plan = digest([a.under, title, a.level, kind, labels])
    report = {"title": title, "in": tree.path(a.under), "noteType": kind, "labels": {a.level: slug(title), **dict(labels)}}
    if not a.confirm:
        return {"nothingCreated": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    note_id = client.create_note(a.under, title, type=kind, content="")["note"]["noteId"]
    try:
        client.create_attribute(note_id, "label", a.level, slug(title), isInheritable=True)
        for k, v in labels:
            client.create_attribute(note_id, "label", k, v)
        path = Tree(client, rules.top).path(note_id)
    except BaseException as e:
        undo(client, note_id, title, e)
        if isinstance(e, EtapiError):
            raise Stop(f"Failed: {e} The new note was removed.")
        raise
    return {"created": note_id, "path": path, **report}
