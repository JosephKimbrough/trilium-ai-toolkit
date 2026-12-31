"""Move, clone and undelete notes, and take them out of a place, within the user's rules.

A note can be in several places (branches, in Trilium); it is one note in all of them. What can't be deleted can't
change places either, and a place has to give out the note's type, as for a new note. No template is ever changed.
"""
from ..etapi import EtapiError
from .tree import Stop, Tree, digest, save, version, writable
from .upkeep import back_up_first
from .writing import parent_for, refuse_taken_title


def start(client, a, rules, what):
    """The checks that every change of place begins with."""
    tree = writable(client, rules)
    n, going = tree.get(a.id), tree.below(a.id)
    for i, m in going.items():
        why = rules.why(tree, i, "delete")
        if why:
            raise Stop(f"{n['title']!r} can't be {what}: {'' if i == a.id else repr(m['title']) + ' is under it, and '}{why}.")
    if version(n) != a.version:
        raise Stop("The note changed since you read it. Read it again.")
    return tree, n, going


def parents(tree, n):
    """The places that count: a note that is only left in the hidden part of Trilium, such as the bookmarks, is lost to the user."""
    return [p for p in n["parentNoteIds"] if p in tree.notes]


def leaving_from(tree, n, wanted):
    """The place a note is taken out of."""
    have = parents(tree, n)
    if wanted and wanted not in have:
        raise Stop(f"{n['title']!r} is not directly under {tree.path(tree.get(wanted)['noteId'])!r}.")
    if not wanted and len(have) > 1:
        raise Stop("This note is in several places. Pass --from: " + ", ".join(f"{p} ({tree.path(p)})" for p in have))
    return wanted or have[0]


def check_new_place(tree, rules, note_id, parent):
    n, going = tree.notes[note_id], tree.below(note_id)
    tree.get(parent)
    if parent in going:
        raise Stop("A note can't go under itself.")
    if parent in n["parentNoteIds"]:
        raise Stop(f"{n['title']!r} is already under {tree.path(parent)!r}.")
    own = [x["value"] for x in tree.own(n) if x["type"] == "relation" and x["name"] == "template"]
    kind = next((name for name, t in tree.types.items() if t["template"] in own), None) if own else tree.type_of(note_id)
    if not kind:
        raise Stop(f"{n['title']!r} has no note type that a place gives out, so the toolkit can't tell where it belongs. Ask the user to do this in Trilium.")
    parent_for(tree, rules, kind, parent)
    scope = rules.title_scope(tree, note_id)
    if scope:
        refuse_taken_title(tree, rules, n["title"], parent, but=note_id, scope=(scope[0], [parent]))
    if not rules.title_exempt(tree, parent):  # titles that could repeat where they were
        new = [i for i in going if rules.title_exempt(tree, i) and not (scope and i == note_id)]
        for i in new:
            refuse_taken_title(tree, rules, tree.notes[i]["title"], parent, but=i)
        titles = [tree.notes[i]["title"].lower() for i in new if not rules.title_scope(tree, i)]
        if rules.unique_titles and len(set(titles)) != len(titles):
            raise Stop("Some notes under it have the same title, which isn't allowed there (rule titles.unique).")


def check_fields(tree, note_id, leaving, parent):
    """Fields are defined by the notes above, so another place can take a definition away or bring a different one."""
    n = tree.notes[note_id]
    stay = {p for q in [*(p for p in parents(tree, n) if p != leaving), *filter(None, [parent])] for p in (q, *tree.all_above(q))}
    gone = ({leaving} | tree.all_above(leaving)) - stay if leaving else set()
    new = tree.definitions(parent) if parent else {}
    for i, m in tree.below(note_id).items():
        now = tree.definitions(i)
        left = {a["name"].partition(":")[2] for a in m["attributes"] if a["type"] == "label" and a["name"].startswith(("label:", "relation:")) and a["noteId"] not in gone}
        for x in tree.own(m):
            name = x["name"]
            if name not in now or now[name]["kind"] != x["type"]:
                continue
            if name in new and new[name] != now[name]:
                if new[name]["kind"] != x["type"]:
                    raise Stop(f"{m['title']!r}: {name} is another kind of field there.")
                tree.check(new, name, x["value"])
            elif name not in new and name not in left:
                raise Stop(f"{m['title']!r} has a value for {name}, which is not a field there. Ask the user what should happen to it.")


