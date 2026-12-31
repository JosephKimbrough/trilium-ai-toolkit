"""Scripted pages and the code they share, against an in-memory Trilium."""
import argparse
import json

import pytest

from fake_trilium import CSS, EXAMPLE, LIB, PAGE_RULES, library, paged, script, sheet, widget_code, shelf
from trilium_ai_toolkit.etapi import EtapiClient, EtapiError
from trilium_ai_toolkit.notes import Stop, rules_file, version
from trilium_ai_toolkit.notes import cli as notes_cli

PARSER = argparse.ArgumentParser()
notes_cli.register(PARSER.add_subparsers())
RULES = EXAMPLE.read_text(encoding="utf-8")


@pytest.fixture
def lib(rules_path, monkeypatch):
    f = paged()
    rules_path.write_text(RULES + PAGE_RULES, encoding="utf-8")
    monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: f))
    return f


@pytest.fixture
def go(lib, capsys):
    def run(*argv):
        notes_cli.run(PARSER.parse_args(["notes", *map(str, argv)]))
        return json.loads(capsys.readouterr().out)

    return run


@pytest.fixture
def confirm(lib, go):
    """Preview, which changes nothing, then confirm."""
    def run(*argv):
        before = lib.state(), len(lib.backups), len(lib.revisions)
        out = go(*argv)
        assert (lib.state(), len(lib.backups), len(lib.revisions)) == before
        return go(*argv, "--confirm", out["plan"]) if "plan" in out else out

    return run


@pytest.fixture
def refused(lib, go):
    def check(why, *argv, confirm=False):
        before = lib.state(), len(lib.backups)
        out = go(*argv)
        if confirm:
            out = go(*argv, "--confirm", out["plan"])
        assert why in out.get("stopped", ""), out
        assert (lib.state(), len(lib.backups)) == before

    return check


@pytest.fixture
def code(tmp_path):
    def write(text, name="code.js"):
        f = tmp_path / name
        f.write_bytes(text.encode("utf-8"))
        return f

    return write


def v(lib, i):
    return "--version", version(lib.get_note(i))


def ids(lib):
    return json.loads(lib.text["ledger"])["ids"]


def shows(lib, i):
    return [a["value"] for a in lib.n[i]["attributes"] if a["name"] == "renderNote"]


# -- reading --------------------------------------------------------------------------------------------------

def test_list_and_check(lib, go):
    out = {p["page"]: p for p in go("page", "list")["pages"]}
    assert out["rhymes"]["shownBy"] == ["Library > Fiction > Poems"] and out["spare"]["shownBy"] == [] and out["Card"]["switchedOff"] and out["Rain"]["kind"] == "jsx"
    assert go("page", "check") == {"pages": 5, "upToDate": 5, "differ": [], "problems": []}
    assert "unchanged" in go("page", "publish") and not lib.writes


@pytest.mark.parametrize("ref", ["rhymes", "Poems", "s-rhymes", "h-rhymes", "poems"])
def test_read_gives_only_the_pages_own_code(lib, go, ref, tmp_path):
    out = go("page", "read", ref)
    assert out["text"] == "el('shelf');\n" and out["settings"] == {"poems": "poems"} and out["version"] == version(lib.get_note("s-rhymes"))
    file = tmp_path / "x.js"
    assert go("page", "read", ref, "--out", file)["bytes"] == 13 and file.read_bytes() == b"el('shelf');\n"
    assert "Can't write" in go("page", "read", ref, "--out", file)["stopped"]


def test_read_the_other_kinds(lib, go):
    assert go("page", "read", "rainy")["text"] == "export default () => <p/>;\n" and go("page", "read", "Card")["text"] == "class Card {}\n"
    assert "no page" in go("page", "read", "nope")["stopped"]


# -- changing a page's own code ---------------------------------------------------------------------------------

