---
name: trilium-pages
description: "Read, change, publish and create the scripted pages in the user's Trilium: render notes that show a script or JSX, widgets, and the library and style sheet they share. Use to edit a page or its styles, check whether pages are up to date, give a category a page, show a new field on a list page, or switch a page or widget on or off."
---

# Work with scripted pages

Run from the toolkit root. `python` is `.venv/bin/python` on Linux and macOS, `.venv\Scripts\python` on Windows. Write each command as `python -m trilium_ai_toolkit notes ...`. It prints JSON. `{"stopped": "..."}` means it was refused or failed: tell the user the reason; don't work around it.

**Before you write or change any script**, read `docs/tasks/frontend-scripts.md` and what it names. Before you build a page, read how an existing one is made, and follow it. Run `notes rules show` first if you haven't: its `guidance` can hold the user's own rules for pages.

| Task | Command |
|---|---|
| See the pages, check them | `notes page list`, `notes page check` |
| Change one page | `notes page read PAGE --out F`, `notes page update PAGE --version V --file F` |
| Change shared code | `notes source list`, `notes source read SOURCE --out F`, `notes source update SOURCE --version V --file F` |
| Bring pages up to date with the shared code | `notes page publish [--page P]` |
| Give a category a page, or go back to its table or folder | `notes page create ID`, `notes page create ID --off` |
| Show a new or changed field on a list page | `notes page refresh-fields PAGE`, after the field was set |
| Show a JSX page, or what was there before | `notes page render NAME`, `notes page render NAME --off` |
| Switch a widget on or off | `notes page widget NAME`, `notes page widget NAME --off` |
| Add a page that the user made in Trilium | `notes page register NAME --note ID` |
| Put a new shared file in Trilium | `notes source add FILE [--folder TITLE]` |

## Change a page

1. Read its code to a file outside the repo, and edit that. Leave its settings line (`CFG`) out: the page keeps the one it has.
2. Run `update` without `--confirm`. Show the user the result, and check that it names only the pages you expect.
3. After they agree, rerun with `--confirm PLAN`.
4. Ask the user to reload Trilium and look. Nothing here runs a script to test it.

- The code of a page exists only in Trilium. The old code is kept as a revision, which trilium-notes can list and read. To go back, put the old code in a file and use `update` again.
- `sameCodeNotChanged` lists other pages with the same code. Ask whether to change those too (`--with-same`).
- Helpers and styles that several pages use belong in the shared code. A change to it reaches the pages only with `publish`.
- A page that was edited by hand in its shared part is refused. Ask the user what to do with that edit.

## Know this

- A new JSX page or widget needs `--file`, `--title` and `--set NAME=ID`; a JSX page also `--on ID`. A widget is JSX when its file ends in `.jsx`. JSX pages and widgets stand alone: they get no shared code and take no `--uses`.
- A dashboard or a part of one is always JSX: see `docs/tasks/frontend-scripts.md`.
- If a JSX page shows nothing, JSX may have to be switched on in Trilium under Options → Code Notes.
- A widget draws on top of notes and never changes them. It doesn't appear in exports or shared pages.
- A page that makes notes doesn't check the user's rules. If a rule changes, look for pages that make the same notes.
