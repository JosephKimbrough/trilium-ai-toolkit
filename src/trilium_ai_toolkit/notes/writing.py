"""Create, update, rename and delete notes, within the user's rules."""
import argparse
import json
import re
from datetime import datetime

from ..etapi import EtapiError
from .tree import Stop, Tree, body_file, digest, is_markdown, save, slug, summary, version, writable
from .upkeep import back_up_first


def pair(text):
    name, eq, value = text.partition("=")
    if not eq or not name:
        raise argparse.ArgumentTypeError(f"{text!r} should look like name=value")
    return name, value


def refuse_taken_title(tree, rules, title, where, but=None, hint="Update that one, or choose another title"):
    """where: the note itself, or the one it goes under."""
    if rules.unique_titles and not rules.title_exempt(tree, where):
        same = [i for i, n in tree.notes.items() if i != but and n["title"].lower() == title.lower() and not rules.title_exempt(tree, i)]
        if same:
            raise Stop(f"There is already a note titled {title!r}: {same[0]} ({tree.path(same[0])}). "
                       f"{hint} (rule titles.unique).")


# -- create -------------------------------------------------------------------------------------------

def create_arguments(p):
    p.add_argument("--type", required=True, help="note type; the types command lists them")
    p.add_argument("--title", help="readable title; a dated record, such as a reading, makes its own")
    p.add_argument("--date", metavar="YYYY-MM-DD", help="for a dated record: when it was; default: now")
    p.add_argument("--time", metavar="HH:MM", help="for a dated record: default: now, or none if you give a --date")
    p.add_argument("--set", action="append", default=[], type=pair, metavar="FIELD=VALUE", help="repeatable")
    p.add_argument("--body", metavar="FILE", help="Markdown file; without it the note gets the template's text")
    p.add_argument("--parent", metavar="ID", help="needed when a type has several homes")
    p.add_argument("--dry-run", action="store_true", help="check everything and show the result without creating it")


def parent_for(tree, rules, name, wanted):
    """Where the note goes: a note that gives out its template, or one of the same type if that type nests."""
    kind = tree.kind(name)
    template = kind["template"]
    if wanted:
        tree.get(wanted)
        gives = tree.gives(wanted)
        same = tree.type_of(wanted) == name and not gives
        if same and not rules.type(template).nests:
            raise Stop(f"A {name} doesn't belong under another {name} (rule types.{template}.nests).")
        if gives[:1] != [template] and not same:
            raise Stop(f"A {name} doesn't belong under {tree.path(wanted)!r}.")
        parent = wanted
    elif len(kind["homes"]) == 1:
        parent = kind["homes"][0]
    elif kind["homes"]:
        raise Stop("This type has several homes. Pass --parent: " + ", ".join(f"{h} ({tree.notes[h]['title']})" for h in kind["homes"]))
    else:
        raise Stop(f"No note gives out {name} to its children yet. It reaches notes further down: "
                   + ", ".join(f"{depth} levels below {tree.path(i)!r}" for i, depth in kind["later"]) + ".")
    why = rules.why(tree, parent, "create")
    if why:
        raise Stop(f"Nothing can be added under {tree.path(parent)!r}: {why}.")
    return parent


SAME_MOMENT = "Update that one, or give the --date and --time of this one"


def when(a, record, rule):
    """The date and time of a new record, as fields."""
    if a.title is not None:
        raise Stop(f"A {a.type} is titled by when it was: leave out --title (rule {rule}.record.title).")
    given = [k for k, _ in a.set if k in (record.date_field, record.time_field)]
    if given:
        raise Stop(f"Use --date and --time instead of --set {given[0]}.")
    if a.time and not record.time_field:
        raise Stop(f"A {a.type} has a date but no time (rule {rule}.record.time_field).")
    now = datetime.now()
    # A date without a time is not completed with the time of now, which would be made up.
    time = a.time or ("" if a.date or not record.time_field else f"{now:%H:%M}")
    return [(record.date_field, a.date or f"{now:%Y-%m-%d}"), *([(record.time_field, time)] if time else [])]