def test_update_changes_only_the_code(lib, go, confirm, code):
    before = lib.state()
    out = confirm("page", "update", "rhymes", *v(lib, "s-rhymes"), "--file", code("el('ü');\n"))
    assert out["sameCodeNotChanged"] == ["spare"] and out["changed"] == ["rhymes"] and not lib.backups
    assert lib.text["s-rhymes"] == script({"poems": "poems"}, "el('ü');\n") and out["version"] == version(lib.get_note("s-rhymes"))
    assert [r["blobId"] for r in lib.get_note_revisions("s-rhymes")] == [before["s-rhymes"][2]]
    assert {k for k, s in lib.state().items() if s != before[k]} == {"s-rhymes"}
    assert "unchanged" in go("page", "update", "rhymes", *v(lib, "s-rhymes"), "--file", code("el('ü');\n"))


def test_update_pages_with_the_same_code(lib, confirm, code):
    out = confirm("page", "update", "rhymes", *v(lib, "s-rhymes"), "--file", code("el('x');\n"), "--with-same")
    assert out["changed"] == ["rhymes", "spare"] and len(lib.backups) == 1 and lib.text["s-spare"] == lib.text["s-rhymes"]


def test_update_jsx_and_widget(lib, confirm, code):
    confirm("page", "update", "Rain", *v(lib, "rainPage"), "--file", code("export default () => 1;\n"))
    assert lib.text["rainPage"] == 'const CFG = {"diary": "rainy"};\nexport default () => 1;\n'
    confirm("page", "update", "Card", *v(lib, "card"), "--file", code("class B {}\n"))
    assert lib.text["card"] == widget_code({"template": "tBook"}, "class B {}\n")


def test_update_refuses(lib, go, refused, code):
    at = v(lib, "s-top")
    for why, text in (("CFG line of its own", "const CFG = {};\nx\n"), ("line ends", "a\r\nb\r\n"), ("byte order", "\ufeffa"), ("is empty", " \n")):
        refused(why, "page", "update", "top", *at, "--file", code(text))
    refused("changed since", "page", "update", "top", "--version", "old", "--file", code("x"))
    refused("not what was previewed", "page", "update", "top", *at, "--file", code("x"), "--confirm", "x")
    lib.create_revision = lambda i: None
    refused("didn't keep the current text", "page", "update", "top", *at, "--file", code("x"), confirm=True)


@pytest.mark.parametrize("line", ["", "const CFG = {};", "const CFG = {oops};", "let CFG = {\"a\": 1};", "// note"])
def test_a_wrong_settings_line_blocks_the_page(lib, go, refused, code, line):
    lib.text["s-top"] = f"{line}\n{LIB}\nel('top');\n"
    lib.text["ink-lib"] = "// new\n"
    refused("not the settings line", "page", "update", "top", *v(lib, "s-top"), "--file", code("x"))
    refused("Nothing was published", "page", "publish")
    assert "top: its first line" in go("page", "check")["problems"][0]


# -- publishing ----------------------------------------------------------------------------------------------------

def change_library(lib, confirm, code, text="// new\nconst el = 1;\n"):
    out = confirm("source", "update", "lib.js", *v(lib, "ink-lib"), "--file", code(text, "lib.js"))
    assert out["pagesThatUseIt"] == ["top", "rhymes", "spare", "Card"]
    return text


def test_shared_code_reaches_every_page(lib, go, confirm, code):
    before = lib.state()
    new = change_library(lib, confirm, code)
    assert {k for k, s in lib.state().items() if s != before[k]} == {"ink-lib"} and not lib.backups
    css = ".sheet { color: blue; }\n"
    confirm("source", "update", "ink-css", *v(lib, "ink-css"), "--replace", "red", "blue")
    preview = go("page", "check")
    assert [d["page"] for d in preview["differ"]] == ["top", "rhymes", "spare", "Card"] and preview["differ"][0]["parts"] == ["script", "style"]
    out = confirm("page", "publish")
    assert out["count"] == 3 and [d["page"] for d in out["leftOut"]] == ["Card"] and len(lib.backups) == 1
    assert lib.text["s-top"] == script({"links": [["fiction", "Fiction"]]}, "el('top');\n", new) and lib.text["h-top"] == sheet(css)
    assert confirm("page", "publish", "--page", "Card")["updated"][0]["switchedOff"]
    assert lib.text["card"] == widget_code({"template": "tBook"}, "class Card {}\n", new, css) and go("page", "check")["upToDate"] == 5
    changed = {k for k, s in lib.state().items() if s != before[k]}
    assert changed == {"ink-lib", "ink-css", "card", *(f"{p}-{n}" for p in "hs" for n in ("top", "rhymes", "spare"))}


