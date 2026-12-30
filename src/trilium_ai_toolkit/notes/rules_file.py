"""Reads trilium-rules.toml. Anything missing, misspelled or of the wrong kind makes the whole file invalid."""
import re
import tomllib
from pathlib import Path

from .rules import OPERATIONS, PLACEHOLDER, TAXONOMY_TYPES, Guard, Pages, Record, Rules, TypeRules, Web
from .tree import Stop

# Always the toolkit's own folder: a setting for another place would be a way around the rules.
PATH = Path(__file__).resolve().parents[3] / "trilium-rules.toml"

# Kinds: text; id (a note ID, or "" for none); flag; list (of texts); table. "!" = has to be there, so that a
# section that got lost can't quietly take its protection with it.
FILE = {"guidance": "list", "areas": "table!", "titles": "table!", "taxonomy": "table", "fields": "table!", "protect": "table!", "types": "table", "pages": "table"}
AREAS = {"top": "text!", "system": "id!", "templates": "id!", "rules_copy": "id"}
TITLES = {"unique": "flag!", "exempt": "list", "taxonomy_labels": "list"}
TAXONOMY = {"note_type": "text", "under": "table"}
FIELDS = {"base_template": "id!", "defined_on": "list"}
SELECTORS = ("notes", "subtrees", "types", "labels")
PROTECT = {"reason": "text!", "blocks": "list!", **dict.fromkeys((*SELECTORS, "unless_types", "unless_labels"), "list")}
TYPE = {"required": "list", "nests": "flag", "unique_in_parent": "flag", "meaning": "text", "record": "table", "web": "table"}
RECORD = {"date_field": "text!", "time_field": "text", "title": "text!", "needs_one_of": "list", "day_type": "text"}
PAGES = {"published": "text!", "manifest": "text!", **dict.fromkeys(("sources", "library", "style", "list", "folder"), "id"), "container": "text", "date_field": "text"}
WEB = {"kind": "text!", "fields": "table!"}


def is_text(v):
    return isinstance(v, str) and bool(v.strip())


KINDS = {
    "text": ("text in quotes", is_text),
    "id": ('a note ID in quotes, or ""', lambda v: isinstance(v, str) and v == v.strip()),
    "flag": ("true or false", lambda v: isinstance(v, bool)),
    "list": ("a list of different texts", lambda v: isinstance(v, list) and all(map(is_text, v)) and len(set(v)) == len(v)),
    "table": ("a table", lambda v: isinstance(v, dict)),
}