def create(client, a, rules):
    """Create one note from the template for its type."""
    tree = writable(client, rules)
    template = tree.kind(a.type)["template"]
    record, rule = rules.type(template).record, f"types.{template}"
    values = [*when(a, record, rule), *a.set] if record else a.set
    if not record and (a.date or a.time):
        raise Stop(f"--date and --time are for dated records, and a {a.type} isn't one. Use --set.")
    if not record and not (a.title or "").strip():
        raise Stop("Give a --title. It can't be empty.")
    parent = parent_for(tree, rules, a.type, a.parent)
    defs = tree.fields_for(template, parent)
    clean = [(k, tree.check(defs, k, v)) for k, v in values]
    if record and record.needs_one_of and not {k for k, _ in clean} & set(record.needs_one_of):
        raise Stop(f"Give at least one of {', '.join(record.needs_one_of)} (rule {rule}.record.needs_one_of).")
    title = record.title_of(dict(clean), rule) if record else a.title.strip()
    refuse_taken_title(tree, rules, title, parent, **({"hint": SAME_MOMENT} if record else {}))
    names = [k for k, _ in clean]
    for k in dict.fromkeys(names):
        if names.count(k) > 1 and not defs[k]["multi"]:
            raise Stop(f"{k} takes one value.")
    missing = [k for k in rules.type(template).required if k not in names]
    if missing:
        raise Stop(f"A {a.type} needs {', '.join(missing)} (rule types.{template}.required).")
    markdown = is_markdown(tree.notes[template])
    text = "" if not a.body else body_file(a.body) if markdown else tree.html(body_file(a.body))
    if a.dry_run:
        return {"wouldCreate": title, "in": tree.path(parent), "fields": [list(f) for f in clean], "text": text or "(template text)"}
    extra = {"type": "code", "mime": tree.notes[template]["mime"]} if markdown else {}
    note_id = client.create_note(parent, title, content=text, **extra)["note"]["noteId"]
    try:
        if not any(x["type"] == "relation" and x["name"] == "template" for x in tree.own(client.get_note(note_id))):
            client.create_attribute(note_id, "relation", "template", template)  # nested: the parent gives out no template
        for k, v in clean:
            client.create_attribute(note_id, defs[k]["kind"], k, v)
        if text:
            client.put_note_content(note_id, text)  # Trilium registers links only when text is saved to an existing note
        tree = Tree(client, rules.top)
    except BaseException as e:
        try:
            client.delete_note(note_id)  # never leave a half-made note behind
        except EtapiError as e2:
            raise Stop(f"Creating {title!r} failed ({e}), and the half-made note {note_id} may still be there because removing it failed too: {e2}")
        raise
    return {"created": summary(tree, note_id), "version": version(tree.notes[note_id])}


# -- update -------------------------------------------------------------------------------------------

def update_arguments(p):
    p.add_argument("id")
    p.add_argument("--version", required=True, help="the version read printed; stops if the note changed since")
    p.add_argument("--title")
    p.add_argument("--set", action="append", default=[], type=pair, metavar="FIELD=VALUE", help="replace a field's value")
    p.add_argument("--add", action="append", default=[], type=pair, metavar="FIELD=VALUE", help="add a value to a field that takes several")
    p.add_argument("--unset", action="append", default=[], metavar="FIELD[=VALUE]", help="remove a field, or one of its values")
    text = p.add_mutually_exclusive_group()
    text.add_argument("--body", metavar="FILE", help="replace all text with this Markdown file")
    text.add_argument("--append", metavar="FILE", help="add this Markdown file to the end")
    text.add_argument("--replace", nargs=2, metavar=("OLD", "NEW"), help="swap one exact piece of the stored text (see read --html)")
    p.add_argument("--drop-embeds", action="store_true", help="allow --body or --replace to remove embedded notes, images or attachments")
    p.add_argument("--dry-run", action="store_true")


