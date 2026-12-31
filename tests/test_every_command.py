"""No command writes outside the rules unless raw writes are on.

The commands come from the parser itself. A new command, or a new option of a guarded one, fails here until a test covers it.
"""
import argparse
import functools
import inspect
import io
import json
import shlex
from pathlib import Path

import pytest

from fake_trilium import EXAMPLE, PAGE_RULES, FakeTrilium, library, paged, script, sheet
from trilium_ai_toolkit import cli, docs
from trilium_ai_toolkit.etapi import RAW_WRITES, EtapiClient, WritesOff
from trilium_ai_toolkit.etapi import cli as etapi_cli
from trilium_ai_toolkit.notes import cli as notes_cli
from trilium_ai_toolkit.notes import rules_file, version

PARSER = cli.build_parser()
PARSE = functools.lru_cache(rules_file.parse)  # the same few texts, hundreds of times


def leaves(parser, path=()):
    """Every command: its words and its own parser."""
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return [leaf for g in groups for name, p in g.choices.items() for leaf in leaves(p, (*path, name))] if groups else [(path, parser)]


LEAVES = leaves(PARSER)
RAW = [x for x in LEAVES if x[0][0] == "etapi"]
GUARDED = {" ".join(path[1:]): p for path, p in LEAVES if path[0] == "notes"}


def test_every_group_is_known():
    assert {path[0] for path, _ in LEAVES} == {"llms", "etapi", "notes"}, "say here how the new group is kept from writing"
    assert not any("etapi" in f.read_text(encoding="utf-8").lower() for f in Path(docs.__file__).parent.glob("*.py"))  # llms never talks to Trilium


# -- raw commands -----------------------------------------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    """What reaches the server, as (method, path)."""
    requests = []

    def urlopen(req, timeout):
        requests.append((req.get_method(), req.full_url.split("/etapi", 1)[1]))
        answer = io.BytesIO(json.dumps({"noteId": "abc", "title": "T", "childNoteIds": [], "parentNoteId": "p", "attachmentId": "x", "results": []}).encode())
        answer.headers = {"Content-Type": "application/json"}
        return answer

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setenv("TRILIUM_ETAPI_TOKEN", "test-token")
    return requests


def writing(requests):
    return [r for r in requests if r[0] != "GET" or r[1].startswith(("/calendar", "/inbox"))]


def fill(parser, path, tmp_path, pick):
    """Arguments that use every option, and the first or last one where only one is allowed."""
    source = tmp_path / "in.txt"
    source.write_text("x", encoding="utf-8")
    exclusive = [g._group_actions for g in parser._mutually_exclusive_groups]
    skip = {id(a) for g in exclusive for a in g if a is not g[pick]}
    argv = list(path)
    for a in parser._actions:
        if isinstance(a, argparse._HelpAction) or id(a) in skip:
            continue
        value = a.choices[0] if a.choices else "1" if a.type is int else str(source) if "file" in a.dest else str(tmp_path / "out") if a.dest == "out" else "abc"
        argv += ([a.option_strings[-1]] if a.option_strings else []) + ([] if a.nargs == 0 else [str(value)])
    return argv


@pytest.mark.parametrize("pick", [0, -1])
@pytest.mark.parametrize("path, parser", RAW, ids=[" ".join(p) for p, _ in RAW])
def test_raw_commands_write_only_with_the_variable(path, parser, pick, sent, tmp_path, monkeypatch, capsys):
    args = PARSER.parse_args(fill(parser, path, tmp_path, pick))
    for off in (None, "", "0", "true"):
        if off is not None:
            monkeypatch.setenv(RAW_WRITES, off)
        code = etapi_cli.run(args)
        assert not writing(sent), "sent while raw writes are off"
    refused = "RAW_WRITES_OFF" in capsys.readouterr().err
    monkeypatch.setenv(RAW_WRITES, "1")
    assert etapi_cli.run(args) == 0
    assert refused == bool(writing(sent)) == (code == 1)
    known = {"note": "create update delete undelete set-content import snapshot reorder", "branch": "create update delete", "attribute": "create update delete",
             "attachment": "create update delete set-content", "calendar": "inbox day week-first-day week month year"}
    if path[1] == "backup" or path[-1] in known.get(path[1], "").split():
        assert refused