def test_a_page_two_versions_behind_is_recognized(lib, go, confirm, code):
    change_library(lib, confirm, code, LIB + "// more\n")
    change_library(lib, confirm, code, LIB + "// more\n// still more\n")
    confirm("page", "publish", "--page", "top")
    assert lib.text["s-top"].count("const el") == 1 and lib.text["s-top"].endswith("still more\n\nel('top');\n")
    assert [d["page"] for d in go("page", "check")["differ"]] == ["rhymes", "spare", "Card"]


def test_a_page_edited_by_hand_is_refused(lib, refused, go):
    lib.text["s-top"] = lib.text["s-top"].replace("const el", "const  el")
    refused("the library in it is not a version", "page", "publish")
    lib.text["h-rhymes"] += "<p>mine</p>"
    refused("its HTML note is not a version", "page", "publish", "--page", "rhymes")
    lib.text["card"] = "const CFG = {\"a\": 1};\nclass Card {}\n"
    refused("not built like a widget", "page", "publish", "--page", "Card")
    assert go("page", "check")["upToDate"] == 2 and len(go("page", "check")["problems"]) == 3


def test_a_widget_from_before_the_revisions_can_be_updated(lib, confirm):
    lib.text["card"] = widget_code({"template": "tBook"}, "class Card {}\n", "function a() {\n    return { b: 1 };\n}\n")
    confirm("page", "publish", "--page", "Card")
    assert lib.text["card"] == widget_code({"template": "tBook"}, "class Card {}\n")


def test_a_failed_publish_says_what_was_saved(lib, go, confirm, code):
    change_library(lib, confirm, code)
    plan, real = go("page", "publish")["plan"], lib.put_note_content

    def put(i, text):
        if i == "s-rhymes":
            raise EtapiError(500, "BROKEN", "server error")
        real(i, text)

    lib.put_note_content = put
    out = go("page", "publish", "--confirm", plan)["stopped"]
    assert "Saved: top script. Failed at rhymes script" in out and "backup-before-publish" in out
    lib.put_note_content = real
    assert confirm("page", "publish")["count"] == 2
    lib.fail_on = "backup"
    change_library(lib, confirm, code, "// other\n")
    before = lib.state()
    assert "Nothing was changed" in go("page", "publish", "--confirm", go("page", "publish")["plan"])["stopped"] and lib.state() == before


def test_a_lost_answer_is_checked(lib, go, confirm, code):
    change_library(lib, confirm, code)
    real = lib.put_note_content

    def put(i, text):
        real(i, text)
        raise EtapiError(0, "CONNECTION_FAILED", "lost")

    lib.put_note_content = put
    assert confirm("page", "publish")["count"] == 3 and go("page", "check")["upToDate"] == 4
    lib.put_note_content = lambda i, text: real(i, text.strip())  # stored, but not exactly
    assert "NOT_STORED" in go("source", "update", "ink-css", *v(lib, "ink-css"), "--replace", "red", "blue", "--confirm",
                              go("source", "update", "ink-css", *v(lib, "ink-css"), "--replace", "red", "blue")["plan"])["stopped"]


# -- a page for a category -------------------------------------------------------------------------------------------

