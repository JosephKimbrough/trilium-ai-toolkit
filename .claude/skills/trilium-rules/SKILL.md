---
name: trilium-rules
description: "Show and check the user's rules for their Trilium notes (trilium-rules.toml), back up Trilium, and make the note that keeps a copy of the rules. Use when a command was refused because of a rule, before changing the rules file, before changing several notes, when the user asks what agents may do, or when they ask for a backup."
---

# Rules and backups

Run from the toolkit root. `python` is `.venv/bin/python` on Linux and macOS, `.venv\Scripts\python` on Windows. Without a virtual environment, use Python 3.11 or later with `PYTHONPATH=src`. Each command prints JSON. `{"stopped": "..."}` with exit code 1 means it was refused or failed: tell the user the reason, don't work around it.

| Command | Does | Changes Trilium |
|---|---|---|
| `notes rules show` | Shows the rules and checks them against the notes | No |
| `notes backup` | Saves the rules to their note, then copies the database on the server | Only the rules copy |
| `notes rules create-copy` | Makes the note for the rules copy; needed once | Only with `--confirm` |

## Show and check

```bash
python -m trilium_ai_toolkit notes rules show
python -m trilium_ai_toolkit notes rules show --file DRAFT.toml
```

- `holds: false`: notes can be read but not changed until everything in `problems` is fixed.
- `warnings`: a rule names a label or note type that no note has, perhaps a typing mistake.
- `guidance`: the user's rules that need judgment. Follow them.

## Change the rules

1. Ask the user first. Never change a rule to get past a refusal.
2. Write the new version to a draft outside the repo, check it with `--file`, and show the user the change.
3. After they agree, edit `trilium-rules.toml`, run `rules show`, then `backup` to update the copy.

## Back up

```bash
python -m trilium_ai_toolkit notes backup --name before-retagging
```

- `--name`: a short reason in lowercase letters, digits and hyphens. A timestamp is added.
- `rulesCopy` says whether the copy was saved. A problem with the copy doesn't stop the backup.
- Restoring is the user's job. Never do it for them.

These commands back up by themselves, right before the change: a rename, delete, undelete, move, clone or `remove-place` that affects several notes; a change to a template in use; `field set`; deleting an attachment; `source add`; and every `page` command that changes something, except `page refresh-fields` and `page update` of a single page. The name is in `backup`. If the backup fails, nothing is changed. Make one yourself before a series of separate commands.

## What the rules cover

- Every `notes` command that changes something. `protect` names the operations: `create`, `update`, `title`, `rename`, `delete`, `fields` and `page`.
- `delete` also decides on `move`, `clone` and `remove-place`. `create` also decides on the place a note is moved, cloned or restored to.
- `update` also decides on restoring a revision, and on adding and deleting attachments.
- `fields` decides on `field set` for the fields a note defines. Nothing else about the note's protection does.
- `page` decides on `page create` and `page render` for the note that shows the page. Nothing else about the note's protection does.
- `pages` names the notes of the scripted pages. The `page` and `source` commands can change only those in the system area.
- `types.ID.record` makes a type a dated record: `create` and `update` make its title. With `day_type`, it goes under the note for its day and keeps that date.
- `types.ID.unique_in_parent`: titles of this type may come up again under another parent.
- `taxonomy` says what `category create` makes. `titles.taxonomy_labels` lists the levels, highest first.
- `types.ID.web` says what `fetch` looks for.
- The raw `etapi` commands check no rules, so they only read. `TRILIUM_RAW_WRITES=1` switches their writes on. Never set it to get past a refusal: tell the user what was refused, and use it only if they agree to that exact command.

## Make the note for the copy

```bash
python -m trilium_ai_toolkit notes rules create-copy                  # shows what would be made
python -m trilium_ai_toolkit notes rules create-copy --confirm PLAN   # makes it
```

1. Run without `--confirm`. Tell the user the title and place.
2. After they agree, rerun with the `plan` from the preview.
3. With their agreement, set `rules_copy` under `[areas]` in `trilium-rules.toml` to the ID in `created`.
4. Run `rules show`, then `backup`. The copy is for safekeeping only: nothing reads it back.