def test_the_client_itself_is_locked(sent):
    """So a script that uses the client is held to the same, and so is a method added later. The in-memory Trilium behaves alike."""
    client, fake, refused = EtapiClient.from_env(), FakeTrilium(), set()
    fake.can_write = False
    for name, method in inspect.getmembers(client, inspect.ismethod):
        if name.startswith("_") or name in ("request", "from_env"):
            continue
        needed = [p for p in inspect.signature(method).parameters.values() if p.default is p.empty and p.kind is p.POSITIONAL_OR_KEYWORD]
        arguments = [b"x" if "bytes" in p.name else "x" for p in needed]
        try:
            method(*arguments)
        except WritesOff:
            refused.add(name)
            if hasattr(fake, name):
                with pytest.raises(WritesOff):
                    getattr(fake, name)(*arguments)
    assert sent and not writing(sent) and {"create_note", "undelete_note", "get_day_note", "get_inbox_note", "create_backup"} <= refused
    for method, path in (("DELETE", "/notes/x"), ("GET", "/Calendar/days/2026-01-01")):
        with pytest.raises(WritesOff):
            client.request(method, path)


# -- guarded commands -------------------------------------------------------------------------------------

# How to try each command. {id} becomes each note in turn; {rev} and {att} are a revision and an attachment of that note.
V = "--version {version}"
TRIES = {
    "types": [""], "find": ["--type book --title a --text a --where rating>1 --under {id} --sort title --limit 1 --system"], "read": ["{id} --html"],
    "tree": ["--under {id} --system"], "fetch": ["https://example.com/x --type book --html {page} --out {new}", "https://example.com/x --for {id} --html {page}"],
    "category create": ["--title New --level shelf --under {id} --label a=b --confirm PLAN"],
    "field set": ["{id} rating --type number --alias Stars --decimals 1 --show --single --confirm PLAN", "{id} extra --type select --options a;b --several --hide --confirm PLAN"],
    "create": ["--type book --title New --set state=owned --parent {id}", "--type poem --title New --parent {id}", "--type memo --title New --body {file} --parent {id}",
               "--type chapter --title New --parent {id}", "--type diary --date 2026-02-02 --time 08:15 --set rain=1 --parent {id}", "--type book --title New --set state=owned", "--type poem --title New --dry-run"],
    "update": [f"{{id}} {V} --title New", f"{{id}} {V} --set tag=x", f"{{id}} {V} --add tag=x", f"{{id}} {V} --unset tag", f"{{id}} {V} --unset rating", f"{{id}} {V} --body {{file}} --drop-embeds",
               f"{{id}} {V} --append {{file}}", f"{{id}} {V} --replace now later", f"{{id}} {V} --title New --dry-run"],
    "rename": ["{id} {title} Else --confirm PLAN"], "delete": [f"{{id}} {V} --with-children --break-links --confirm PLAN"],
    "undelete": ["", "{id} --confirm PLAN", "lost --confirm PLAN"],
    "move": [f"{{id}} {V} --to {to} --confirm PLAN" for to in ("novels", "poems", "machinery", "root")] + [f"{{id}} {V} --from club1 --to club2 --confirm PLAN"],
    "clone": [f"{{id}} {V} --to {to}" for to in ("novels", "poems", "club2", "machinery")] + [f"{{id}} {V} --to club2 --dry-run"],
    "remove-place": [f"{{id}} {V} --from {place} --confirm PLAN" for place in ("club2", "novels", "moulds")],
    "revision list": ["{id}"], "revision read": ["{rev} --html"], "revision restore": [f"{{rev}} {V} --drop-embeds --confirm PLAN"],
    "attachment list": ["{id}"], "attachment download": ["{att} --out {new}"], "attachment delete": [f"{{att}} {V} --confirm PLAN"],
    "attachment add": [f"{{id}} {V} --file {{file}}", f"{{id}} {V} --file {{file}} --title x.png --mime image/png", f"{{id}} {V} --file {{file}} --dry-run"],
    "template list": [""], "template read": ["{id}"], "template delete": [f"{{id}} {V} --confirm PLAN"],
    "template create": ["--title New --format markdown --body {file} --label a=b --home {id}", "--title New --home-below {id}", "--title New --inherit {id} --dry-run"],
    "template update": [f"{{id}} {V} --label a=b", f"{{id}} {V} --page Rain", f"{{id}} {V} --no-page", f"{{id}} {V} --title New", f"{{id}} {V} --body {{file}}", f"{{id}} {V} --remove-label old", f"{{id}} {V} --inherit tSpare", f"{{id}} {V} --no-inherit",
                        f"{{id}} {V} --home clubs", f"{{id}} {V} --remove-home novels", f"{{id}} {V} --home-below clubs", f"{{id}} {V} --remove-home-below series", f"{{id}} {V} --label a=b --dry-run"],
    "page list": [""], "page read": ["{id} --out {new}"], "page check": ["", "--page {id}"], "page publish": ["--confirm PLAN", "--page {id} --confirm PLAN"],
    "page update": [f"{{id}} {V} --file {{code}} --confirm PLAN", f"{{id}} {V} --file {{code}} --with-same --confirm PLAN"],
    "page create": ["{id} --confirm PLAN", "{id} --off --confirm PLAN"], "page refresh-fields": ["{id} --confirm PLAN"], "page register": ["late --note {id} --confirm PLAN"],
    "page render": ["Rain --off --confirm PLAN", "Rain --on {id} --confirm PLAN", "New --file {code} --title New --set a={id} --on {id} --confirm PLAN"],
    "page widget": ["Card --confirm PLAN", "Card --off --confirm PLAN", "New --file {code} --title New --set a={id} --uses el --confirm PLAN"],
    "source list": [""], "source read": ["{id} --out {new}"], "source add": ["{code} --confirm PLAN", "{code} --folder Inks --confirm PLAN"],
    "source update": [f"{{id}} {V} --file {{code}} --confirm PLAN", f"{{id}} {V} --replace e E --confirm PLAN"],
    "rules show": ["", "--file {rules}"], "rules create-copy": ["--confirm PLAN"], "backup": ["", "--name x"],
}
READS = {"types", "find", "read", "tree", "fetch", "revision list", "revision read", "attachment list", "attachment download", "template list", "template read", "rules show", "backup",
         "page list", "page read", "page check", "source list", "source read"}
