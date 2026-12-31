# CLAUDE.md

Tools and skills for working with a Trilium Notes server, and for keeping the `llms.txt` files of its documentation.

This file is public and holds for everyone. What a user wants for their own notes is in `trilium-rules.toml`, which git ignores.

## Work with notes

1. **Start with the user's rules.** Run `notes rules show` before the first task with notes in a session. Follow every line of its `guidance`.
2. **Change notes only with the `notes` commands.** They check each change against the rules. The `etapi` commands check nothing, so they only read.
3. **Never call the API directly**, with `curl`, `Invoke-RestMethod` or a script of your own.
4. **Never read or change Trilium's data folder**, usually `trilium-data`. It holds the live database.
5. **If no command does the job, stop and say so.** Suggest a new command or a change to one. Never work around a refusal.
6. **Get the user's agreement to a preview** before you confirm it. A permission prompt is not that agreement.
7. **Never print the token** (`TRILIUM_ETAPI_TOKEN`), pass it as an argument or write it to a file.

## Run it

From this folder:

| System | Command |
|---|---|
| Linux, macOS | `.venv/bin/python -m trilium_ai_toolkit notes ...` |
| Windows | `.venv\Scripts\python -m trilium_ai_toolkit notes ...` |

Without a virtual environment, use Python 3.11 or later with `PYTHONPATH=src`. A virtual environment works only on the system that made it: see Setup in the README.

## Skills

| Skill | For |
|---|---|
| `trilium-notes` | Notes, web pages, templates, fields and categories |
| `trilium-pages` | Scripted pages, widgets and the code they share |
| `trilium-rules` | The rules, and backups |
| `trilium-llms` | The `llms.txt` files |
| `google-calendar-scheduler` | Google Calendar events, each recorded in a note |

They are only in `.claude/skills`, which GitHub Copilot reads too. Don't make a second copy.

## Task references

Before a task in this table, read its file and then every document that file names, in order, before anything else.

| Task | File |
|---|---|
| Frontend scripts, widgets, Preact, page scripts | `docs/tasks/frontend-scripts.md` |

## Change the toolkit

- Run the tests after each change: `python -m pytest -q`. They use an in-memory Trilium and never reach a server.
- A new command or option has to be added to `tests/test_every_command.py`, and to exactly one skill.
- After changing a command that writes, offer to run `tests/live.py`. It works on the user's real server, in a note of its own that it removes. **Ask before every run.**
- The code has to run on Linux and Windows.
- Changing `trilium-rules.toml` needs the user's agreement to the exact change. The trilium-rules skill says how.

## Private data

- **Nothing personal goes in a committed file**: no titles, note IDs, field names, paths or page code of a user, also not in tests and examples. Make them up.
- Keep exports, drafts, page code and other temporary files outside this folder.
- Don't commit or push unless asked.

## What this can't stop

The rules, the lock on raw writes and the permission rules in `.claude/settings.json` guard against mistakes. An agent that has the token and a shell can still get around all of them.
