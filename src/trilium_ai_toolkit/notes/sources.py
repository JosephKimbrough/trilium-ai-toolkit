"""The code that scripted pages share, such as the library and the style sheet. Each file is a plain text note, which Trilium never runs.

Changing one changes no page: page publish does that.
"""
from pathlib import Path

from ..etapi import EtapiError
from .pages import CONFIRM, RUNS, Desk, after, code_file, confirm_option, confirmed, exact, give
from .revisions import keep_current
from .rules import labels_of
from .tree import Stop, digest, reads, version, writable
from .upkeep import back_up_first

PLAIN = "text/plain"


def folder(tree, rules):
    if not rules or not rules.pages or not rules.pages.sources:
        raise Stop("The rules don't say which folder holds the shared code (rule pages.sources). source add makes it.")
    return tree.get(rules.pages.sources)["noteId"]


def get(tree, rules, ref):
    """A source by ID or title."""
    found = [i for i in tree.notes[folder(tree, rules)]["childNoteIds"] if i in tree.notes and tree.notes[i]["type"] == "code"]
    hits = [i for i in found if ref in (i, tree.notes[i]["title"])]
    if len(hits) != 1:
        raise Stop(f"There is no source {ref!r}. The source list command shows them.")
    return hits[0]


def about(desk, tree, i):
    used_as = [k for k, j in desk.set.shared() if j == i]
    return {"id": i, "title": tree.notes[i]["title"], "version": version(tree.notes[i]), "usedAs": used_as, "usedBy": list(dict.fromkeys(p.name for k in used_as for p in desk.using(k)))}


def list_arguments(p):
    pass


@reads
def list_sources(tree, a, rules):
    """List the shared code and the pages that contain it."""
    desk = Desk(tree.client, tree, rules)
    found = [i for i in tree.notes[folder(tree, rules)]["childNoteIds"] if i in tree.notes]
    runs = [f"{tree.notes[i]['title']} has a label that makes Trilium run or apply it" for i in found if labels_of(tree, tree.notes[i]) & set(RUNS)]
    return {"folder": tree.path(folder(tree, rules)), "sources": [about(desk, tree, i) for i in found], "problems": runs}


def read_arguments(p):
    p.add_argument("source", help="ID or title")
    p.add_argument("--out", metavar="FILE", help="save the exact text to a new file instead of printing it")


@reads
def read(tree, a, rules):
    """Read shared code and its version."""
    i = get(tree, rules, a.source)
    return {**about(Desk(tree.client, tree, rules), tree, i), **give(a.out, exact(tree.client, i))}


def update_arguments(p):
    p.add_argument("source", help="ID or title")
    p.add_argument("--version", required=True, help="the version source read printed")
    text = p.add_mutually_exclusive_group(required=True)
    text.add_argument("--file", help="the new code, as source read --out saved it")
    text.add_argument("--replace", nargs=2, metavar=("OLD", "NEW"), help="swap one exact piece of the code")
    confirm_option(p)


def update(client, a, rules):
    """Change shared code. No page changes until page publish. The code of now is kept as a revision. Shows the pages that use it unless --confirm is given."""
    tree = writable(client, rules)
    desk, i = Desk(client, tree, rules), get(tree, rules, a.source)
    if version(tree.notes[i]) != a.version:
        raise Stop("The source changed since you read it. Read it again.")
    old = desk.text(i)
    if a.replace:
        times = old.count(a.replace[0]) if a.replace[0] else 0
        if times != 1:
            raise Stop(f"The text to replace appears {times} times; it must appear exactly once.")
        new = old.replace(*a.replace)
        if not new.strip():
            raise Stop("The code can't be empty.")
    else:
        new = code_file(a.file, old)
    if new == old:
        return {"unchanged": "The source already has this text."}
    plan = digest([i, a.version, new])
    what = about(desk, tree, i)
    report = {"source": what["title"], "lines": f"{len(old.splitlines())} -> {len(new.splitlines())}", "pagesThatUseIt": what["usedBy"]}
    if not a.confirm:
        return {"nothingChanged": CONFIRM, "plan": plan, **report}
    confirmed(a, plan)
    keep_current(client, tree.notes[i], "changed")
    try:
        desk.put(i, new)
    except EtapiError as e:
        raise Stop(f"{what['title']!r} was not changed, as far as can be told: {e} Read it before trying again.")
    return {"changed": what["title"], **report, **after(client, rules, i), "next": "No page has changed yet. page check shows which are behind, page publish updates them."}


def add_arguments(p):
    p.add_argument("files", nargs="+", metavar="FILE", help="each becomes a note, titled with the name of the file")
    p.add_argument("--folder", metavar="TITLE", help="the first time: also make the folder for them, in the system area")
    confirm_option(p)


def add(client, a, rules):
    """Put files with shared code in notes, exactly as they are. Shows the notes unless --confirm is given."""
    tree = writable(client, rules)
    there = rules.pages.sources if rules.pages else ""
    if bool(there) == bool(a.folder):
        raise Stop(f"There is already a folder: {tree.path(there)!r} (rule pages.sources). Leave out --folder." if there else "There is no folder for shared code yet (rule pages.sources). Give its title with --folder.")
    if not rules.system:
        raise Stop("The rules name no system area to put it in (rule areas.system).")
    texts = {}
    for path in a.files:
        title = Path(path).name
        if title.lower() in map(str.lower, texts):
            raise Stop(f"Two files are named {title!r}.")
        texts[title] = code_file(path)
    parent = there or rules.system
    names = {tree.notes[i]["title"].lower() for i in tree.notes[parent]["childNoteIds"] if i in tree.notes}
    taken = [t for t in ([a.folder.strip()] if a.folder else texts) if not t or t.lower() in names]
    if taken:
        raise Stop(f"There is already a note titled {taken[0]!r} in {tree.path(parent)!r}." if taken[0] else "The title of the folder can't be empty.")
    plan = digest([parent, a.folder, sorted(texts.items())])
    where = f"{tree.path(parent)} > {a.folder.strip()}" if a.folder else tree.path(parent)
    report = {"in": where, "newFolder": bool(a.folder), "notes": {t: f"{len(x.encode('utf-8'))} bytes" for t, x in texts.items()}}
    if not a.confirm:
        return {"nothingCreated": CONFIRM, "plan": plan, **report}
    confirmed(a, plan)
    report["backup"], made, new = back_up_first(client, rules, "source"), [], {}
    try:
        if a.folder:
            parent = client.create_note(rules.system, a.folder.strip(), type="text", content="")["note"]["noteId"]
            made.append(parent)
        for title, text in texts.items():
            new[title] = client.create_note(parent, title, type="code", mime=PLAIN, content=text)["note"]["noteId"]
            made.append(new[title])
            if exact(client, new[title]) != text:
                raise Stop(f"Trilium didn't store {title!r} exactly.")
    except (EtapiError, Stop) as e:
        raise Stop(f"No source was added: {e} {undo(client, made[:1] if a.folder else made)}")
    return {"created": new, **({"folder": parent} if a.folder else {}), **report, "everyByteMatches": True,
            "next": "Ask the user to let you name them under [pages] in the rules file: " + (f'sources = "{parent}", and ' if a.folder else "") + "library, style, list or folder for each note."}


def undo(client, made):
    left = []
    for i in made:
        try:
            client.delete_note(i)
        except EtapiError:
            left.append(i)
    return f"These new notes may still be there: {', '.join(left)}." if left else "What was made is removed again."