OWN_AREA = {"template create", "template update", "template delete", "rules create-copy", "page update", "page publish", "page create", "page refresh-fields", "page register", "page render", "page widget",
            "source add", "source update"}  # the only way to change these notes, which every other command protects
CLOSED = '\n[protect.everything]\nreason = "closed"\nsubtrees = ["root"]\nblocks = ["create", "update", "title", "rename", "delete", "fields", "page"]\n'


def test_every_guarded_command_is_tried():
    assert set(GUARDED) == set(TRIES), "add the new command to TRIES"
    for name, parser in GUARDED.items():
        for a in parser._actions:
            if a.option_strings and not isinstance(a, argparse._HelpAction):
                assert any(o in t for o in a.option_strings for t in TRIES[name]), f"try {name} with {a.option_strings[0]}"


def full_library(command=""):
    """The library, with pages for the commands that need them, in which every note also has a revision and an attachment, one has two places, and one is deleted."""
    f = paged() if on_pages(command) else library()
    if on_pages(command):  # a list page that shows no fields yet
        f.add("h-list", "press", "List Page", type="code", content=sheet())
        f.add("s-list", "h-list", "List Script", type="code", content=script({"source": "novels", "fields": [], "dated": False}, f.text["ink-list"]))
        f.text["ledger"] = f.text["ledger"].replace('{"ids": {', '{"ids": {"js:list:novels": "s-list", "html:list:novels": "h-list", ')
    code = [i for i in f.n if on_pages(command) and within_pages(f, i)]  # has to stay as it is, or it would no longer be a page
    f.add("lost", "novels", "Lost")
    f.add("lost2", "lost", "Lost Too")
    f.delete_note("lost")
    f.place("memo", "club2")
    for i in list(f.n):
        f.attach(i, "label", "old")
        f.create_revision(i)
        f.text[i] += " now" if i not in code else ""
        f.create_attachment(i, "file", "text/plain", f"{i}.txt", "x")
    if code:  # something to publish
        f.text["ink-lib"] = "// new\n"
    f.writes = 0
    return f


def on_pages(command):
    return command.split(" ")[0] in ("page", "source")


