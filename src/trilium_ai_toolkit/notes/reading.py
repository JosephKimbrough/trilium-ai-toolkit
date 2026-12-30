"""Find and read notes. Never changes anything."""
import re
from collections import Counter
from html.parser import HTMLParser

from .tree import Stop, reads, summary, version

CONDITION = re.compile(r"([A-Za-z]\w*)\s*(>=|<=|!=|=|>|<)\s*(.+)")


def compare(have, op, want):
    """Numbers compare as numbers, everything else as text (which is right for YYYY-MM-DD)."""
    try:
        have, want = float(have), float(want)
    except ValueError:
        have, want = have.lower(), want.lower()
    return {"=": have == want, "!=": have != want, ">": have > want, "<": have < want, ">=": have >= want, "<=": have <= want}[op]


def matches(tree, note_id, conditions):
    fields = tree.fields(note_id)
    for name, op, want in conditions:
        have = fields.get(name)
        values = have if isinstance(have, list) else [] if have is None else [have]
        test = any if op != "!=" else all
        if not values and op != "!=" or not test(compare(v, op, want) for v in values):
            return False
    return True


def types_arguments(p):
    pass


def describe_field(d):
    """What goes in a field: its choices, or the kind of value."""
    if d["options"] and not d["multi"]:
        return d["options"]
    what = f"any of {', '.join(d['options'])}" if d["options"] else "note" if d["kind"] == "relation" else d["type"]
    return what + (f", {d['precision']} decimals" if d["precision"] else "") + (", several values" if d["multi"] else "")


@reads
def types(tree, a, rules):
    """List note types: what they mean, where they live and their fields. Also the notes with fields of their own."""
    out = {}
    for name, t in sorted(tree.types.items()):
        defs, rule = {**tree.definitions(t["template"]), **(tree.definitions(t["homes"][0]) if t["homes"] else {})}, rules and rules.type(t["template"])
        out[name] = {**({"meaning": rule.meaning} if rule and rule.meaning else {}),
                     "homes": [{"id": h, "path": tree.path(h)} for h in t["homes"] if not made_below(tree, t, h)], "fields": {f: describe_field(d) for f, d in defs.items()}}
        inside = Counter(tree.type_of(h) for h in t["homes"] if made_below(tree, t, h))
        if inside:
            out[name]["homesOfType"] = dict(inside)
        if t["later"]:
            out[name]["givenDeeper"] = [{"id": i, "path": tree.path(i), "levelsDown": depth} for i, depth in t["later"]]
        if rule and rule.required:
            out[name]["required"] = list(rule.required)
        if rule and rule.record:
            out[name]["record"] = {"title": rule.record.title, **({"needsOneOf": list(rule.record.needs_one_of)} if rule.record.needs_one_of else {}),
                                   **({"goesUnder": next((k for k, x in tree.types.items() if x["template"] == rule.record.day_type), rule.record.day_type)} if rule.record.day_type else {})}
        if rule and rule.web:
            out[name]["fetches"] = rule.web.kind
    own = [i for i in (rules.own_fields if rules else ()) if i in tree.notes and i not in {t["template"] for t in tree.types.values()}]
    return {"types": out, **({"notesWithOwnFields": [{"id": i, "path": tree.path(i), "fields": {f: describe_field(d) for f, d in tree.definitions(i).items()}} for i in own]} if own else {})}


def made_below(tree, kind, home):
    """Whether a home of this type is an ordinary note of another type, as a day is that holds entries. There can be any number of those."""
    return bool(tree.type_of(home) and any(i in tree.all_above(home) for i, _ in kind["later"]))


def tree_arguments(p):
    p.add_argument("--under", metavar="ID", help="only this note and what is below it")
    p.add_argument("--system", action="store_true", help="include the system area, such as templates")


@reads
def show_tree(tree, a, rules):
    """Print the note tree as it is now. Notes made from a template are counted, unless they hold notes of another kind."""
    top, lines = tree.get(a.under)["noteId"] if a.under else tree.top, []
    names = {t["template"]: name for name, t in tree.types.items()}
    labels = rules.taxonomy_labels if rules else ()

    def children(i):
        return [c for c in tree.notes[i]["childNoteIds"] if c in tree.notes and (a.system or not (rules and rules.in_system(tree, c)))]

    def made_from(i):
        return next((x["value"] for x in tree.own(tree.notes[i]) if x["type"] == "relation" and x["name"] == "template"), None)

    def counted(i):
        """A note of a type that says nothing about the structure: no label, and nothing but such notes under it."""
        own = {x["name"] for x in tree.own(tree.notes[i]) if x["type"] == "label"}
        gives = all(made_below(tree, tree.types[names[t]], i) for t in tree.types_given(i))  # nothing that the notes above don't say already
        return made_from(i) in names and not own & set(labels) and gives and all(counted(c) for c in children(i))

    def total(i):
        return sum((total(c) for c in children(i)), Counter([names[made_from(i)]]))

    def add(i, depth):
        n = tree.notes[i]
        about = [x["name"] for x in tree.own(n) if x["type"] == "label" and x["name"] in labels] + ([n["type"]] if n["type"] != "text" else [])
        about += [f"new notes are of type {names[t]}" for t in tree.gives(i)[:1]] + ([f"in {len(tree.places(i))} places"] if len(tree.places(i)) > 1 else [])
        lines.append(f"{'  ' * depth}{n['title']} [{i}]" + (f" ({', '.join(about)})" if about else ""))
        few = Counter()
        for c in children(i):
            if counted(c):
                few += total(c)
            else:
                add(c, depth + 1)
        lines.extend(f"{'  ' * (depth + 1)}+ {count} of type {kind}" for kind, count in few.items())

    add(top, 0)
    return {"tree": lines}


