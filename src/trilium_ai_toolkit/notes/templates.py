"""List, read, create, change and delete templates."""
import re

from ..etapi import EtapiError
from .pages import Desk, point, relations
from .tree import CHILD_TEMPLATE, MARKDOWN, Stop, Tree, body_file, digest, is_markdown, reads, save, slug, version, writable
from .upkeep import back_up_first
from .writing import pair

RESERVED = ("template",)  # managed here, not with --label
FIELD = re.compile(r"(?:label|relation):(.*)")


def folder(tree, rules):
    if not rules or not rules.templates:
        raise Stop("The rules don't say which folder holds the templates (rule areas.templates).")
    return tree.get(rules.templates)["noteId"]


def has(tree, i, name):
    return any(a["type"] == "label" and a["name"] == name for a in tree.own(tree.notes[i]))


def templates(tree, rules):
    return [i for i in tree.notes[folder(tree, rules)]["childNoteIds"] if i in tree.notes and has(tree, i, "template")]


def get(tree, rules, ref):
    """A template by ID or title."""
    found = templates(tree, rules)
    hits = [ref] if ref in found else [i for i in found if tree.notes[i]["title"].lower() == ref.lower()]
    if len(hits) != 1:
        raise Stop(f"There is no template {ref!r}. The template list command shows them.")
    return hits[0]


def pointing(tree, template_id, name):
    """Notes whose own relation points at the template. name is a string or a compiled pattern."""
    same = name.fullmatch if hasattr(name, "fullmatch") else name.__eq__
    return [i for i, n in tree.notes.items() if any(a["type"] == "relation" and same(a["name"]) and a["value"] == template_id for a in tree.own(n))]


def inherits(tree, template_id):
    return next((a["value"] for a in tree.own(tree.notes[template_id]) if a["type"] == "relation" and a["name"] == "inherit"), None)


BELOW = "child:child:template"


def giving(tree, home, name="child:template"):
    """The child:template relation a folder has itself, or the deeper form that reaches the notes under its new notes."""
    return [x for x in tree.own(tree.get(home)) if x["type"] == "relation" and x["name"] == name]


def check_free(tree, home, name="child:template", but=None):
    """Whether the folder still has to be told to give out the template but. It gives out one per level."""
    given = giving(tree, home, name)
    if given and given[0]["value"] != but:
        raise Stop(f"{tree.path(home)!r} already gives out a template{' to the notes under its new notes' if name == BELOW else ''}. Remove that one first.")
    return not given


def describe(tree, i):
    n, base = tree.notes[i], inherits(tree, i)
    deeper = [(h, a["name"]) for h, m in tree.notes.items() for a in tree.own(m)
              if a["type"] == "relation" and a["value"] == i and a["name"] != "child:template" and CHILD_TEMPLATE.fullmatch(a["name"])]
    return {"id": i, "title": n["title"], "format": "markdown" if is_markdown(n) else n["type"],
            "labels": {a["name"]: a["value"] for a in tree.own(n) if a["type"] == "label" and a["name"] not in RESERVED},
            "inherits": tree.notes[base]["title"] if base in tree.notes else None,
            "givenTo": [tree.path(h) for h in pointing(tree, i, "child:template")],
            **({"givenDeeper": [f"{tree.path(h)} (~{name})" for h, name in deeper]} if deeper else {}),
            "usedBy": len(pointing(tree, i, "template")),
            "inheritedBy": [tree.notes[x]["title"] for x in pointing(tree, i, "inherit")]}


def check_field_name(name):
    if not re.fullmatch(r"[a-z][A-Za-z0-9]*", name):
        raise Stop(f"{name!r} is not a good field name: use camelCase, such as startDate.")


def check_label(rules, name, template=None):
    if name in RESERVED:
        raise Stop(f"#{name} can't be changed here.")
    m = FIELD.fullmatch(name)
    if not m:
        return
    check_field_name(m[1])
    if rules.base_template and template != rules.base_template and template not in rules.own_fields:
        raise Stop(f"Fields are defined on the base template or on a folder, not on this template: {m[1]} (rule fields.defined_on).")


def list_arguments(p):
    pass


@reads
def list_templates(tree, a, rules):
    """List the templates, where each is given out and how many notes use it."""
    return {"templates": [describe(tree, i) for i in templates(tree, rules)]}


def read_arguments(p):
    p.add_argument("template", help="ID or title")


@reads
def read(tree, a, rules):
    """Read one template: its labels, stored text and version."""
    i = get(tree, rules, a.template)
    return {**describe(tree, i), "version": version(tree.notes[i]), "text": tree.content(i)}