def new_date(tree, rules, note_id, parent):
    """(field, attribute, date) if the note is a record that gets another date by going under this day, else None."""
    rule, record = rules.record(tree, note_id)
    day = rules.day(tree, parent, record) if record else None
    if not day:
        if record and record.day_type:
            raise Stop(f"It goes under a note for a day, and {tree.path(parent)!r} is not one (rule {rule}.record.day_type).")
        return None
    name = record.date_field
    if not day[1]:
        raise Stop(f"{tree.path(parent)!r} has no {day[0]}, so the date of the note can't be set. Give it one first.")
    if tree.fields(note_id).get(name) == day[1]:
        return None
    return name, next((x for x in tree.own(tree.notes[note_id]) if x["type"] == "label" and x["name"] == name), None), day[1]


def take_out(client, tree, note_id, parent):
    """Remove one place, after making sure that the note has another. Removing the last one would delete the note."""
    now = client.get_note(note_id)
    if not any(p != parent and p in tree.notes for p in now["parentNoteIds"]):
        raise Stop(f"{now['title']!r} has no other place now, so it was left where it was.")
    for b in now["parentBranchIds"]:
        if client.get_branch(b)["parentNoteId"] == parent:
            return client.delete_branch(b)
    raise Stop(f"{now['title']!r} is no longer under {tree.path(parent)!r}.")


def finish(client, rules, note_id, done, saved):
    try:
        tree = Tree(client, rules.top)
        return {"changed": done, **saved, "places": tree.places(note_id), "version": version(tree.get(note_id))}
    except EtapiError as e:
        return {"changed": done, **saved, "problem": f"Everything was saved, but the note couldn't be read back: {e}"}


# -- move ---------------------------------------------------------------------------------------------

def move_arguments(p):
    p.add_argument("id")
    p.add_argument("--to", required=True, metavar="ID", help="the note to put it under")
    p.add_argument("--from", dest="source", metavar="ID", help="the note to take it from; needed when it is in several places")
    p.add_argument("--version", required=True, help="the version read printed")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to this move")