def test_create_a_list_page_and_switch_it(lib, go, confirm):
    lib.n["diary"]["attributes"].append({"attributeId": "x", "noteId": "diary", "type": "label", "name": "shelf", "value": "diaries", "isInheritable": True})
    before = len(lib.n)
    out = confirm("page", "create", "diary")
    assert out["kind"] == "list" and out["settings"] == {"source": "diary", "fields": [["day", "day"], ["hour", "hour"], ["rain", "rain"], ["warmth", "warmth"]], "dated": True}
    page = shows(lib, "diary")[0]
    made = ids(lib)["js:list:diary"]
    assert ids(lib)["html:list:diary"] == page and lib.text[made] == script(out["settings"], "el(CFG.fields);\n") and lib.text[page] == sheet()
    assert lib.n["diary"]["type"] == "render" and lib.n[made]["parentNoteIds"] == [page] and lib.n[page]["parentNoteIds"] == ["press"] and len(lib.n) == before + 2
    data = json.loads(lib.text["ledger"])
    assert data["prints"] == {"a": 1} and data["ids"]["old"] == "gone" and lib.text["ledger"] == json.dumps(data)
    assert "unchanged" in go("page", "create", "diary") and go("page", "check")["upToDate"] == 6
    confirm("page", "create", "diary", "--off")
    assert lib.n["diary"]["type"] == "book" and not shows(lib, "diary") and "alreadyOff" in go("page", "create", "diary", "--off")
    lib.text[made] = lib.text[made].replace('"day", "day"', '"day", "Day"')
    assert "turnedOn" in confirm("page", "create", "diary") and shows(lib, "diary") == [page] and '"Day"' in lib.text[made] and len(lib.n) == before + 2


def test_a_list_page_follows_the_shared_code(lib, go, confirm, refused, code):
    confirm("page", "create", "novels")
    refused("source update ink-list", "page", "update", "list:novels", *v(lib, ids(lib)["js:list:novels"]), "--file", code("x"))
    out = confirm("source", "update", "listing.js", *v(lib, "ink-list"), "--file", code("el(1);\n", "listing.js"))
    assert out["pagesThatUseIt"] == ["list:novels"]
    line = lib.text[ids(lib)["js:list:novels"]].split("\n", 1)[0]
    confirm("page", "publish")
    assert lib.text[ids(lib)["js:list:novels"]] == f"{line}\n{LIB}\nel(1);\n"


def test_a_list_page_gets_a_field_that_was_added_later(lib, go, confirm, refused):
    confirm("page", "create", "novels")
    note = ids(lib)["js:list:novels"]
    settings = lambda: json.loads(lib.text[note].split("\n", 1)[0][len("const CFG = "):-1])
    rest = lib.text[note].split("\n", 1)[1]
    first = settings()
    assert "unchanged" in go("page", "refresh-fields", "novels") and "fieldsBehind" not in go("page", "check")
    # the user put another order and a setting of their own on the line
    mine = {**first, "fields": first["fields"][::-1], "extra": [1]}
    lib.text[note] = f"const CFG = {json.dumps(mine)};\n{rest}"
    assert "unchanged" in go("page", "refresh-fields", "novels")
    confirm("field", "set", "novels", "day", "--type", "date", "--alias", "Bought")
    confirm("field", "set", "novels", "rating", "--alias", "Stars")
    out = go("page", "check")
    assert out["fieldsBehind"] == ["list:novels"] and out["differ"] == []
    before, saved = lib.state(), len(lib.backups)
    out = confirm("page", "refresh-fields", "list:novels")
    assert out["adds"] == ["day"] and out["renames"] == ["rating: rating -> Stars"] and out["removes"] == [] and len(lib.backups) == saved
    assert settings() == {**mine, "fields": [[f, "Stars" if f == "rating" else l] for f, l in mine["fields"]] + [["day", "Bought"]], "dated": True}
    assert lib.text[note].split("\n", 1)[1] == rest and [r["blobId"] for r in lib.get_note_revisions(note)] == [before[note][2]]
    assert {k for k, s in lib.state().items() if s != before[k]} == {note} and go("page", "check")["upToDate"] == 6
    lib.n["novels"]["attributes"] = [x for x in lib.n["novels"]["attributes"] if x["name"] != "label:read"]
    assert confirm("page", "refresh-fields", "novels")["removes"] == ["read"]


def test_a_field_defined_twice_is_shown_once_with_the_categorys_own_name(lib, confirm):
    lib.n["fiction"]["attributes"].append({"attributeId": "x", "noteId": "fiction", "type": "label", "name": "label:rating", "value": "promoted,alias=Inherited,single,number", "isInheritable": True})
    confirm("field", "set", "novels", "rating", "--alias", "Own")
    names = [a["name"] for a in lib.get_note("novels")["attributes"]]
    assert names.count("label:rating") == 2
    fields = confirm("page", "create", "novels")["settings"]["fields"]
    assert [f for f in fields if f[0] == "rating"] == [["rating", "Own"]]
    note = ids(lib)["js:list:novels"]
    want = lib.text[note]
    lib.text[note] = want.replace('"fields": [', '"fields": [["rating", "Own"], ', 1)
    assert confirm("page", "refresh-fields", "novels")["listedTwice"] == ["rating"] and lib.text[note].count('"rating"') == 1


