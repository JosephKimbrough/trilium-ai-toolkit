"""Reading web pages, on made-up pages. No network, and recipe-scrapers is replaced by a stand-in."""
import argparse
import io
import json
import re
import ssl
import sys
import types
import urllib.error

import pytest

from fake_trilium import EXAMPLE, library
from trilium_ai_toolkit.etapi import EtapiClient
from trilium_ai_toolkit.notes import cli as notes_cli
from trilium_ai_toolkit.notes import fetch, version

PARSER = argparse.ArgumentParser()
notes_cli.register(PARSER.add_subparsers())
URL = "https://example.com/page"
RULES = EXAMPLE.read_text(encoding="utf-8")
RECIPES = RULES.replace('kind = "Book"', 'kind = "Recipe"').replace('rating = "aggregateRating.ratingValue"', 'servings = "recipeYield"\nprepMinutes = "prepTime"\ncookMinutes = "cookTime"')
SOUP = {"@type": ["Recipe"], "name": "Leek &amp; Potato Soup", "recipeYield": ["4", "4 servings"], "prepTime": "PT10M", "cookTime": "PT1H5M",
        "recipeIngredient": ["1 leek", "2 [[secret]] *big* potatoes", "[ ] salt", "1. pepper"],
        "recipeInstructions": [{"@type": "HowToSection", "name": "Soup", "itemListElement": [{"@type": "HowToStep", "text": "<p>Chop.</p>"}, {"@type": "HowToStep", "name": "Simmer"}]},
                               {"@type": "HowToSection", "name": "Topping", "itemListElement": [{"@type": "HowToStep", "text": "Fry & add"}]}]}
BOOK = {"@type": "Book", "name": "Low Tide", "description": "<p>A <b>quiet</b> book.</p><p>See [[Lamp]] and # this.</p>", "author": [{"@type": "Person", "name": "A. Writer"}, {"name": "B. Writer"}],
        "aggregateRating": {"@type": "AggregateRating", "ratingValue": "4.0"}, "datePublished": "2020-03-04T10:00:00Z", "numberOfPages": "1,204 pages"}


@pytest.fixture
def lib(rules_path, monkeypatch):
    f = library()
    for name in ("servings", "prepMinutes", "cookMinutes", "pages"):
        f.attach("novels", "label", f"label:{name}", "single,number", True)
    f.attach("novels", "label", "label:author", "multi,text", True)
    rules_path.write_text(RULES, encoding="utf-8")
    monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: f))
    return f


@pytest.fixture
def go(lib, capsys):
    def run(*argv):
        notes_cli.run(PARSER.parse_args(["notes", *map(str, argv)]))
        return json.loads(capsys.readouterr().out)
    return run


@pytest.fixture
def get(lib, go, tmp_path):
    """Fetch from a saved page."""
    def run(html, *to, url=URL):
        f = tmp_path / "page.html"
        f.write_text(html, encoding="utf-8")
        out = go("fetch", url, *(to or ("--type", "book")), "--html", f)
        assert lib.writes == 0
        return out
    return run


def page(data):
    return f'<html><script type="application/ld+json">{json.dumps(data)}</script></html>'


def body(r):
    with open(r["body"], encoding="utf-8") as f:
        return f.read()


def stub(monkeypatch, **values):
    fake = types.SimpleNamespace(**{k: (lambda v=v: v) for k, v in values.items()})
    monkeypatch.setitem(sys.modules, "recipe_scrapers", types.SimpleNamespace(scrape_html=lambda *a, **k: fake))


# -- any kind of page ---------------------------------------------------------------------------------------

