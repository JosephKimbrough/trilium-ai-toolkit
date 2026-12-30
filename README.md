# trilium-ai-toolkit

Maintains [llms.txt](https://llmstxt.org/) files for the [Trilium Notes](https://github.com/TriliumNext/Trilium) documentation and hosts a library of Python tools and Copilot skills for working with Trilium.

## Layout

```
.github/skills/<skill>/SKILL.md   Copilot skills (thin: they call the package CLI)
src/trilium_ai_toolkit/           Python package (requires Python 3.11+, no runtime dependencies)
  docs/                           manifest, summaries, llms.txt / llms-full.txt builders, link checker
  etapi/                          ETAPI (REST API) client and CLI: reads, and raw writes if you allow them
  notes/                          guarded note commands: every change is checked against the user's rules
  cli.py                          python -m trilium_ai_toolkit {llms|etapi|notes} ... (also the `trilium-ai-toolkit` script)
data/llms/                        llms inputs: manifest, summaries.jsonl, config, intro/header, prompts, notes\n                                  (work/ is gitignored scratch space for summary refreshes)
dist/llms/                        outputs: llms.txt, llms-full.txt (generated, committed)
tests/                            pytest
Trilium/                          upstream clone (gitignored)
```

## Setup

```powershell
git clone https://github.com/TriliumNext/Trilium.git Trilium   # if missing
python -m venv .venv
.venv\Scripts\pip install -e .[dev]
.venv\Scripts\python -m pytest
```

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
| `types`, `find`, `read` | List note types; find and read notes |
| `create`, `update`, `rename`, `delete` | Work on notes |
| `undelete` | Restore a deleted note and what was deleted with it. Without an ID, list what can be restored |
| `move`, `clone`, `remove-place` | Put a note under another parent, show it in a second place as well, or take it out of a place (never its last) |
| `revision list`, `read`, `restore` | See earlier versions, and bring back an earlier text. The current text is kept as a revision |
| `attachment list`, `download`, `add`, `delete` | Work with the files and images of a note |
| `template list`, `read`, `create`, `update`, `delete` | Work with templates |
| `rules show`, `create-copy`; `backup` | See below |

- **Previews:** commands that can lose something show what would happen and print a `plan`. Run them again with `--confirm PLAN` to go ahead. `create`, `update`, `clone`, `attachment add` and the template commands have `--dry-run`.
- **Stale edits:** changing a note needs the `--version` from the last read, and stops if the note changed since.
- **Automatic backups:** a command that changes several notes, changes a template in use or deletes an attachment first backs up the database, and changes nothing if that fails. The name starts with `backup-before-`. They add up on the server, so remove old ones now and then.
- **Moving:** what can't be deleted can't be moved, cloned or taken out of a place either. The new place has to give out the note's type.
- **Undelete:** works until Trilium erases the note (after 7 days by default), and only if the note it was under still exists.
- **Restoring a text** that shows files or images of its own isn't possible through the API; do that in Trilium.
- Converting Markdown needs the optional packages: `pip install -e .[markdown]`.

### Raw commands (`etapi`)

`etapi` has `search`, `note`, `revision`, `branch`, `attribute`, `attachment`, `calendar` and `backup`; `etapi --help` lists them all. Reading always works.

Everything else is refused unless the environment variable `TRILIUM_RAW_WRITES` is `1`. The `calendar` commands are included, because Trilium creates the note if there is none. Set the variable for a single command, not in your profile:

```powershell
$env:TRILIUM_RAW_WRITES = 1; .venv\Scripts\python -m trilium_ai_toolkit etapi calendar day 2026-01-31; Remove-Item Env:TRILIUM_RAW_WRITES
```

```bash
TRILIUM_RAW_WRITES=1 python -m trilium_ai_toolkit etapi calendar day 2026-01-31
```

The lock is in `EtapiClient`, so it holds for Python scripts too. It guards against mistakes: a program that has the token can still get around it.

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
| [trilium-llms](.github/skills/trilium-llms/SKILL.md) | Rebuild and refresh the llms files, including LLM re-summarization of changed pages |
| [trilium-etapi](.github/skills/trilium-etapi/SKILL.md) | Search, read and export notes on a Trilium server, and change them within your rules |
| [trilium-rules](.claude/skills/trilium-rules/SKILL.md) | Show and check the rules, and back up |

## Configuration and secrets

ETAPI tools read `TRILIUM_URL` (default `http://localhost:8080`) and `TRILIUM_ETAPI_TOKEN` (create one in Trilium under Options -> ETAPI) from the environment. Set them in your shell profile; never pass the token as an argument or commit it. `TRILIUM_WORKSPACE` and `TRILIUM_DOCS` override the workspace root and the upstream docs location (default `Trilium/docs`). `TRILIUM_RAW_WRITES=1` allows raw writes. Even then, raw delete, overwrite and import commands do a dry run unless given `--yes`.