def test_refresh_fields_refuses(lib, go, refused, confirm):
    refused("not a list page", "page", "refresh-fields", "rhymes")
    refused("not a list page", "page", "refresh-fields", "Rain")
    confirm("page", "create", "novels")
    note = ids(lib)["js:list:novels"]
    for line, why in (('const CFG = {"source": "novels"};', "doesn't list the fields"), ('const CFG = {"source": "poems", "fields": []};', "doesn't list the fields"), ("// gone", "not the settings line")):
        lib.text[note] = f"{line}\n{LIB}\nel(CFG.fields);\n"
        refused(why, "page", "refresh-fields", "novels")


def test_a_new_category_gets_its_first_page(lib, go, confirm):
    new = confirm("category", "create", "--title", "Maps", "--level", "shelf", "--under", "fiction")["created"]
    lib.n[new]["type"] = "render"  # what the rules can make them start as
    assert "alreadyOff" in go("page", "create", new, "--off")
    assert confirm("page", "create", new)["kind"] == "folder" and lib.text[ids(lib)[f"js:folder:{new}"]] == script({"source": new}, "el(CFG.source);\n")


def test_create_refuses(lib, refused, rules_path):
    for why, i in (("didn't make", "poems"), ("not a part of the taxonomy", "sea"), ("would lose its text", "club1"), ("areas.system", "h-top"), ("areas.top", "root")):
        refused(why, "page", "create", i)
    lib.add("clash", "press", "novels page")
    refused("already a note titled", "page", "create", "novels")
    rules_path.write_text(RULES.replace('blocks = ["title", "delete"]', 'blocks = ["title", "delete", "page"]') + PAGE_RULES, encoding="utf-8")
    refused("protect.shelves", "page", "create", "fiction")


@pytest.mark.parametrize("fail", ["ledger", "renderNote", "hideChildrenOverview", "title"])
def test_a_failed_create_never_shows_a_missing_page(lib, go, confirm, fail):
    before, plan, real = lib.state(), go("page", "create", "novels")["plan"], lib.put_note_content

    def put(i, text):
        if i == fail and text != before["ledger"][2]:
            raise EtapiError(500, "BROKEN", "server error")
        real(i, text)

    lib.put_note_content, lib.fail_on = put, fail
    out = go("page", "create", "novels", "--confirm", plan)["stopped"]
    assert all(i in lib.n for i in shows(lib, "novels")) and lib.n["novels"]["type"] == "book"
    if fail == "ledger":
        assert "removed" in out and lib.state() == before
    lib.put_note_content, lib.fail_on = real, None
    confirm("page", "create", "novels")
    assert len(shows(lib, "novels")) == 1 and lib.n["novels"]["type"] == "render" and len(lib.n) == len(before) + 2


# -- register, JSX and widgets ------------------------------------------------------------------------------------------

def test_register(lib, go, confirm, refused):
    confirm("page", "register", "late", "--note", "h-late")
    assert ids(lib)["js:late"] == "s-late" and ids(lib)["html:late"] == "h-late" and go("page", "check")["upToDate"] == 6
    refused("already a page", "page", "register", "late", "--note", "h-late")
    refused("Already in the manifest", "page", "register", "other", "--note", "h-top")
    for i in ("s-top", "sea", "ink-lib"):
        refused("has to be a code note", "page", "register", "other", "--note", i)
    lib.add("odd", "press", "Odd Page", type="code", content=sheet())
    refused("exactly one script", "page", "register", "odd", "--note", "odd")
    lib.add("odd2", "odd", "Odd Script", type="code", content="// nothing")
    refused("not the settings line", "page", "register", "odd", "--note", "odd")