def create_arguments(p):
    p.add_argument("--title", required=True, help="also the name of the note type, if a folder gives it out")
    p.add_argument("--format", choices=["text", "markdown"], default="text")
    p.add_argument("--body", metavar="FILE", help="Markdown file with the starting text")
    p.add_argument("--label", action="append", default=[], type=pair, metavar="NAME=VALUE", help="repeatable, e.g. iconClass='bx bx-file'")
    p.add_argument("--inherit", metavar="TEMPLATE", help="take the labels of this template too; default: the base template")
    p.add_argument("--home", action="append", default=[], metavar="ID", help="a folder that gives this template to new notes under it")
    p.add_argument("--home-below", action="append", default=[], metavar="ID", help="a folder whose new notes give this template to the notes under them")
    p.add_argument("--dry-run", action="store_true")


def create(client, a, rules):
    """Create a template."""
    tree = writable(client, rules)
    title, parent = a.title.strip(), folder(tree, rules)
    if not title or any(slug(tree.notes[i]["title"]) == slug(title) for i in tree.notes[parent]["childNoteIds"] if i in tree.notes):
        raise Stop(f"Give a title no other template has: {title!r}.")
    for k, _ in a.label:
        check_label(rules, k)
    base = get(tree, rules, a.inherit) if a.inherit else rules.base_template or None
    homes = [(home, "child:template") for home in dict.fromkeys(a.home)] + [(home, BELOW) for home in dict.fromkeys(a.home_below)]
    for home, name in homes:
        check_free(tree, home, name)
    markdown = a.format == "markdown"
    text = body_file(a.body) if a.body else ""
    content = text if markdown or not text else tree.html(text)
    if a.dry_run:
        return {"wouldCreate": title, "in": tree.path(parent), "inherits": tree.notes[base]["title"] if base else None, "content": content}
    saved = {"backup": back_up_first(client, rules, "template")} if len(homes) > 1 else {}
    note_id = client.create_note(parent, title, content=content, **({"type": "code", "mime": MARKDOWN} if markdown else {}))["note"]["noteId"]
    try:
        client.create_attribute(note_id, "label", "template", "")
        for k, v in a.label:
            client.create_attribute(note_id, "label", k, v)
        if base:
            client.create_attribute(note_id, "relation", "inherit", base)
        for home, name in homes:
            client.create_attribute(home, "relation", name, note_id)
    except EtapiError as e:
        try:
            client.delete_note(note_id)
        except EtapiError:
            raise Stop(f"Failed: {e} The half-made template {note_id} is still there.")
        raise Stop(f"Failed: {e} The new template was removed.")
    return {"created": describe(Tree(client, rules.top), note_id), **saved}


def update_arguments(p):
    p.add_argument("template", help="ID or title")
    p.add_argument("--version", required=True, help="the version template read printed")
    p.add_argument("--title")
    p.add_argument("--body", metavar="FILE", help="replace the starting text with this Markdown file")
    shows = p.add_mutually_exclusive_group()
    shows.add_argument("--page", metavar="PAGE", help="have new notes be render notes that show this JSX page")
    shows.add_argument("--no-page", action="store_true", help="have new notes be text notes again")
    p.add_argument("--label", action="append", default=[], type=pair, metavar="NAME=VALUE", help="set a label")
    p.add_argument("--remove-label", action="append", default=[], metavar="NAME")
    base = p.add_mutually_exclusive_group()
    base.add_argument("--inherit", metavar="TEMPLATE", help="take the labels of this template too")
    base.add_argument("--no-inherit", action="store_true")
    p.add_argument("--home", action="append", default=[], metavar="ID", help="give this template to new notes under a folder")
    p.add_argument("--remove-home", action="append", default=[], metavar="ID")
    p.add_argument("--home-below", action="append", default=[], metavar="ID", help="have new notes under a folder give this template to the notes under them")
    p.add_argument("--remove-home-below", action="append", default=[], metavar="ID")
    p.add_argument("--dry-run", action="store_true")