def test_reads_what_the_rules_ask_for(get, rules_path):
    rules_path.write_text(RULES.replace('rating = "aggregateRating.ratingValue"', 'rating = "aggregateRating.ratingValue"\nauthor = "author.name"\npages = "numberOfPages"\nread = "datePublished"'), encoding="utf-8")
    r = get(page({"@graph": [{"@type": "WebPage", "mainEntity": BOOK}, {"@type": "Book", "name": "Related"}]}))
    assert r["title"] == "Low Tide" and r["warnings"] == [] and r["readFrom"] == "page data"
    assert r["fields"] == {"site": URL, "rating": "4", "author": ["A. Writer", "B. Writer"], "pages": "1204", "read": "2020-03-04"}
    assert body(r) == "A quiet book.\n\nSee \\[\\[Lamp\\]\\] and \\# this."  # web text never turns into a link or a heading


def test_the_place_or_the_note_can_say_the_type(get, go, lib):
    assert get(page(BOOK), "--for", "novels")["fields"] == {"site": URL, "rating": "4"}
    r = get(page(BOOK), "--for", "hill")
    assert r["note"].endswith("The Hill Road") and r["fields"] == {"site": URL} and r["differs"] == {"rating": {"note": "2", "page": "4"}}
    assert "rule types.tPoem.web" in get(page(BOOK), "--for", "poems")["stopped"] and "no note type" in get(page(BOOK), "--for", "clubs")["stopped"]


def test_what_does_not_fit_is_left_out(get, rules_path):
    r = get(page({**BOOK, "description": None, "aggregateRating": {"ratingValue": "very good"}}))
    assert r["fields"] == {"site": URL} and r["body"] is None and "'very good', which doesn't fit" in r["warnings"][0]
    rules_path.write_text(RULES.replace('rating = "agg', 'sequelTo = "isPartOf"\nrating = "agg'), encoding="utf-8")
    assert "sequelTo is a link to a note" in get(page({**BOOK, "isPartOf": "Lamp"}))["warnings"][0]


def test_stops_when_there_is_nothing_to_read(get, go, tmp_path):
    assert "describes: Movie, Person" in get(page({"@type": "Movie", "actor": {"@type": "Person"}}))["stopped"]
    assert "no data that can be read" in get("<html>plain</html>")["stopped"] and "no data" in get('<script type="application/ld+json">{oops</script>')["stopped"]
    for url in ("file:///etc/passwd", "example.com"):
        assert "not a web address" in get(page(BOOK), url=url)["stopped"]
    assert "Can't read" in go("fetch", URL, "--type", "book", "--html", tmp_path / "none.html")["stopped"]
    kept = tmp_path / "kept.md"
    kept.write_text("mine")
    (tmp_path / "b.html").write_text(page(BOOK))
    assert "Can't write" in go("fetch", URL, "--type", "book", "--html", tmp_path / "b.html", "--out", kept)["stopped"] and kept.read_text() == "mine"


def test_needs_rules(get, rules_path):
    rules_path.unlink()
    assert "No rules" in get(page(BOOK))["stopped"]


# -- recipes --------------------------------------------------------------------------------------------------

@pytest.fixture
def recipe(get, rules_path):
    rules_path.write_text(RECIPES, encoding="utf-8")
    return get


def test_recipe_from_page_data(recipe):
    r = recipe(page({"@graph": [{"@type": "WebPage"}, {"@type": "Recipe", "name": "Related"}, SOUP]}))
    assert r["title"] == "Leek & Potato Soup" and r["readFrom"] == "page data" and r["warnings"] == [] and (r["ingredients"], r["steps"]) == (4, 3)
    assert r["fields"] == {"site": URL, "servings": "4", "prepMinutes": "10", "cookMinutes": "65"}
    assert "- 2 \\[\\[secret\\]\\] \\*big\\* potatoes\n- salt\n- 1\\. pepper" in body(r) and "### Topping\n\n1. Fry \\& add" in body(r) and body(r).endswith("## Notes\n")


def test_recipe_steps_as_one_text(recipe):
    r = recipe(page({**SOUP, "recipeInstructions": "<ol><li>Chop.</li><li>Boil<br>well.</li></ol>"}))
    assert "1. Chop.\n2. Boil\n3. well." in body(r) and r["steps"] == 3