def test_switch_a_jsx_page_off_and_on(lib, go, confirm):
    text = lib.text["ledger"]
    assert confirm("page", "render", "Rain", "--off")["showsThen"] == "Spare Page" and shows(lib, "rainy") == ["h-spare"]
    assert "alreadyOff" in go("page", "render", "Rain", "--off")
    assert confirm("page", "render", "Rain")["replaces"] == "Spare Page" and shows(lib, "rainy") == ["rainPage"] and lib.text["ledger"] == text
    assert "unchanged" in go("page", "render", "Rain")


def test_a_new_jsx_page(lib, go, confirm, refused, code):
    new = ["page", "render", "Verses", "--file", code("export default 1;\n"), "--title", "Verse Page", "--set", "poems=poems", "--on", "poems"]
    note = confirm(*new)["note"]
    assert shows(lib, "poems") == [note] and ids(lib)["was:Verses"] == "h-rhymes" and lib.n[note]["mime"] == "text/jsx"
    assert lib.text[note] == 'const CFG = {"poems": "poems"};\nexport default 1;\n'
    refused("exists already", *new)
    confirm("page", "render", "Verses", "--off")
    assert shows(lib, "poems") == ["h-rhymes"]
    refused("needs --file", "page", "render", "Other", "--on", "poems")
    refused("page create", "page", "render", "Other", *[x if x != "Verse Page" else "Other Page" for x in new[3:-1]], "novels")
    refused("no jsx", "page", "render", "Other", "--off")
    refused("another kind", "page", "render", "Card")


def test_a_jsx_page_as_the_first_one_of_a_note(lib, confirm, refused, code):
    lib.add("maps", "root", "Maps", shelf("maps"), type="render")  # new, so it shows nothing yet
    note = confirm("page", "render", "Atlas", "--file", code("export default 1;\n"), "--title", "Atlas Page", "--set", "maps=maps", "--on", "maps")["note"]
    assert shows(lib, "maps") == [note] and "was:Atlas" not in ids(lib)
    refused("no earlier page", "page", "render", "Atlas", "--off")


@pytest.mark.parametrize("fail", ["renderNote", "content"])
def test_a_failed_switch_keeps_the_old_page(lib, go, confirm, code, fail):
    before = lib.state()
    new = ["page", "render", "Verses", "--file", code("export default 1;\n"), "--title", "Verse Page", "--set", "poems=poems", "--on", "poems"]
    plan = go(*new)["plan"]
    lib.fail_on = fail
    assert "still show" in go(*new, "--confirm", plan)["stopped"] and shows(lib, "poems") == ["h-rhymes"]
    lib.fail_on = None
    if fail == "content":
        assert lib.state() == before
    else:
        confirm("page", "render", "Verses")
        assert len(shows(lib, "poems")) == 1 and ids(lib)["was:Verses"] == "h-rhymes"


def test_a_jsx_widget(lib, go, confirm, refused, code):
    body = 'import { defineWidget } from "trilium:preact";\nexport default defineWidget({ parent: "center-pane", render: () => <p/> });\n'
    new = ["page", "widget", "Tag", "--file", code(body, "tag.jsx"), "--title", "Tag Widget", "--set", "template=tPoem"]
    refused("Leave out --uses", *new, "--uses", "el")
    note = confirm(*new)["note"]
    assert lib.n[note]["mime"] == "text/jsx" and lib.text[note] == 'const CFG = {"template": "tPoem"};\n' + body
    assert [a["name"] for a in lib.n[note]["attributes"]] == ["widget"] and ids(lib)["widget:Tag"] == note
    assert {p["page"]: p["kind"] for p in go("page", "list")["pages"]}["Tag"] == "jsx-widget"
    change = ["source", "update", "lib.js", *v(lib, "ink-lib"), "--replace", "const", "let"]
    assert "Tag" not in confirm(*change)["pagesThatUseIt"] and "Tag" not in [p["page"] for p in go("page", "publish")["wouldUpdate"]]
    confirm("page", "widget", "Tag", "--off")
    assert not lib.n[note]["attributes"] and "alreadyOff" in go("page", "widget", "Tag", "--off")
    confirm("page", "widget", "Tag")
    confirm("page", "update", "Tag", *v(lib, note), "--file", code("export default 1;\n"))
    assert lib.text[note] == 'const CFG = {"template": "tPoem"};\nexport default 1;\n'
    refused("another kind", "page", "render", "Tag")