def update(client, a, rules):
    """Change one template's title, starting text, labels, base or folders. Notes that exist keep the template they have."""
    tree = writable(client, rules)
    i = get(tree, rules, a.template)
    n, own, steps = tree.notes[i], tree.own(tree.notes[i]), []
    what = describe(tree, i)
    in_use = any(what.get(k) for k in ("usedBy", "givenTo", "givenDeeper", "inheritedBy"))
    if version(n) != a.version:
        raise Stop("The template changed since you read it. Read it again.")
    if a.title is not None and a.title.strip() != n["title"]:
        title = a.title.strip()
        if pointing(tree, i, CHILD_TEMPLATE):
            raise Stop("A folder gives out this template, so its title is the name of a note type. It can't be renamed.")
        if not title or any(slug(tree.notes[j]["title"]) == slug(title) for j in templates(tree, rules) if j != i):
            raise Stop(f"Give a title no other template has: {title!r}.")
        steps.append((f"title: {n['title']} -> {title}", lambda: client.patch_note(i, title=title)))
    if a.body and (a.page or n["type"] == "render"):
        raise Stop("A render template shows a page and has no starting text.")
    if a.page:
        page = Desk(client, tree, rules).find(a.page)
        if page.kind != "jsx":
            raise Stop(f"{page.title!r} is not a JSX page.")
        if is_markdown(n) or n["type"] not in ("text", "render") or tree.content(i).strip():
            raise Stop("Only a text template without starting text can show a page.")
        if [x["value"] for x in relations(tree, i)] != [page.script]:  # first, so that it never shows nothing
            steps.append((f"shows the page {page.title}", lambda: point(client, tree, i, page.script)))
        if n["type"] != "render":
            steps.append(("type: text -> render", lambda: client.patch_note(i, type="render", mime="")))
    if a.no_page and n["type"] == "render":
        steps.append(("type: render -> text", lambda: client.patch_note(i, type="text", mime="text/html")))
        steps += [("shows no page", lambda x=x: client.delete_attribute(x["attributeId"])) for x in relations(tree, i)]
    if a.body:
        text = body_file(a.body)
        content = text if is_markdown(n) else tree.html(text)
        if content != tree.content(i):
            steps.append(("starting text replaced", lambda: client.put_note_content(i, content)))
    held = {x["name"]: x for x in own if x["type"] == "label"}
    for k, v in a.label:
        check_label(rules, k, i)
        if k not in held:
            steps.append((f"#{k}: + {v}", lambda k=k, v=v: client.create_attribute(i, "label", k, v)))
        elif held[k]["value"] != v:
            steps.append((f"#{k}: {held[k]['value']} -> {v}", lambda x=held[k], v=v: client.patch_attribute(x["attributeId"], value=v)))
    for k in a.remove_label:
        if k in RESERVED or k not in held:
            raise Stop(f"There is no label {k!r} to remove.")
        steps.append((f"#{k}: removed", lambda x=held[k]: client.delete_attribute(x["attributeId"])))
    old = [x for x in own if x["type"] == "relation" and x["name"] == "inherit"]
    base = get(tree, rules, a.inherit) if a.inherit else None
    if a.no_inherit and old and rules.base_template:
        raise Stop("Every template has to inherit the base template, directly or through another (rule fields.base_template).")
    if base and base != inherits(tree, i):
        seen = base
        while seen in tree.notes:
            if seen == i:
                raise Stop("A template can't inherit itself, directly or through another.")
            seen = inherits(tree, seen)
        steps.append((f"inherits: {tree.notes[base]['title']}", lambda: client.create_attribute(i, "relation", "inherit", base)))
    if old and (a.no_inherit or (base and base != old[0]["value"])):
        steps.append(("stops inheriting the old base", lambda: client.delete_attribute(old[0]["attributeId"])))
    for name, add, remove, where in (("child:template", a.home, a.remove_home, "new notes under"), (BELOW, a.home_below, a.remove_home_below, "the notes below new notes under")):
        for home in dict.fromkeys(add):
            if check_free(tree, home, name, i):
                steps.append((f"given to {where} {tree.path(home)}", lambda h=home, name=name: client.create_attribute(h, "relation", name, i)))
        for home in dict.fromkeys(remove):
            given = [x for x in giving(tree, home, name) if x["value"] == i]
            if not given:
                raise Stop(f"{tree.path(home)!r} doesn't give out this template to {where} it.")
            steps.append((f"no longer given to {where} {tree.path(home)}", lambda x=given[0]: client.delete_attribute(x["attributeId"])))
    if not steps:
        return {"unchanged": "The template already looks like that."}
    used = len(pointing(tree, i, "template"))
    if a.dry_run:
        return {"wouldChange": [s for s, _ in steps], "usedBy": used}
    folders = len({*a.home, *a.remove_home, *a.home_below, *a.remove_home_below})
    saved = {"backup": back_up_first(client, rules, "template")} if in_use or folders > 1 or (folders and len(steps) > folders) else {}
    return {"changed": save(steps), **saved, "usedBy": used, "template": describe(Tree(client, rules.top), i)}


def delete_arguments(p):
    p.add_argument("template", help="ID or title")
    p.add_argument("--version", required=True, help="the version template read printed")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to this exact template")


def delete(client, a, rules):
    """Delete a template that nothing uses. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    i = get(tree, rules, a.template)
    if version(tree.notes[i]) != a.version:
        raise Stop("The template changed since you read it. Read it again.")
    what = describe(tree, i)
    reasons = [f"{what['usedBy']} note(s) use it"] * bool(what["usedBy"]) \
        + [f"given out by {', '.join([*what['givenTo'], *what.get('givenDeeper', [])])}"] * bool(what["givenTo"] or what.get("givenDeeper")) \
        + [f"inherited by {', '.join(what['inheritedBy'])}"] * bool(what["inheritedBy"]) \
        + ["it is the base template (rule fields.base_template)"] * (i == rules.base_template) \
        + ["it has notes under it"] * bool(tree.notes[i]["childNoteIds"])
    if reasons:
        raise Stop(f"{what['title']!r} can't be deleted: {'; '.join(reasons)}.")
    plan = digest([i, a.version])
    if not a.confirm:
        return {"nothingDeleted": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, "wouldDelete": what["title"]}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    client.delete_note(i)
    return {"deleted": what["title"]}