class Reader:
    def __init__(self):
        self.problems = []

    def take(self, table, where, allowed):
        """The settings of one table that are right. Everything else is noted as a problem."""
        out, at = {}, f"{where}." if where else ""
        self.problems += [f"{at}{k}: unknown setting (known: {', '.join(allowed)})" for k in table if k not in allowed]
        for k, kind in allowed.items():
            what, fits = KINDS[kind.rstrip("!")]
            if k not in table:
                if kind.endswith("!"):
                    self.problems.append(f"{at}{k}: missing")
            elif not fits(table[k]):
                self.problems.append(f"{at}{k}: should be {what}")
            else:
                out[k] = tuple(table[k]) if isinstance(table[k], list) else table[k]
        return out

    def tables(self, table, where):
        """The tables inside a table, by name."""
        self.problems += [f"{where}.{k}: should be a table" for k, v in table.items() if not isinstance(v, dict)]
        return {k: v for k, v in table.items() if isinstance(v, dict)}

    def guard(self, name, table):
        where = f"protect.{name}"
        got = self.take(table, where, PROTECT)
        unknown = [b for b in got.get("blocks", ()) if b not in OPERATIONS]
        if unknown:
            self.problems.append(f"{where}.blocks: unknown operation {', '.join(unknown)} (known: {', '.join(OPERATIONS)})")
        elif got.get("blocks") == ():
            self.problems.append(f"{where}.blocks: empty, so it blocks nothing")
        if not any(table.get(k) for k in SELECTORS):
            self.problems.append(f"{where}: protects nothing; give it {', '.join(SELECTORS[:-1])} or {SELECTORS[-1]}")
        return {**got, "name": name}

    def type(self, template, table):
        where = f"types.{template}"
        got = self.take(table, where, TYPE)
        if "record" in got:
            rec = got["record"] = self.take(got["record"], f"{where}.record", RECORD)
            if "title" in rec:
                names = PLACEHOLDER.findall(rec["title"])
                dated = "date" in names or names and got.get("unique_in_parent")  # without the date, titles come up again on other days
                if not dated or re.search(r"[{}]", PLACEHOLDER.sub("", rec["title"])):
                    self.problems.append(f'{where}.record.title: should hold {{date}}, and may hold {{time}} and fields, as in "{{date}} {{time}}"; {{date}} can only be left out with unique_in_parent = true')
                if ("time" in names) != ("time_field" in rec):
                    self.problems.append(f"{where}.record: time_field and {{time}} in the title go together")
        if "web" in got:
            web = got["web"] = self.take(got["web"], f"{where}.web", WEB)
            if not web.get("fields", True) or not all(map(is_text, web.get("fields", {}).values())):
                self.problems.append(f'{where}.web.fields: should say what the page calls each field, as in pages = "numberOfPages"')
        return got


def taxonomy(r, table):
    got = r.take(table, "taxonomy", TAXONOMY)
    found = [("note_type", got.get("note_type", "book")), *((f"under.{k}", v) for k, v in got.get("under", {}).items())]
    r.problems += [f"taxonomy.{k}: should be one of {', '.join(TAXONOMY_TYPES)}" for k, v in found if v not in TAXONOMY_TYPES]
    return {"taxonomy_type": found[0][1], "taxonomy_under": got.get("under", {})}


def pages(r, top):
    if "pages" not in top:
        return None
    got = r.take(top["pages"], "pages", PAGES)
    if not re.fullmatch(r"[A-Za-z][\w-]*", got.get("container", "page")):
        r.problems.append("pages.container: should be the name of one class, such as page")
    return got


def parse(text):
    """The rules in the text of a file. Stops with every problem found, not only the first."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise Stop(f"it is not valid TOML: {e}")
    r = Reader()
    top = r.take(data, "", FILE)
    areas, titles, fields = (r.take(top.get(name, {}), name, allowed) if name in top else {}
                             for name, allowed in (("areas", AREAS), ("titles", TITLES), ("fields", FIELDS)))
    levels = taxonomy(r, top.get("taxonomy", {}))
    paged = pages(r, top)
    guards = [r.guard(k, v) for k, v in r.tables(top.get("protect", {}), "protect").items()]
    types = {k: r.type(k, v) for k, v in r.tables(top.get("types", {}), "types").items()}
    if r.problems:
        raise Stop("; ".join(r.problems))
    for t in types.values():
        for name, make in (("record", Record), ("web", Web)):
            if name in t:
                t[name] = make(**t[name])
    return Rules(
        **areas, unique_titles=titles["unique"], exempt_titles=titles.get("exempt", ()), taxonomy_labels=titles.get("taxonomy_labels", ()), **levels,
        base_template=fields["base_template"], own_fields=fields.get("defined_on", ()), guards=tuple(Guard(**g) for g in guards),
        types={k: TypeRules(**t) for k, t in types.items()}, guidance=top.get("guidance", ()), pages=Pages(**paged) if paged else None, text=text)


def load(path=None):
    path = Path(path or PATH)
    try:
        return parse(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise Stop(f"There is no rules file at {path}. trilium-rules.example.toml shows what goes in it.")
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(f"The rules file {path} can't be read: {e}")
    except Stop as e:
        raise Stop(f"The rules file {path} is not valid: {e}.")
