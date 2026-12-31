# trilium-ai-toolkit

Maintains [llms.txt](https://llmstxt.org/) files for the [Trilium Notes](https://github.com/TriliumNext/Trilium) documentation and hosts a library of Python tools and agent skills for working with Trilium.

## Layout

```
CLAUDE.md                         instructions for agents
.claude/skills/<skill>/SKILL.md   skills for Claude Code and GitHub Copilot (thin: they call the package CLI)
.claude/settings.json             permission rules for Claude Code
docs/tasks/                       what to read before certain tasks
src/trilium_ai_toolkit/           Python package (requires Python 3.11+, no runtime dependencies)
  docs/                           manifest, summaries, llms.txt / llms-full.txt builders, link checker
  etapi/                          ETAPI (REST API) client and CLI: reads, and raw writes if you allow them
  notes/                          guarded note commands: every change is checked against the user's rules
  cli.py                          python -m trilium_ai_toolkit {llms|etapi|notes} ... (also the `trilium-ai-toolkit` script)
data/llms/                        llms inputs: manifest, summaries.jsonl, config, intro/header, prompts, notes
                                  (work/ is gitignored scratch space for summary refreshes)
dist/llms/                        outputs: llms.txt, llms-full.txt (generated, committed)
tests/                            pytest; live.py tries the commands on a real server
Trilium/                          upstream clone (gitignored)
```

## Setup

```powershell
# Windows
python -m venv .venv
.venv\Scripts\pip install -e .[markdown,web,dev]
.venv\Scripts\python -m pytest
```

```bash
# Linux and macOS
python3 -m venv .venv
.venv/bin/pip install -e '.[markdown,web,dev]'
.venv/bin/python -m pytest
```

- `git clone https://github.com/TriliumNext/Trilium.git Trilium` is only needed to refresh the llms files.
- A virtual environment works only on the system that made it. If Linux and Windows use the same folder, give Windows another one: `python -m venv .venv-windows`. Or use its own Python with `$env:PYTHONPATH = "src"`.
- If Debian or Ubuntu says that `ensurepip` is not available, install `python3-venv` first.

The examples below are for Windows. On Linux and macOS, write `.venv/bin/python`.

## Usage

```powershell
.venv\Scripts\python -m trilium_ai_toolkit llms manifest     # rebuild data/llms/manifest.json from Trilium/docs
.venv\Scripts\python -m trilium_ai_toolkit llms status       # pages whose summary is missing, outdated or orphaned (--strict: exit 1 if any)
.venv\Scripts\python -m trilium_ai_toolkit llms plan         # write batches of pages to (re)summarize into data/llms/work (--batch-size N, default 40)
.venv\Scripts\python -m trilium_ai_toolkit llms merge        # merge data/llms/work/batch*.jsonl into summaries.jsonl and prune orphans
.venv\Scripts\python -m trilium_ai_toolkit llms build        # rebuild dist/llms/llms.txt and llms-full.txt (--only llms|full)
.venv\Scripts\python -m trilium_ai_toolkit llms check-links   # verify every link in llms.txt (or a given file)
.venv\Scripts\python -m trilium_ai_toolkit etapi app-info    # check the Trilium server connection
.venv\Scripts\python -m trilium_ai_toolkit etapi search "#todo" --brief
```

There are two groups of commands for notes:

| Group | Reads | Changes notes |
|---|---|---|
| `notes` | Yes | Yes, after checking each change against your [rules file](#rules-file) |
| `etapi` | Yes | Only with `TRILIUM_RAW_WRITES=1`, because it checks no rules |

### Guarded commands (`notes`)

| Command | Does |
|---|---|
| `types`, `tree` | List note types with their meaning and fields; print the note tree as it is now |
| `find`, `read` | Find and read notes |
| `fetch` | Read a web page about something, such as a recipe or a book, for `create` or `update` |
| `create`, `update`, `rename`, `delete` | Work on notes |
| `undelete` | Restore a deleted note and what was deleted with it. Without an ID, list what can be restored |
| `move`, `clone`, `remove-place` | Put a note under another parent, show it in a second place as well, or take it out of a place (never its last) |
| `revision list`, `read`, `restore` | See earlier versions, and bring back an earlier text. The current text is kept as a revision |
| `attachment list`, `download`, `add`, `delete` | Work with the files and images of a note |
| `template list`, `read`, `create`, `update`, `delete` | Work with templates |
| `category create` | Make a place that holds other notes, such as a category |
| `field set` | Add a field to the notes under a collection, or change one, such as its choices |
| `page list`, `read`, `check`, `update`, `publish`, `create`, `refresh-fields`, `register`, `render`, `widget` | Work with [scripted pages](#scripted-pages) |
| `source list`, `read`, `add`, `update` | Work with the code that scripted pages share |
| `rules show`, `create-copy`; `backup` | See below |

- **Previews:** commands that can lose something show what would happen and print a `plan`. Run them again with `--confirm PLAN` to go ahead. `create`, `update`, `clone`, `attachment add` and the template commands have `--dry-run`.
- **Stale edits:** changing a note needs the `--version` from the last read, and stops if the note changed since.
- **Automatic backups:** a command that changes several notes, changes a template in use, sets a field or deletes an attachment first backs up the database, and changes nothing if that fails. The name starts with `backup-before-`. They add up on the server, so remove old ones now and then.
- **Moving:** what can't be deleted can't be moved, cloned or taken out of a place either. The new place has to give out the note's type.
- **Undelete:** works until Trilium erases the note (after 7 days by default), and only if the note it was under still exists.
- **Restoring a text** that shows files or images of its own isn't possible through the API; do that in Trilium.
- Converting Markdown needs optional packages: `pip install -e .[markdown]`. So does reading recipes from pages that don't describe them in their data: `pip install -e .[web]`. For both: `pip install -e .[markdown,web]`.

#### Dated records

For readings, sets, visits and the like: one note each, as many a day as needed, with the values in fields. The type's `record` setting in the rules file says which fields hold the date and time, how the title is made (`2026-01-31 07:45`), and which values it needs.

```bash
python -m trilium_ai_toolkit notes create --type diary --set rain=2                        # now
python -m trilium_ai_toolkit notes create --type diary --date 2026-01-31 --set rain=2      # time unknown: the title is only the date
python -m trilium_ai_toolkit notes update ID --version V --set hour=21:10                  # the title follows
```

- Two records with the same title are refused, wherever they are, and the title comes from the moment. Set `unique_in_parent` for the type if its titles only have to be unique under one parent. Only then may the title leave out `{date}`.
- A title of your own is refused.
- If you change a date or time in Trilium itself, the title doesn't follow. The next `notes update` of that note corrects it.

##### Records under a day

With `day_type`, a record goes under the note for its day, such as `2026-01-31 Birds > Wren 08:15`:

- `create` finds the day by its date. If there is none, it makes one and reports it in `alsoCreated`. If the record can't be saved, the new day is removed again.
- A record always has the date of its day. To change it, `move` the record to the other day: the preview shows the new date. `update` refuses another date, and so does a day that has records.
- The folder gives new days their template (`template create --home ID`), and the days theirs to the notes under them (`template create --home-below ID`). Days that exist already don't change.
- `types` and `tree` count the days instead of listing them.

#### Categories

`notes category create --title T --level LABEL --under ID` makes a note for one level of your taxonomy, and labels it. The levels are `titles.taxonomy_labels` in the rules file, highest first; `[taxonomy]` says which note type a new one starts as. `--label` adds others, such as `iconClass`.

#### Web pages

`notes fetch URL` prints a title, fields and a file with the text. It never changes Trilium. Say what the page is for with `--type NAME`, or with `--for ID`: a place that gives out a type, or an existing note to fill in.

The type's `web` setting says which kind of [schema.org](https://schema.org) data to look for and which field each detail goes in. A page without such data can't be read, except for recipes. Use `--html FILE` for a page saved from a browser.

#### Fields

`notes field set ID NAME` defines a field on a note that gives out a note type. It refuses if a value that exists doesn't fit. `protect` can block it with the operation `fields`.

#### Scripted pages

A scripted page is a render note that shows a script. The script starts with a settings line (`const CFG = {...};`), then has the shared library, then the page's own code. A JSX page or widget has only its settings line and its own code.

- **A page's own code** exists only in Trilium. Save it with `page read PAGE --out FILE`, edit the file, and put it back with `page update PAGE --version V --file FILE`.
- **Shared code** (library, style sheet, and the code of list and folder pages) is in plain text notes, which Trilium never runs. `source update` changes one and lists the pages that use it. `page publish` then updates those pages.
- **`page create ID`** gives a category its first page. `--off` shows the table or folder again.
- **`page refresh-fields PAGE`** has a list page show the fields its category has now. Use it after `field set`; `page check` lists the pages that need it in `fieldsBehind`.
- **`page render`** shows a JSX page on a note, or switches back. **`page widget`** switches a widget on or off. Both can also make a new one. A new widget from a `.jsx` file is a JSX widget: it gets no shared code and takes no `--uses`.
- **`page register`** adds a page that you made in Trilium to the manifest.

What to know:

- The settings line stays as it is, and a page where it is missing or wrong is refused. Only `page refresh-fields` changes it, and only the list of fields in it: new fields come last, and the order of the others stays.
- To update shared code, the toolkit has to recognize the old version in each page. It compares with the revisions of the source, so a page whose shared part was edited by hand is refused.
- `page update`, `page refresh-fields` and `source update` keep the old text as a revision. The other commands back up first.
- `page publish` leaves switched-off widgets alone unless you name them with `--page`.
- Nothing here runs a script to test it. Look at the page in Trilium afterwards.
- Set `[pages]` in the rules file first. `source add FILE... --folder TITLE` works without it, and makes the notes that go in it.

### Raw commands (`etapi`)

`etapi` has `search`, `note`, `revision`, `branch`, `attribute`, `attachment`, `calendar` and `backup`; `etapi --help` lists them all. Reading always works.

Everything else is refused unless the environment variable `TRILIUM_RAW_WRITES` is `1`. The `calendar` commands are included, because Trilium creates the note if there is none. Set the variable for a single command, not in your profile:

```powershell
$env:TRILIUM_RAW_WRITES = 1; .venv\Scripts\python -m trilium_ai_toolkit etapi calendar day 2026-01-31; Remove-Item Env:TRILIUM_RAW_WRITES
```

```bash
TRILIUM_RAW_WRITES=1 python -m trilium_ai_toolkit etapi calendar day 2026-01-31
```

The lock is in `EtapiClient`, so it holds for Python scripts too.

### What protects your notes, and what doesn't

| Guard | Works for |
|---|---|
| The rules file, checked by every `notes` command | Every agent and person |
| The lock on raw writes | Every agent and script that uses this toolkit |
| Permission rules in `.claude/settings.json` | Claude Code, when it starts in this folder |

The permission rules make Claude Code ask before it confirms a delete, uses raw writes, touches the rules file or runs the live test. A preview of a delete doesn't ask. They block any command that names `trilium-data` or the token, and calls to the API with `curl` and the like.

**All of this guards against mistakes, not against intent.** An agent that has the token and a shell can still get around it: with a script of its own, for example, because a permission rule only sees the text of the command. For a hard limit, don't give the agent the token.

### Live test

`tests/live.py` runs the guarded commands on your real server. It needs the optional packages.

```powershell
.venv\Scripts\python tests/live.py            # one run
.venv\Scripts\python tests/live.py --clean    # show what an interrupted run left behind; add --yes to remove it
```

- It works only inside a new note at the top of your tree, which it removes at the end, also after a failure. It has rules of its own and never opens yours.
- It can't change another note: its rules cover only that note, and every write to a note that it didn't make is refused. It also compares all your notes before and after, so don't edit notes meanwhile.
- **It leaves behind:** one backup, `backup-toolkit-live-test.db`, which the next run replaces, and the deleted test notes until Trilium erases them. It also adds to Trilium's recent changes. `undelete` sees only the last 500 of those, so notes that you deleted earlier can drop off its list. If you want any of them back, restore them first.

### Upgrading from 0.5

A rules file for 0.5 stays valid and means the same. Two things can break:

- **Skills** are only in `.claude/skills`, which GitHub Copilot reads as well. `trilium-etapi` is now `trilium-notes`, and `trilium-pages` is new.
- **Options have to be written in full.** `--conf` for `--confirm` no longer works, because the permission rules look for the full word.

### Upgrading from 0.4

Nothing breaks: a rules file for 0.4 stays valid and means the same. The new operation `page` isn't blocked by existing `protect` rules. Add it to `blocks` where you want it.

### Upgrading from 0.3

Nothing breaks: a rules file for 0.3 stays valid and means the same. Two things look different:

- `types` no longer lists a home that is itself a note of another type, such as a day. It counts them in `homesOfType`.
- `category create` takes `titles.taxonomy_labels` as the order of the levels, so put the highest first.

### Upgrading from 0.2

- The `daily_log` setting is gone, and a rules file that still has it is invalid, so notes can't be changed until you replace it with `record`. The values are then only in fields; there is no table and nothing to sync. Convert existing notes first if their table has something the fields don't.
- The new operation `fields` isn't blocked by existing `protect` rules. Add it to `blocks` where you want it.
- `types` marks fields that take several values or a number of decimals, as in `text, several values`.

### Upgrading from 0.1

- Raw writes, including `etapi backup` and `etapi calendar`, now need `TRILIUM_RAW_WRITES=1`.
- `etapi backup NAME` adds a timestamp to the name, and takes only lowercase letters, digits and hyphens.
- Scripts that write with `EtapiClient` need the variable too.

### Rules file

`trilium-rules.toml`, in the toolkit root, says which notes are protected, which titles have to be unique, what each note type needs, and what else agents should know. It is personal, so git ignores it. Copy `trilium-rules.example.toml` to start.

```powershell
.venv\Scripts\python -m trilium_ai_toolkit notes rules show                 # show the rules and check them against your notes
.venv\Scripts\python -m trilium_ai_toolkit notes rules show --file DRAFT    # check a draft first
.venv\Scripts\python -m trilium_ai_toolkit notes rules create-copy          # once: make the note that backups save the rules to
.venv\Scripts\python -m trilium_ai_toolkit notes backup --name before-x     # save the rules copy, then back up the database
```

- While the file is missing, invalid, or names a note that doesn't exist, notes can be read but not changed.
- A refusal ends with the rule behind it, such as `(rule protect.tables)`.
- The copy in Trilium is for safekeeping only. Nothing reads it back.
- `etapi` commands don't check the rules, and `etapi backup` doesn't save the copy.
- Automatic backups save the copy too.

### Refreshing the llms files

Run `manifest`, then `status`; if pages need summaries, `plan` writes batch files, an LLM summarizes them using `data/llms/prompts/summarize.md`, `merge` ingests the results, and `build` regenerates the outputs.

## Skills

| Skill | Purpose |
|---|---|
| [trilium-notes](.claude/skills/trilium-notes/SKILL.md) | Find, read and change notes, templates, fields and categories within your rules; save web pages; raw reads |
| [trilium-pages](.claude/skills/trilium-pages/SKILL.md) | Work with scripted pages, widgets and the code they share |
| [trilium-rules](.claude/skills/trilium-rules/SKILL.md) | Show and check the rules, and back up |
| [trilium-llms](.claude/skills/trilium-llms/SKILL.md) | Rebuild and refresh the llms files, including LLM re-summarization of changed pages |
| [google-calendar-scheduler](.claude/skills/google-calendar-scheduler/SKILL.md) | Create, change and delete Google Calendar events, each recorded in a note |

## Configuration and secrets

ETAPI tools read `TRILIUM_URL` (default `http://localhost:8080`) and `TRILIUM_ETAPI_TOKEN` (create one in Trilium under Options -> ETAPI) from the environment. Set them in your shell profile; never pass the token as an argument or commit it. `TRILIUM_WORKSPACE` and `TRILIUM_DOCS` override the workspace root and the upstream docs location (default `Trilium/docs`). `TRILIUM_RAW_WRITES=1` allows raw writes. Even then, raw delete, overwrite and import commands do a dry run unless given `--yes`.
