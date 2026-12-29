---
name: trilium-etapi
description: Read and change notes in a running Trilium Notes server through ETAPI (its REST API). Use when asked to search, read, create, edit, organize, tag, attach files to, export, import, or back up Trilium notes, or to get today's journal/inbox note.
---

# trilium-etapi

Talks to a Trilium server through ETAPI with `trilium_ai_toolkit.etapi` (standard library only). Run from the workspace root:

```powershell
.venv\Scripts\python -m trilium_ai_toolkit etapi <resource> <action> [args]   # JSON on stdout
```

Add `--help` at any level for every option. API spec: `Trilium/apps/server/src/assets/etapi.openapi.yaml`.

## Configuration and secrets

- `TRILIUM_URL`: server address, default `http://localhost:8080`. A trailing `/etapi` is optional.
- `TRILIUM_ETAPI_TOKEN`: created by the user in Trilium under Options -> ETAPI.
- The user sets both in their own shell or profile. **Never** read, echo, print or log the token, never pass it as an argument, and never write it to a file. If it is missing, the command says so; ask the user to set it.
- Check the connection first with `etapi app-info`.

## Destructive actions need `--yes`

`note delete`, `note set-content`, `note import`, `branch delete`, `attribute delete`, `attachment delete` and `attachment set-content` do a **dry run** unless `--yes` is passed. The dry run prints `{"dryRun": true, "wouldDo": ...}` (naming the note) and exits with code 2. Show the `wouldDo` text to the user and get explicit confirmation **before** re-running with `--yes`. Deleting a note's last branch deletes the note. Deleted notes can be restored with `note undelete`.

## Commands

| Task | Command |
|---|---|
| Server info | `etapi app-info` |
| Search | `etapi search "<query>" [--ancestor ID] [--depth eq1] [--order-by title] [--desc] [--limit N] [--fast] [--archived] [--brief]` |
| Read note metadata | `etapi note get ID` (title, type, mime, attributes, parent/child IDs) |
| Read content | `etapi note content ID [--out FILE]` |
| Create | `etapi note create --parent ID --title T [--type text] [--content HTML \| --content-file F] [--mime M] [--position N]` |
| Rename / retype | `etapi note update ID [--title T] [--type T] [--mime M]` |
| Replace content | `etapi note set-content ID (--text HTML \| --file F) --yes` |
| Delete / restore | `etapi note delete ID --yes` / `etapi note undelete ID` |
| Revisions | `etapi note snapshot ID`, `etapi note revisions ID`, `etapi revision content REV_ID` |
| Recent changes | `etapi note history [--ancestor ID]` |
| Export / import ZIP | `etapi note export ID --out x.zip [--format html\|markdown\|share]`, `etapi note import PARENT --file x.zip --yes` |
| Labels / relations | `etapi attribute create --note ID --type label --name todo [--value V] [--inheritable]`, `attribute update ATTR_ID --value V`, `attribute delete ATTR_ID --yes` |
| Clone / move | `etapi branch create --note ID --parent P [--prefix X]`; to move, create the new branch and then `branch delete OLD_BRANCH_ID --yes` |
| Reorder | `etapi branch update BR_ID --position 15`, then `etapi note reorder PARENT_ID` |
| Attachments | `etapi attachment create --owner ID --mime application/pdf --title r.pdf --file r.pdf`, `note attachments ID`, `attachment content ATT_ID --out F` |
| Journal | `etapi calendar day 2026-12-29` (also `inbox`, `week-first-day`, `week 2026-W52`, `month 2026-12`, `year 2026`); created if missing |
| Backup | `etapi backup NAME` (writes `backup-NAME.db` on the server) |

## Tips

- Use `"root"` as the note ID of the tree root.
- Text note content is HTML (CKEditor). Read it before rewriting and keep the structure.
- Search syntax: `#label`, `#label=value`, `note.title *=* abc` (contains; `=*` starts with, `*=` ends with), `~author.title *=* Tolkien`, `#dateNote >= TODAY-30`, `note.isEditedOn(TODAY-6 -> TODAY)`, fulltext words, `AND`/`OR` and parentheses. Details: the Search page listed in `dist/llms/llms.txt`.
- Protected notes come back as `[protected]` and can't be changed through ETAPI.
- Errors go to stderr as `{"error": {"status", "code", "message"}}` with exit code 1. `status: 0` means the server could not be reached.

## Python use

```python
from trilium_ai_toolkit.etapi import EtapiClient, EtapiError
c = EtapiClient.from_env()
for n in c.search_notes("#todo", limit=20)["results"]:
    print(n["noteId"], n["title"])
note = c.create_note("root", "Meeting notes", content="<p>Agenda</p>")["note"]
c.create_attribute(note["noteId"], "label", "meeting")
```
