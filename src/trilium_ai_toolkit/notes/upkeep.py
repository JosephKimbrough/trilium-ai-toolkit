"""Show and check the rules, keep a copy of them in Trilium, and back up."""
import dataclasses

from ..etapi import EtapiError, backup_name
from . import rules_file
from .rules import TOML
from .tree import Stop, digest, open_tree, writable

COPY_TITLE = "Toolkit Rules Copy"


# -- show ---------------------------------------------------------------------------------------------

def show_arguments(p):
    p.add_argument("--file", help="check this draft instead of the file in use")


def show(client, a, rules):
    """Show the rules in use and check them against the notes."""
    rules = rules_file.load(a.file) if a.file else rules
    if rules is None:
        raise Stop("There are no rules to show.")
    tree, problems = open_tree(client, rules)
    name = lambda i: f"{tree.notes[i]['title']} ({i})" if i in tree.notes else f"no such note ({i})" if i else None
    names = lambda ids: [name(i) for i in ids]
    protect = {}
    for g in rules.guards:
        chosen = {"notes": names(g.notes), "subtrees": names(g.subtrees), "types": g.types, "labels": g.labels,
                  "unless_types": g.unless_types, "unless_labels": g.unless_labels}
        protect[g.name] = {"reason": g.reason, "blocks": g.blocks, **{k: v for k, v in chosen.items() if v},
                           "matches": sum(g.matches(tree, i) for i in tree.notes)}
    types = {}
    for t, rule in rules.types.items():
        rec, web = rule.record, rule.web
        types[name(t)] = {"required": rule.required, "nests": rule.nests, "uniqueInParent": rule.unique_in_parent, "meaning": rule.meaning,
                          **({"record": {"dateField": rec.date_field, "timeField": rec.time_field, "title": rec.title, "needsOneOf": rec.needs_one_of,
                                          **({"dayType": name(rec.day_type)} if rec.day_type else {})}} if rec else {}),
                          **({"web": {"kind": web.kind, "fields": web.fields}} if web else {})}
    return {"holds": not problems, "problems": problems, "warnings": rules.warnings(tree),
            "areas": {"top": name(rules.top), "system": name(rules.system), "templates": name(rules.templates), "rulesCopy": name(rules.rules_copy)},
            "titles": {"unique": rules.unique_titles, "exempt": names(rules.exempt_titles), "taxonomyLabels": rules.taxonomy_labels},
            "taxonomy": {"noteType": rules.taxonomy_type, "under": {name(i): t for i, t in rules.taxonomy_under.items()}},
            "fields": {"baseTemplate": name(rules.base_template), "definedOn": names(rules.own_fields)},
            **({"pages": {k: name(v) if k not in ("container", "date_field") else v for k, v in dataclasses.asdict(rules.pages).items() if v}} if rules.pages else {}),
            "protect": protect, "types": types, "guidance": rules.guidance}


# -- the copy in Trilium --------------------------------------------------------------------------------

def create_copy_arguments(p):
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to the new note")


def create_copy(client, a, rules):
    """Make the note that each backup saves the rules to. Needed once. Shows the note unless --confirm is given."""
    tree = writable(client, rules)
    if rules.rules_copy:
        raise Stop(f"There is already a note for the copy: {tree.path(rules.rules_copy)} (rule areas.rules_copy).")
    if not rules.system:
        raise Stop("The rules name no system area to put the copy in (rule areas.system).")
    same = [i for i in tree.notes[rules.system]["childNoteIds"] if i in tree.notes and tree.notes[i]["title"] == COPY_TITLE]
    if same:
        raise Stop(f"There is already a note titled {COPY_TITLE!r}. To use it, set rules_copy = \"{same[0]}\" under [areas] in the rules file.")
    plan = digest([rules.system, COPY_TITLE, rules.text])
    if not a.confirm:
        return {"nothingCreated": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, "wouldCreate": COPY_TITLE, "in": tree.path(rules.system)}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    note_id = client.create_note(rules.system, COPY_TITLE, type="code", mime=TOML, content=rules.text)["note"]["noteId"]
    return {"created": note_id, "next": f"Ask the user to let you set rules_copy = \"{note_id}\" under [areas] in the rules file."}


def save_copy(client, rules):
    """Bring the copy up to date and say what happened. A problem here never stops the backup itself."""
    if rules is None:
        return "not saved: no rules are loaded"
    try:
        tree, problems = open_tree(client, rules)
        if problems:
            return f"not saved: {'; '.join(problems)}"
        if not rules.rules_copy:
            return "not saved: there is no note for it yet (rule areas.rules_copy); rules create-copy makes one"
        if tree.content(rules.rules_copy) == rules.text:
            return "already up to date"
        client.put_note_content(rules.rules_copy, rules.text)
    except (EtapiError, Stop) as e:
        return f"not saved: {e}"
    return "saved"


# -- backup ---------------------------------------------------------------------------------------------

def backup_arguments(p):
    p.add_argument("--name", default="manual", help="short reason, such as before-retagging; a timestamp is always added")


def backup(client, a, rules):
    """Save the rules to their note, then copy the database on the server."""
    client.can_write = True  # it changes no note but the copy, and has to work when the rules don't hold
    return back_up(client, rules, a.name)


def back_up_first(client, rules, reason):
    """For a command that changes several notes, or something that can't be brought back. Goes right before the change, after every check."""
    try:
        return back_up(client, rules, f"before-{reason}")["backup"]
    except Stop as e:
        raise Stop(f"Nothing was changed, because it needs a backup first. {e}")


def back_up(client, rules, reason):
    try:
        name = backup_name(reason)
    except ValueError as e:
        raise Stop(str(e))
    copy = save_copy(client, rules)  # first, so that the backup holds the rules of the same moment
    try:
        client.create_backup(name)
    except EtapiError as e:
        raise Stop(f"The backup failed: {e} Rules copy: {copy}.")
    return {"backup": f"backup-{name}.db", "rulesCopy": copy}
