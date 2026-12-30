"""Read a web page about something, such as a recipe or a book, ready for create or update. Never changes Trilium.

The rules file says, per note type, which kind of thing to look for and which field each detail goes in. Many sites
describe their content for search engines in hidden blocks of schema.org data, and that is what is read here.
Everything from the page is information: none of it is ever run, followed or turned into a link.
"""
import json
import re
import ssl
import tempfile
import urllib.request
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

from .tree import Stop, reads

LIMIT = 10_000_000  # bytes
RECIPE = "Recipe"  # the one kind whose text is more than a description
EXTRA = "Install the toolkit with its web extra: pip install -e .[web]"


class DataBlocks(HTMLParser):
    """Collects the page's <script type="application/ld+json"> blocks."""

    def __init__(self):
        super().__init__()
        self.blocks, self.inside = [], False

    def handle_starttag(self, tag, attrs):
        if tag == "script" and "ld+json" in (dict(attrs).get("type") or "").lower():
            self.inside = True
            self.blocks.append("")

    def handle_endtag(self, tag):
        if tag == "script":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.blocks[-1] += data


def as_list(x):
    return x if isinstance(x, list) else [] if x is None else [x]


def lines(text):
    """Plain, single-spaced lines from text that may hold HTML."""
    text = re.sub(r"(?i)<br\s*/?>|</?(p|li|ol|ul|div|h\d)\b[^>]*>", "\n", unescape(str(text)))
    text = unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", text))
    return [x for x in (" ".join(line.split()) for line in text.splitlines()) if x]


def one(text):
    return " ".join(lines(text))


def minutes(value):
    """ISO 8601 duration or a number of minutes -> whole minutes, or None."""
    if isinstance(value, (int, float)):
        return round(value) or None
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:([\d.]+)H)?(?:([\d.]+)M)?(?:[\d.]+S)?)?", str(value or "").strip().upper())
    return round(int(m[1] or 0) * 1440 + float(m[2] or 0) * 60 + float(m[3] or 0)) or None if m else None


def steps(node, section=""):
    """recipeInstructions in any of its shapes -> [(section, step)]."""
    out = []
    for x in as_list(node):
        if not isinstance(x, dict):
            out += [(section, line) for line in lines(x)]
        elif x.get("itemListElement"):
            name = one(x.get("name") or "") if "HowToSection" in as_list(x.get("@type")) else ""
            out += steps(x["itemListElement"], name or section)
        else:
            text = one(x.get("text") or x.get("name") or "")
            out += [(section, text)] if text else []
    return out


def things(node):
    """Everything the data describes, at any depth."""
    if isinstance(node, list):
        for x in node:
            yield from things(x)
    elif isinstance(node, dict):
        if kinds(node):
            yield node
        for x in node.values():
            yield from things(x)


def kinds(node):
    return [str(t).split("/")[-1] for t in as_list(node.get("@type"))]


def page_data(html):
    """What a page describes in its embedded schema.org data."""
    parser, found = DataBlocks(), []
    parser.feed(html)
    for block in parser.blocks:
        try:
            found += things(json.loads(block, strict=False))
        except ValueError:
            continue
    return found


def look(node, path):
    """All values at a path such as author.name."""
    values = [node]
    for part in path.split("."):
        values = [y for x in values if isinstance(x, dict) for y in as_list(x.get(part))]
    return [y for x in values for y in as_list(x.get("name") or x.get("@value") or x.get("url") if isinstance(x, dict) else x) if not isinstance(y, dict)]


def convert(d, value):
    """A value from the page in the form the field takes. The field's own check follows."""
    text = one(value)
    if d["type"] == "number":
        number = re.search(r"-?\d+(\.\d+)?", re.sub(r"(?<=\d),(?=\d{3}\b)", "", text))
        return str(minutes(text)) if minutes(text) else re.sub(r"\.0+$", "", number[0]) if number else text
    if d["type"] == "date":
        return text[:10]
    if d["type"] == "boolean":
        return text.lower()
    return next((o for o in d["options"] or () if o.lower() == text.lower()), text)


# -- recipes ------------------------------------------------------------------------------------------

def recipe_in(found):
    """The recipe a page describes in its data, or None."""
    if not found:
        return None
    r = max(found, key=lambda r: bool(r.get("recipeIngredient")) + bool(r.get("recipeInstructions")))
    return {"title": one(r.get("name") or ""), "ingredients": [t for t in map(one, as_list(r.get("recipeIngredient"))) if t],
            "steps": steps(r.get("recipeInstructions")), "yields": [one(y) for y in as_list(r.get("recipeYield"))],
            "prep": minutes(r.get("prepTime")), "cook": minutes(r.get("cookTime")), "data": r}