def embeds(text):
    """Embedded notes, images and attachments in a note's text."""
    found = re.findall(r'data-note-id="([^"]+)"|<img\b[^>]*?\bsrc="([^"]+)"|!\[[^\]]*\]\(([^)\s]+)|\battachmentId=(\w+)|data-attachment-id="([^"]+)"', text)
    return {next(filter(None, groups)) for groups in found if any(groups)}


def new_text(tree, a, n, old):
    if a.replace:
        times = old.count(a.replace[0]) if a.replace[0] else 0
        if times != 1:
            raise Stop(f"The text to replace appears {times} times; it must appear exactly once.")
        return old.replace(*a.replace)
    if n["type"] != "text" and not is_markdown(n):
        raise Stop(f"This is a {n['type']} note, so Markdown can't be added to it. Use --replace.")
    added = body_file(a.body or a.append)
    added = added if is_markdown(n) else tree.html(added)
    return added if a.body else f"{old}\n\n{added}" if is_markdown(n) else f"{old}\n{added}"


def update(client, a, rules):
    """Change one note's title, fields or text."""
    tree = writable(client, rules)
    n, why = tree.get(a.id), rules.why(tree, a.id, "update")
    if why:
        raise Stop(f"{n['title']!r} can't be updated: {why}.")
    if version(n) != a.version:
        raise Stop("The note changed since you read it. Read it again and check the change still makes sense.")
    defs, own, steps = tree.definitions(a.id), tree.own(n), []
    held = lambda k: [x for x in own if x["name"] == k and x["type"] == defs[k]["kind"]]

    rule, record = rules.record(tree, a.id)
    title = a.title.strip() if a.title is not None else None
    if title is not None and record:
        raise Stop(f"The title can't be changed: {rules.why_record(tree, a.id)}.")
    if title == "":
        raise Stop("The title can't be empty.")
    if title and title != n["title"]:
        why = rules.why(tree, a.id, "title")
        if why:
            raise Stop(f"The title of {n['title']!r} can't be changed with update: {why}. Use rename.")
        refuse_taken_title(tree, rules, title, a.id, but=a.id)
        steps.append((f"title: {n['title']} -> {title}", lambda: client.patch_note(a.id, title=title)))

    touched = [k for k, _ in a.set] + [u.split("=")[0] for u in a.unset]
    if len(touched) != len(set(touched)):
        raise Stop("Change each field once per update.")
    for k, v in a.set:
        v = tree.check(defs, k, v)
        old = held(k)
        if [x["value"] for x in old] == [v]:
            continue

        def put(k=k, v=v, old=old):
            if old and defs[k]["kind"] == "label":
                client.patch_attribute(old[0]["attributeId"], value=v)
                old = old[1:]
            else:  # Trilium can't change where a relation points, so add the new one, then drop the old
                client.create_attribute(a.id, defs[k]["kind"], k, v)
            for x in old:
                client.delete_attribute(x["attributeId"])

        steps.append((f"{k}: {', '.join(x['value'] for x in old) or '(none)'} -> {v}", put))
    for k, v in a.add:
        v = tree.check(defs, k, v)
        if not defs[k]["multi"]:
            raise Stop(f"{k} takes one value: use --set.")
        if v not in [x["value"] for x in held(k)]:
            steps.append((f"{k}: + {v}", lambda k=k, v=v: client.create_attribute(a.id, defs[k]["kind"], k, v)))
    required = {k: t for t in tree.templates_of(a.id) for k in rules.type(t).required}
    for u in a.unset:
        k, eq, v = u.partition("=")
        if k not in defs:
            raise Stop(f"{k!r} is not a field here.")
        gone = [x for x in held(k) if not eq or x["value"] == v]
        if not gone:
            raise Stop(f"{k} has no {'value ' + repr(v) if eq else 'value of its own'} on this note.")
        if k in required and len(gone) == len(held(k)) and k not in [name for name, _ in a.add]:
            raise Stop(f"{k} is required on this type of note, so it can't be removed (rule types.{required[k]}.required).")
        for x in gone:
            steps.append((f"{k}: - {x['value']}", lambda x=x: client.delete_attribute(x["attributeId"])))

    if record:
        now = tree.fields(a.id)
        after = {**now, **{k: v.strip() for k, v in a.set}}
        for k, eq, _ in (u.partition("=") for u in a.unset):
            if not (eq and defs[k]["multi"]):
                after.pop(k, None)
        has = lambda values: any(values.get(k) for k in record.needs_one_of)
        if has(now) and not has(after):
            raise Stop(f"It needs at least one of {', '.join(record.needs_one_of)} (rule {rule}.record.needs_one_of). To remove the record, delete the note.")
        title = record.title_of(after, rule)
        if title != n["title"]:
            refuse_taken_title(tree, rules, title, a.id, but=a.id, hint="Two records can't be of the same moment")
            steps.append((f"title: {n['title']} -> {title}", lambda: client.patch_note(a.id, title=title)))

    if a.body or a.append or a.replace:
        old = tree.content(a.id)
        new = new_text(tree, a, n, old)
        lost = embeds(old) - embeds(new)
        if lost and not a.drop_embeds:
            raise Stop(f"This would remove {len(lost)} embedded note(s), image(s) or attachment(s): {', '.join(sorted(lost)[:5])}. "
                       "Use --replace or --append, or pass --drop-embeds if the user wants them gone.")
        if new != old:
            steps.append((f"text: {len(old)} -> {len(new)} characters", lambda: client.put_note_content(a.id, new)))
    if not steps:
        return {"unchanged": "The note already looks like that."}
    if a.dry_run:
        return {"wouldChange": [s for s, _ in steps]}
    done = save(steps)
    try:
        tree = Tree(client, rules.top)
    except EtapiError as e:
        return {"changed": done, "problem": f"Everything was saved, but the note couldn't be read back: {e}"}
    return {"changed": done, "note": summary(tree, a.id), "version": version(tree.notes[a.id])}


