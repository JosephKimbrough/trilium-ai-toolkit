"""Reads trilium-rules.toml. Anything missing, misspelled or of the wrong kind makes the whole file invalid."""
import re
import tomllib
from pathlib import Path

from .rules import OPERATIONS, DailyLog, Guard, Rules, TypeRules
from .tree import Stop

# Always the toolkit's own folder: a setting for another place would be a way around the rules.
PATH = Path(__file__).resolve().parents[3] / "trilium-rules.toml"

# Kinds: text; id (a note ID, or "" for none); flag; list (of texts); table. "!" = has to be there, so that a
# section that got lost can't quietly take its protection with it.
FILE = {"guidance": "list", "areas": "table!", "titles": "table!", "fields": "table!", "protect": "table!", "types": "table"}
AREAS = {"top": "text!", "system": "id!", "templates": "id!", "rules_copy": "id"}
TITLES = {"unique": "flag!", "exempt": "list", "taxonomy_labels": "list"}
FIELDS = {"base_template": "id!", "defined_on": "list"}
SELECTORS = ("notes", "subtrees", "types", "labels")
PROTECT = {"reason": "text!", "blocks": "list!", **dict.fromkeys((*SELECTORS, "unless_types", "unless_labels"), "list")}
TYPE = {"required": "list", "nests": "flag", "meaning": "text", "daily_log": "table"}
DAILY_LOG = {"date_field": "text!", "heading": "text!", "rows": "table!"}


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
        if "daily_log" in got:
            log = self.take(got["daily_log"], f"{where}.daily_log", DAILY_LOG)
            rows = log.get("rows")
            if rows is not None:
                labels = list(rows.values())
                if not rows or not all(is_text(v) and not re.search(r"[|\r\n]", v) for v in labels) or len(set(labels)) != len(labels):
                    self.problems.append(f'{where}.daily_log.rows: should give each field a different row name, as in weight = "Weight"')
            got["daily_log"] = log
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
    guards = [r.guard(k, v) for k, v in r.tables(top.get("protect", {}), "protect").items()]
    types = {k: r.type(k, v) for k, v in r.tables(top.get("types", {}), "types").items()}
    if r.problems:
        raise Stop("; ".join(r.problems))
    for t in types.values():
        if "daily_log" in t:
            t["daily_log"] = DailyLog(**t["daily_log"])
    return Rules(
        **areas, unique_titles=titles["unique"], exempt_titles=titles.get("exempt", ()), taxonomy_labels=titles.get("taxonomy_labels", ()),
        base_template=fields["base_template"], own_fields=fields.get("defined_on", ()), guards=tuple(Guard(**g) for g in guards),
        types={k: TypeRules(**t) for k, t in types.items()}, guidance=top.get("guidance", ()), text=text)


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