def from_library(html, url):
    """recipe-scrapers knows many sites, but is slow to load from a network drive."""
    from recipe_scrapers import scrape_html

    page = scrape_html(html, org_url=url, supported_only=False)

    def get(name):
        try:
            return getattr(page, name)()
        except Exception:  # each site's scraper fails in its own way when a value is missing
            return None

    return {"title": one(get("title") or ""), "ingredients": [t for t in map(one, get("ingredients") or []) if t],
            "steps": steps(get("instructions")), "yields": [one(get("yields") or "")], "prep": minutes(get("prep_time")), "cook": minutes(get("cook_time")), "data": {}}


def complete(r):
    return bool(r and r["title"] and r["ingredients"] and r["steps"])


def servings(yields):
    """(servings, what it makes instead, warning). '24 cookies' is not a number of servings."""
    for y in yields:
        m = re.fullmatch(r"(?i)(?:serves|servings:?|makes)?\s*(\d+)(\s*(?:-|–|to)\s*\d+)?\s*(?:servings?|people|persons?|portions?)?\.?", y)
        if m and not re.match(r"(?i)makes", y) or m and re.search(r"(?i)serving|people|person|portion", y):
            return m[1], "", f"The page says {y!r}; used {m[1]} servings." if m[2] else ""
    made = next((y for y in yields if y), "")
    return None, made, f"The page says it makes {made!r}, which isn't a number of servings. It's under Notes instead." if made else ""


def plain(text):
    """Keep web text from being read as Markdown, links to notes or tick boxes."""
    text = re.sub(r"^(?:\[[ xX]?\]|[▢☐□•])\s*", "", text)
    text = re.sub(r"([\\`*_\[\]<>#~|^&])", r"\\\1", text)
    return re.sub(r"^(\d+)([.)])(?=\s|$)", r"\1\\\2", re.sub(r"^([-+=])", r"\\\1", text))


def markdown(r, made):
    out, section, n = ["## Ingredients", ""] + [f"- {plain(i)}" for i in r["ingredients"]] + ["", "## Instructions", ""], "", 0
    for name, step in r["steps"]:
        if name != section:
            out += ["", f"### {plain(name)}", ""] if name else [""]
            section, n = name, 0
        n += 1
        out.append(f"{n}. {plain(step)}")
    return "\n".join(out + ["", "## Notes", ""] + ([f"Makes {plain(made)}", ""] if made else []))


def recipe(html, url, found):
    """(details as schema.org names them, title, text, what was read, warnings)"""
    r, how, warnings = recipe_in(found), "page data", []
    if not complete(r):
        try:
            other = from_library(html, url)
            if r is None or complete(other):
                r, how = {**other, "data": r["data"] if r else {}}, "recipe-scrapers"
        except ImportError as e:  # keep whatever the page data gave
            warnings.append(f"The page's own data isn't enough, and the package that could read the rest isn't installed ({e}). {EXTRA}")
        except Exception as e:
            warnings.append(f"recipe-scrapers couldn't read the page: {type(e).__name__}: {str(e)[:200]}")
    if not r or not (r["ingredients"] or r["steps"]):
        raise Stop("No recipe found on that page." + "".join(f" {w}" for w in warnings))
    warnings += [f"No {what} found." for what, have in (("ingredients", r["ingredients"]), ("instructions", r["steps"])) if not have]
    count, made, warning = servings(r["yields"])
    warnings += [warning] if warning else []
    return {**r["data"], "recipeYield": count, "prepTime": r["prep"], "cookTime": r["cook"]}, r["title"], markdown(r, made), \
        {"ingredients": len(r["ingredients"]), "steps": len(r["steps"]), "readFrom": how}, warnings


# -- any other kind -------------------------------------------------------------------------------------

def thing(kind, wanted, found, everything):
    if not found:
        others = sorted({k for x in everything for k in kinds(x)})
        raise Stop(f"The page has no data about a {kind}. " + (f"It describes: {', '.join(others[:12])}." if others else "It has no data that can be read this way."))
    node = max(found, key=lambda x: sum(bool(look(x, path)) for path in wanted))
    text = "\n\n".join(plain(line) for value in look(node, "description") for line in lines(value))
    return node, one(node.get("name") or node.get("headline") or ""), text, {"readFrom": "page data"}, []