# -- rename -------------------------------------------------------------------------------------------

def rename_arguments(p):
    p.add_argument("id", help="the note the name belongs to; it and everything under it change")
    p.add_argument("old", help="the name as it is written now (case matters)")
    p.add_argument("new")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to those changes")


def rename(client, a, rules):
    """Replace a name in the titles of one note and everything under it. Shows the changes unless --confirm is given."""
    tree = writable(client, rules)
    tree.get(a.id)
    old, new = a.old.strip(), a.new.strip()
    if not old or not new or old == new:
        raise Stop("Give the current name and a different new one.")
    name = re.compile(rf"(?<![^\W_]){re.escape(old)}(?![^\W_])")  # whole words only: not the Car-A in Car-AB
    if name.search(new):
        raise Stop(f"The new name can't contain {old!r}.")
    going = tree.below(a.id)
    for i, n in going.items():
        why = rules.why(tree, i, "rename")
        if why:
            raise Stop(f"{n['title']!r} can't be renamed: {why}.")

    changes, titles, labels = [], {}, []
    for i, n in going.items():
        title = name.sub(lambda _: new, n["title"])
        if title != n["title"]:
            why = rules.why_record(tree, i)
            if why:
                raise Stop(f"{n['title']!r} can't be renamed: {why}.")
            titles[i] = title
            changes.append({"id": i, "change": f"title: {n['title']} -> {title}"})
        for x in tree.own(n):  # the label that names this part of the taxonomy
            if x["type"] == "label" and x["name"] in rules.taxonomy_labels and x["value"] == slug(old) != slug(new):
                labels.append(x["attributeId"])
                changes.append({"id": i, "change": f"{x['name']}: {x['value']} -> {slug(new)}"})
    if not changes:
        return {"unchanged": f"No title under it contains {old!r}."}

    if rules.unique_titles:
        final = {}
        for i, n in tree.notes.items():
            if not rules.title_exempt(tree, i):
                final.setdefault(titles.get(i, n["title"]).lower(), []).append(i)
        clashes = sorted({t for t in titles.values() if len(final.get(t.lower(), [])) > 1})
        if clashes:
            raise Stop(f"These titles would not be unique (rule titles.unique): {', '.join(clashes)}.")

    # Text is never edited, so say where the old name is still written.
    found = [n["noteId"] for n in client.search_notes(json.dumps(old, ensure_ascii=False))["results"]]
    mentions = sorted(tree.path(i) for i in found if i in tree.notes and tree.notes[i]["type"] in ("text", "code")
                      and not rules.in_system(tree, i) and name.search(tree.content(i)))

    plan = digest(sorted([c["id"], c["change"]] for c in changes))
    report = {"textStillMentions": mentions} if mentions else {}
    if not a.confirm:
        return {"nothingRenamed": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, "wouldChange": [c["change"] for c in changes], **report}
    if a.confirm != plan:
        raise Stop("The changes are not the ones previewed. Run without --confirm and show the user the new list.")
    steps = [(f"title: {going[i]['title']} -> {t}", lambda i=i, t=t: client.patch_note(i, title=t)) for i, t in titles.items()]
    steps += [(f"label: {slug(old)} -> {slug(new)}", lambda x=x: client.patch_attribute(x, value=slug(new))) for x in labels]
    if len({c["id"] for c in changes}) > 1:
        report["backup"] = back_up_first(client, rules, "rename")
    return {"changed": save(steps), **report}