def move(client, a, rules):
    """Put a note, with everything under it, under another parent. Shows the effect unless --confirm is given."""
    tree, n, going = start(client, a, rules, "moved")
    source = leaving_from(tree, n, a.source)
    check_new_place(tree, rules, a.id, a.to)
    check_fields(tree, a.id, source, a.to)
    dated, extra, changes = new_date(tree, rules, a.id, a.to), [], {}
    if dated:
        name, held, date = dated
        extra.append((f"{name}: {held['value'] if held else '(none)'} -> {date}", (lambda: client.patch_attribute(held["attributeId"], value=date)) if held
                      else lambda: client.create_attribute(a.id, "label", name, date)))
        rule, record = rules.record(tree, a.id)
        title = record.title_of({**tree.fields(a.id), name: date}, rule)
        if title != n["title"]:
            refuse_taken_title(tree, rules, title, a.to, but=a.id, scope=(scope[0], [a.to]) if (scope := rules.title_scope(tree, a.id)) else None)
            extra.append((f"title: {n['title']} -> {title}", lambda: client.patch_note(a.id, title=title)))
        changes = {"alsoChanges": [what for what, _ in extra]}
    under = sorted(tree.path(i) for i in going if i != a.id)
    plan = digest([a.id, a.version, source, a.to, sorted(going), [what for what, _ in extra]])
    report = {"note": n["title"], "from": tree.path(source), "to": tree.path(a.to), "alsoMoves": under, **changes}
    if not a.confirm:
        return {"nothingMoved": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    old = next((b for b in map(client.get_branch, n["parentBranchIds"]) if b["parentNoteId"] == source), {})
    saved = {"backup": back_up_first(client, rules, "move")} if under else {}
    done = save([(f"placed under {tree.path(a.to)}", lambda: client.create_branch(a.id, a.to, prefix=old.get("prefix") or None)), *extra,
                 (f"taken out of {tree.path(source)}", lambda: take_out(client, tree, a.id, source))])  # in this order, so it always has a place
    return finish(client, rules, a.id, done, saved)


# -- clone --------------------------------------------------------------------------------------------

def clone_arguments(p):
    p.add_argument("id")
    p.add_argument("--to", required=True, metavar="ID", help="the note to show it under as well")
    p.add_argument("--version", required=True, help="the version read printed")
    p.add_argument("--dry-run", action="store_true", help="check everything and show the result without doing it")


def clone(client, a, rules):
    """Show a note, with everything under it, in a second place as well. It stays one note: a change shows in both places."""
    tree, n, going = start(client, a, rules, "cloned")
    check_new_place(tree, rules, a.id, a.to)
    check_fields(tree, a.id, None, a.to)
    if new_date(tree, rules, a.id, a.to):
        raise Stop("It has the date of the day it is under, so it can't be under another day as well. Use move.")
    if a.dry_run:
        return {"wouldPlace": n["title"], "under": tree.path(a.to), "places": tree.places(a.id), "alsoShows": sorted(tree.path(i) for i in going if i != a.id)}
    saved = {"backup": back_up_first(client, rules, "clone")} if len(going) > 1 else {}
    done = save([(f"placed under {tree.path(a.to)}", lambda: client.create_branch(a.id, a.to))])
    return finish(client, rules, a.id, done, saved)


# -- remove-place ---------------------------------------------------------------------------------------

def remove_place_arguments(p):
    p.add_argument("id")
    p.add_argument("--from", dest="source", required=True, metavar="ID", help="the note to take it out of")
    p.add_argument("--version", required=True, help="the version read printed")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to it")


def remove_place(client, a, rules):
    """Take a note out of one of its places, never the last. Shows the effect unless --confirm is given."""
    tree, n, going = start(client, a, rules, "taken out of a place")
    source = leaving_from(tree, n, a.source)
    stays = [tree.path(p) for p in parents(tree, n) if p != source]
    if not stays:
        raise Stop(f"This is the only place of {n['title']!r}, so removing it would delete the note. Use move or delete.")
    check_fields(tree, a.id, source, None)
    under = sorted(tree.path(i) for i in going if i != a.id)
    plan = digest([a.id, a.version, source, stays, sorted(going)])
    report = {"note": n["title"], "from": tree.path(source), "staysUnder": stays, "alsoLeaves": under}
    if not a.confirm:
        return {"nothingRemoved": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    saved = {"backup": back_up_first(client, rules, "remove-place")} if under else {}
    done = save([(f"taken out of {tree.path(source)}", lambda: take_out(client, tree, a.id, source))])
    return finish(client, rules, a.id, done, saved)


# -- undelete -------------------------------------------------------------------------------------------

def undelete_arguments(p):
    p.add_argument("id", nargs="?", help="the deleted note; without it, lists the notes that can be restored")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to restore this note")


def deleted_notes(client, top):
    """Deleted note ID -> its entry in Trilium's recent changes, which goes back 500 changes."""
    out = {}
    for x in client.get_note_history(top):
        if x.get("current_isDeleted"):
            out.setdefault(x["noteId"], x)
    return out


def places_of_deleted(client, tree, note_id):
    """The notes it was under, now or before a move: Trilium lists a deleted note's changes below both, and doesn't say which is which."""
    found, seen, todo = [], set(), [tree.top]
    while todo:
        i = todo.pop()
        if i not in seen:
            seen.add(i)
            inside = [c for c in tree.notes[i]["childNoteIds"] if c in tree.notes and any(x["noteId"] == note_id for x in client.get_note_history(c))]
            todo += inside
            if not inside:
                found.append(i)
    return sorted(found)


def undelete(client, a, rules):
    """Restore a deleted note and what was deleted with it. Without an ID, lists what can be restored. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    gone = deleted_notes(client, tree.top)
    if not a.id:
        return {"canBeRestored": [{"id": i, "title": x["current_title"], "lastChange": x["date"][:19]} for i, x in gone.items() if x.get("canBeUndeleted")]}
    if a.id in tree.notes:
        raise Stop(f"{tree.path(a.id)!r} is not deleted.")
    x = gone.get(a.id)
    if not x:
        raise Stop(f"Trilium's recent changes show no deleted note {a.id!r}. It may have been erased, or be too long ago.")
    if not x.get("canBeUndeleted"):
        raise Stop(f"{x['current_title']!r} can't be restored: Trilium erased it, or the note it was under is deleted too. Restore that one first.")
    if x.get("current_isProtected"):
        raise Stop("This note is encrypted, so its title can't be checked. Ask the user to restore it in Trilium.")
    places = places_of_deleted(client, tree, a.id)
    for p in places:
        why = rules.why(tree, p, "create")
        if why:
            raise Stop(f"{x['current_title']!r} can't be restored under {tree.path(p)!r}: {why}.")
    others = {i: y["current_title"] for i, y in gone.items() if y["current_deleteId"] == x["current_deleteId"] and i != a.id}
    for p in places:
        t = next(iter(tree.gives(p)), None)
        refuse_taken_title(tree, rules, x["current_title"], p, scope=(f"types.{t}.unique_in_parent", [p]) if rules.type(t).unique_in_parent else None)
        if not any(t.unique_in_parent for t in rules.types.values()):  # else a title may be free to repeat, which only shows once it is back
            for title in others.values():
                refuse_taken_title(tree, rules, title, p)
    plan = digest([a.id, x["current_deleteId"], x["current_title"], places, sorted(others.items())])
    report = {"note": x["current_title"], "under": [tree.path(p) for p in places], "deletedWithIt": sorted(others.values())}
    if len(places) > 1:
        report["underNote"] = "It comes back only where it was when it was deleted. The other places are ones it had left before; Trilium doesn't say which."
    if not a.confirm:
        return {"nothingRestored": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    saved = {"backup": back_up_first(client, rules, "undelete")} if others else {}
    client.undelete_note(a.id)
    try:
        after = Tree(client, rules.top)
    except EtapiError as e:
        raise Stop(f"{x['current_title']!r} was restored, but the result couldn't be checked against the rules. Read it before doing anything else. {e}")
    wrong = why_not_restored(tree, after, rules, a.id, places)
    if wrong:
        try:
            client.delete_note(a.id)
        except EtapiError as e:
            raise Stop(f"{x['current_title']!r} was restored, but {wrong}. Deleting it again failed, so it is still there: {e}")
        raise Stop(f"{x['current_title']!r} was deleted again, because {wrong}.")
    return {"restored": after.places(a.id), "notes": len(set(after.notes) - set(tree.notes)), **saved, "version": version(after.notes[a.id])}


def why_not_restored(before, after, rules, note_id, places):
    """Trilium shows little of a deleted note, so what came back is checked again."""
    if note_id not in after.notes:
        return "it came back outside the notes the rules cover (rule areas.top)"
    if not set(parents(after, after.notes[note_id])) <= set(places):
        return f"it came back in a place that the preview didn't show: {', '.join(after.places(note_id))}. The user can restore it in Trilium, under Recent Changes"
    try:
        for i in set(after.notes) - set(before.notes):
            refuse_taken_title(after, rules, after.notes[i]["title"], i, but=i)
            wrong = rules.why_wrong_day(after, i)
            if wrong:
                return f"{after.notes[i]['title']!r} no longer fits there: {wrong}"
    except Stop as e:
        return f"a title is taken: {e}"
    return None