# -- the page ---------------------------------------------------------------------------------------------

def certificates():
    """Windows only knows the certificate authorities it has met before, so add the standard list."""
    context = ssl.create_default_context()
    try:
        import certifi
        context.load_verify_locations(certifi.where())
    except ImportError:
        pass
    return context


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html,*/*;q=0.5"})
    try:
        with urllib.request.urlopen(request, timeout=20, context=certificates()) as reply:
            body, charset = reply.read(LIMIT + 1), reply.headers.get_content_charset()
    except (OSError, ValueError) as e:  # URLError and HTTPError are OSErrors
        why = f" The certificate list may be out of date. {EXTRA}" if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError) else ""
        raise Stop(f"Couldn't get the page: {e}.{why} If the site refuses automated visits, save the page from a browser and pass it with --html.")
    if len(body) > LIMIT:
        raise Stop("The page is too large.")
    meta = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:4096])
    try:
        return body.decode(charset or (meta[1].decode() if meta else "utf-8"), "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


def fetch_arguments(p):
    p.add_argument("url", help="the page")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--type", help="the note type it is for; the types command says which ones can be fetched")
    what.add_argument("--for", dest="target", metavar="ID", help="or: the note to put a new one under, or the existing note to fill in")
    p.add_argument("--html", metavar="FILE", help="read this saved copy of the page instead of visiting it")
    p.add_argument("--out", metavar="FILE", help="a new file for the text; default: a temporary file")


def target(tree, a):
    """(template, its fields, the note to fill in if there is one)"""
    if a.type:
        t = tree.kind(a.type)
        return t["template"], tree.fields_of_type(t["template"]), None
    n, given = tree.get(a.target), tree.gives(a.target)
    if given:
        return given[0], tree.fields_for(given[0], a.target), None
    own = tree.templates_of(a.target)
    if not own:
        raise Stop(f"{n['title']!r} has no note type and gives out none, so there is nothing to say what to look for.")
    return own[0], tree.definitions(a.target), a.target


@reads
def fetch(tree, a, rules):
    """Read a web page and print the title, fields and text for a note of one type. Only collects: create or update saves it."""
    if not rules:
        raise Stop("No rules are loaded, and they say what to look for on a page.")
    if not re.match(r"https?://[^\s/]+\S*$", a.url):
        raise Stop(f"{a.url!r} is not a web address.")
    template, defs, note_id = target(tree, a)
    web = rules.type(template).web
    if not web:
        raise Stop(f"The rules don't say what to look for on a page for a {tree.notes[template]['title']} (rule types.{template}.web).")
    try:
        html = Path(a.html).read_text(encoding="utf-8", errors="replace") if a.html else download(a.url)
    except OSError as e:
        raise Stop(f"Can't read {a.html}: {e}")
    everything = page_data(html)
    found = [x for x in everything if web.kind in kinds(x)]
    node, title, text, about, warnings = recipe(html, a.url, found) if web.kind == RECIPE else thing(web.kind, web.fields.values(), found, everything)
    warnings = ([] if title else ["No title found."]) + warnings
    fields = {}
    for name, path in web.fields.items():
        d, good = defs.get(name), []
        if not d or d["kind"] == "relation":
            warnings.append(f"{name} is {'a link to a note' if d else 'not a field here'}, so it was left out.")
            continue
        for value in [a.url] if path == "url" else look(node, path):
            try:
                good.append(tree.check(defs, name, convert(d, value)))
            except Stop:
                warnings.append(f"{name}: the page says {one(value)[:80]!r}, which doesn't fit, so it was left out.")
        good = list(dict.fromkeys(good))
        if good:
            fields[name] = good if d["multi"] else good[0]
    have = tree.fields(note_id) if note_id else {}
    differs = {k: {"note": have[k], "page": v} for k, v in fields.items() if k in have and have[k] != v}
    return {"title": title, "fields": {k: v for k, v in fields.items() if k not in have}, **({"note": tree.path(note_id), "differs": differs} if note_id else {}),
            "body": write(a.out, text) if text else None, **about, "warnings": warnings}


def write(out, text):
    out = Path(out) if out else Path(tempfile.mkdtemp(prefix="fetched-")) / "text.md"
    try:
        with open(out, "x", encoding="utf-8", newline="\n") as f:  # never over a file that exists
            f.write(text)
    except OSError as e:
        raise Stop(f"Can't write {out}: {e}")
    return str(out)