# -- delete -------------------------------------------------------------------------------------------

def delete_arguments(p):
    p.add_argument("id")
    p.add_argument("--version", required=True, help="the version read printed")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to this exact note")
    p.add_argument("--with-children", action="store_true", help="the user also agreed to delete everything under it")
    p.add_argument("--break-links", action="store_true", help="the user also agreed to leave the links to it broken")


def delete(client, a, rules):
    """Delete one note after checking what depends on it. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    n, why = tree.get(a.id), rules.why(tree, a.id, "delete")
    if why:
        raise Stop(f"{n['title']!r} can't be deleted: {why}.")
    if version(n) != a.version:
        raise Stop("The note changed since you read it. Read it again before deleting.")
    going = tree.below(a.id)
    blocked = [f"{m['title']}: {why}" for i, m in going.items() if (why := rules.why(tree, i, "delete"))]
    if blocked:
        raise Stop(f"These notes under it are protected: {'; '.join(blocked)}.")
    links = sorted({f"{tree.path(i)} ({x['name']})" for i, m in tree.notes.items() if i not in going
                    for x in tree.own(m) if x["type"] == "relation" and x["value"] in going})
    under = sorted(tree.path(i) for i in going if i != a.id)
    plan = digest([sorted([i, version(m)] for i, m in going.items()), links, sorted(tree.places(a.id))])
    report = {"note": tree.path(a.id), "places": tree.places(a.id), "alsoDeletes": under, "linkedFrom": links}
    if not a.confirm:
        return {"nothingDeleted": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    if under and not a.with_children:
        raise Stop(f"{len(under)} note(s) under it would go too: {'; '.join(under[:5])}. Needs --with-children.")
    if links and not a.break_links:
        raise Stop(f"{len(links)} link(s) point to it: {'; '.join(links[:5])}. Needs --break-links.")
    if under or links:  # the links are attributes of other notes, and go with it
        report["backup"] = back_up_first(client, rules, "delete")
    client.delete_note(a.id)
    return {"deleted": report["note"], **report}