def within_pages(f, i):
    """The only notes in the system area that the page commands may change."""
    return i == "ledger" or i in ("press", "inks") or any(within_pages(f, p) for p in f.n[i]["parentNoteIds"])


@pytest.fixture
def attempt(rules_path, tmp_path, monkeypatch, capsys):
    body = tmp_path / "body.md"
    body.write_text("plain", encoding="utf-8")
    code = tmp_path / "code.js"
    code.write_bytes(b"el('new');\n")
    page = tmp_path / "page.html"
    page.write_text('<script type="application/ld+json">{"@type": "Book", "name": "B", "description": "D"}</script>', encoding="utf-8")
    monkeypatch.setattr(rules_file, "parse", PARSE)

    def run(trilium, command, text, i):
        monkeypatch.setattr(EtapiClient, "from_env", classmethod(lambda cls: trilium))
        values = {"id": i, "version": version(trilium.get_note(i)), "file": shlex.quote(body.as_posix()), "page": shlex.quote(page.as_posix()), "code": shlex.quote(code.as_posix()), "new": shlex.quote((tmp_path / "new").as_posix()), "rules": shlex.quote(rules_path.as_posix()),
                  "title": shlex.quote(trilium.n[i]["title"]), "rev": next(r["revisionId"] for r in trilium.get_note_revisions(i)), "att": next(x["attachmentId"] for x in trilium.get_note_attachments(i))}
        argv = ["notes", *command.split(), *shlex.split(text.format(**values))]
        if "PLAN" in argv:  # always the last argument
            before = trilium.writes
            notes_cli.run(PARSER.parse_args(argv[:-2]))
            assert trilium.writes == before and not trilium.backups, "a preview changes nothing"
            argv[-1] = json.loads(capsys.readouterr().out).get("plan", "none")
        notes_cli.run(PARSER.parse_args(argv))
        assert json.loads(capsys.readouterr().out)
        if "--dry-run" in argv:
            assert not trilium.writes and not trilium.backups

    return run


def changed(before, after):
    return {i for i in {*before, *after} if before.get(i) != after.get(i)}


@pytest.mark.parametrize("command", GUARDED)
def test_guarded_commands_keep_to_the_rules(command, attempt, rules_path, monkeypatch):
    text = EXAMPLE.read_text(encoding="utf-8") + (PAGE_RULES if on_pages(command) else "")
    full = functools.partial(full_library, command)

    # rules that allow it: a command that changes notes does so here, or the checks below would prove nothing
    rules_path.write_text(text, encoding="utf-8")
    wrote = False
    for i in full().n:
        for t in TRIES[command]:
            trilium = full()
            before = trilium.state()
            attempt(trilium, command, t, i)
            wrote = wrote or bool(changed(before, trilium.state()))
        if wrote:
            break
    assert wrote == (command not in READS)

    # rules that protect every note, and no rules at all; the variable for raw writes makes no difference
    monkeypatch.setenv(RAW_WRITES, "1")
    trilium = full()
    before, targets = trilium.state(), list(trilium.n)
    for rules in (text + CLOSED, None):
        rules_path.write_text(rules, encoding="utf-8") if rules else rules_path.unlink()
        for i in targets if rules else targets[-3:]:
            for t in TRIES[command]:
                if "{rules}" in t and not rules:
                    continue
                attempt(trilium, command, t, i)
                now = trilium.state()
                if on_pages(command) and command in OWN_AREA and rules:
                    kept = {k for k in before if not within_pages(trilium, k) and k != "machinery"}
                    assert {k: now[k] for k in kept} == {k: before[k] for k in kept}, (t, i)
                    new = {k for k in now if k not in before}
                    assert all(within_pages(trilium, k) or k in kept for k in new if "Inks" not in t), (t, i)
                    trilium = full()
                elif command in OWN_AREA and rules:
                    outside = lambda state: {k: (*v[:4], [a for a in v[4] if a[1] not in ("child:template", "child:child:template")], v[5]) for k, v in state.items()
                                             if k != "machinery" and not {"machinery", "moulds"} & set(v[3])}
                    assert outside(now) == outside(before), (t, i)
                    trilium = full()
                else:
                    assert now == before, (t, i)
    assert command in ("backup", *OWN_AREA) or not trilium.backups