def test_a_template_that_shows_a_page(lib, go, refused, code):
    at = lambda: ["--version", go("template", "read", "Book")["version"]]
    refused("without starting text", "template", "update", "Book", *at(), "--page", "Rain")
    lib.text["tBook"] = ""
    refused("not a JSX page", "template", "update", "Book", *at(), "--page", "Card")
    assert go("template", "update", "Book", *at(), "--page", "Rain")["changed"] == ["shows the page Rain Chart", "type: text -> render"]
    assert lib.n["tBook"]["type"] == "render" and shows(lib, "tBook") == ["rainPage"]
    refused("no starting text", "template", "update", "Book", *at(), "--body", code("x", "x.md"))
    refused("Leave out --body", "create", "--type", "book", "--title", "Atlas", "--set", "state=owned", "--body", code("x", "x.md"))
    made = go("create", "--type", "book", "--title", "Atlas", "--set", "state=owned")["created"]["id"]
    assert lib.n[made]["type"] == "render"
    go("template", "update", "Book", *at(), "--no-page")
    assert lib.n["tBook"]["type"] == "text" and not shows(lib, "tBook")


def test_widgets(lib, go, confirm, refused, code):
    labels = lambda i: [a["name"] for a in lib.n[i]["attributes"]]
    confirm("page", "widget", "Card")
    assert labels("card") == ["widget"] and "unchanged" in go("page", "widget", "Card")
    confirm("page", "widget", "Card", "--off")
    assert labels("card") == [] and "alreadyOff" in go("page", "widget", "Card", "--off")
    new = ["page", "widget", "Tag", "--file", code("class Tag {}\n"), "--title", "Tag Widget", "--set", "template=tPoem", "--uses", "el"]
    before, plan = lib.state(), go(*new)["plan"]
    lib.fail_on = "widget"
    assert "No widget was made" in go(*new, "--confirm", plan)["stopped"] and lib.state() == before
    lib.fail_on = None
    note = confirm(*new)["note"]
    assert labels(note) == ["widget"] and lib.text[note] == widget_code({"template": "tPoem"}, "class Tag {}\n") and ids(lib)["widget:Tag"] == note
    refused("--uses", *[x if x != "Tag" else "Tag2" for x in new[:-1]], "el;x")
    change = ["source", "update", "lib.js", *v(lib, "ink-lib"), "--replace", "const", "let"]
    assert "Tag" in confirm(*change)["pagesThatUseIt"] and go("page", "publish")["wouldUpdate"][-1]["page"] == "Tag"


# -- the shared code ---------------------------------------------------------------------------------------------------------

def test_sources(lib, go, refused, tmp_path, code):
    out = {s["title"]: s for s in go("source", "list")["sources"]}
    assert out["style.css"]["usedAs"] == ["style"] and out["listing.js"]["usedBy"] == [] and len(out) == 4
    file = tmp_path / "copy.js"
    assert go("source", "read", "lib.js", "--out", file)["title"] == "lib.js" and file.read_bytes() == LIB.encode()
    at = v(lib, "ink-lib")
    refused("no source", "source", "update", "s-top", *at, "--file", code("x"))
    refused("changed since", "source", "update", "lib.js", "--version", "old", "--file", code("x"))
    refused("appears 0 times", "source", "update", "lib.js", *at, "--replace", "zzz", "y")
    assert "unchanged" in go("source", "update", "lib.js", *at, "--file", file)
    lib.attach("ink-css", "label", "appCss")
    refused("runs or applies", "page", "publish")
    assert go("source", "list")["problems"]