def find_arguments(p):
    p.add_argument("--type", help="note type; the types command lists them")
    p.add_argument("--title", help="part of the title")
    p.add_argument("--text", help="words in the title or text")
    p.add_argument("--where", action="append", default=[], metavar="'FIELD OP VALUE'", help="e.g. 'rating>3' or 'status=draft'; repeatable")
    p.add_argument("--under", metavar="ID", help="only notes below this note")
    p.add_argument("--sort", metavar="FIELD", help="sort by a field or 'title'; add - in front for descending, as --sort=-rating")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--system", action="store_true", help="include the system area, such as templates")


@reads
def find(tree, a, rules):
    """Find notes by type, title, field or text."""
    if a.type:
        tree.kind(a.type)
    conditions = []
    for c in a.where:
        m = CONDITION.fullmatch(c.strip())
        if not m:
            raise Stop(f"Can't read the condition {c!r}. Use FIELD OP VALUE, such as rating>3.")
        conditions.append(m.groups())
    known = {f for i in tree.notes for f in tree.definitions(i)}
    sort = (a.sort or "").lstrip("-")
    for name in [c[0] for c in conditions] + ([sort] if sort not in ("", "title") else []):
        if name not in known:
            raise Stop(f"No note has a field {name!r}. Fields: {', '.join(sorted(known))}.")
    ids = set(tree.below(tree.get(a.under)["noteId"])) - {a.under} if a.under else set(tree.notes) - {tree.top}
    if a.text:
        words = re.sub(r"""["'`\\#~=*<>()]""", " ", a.text).strip()  # keep search operators out of the query
        if not words:
            raise Stop("No words to search for.")
        ids &= {n["noteId"] for n in tree.client.search_notes(f'"{words}"')["results"]}
    hits = [i for i in ids if (a.system or not (rules and rules.in_system(tree, i)))
            and (not a.type or tree.type_of(i) == a.type)
            and (not a.title or a.title.lower() in tree.notes[i]["title"].lower()) and matches(tree, i, conditions)]

    def key(i):
        v = tree.notes[i]["title"] if sort in ("", "title") else tree.fields(i).get(sort, "")
        v = v[0] if isinstance(v, list) else v
        return (0, float(v), "") if re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", v) else (1, 0, v.lower())

    if sort not in ("", "title"):  # notes without the field go last either way
        have = [i for i in hits if sort in tree.fields(i)]
        hits = sorted(have, key=key, reverse=a.sort.startswith("-")) + [i for i in hits if i not in have]
    else:
        hits.sort(key=key, reverse=(a.sort or "").startswith("-"))
    return {"count": len(hits), "shown": min(len(hits), a.limit), "notes": [summary(tree, i) for i in hits[:a.limit]]}


class Plain(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out = []

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.out.append("\n- ")
        elif tag == "input":
            self.out.append("[x] " if "checked" in dict(attrs) else "[ ] ")
        elif tag in ("p", "h2", "h3", "h4", "tr", "pre", "br"):
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_data(self, data):
        self.out.append(data)


def plain(html):
    p = Plain()
    p.feed(html)
    return "".join(p.out).strip()


def read_arguments(p):
    p.add_argument("id", help="note ID, from find")
    p.add_argument("--html", action="store_true", help="the stored HTML instead of plain text (needed before update --replace)")


@reads
def read(tree, a, rules):
    """Read one note: fields, text, children, links and version."""
    n = tree.get(a.id)
    text = tree.content(a.id) if n["type"] in ("text", "code") else ""
    linked = [{"id": i, "title": m["title"], "as": x["name"]} for i, m in tree.notes.items() for x in tree.own(m)
              if x["type"] == "relation" and x["value"] == a.id and i != a.id and not x["name"].endswith("template")]
    why = {f"cant{op.title()}": rules.why(tree, a.id, op) if rules else "no rules are loaded" for op in ("update", "rename", "delete")}
    return {**summary(tree, a.id), "version": version(n), **why, "places": tree.places(a.id),
            "created": n["dateCreated"][:19], "modified": n["dateModified"][:19],
            "children": [{"id": c, "title": tree.notes[c]["title"]} for c in n["childNoteIds"] if c in tree.notes],
            "linkedFrom": linked, "text": text if a.html or n["type"] == "code" else plain(text)}
