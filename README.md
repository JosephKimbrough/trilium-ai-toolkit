# trilium-ai-toolkit

Maintains [llms.txt](https://llmstxt.org/) files for the [Trilium Notes](https://github.com/TriliumNext/Trilium) documentation and hosts a library of Python tools and Copilot skills for working with Trilium.

## Layout

```
.github/skills/<skill>/SKILL.md   Copilot skills (thin: they call the package CLI)
src/trilium_ai_toolkit/           Python package (requires Python 3.11+, no runtime dependencies)
  docs/                           manifest, summaries, llms.txt / llms-full.txt builders, link checker
  etapi/                          ETAPI (REST API) client and CLI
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

The `etapi` group also has `note`, `revision`, `branch`, `attribute`, `attachment` and `calendar` subcommands; run `etapi --help` for the full list.

The `notes` group (`types`, `find`, `read`, `create`, `update`, `rename`, `delete`, `template`, `rules`, `backup`) checks every change against your rules file. Converting Markdown needs the optional packages: `pip install -e .[markdown]`.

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

Refreshing the llms files: run `manifest`, then `status`; if pages need summaries, `plan` writes batch files, an LLM summarizes them using `data/llms/prompts/summarize.md`, `merge` ingests the results, and `build` regenerates the outputs.
## Skills

| Skill | Purpose |
|---|---|
| [trilium-llms](.github/skills/trilium-llms/SKILL.md) | Rebuild and refresh the llms files, including LLM re-summarization of changed pages |
| [trilium-etapi](.github/skills/trilium-etapi/SKILL.md) | Search, read, create, edit, organize, export/import and back up notes on a Trilium server |

## Configuration and secrets

ETAPI tools read `TRILIUM_URL` (default `http://localhost:8080`) and `TRILIUM_ETAPI_TOKEN` (create one in Trilium under Options -> ETAPI) from the environment. Set them in your shell profile; never pass the token as an argument or commit it. `TRILIUM_WORKSPACE` and `TRILIUM_DOCS` override the workspace root and the upstream docs location (default `Trilium/docs`). Delete, overwrite and import commands do a dry run unless given `--yes`.