def test_add_sources(lib, go, confirm, refused, rules_path, code):
    awkward = "é 😀 \u2028\nno final newline"
    files = [code(LIB, "lib.js"), code(awkward, "odd.css")]
    refused("already a note titled", "source", "add", *files)
    rules_path.write_text(RULES, encoding="utf-8")  # before the rules know of any pages
    refused("Give its title with --folder", "source", "add", *files)
    refused("already a note titled", "source", "add", *files, "--folder", "Inks")
    out = confirm("source", "add", *files, "--folder", "Paints")
    folder = out["folder"]
    assert lib.n[folder]["parentNoteIds"] == ["machinery"] and lib.n[folder]["type"] == "text" and len(lib.backups) == 1
    for (title, i), text in zip(out["created"].items(), (LIB, awkward)):
        assert lib.text[i] == text and lib.n[i]["title"] == title and lib.n[i]["mime"] == "text/plain" and not lib.n[i]["attributes"]
    refused("Two files", "source", "add", files[0], files[0], "--folder", "Other")


def test_failed_add_leaves_nothing(lib, go, rules_path, code):
    rules_path.write_text(RULES, encoding="utf-8")
    argv = ["source", "add", code("a", "a.js"), code("b\n", "b.js"), "--folder", "Paints"]
    before, plan, real = lib.state(), go(*argv)["plan"], lib.get_note_content
    lib.get_note_content = lambda i: real(i).rstrip()  # a server that trims
    assert "didn't store 'b.js' exactly" in go(*argv, "--confirm", plan)["stopped"] and lib.state() == before


# -- the rules ------------------------------------------------------------------------------------------------------------------

def test_the_section_is_optional(lib, go, refused, rules_path):
    rules_path.write_text(RULES, encoding="utf-8")
    assert go("rules", "show")["holds"] and rules_file.load(EXAMPLE).pages is None
    for argv in (["page", "list"], ["page", "publish"], ["page", "create", "novels"], ["source", "list"]):
        refused("(rule pages", *argv)


@pytest.mark.parametrize("old, new, why", [
    ('manifest = "ledger"', "", "pages.manifest: missing"), ('container = "sheet"', 'container = "a b"', "pages.container"), ("[pages]", "[pages]\nfoo = 'x'", "pages.foo: unknown"),
    ('library = "ink-lib"', 'library = "gone"', "pages.library: there is no note 'gone'"), ('library = "ink-lib"', 'library = "sea"', "pages.library: 'The Sea Road' is not a code note"),
    ('published = "press"', 'published = "machinery"', "not below the system area"), ('published = "press"', 'published = "novels"', "not below the system area"),
    ('published = "press"', 'published = "moulds"', "pages.published: holds the note of areas.templates"), ('manifest = "ledger"', 'manifest = "s-top"', "pages.published: holds the note of pages.manifest"),
    ('manifest = "ledger"', 'manifest = "widget"', "is not a JSON code note")])
def test_wrong_page_rules_block_every_change(lib, refused, rules_path, old, new, why):
    assert old in PAGE_RULES
    rules_path.write_text(RULES + PAGE_RULES.replace(old, new), encoding="utf-8")
    refused("", "update", "lamp", *v(lib, "lamp"), "--set", "rating=3")
    try:
        rules = rules_file.load()
    except Stop as e:
        assert why in str(e)
    else:
        from trilium_ai_toolkit.notes import Tree
        assert why in "; ".join(rules.problems(Tree(lib)))


def test_the_rest_of_the_system_area_stays_closed(lib, go, refused, code):
    """Not even a manifest that points elsewhere opens another note."""
    data = json.loads(lib.text["ledger"])
    data["ids"].update({"js:bad": "widget", "html:bad": "tBook", "widget:worse": "sea"})
    lib.text["ledger"], lib.text["widget"] = json.dumps(data), script({"a": 1}, "x")
    lib.text["ink-lib"] = "// new\n"
    refused("bad: a note of this page is missing", "page", "update", "bad", *v(lib, "widget"), "--file", code("y"))
    refused("a note of this page is missing", "page", "publish", "--page", "worse")
    assert len(go("page", "check")["problems"]) >= 2
    for i in ("widget", "tBook", "machinery", "moulds"):
        refused("", "page", "create", i)
        refused("no source", "source", "update", i, *v(lib, i), "--file", code("y"))
    for i in ("s-top", "ink-lib", "ledger"):
        refused("areas.system", "update", i, *v(lib, i), "--replace", "a", "b")