def test_recipe_saves_through_create(recipe, go, lib):
    pytest.importorskip("markdown_it")
    pytest.importorskip("linkify_it")
    r = recipe(page(SOUP))
    sets = [x for k, v in r["fields"].items() for x in ("--set", f"{k}={v}")]
    made = go("create", "--type", "book", "--title", r["title"], "--set", "state=wanted", "--body", r["body"], *sets)["created"]
    text = lib.text[made["id"]]
    assert made["fields"] == {"state": "wanted", **r["fields"]} and "<li>2 [[secret]] *big* potatoes</li>" in text and "reference-link" not in text and text.endswith("<h2>Notes</h2>")


@pytest.mark.parametrize("given, count, made", [(["4"], "4", ""), (["Serves 6"], "6", ""), (["4-6 servings"], "4", ""), (["Servings: 8"], "8", ""), (["24", "24 cookies"], "24", ""),
                                                (["24 cookies"], None, "24 cookies"), (["Makes 12"], None, "Makes 12"), ([], None, "")])
def test_servings(given, count, made):
    assert fetch.servings(given)[:2] == (count, made)


@pytest.mark.parametrize("given, want", [("PT15M", 15), ("P0DT1H30M", 90), ("PT0M", None), ("", None), (None, None), ("20 min", None), (25, 25), ("PT1.5H", 90)])
def test_minutes(given, want):
    assert fetch.minutes(given) == want


def test_recipe_falls_back_to_the_library(recipe, monkeypatch):
    stub(monkeypatch, title="Old Soup", ingredients=["stock"], instructions="Boil.\nServe.", yields="4 servings", prep_time=5)
    r = recipe("<html>plain page</html>")
    assert (r["title"], r["steps"], r["readFrom"]) == ("Old Soup", 2, "recipe-scrapers") and r["fields"] == {"site": URL, "servings": "4", "prepMinutes": "5"}


def test_partial_recipe_is_kept(recipe, monkeypatch):
    stub(monkeypatch)
    r = recipe(page({**SOUP, "recipeInstructions": None}))
    assert r["ingredients"] == 4 and r["warnings"] == ["No instructions found."]
    assert "No recipe found" in recipe("<html></html>")["stopped"]


def test_missing_package_is_explained(recipe, monkeypatch):
    monkeypatch.setitem(sys.modules, "recipe_scrapers", None)
    assert "pip install -e .[web]" in recipe("<html>plain page</html>")["stopped"]
    assert "pip install -e .[web]" in recipe(page({**SOUP, "recipeInstructions": None}))["warnings"][0]
    assert recipe(page(SOUP))["warnings"] == []  # not needed here


# -- getting the page -----------------------------------------------------------------------------------------

def test_download(go, lib, monkeypatch):
    def reply(data, charset=None):
        r = io.BytesIO(data)
        r.headers = types.SimpleNamespace(get_content_charset=lambda: charset)
        return r

    seen = []
    monkeypatch.setattr("urllib.request.urlopen", lambda req, **k: seen.append(dict(req.header_items())) or reply(page({**BOOK, "name": "Café"}).replace("\\u00e9", "é").encode("latin-1"), "latin-1"))
    assert go("fetch", URL, "--type", "book")["title"] == "Café" and set(seen[0]) == {"User-agent", "Accept"}  # nothing about the user is sent
    monkeypatch.setattr(fetch, "LIMIT", 10)
    assert "too large" in go("fetch", URL, "--type", "book")["stopped"]

    def fail(error):
        monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: (_ for _ in ()).throw(error))
        return go("fetch", URL, "--type", "book")["stopped"]

    assert "--html" in fail(urllib.error.URLError("refused")) and re.search(r"certificate.*\[web\]", fail(urllib.error.URLError(ssl.SSLCertVerificationError("bad"))))
    assert lib.writes == 0 and version(lib.get_note("sea"))
