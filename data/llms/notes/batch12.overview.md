# Batch 12 overview

**Themes:** Trilium database format specs for note types (links/embeds, mind maps, relation maps, saved searches, spreadsheets, text notes, web view/render/note map/plugins/icon packs/themes), the notes and branches tables, and the full option reference.

**Key facts:**
- Internal links have the form `#root/<path>/<noteId>`; only the last ID identifies the target (447).
- Mind maps store Mind Elixir 6.0.3 JSON; spreadsheets store Univer 1.6.3 workbooks wrapped in `{"version":1,"workbook":...}` (448, 452).
- Saved searches have empty content; the query is in `#searchString`, with `~ancestor`, `#orderBy`/`#orderDirection`, `#limit`, and bulk `#action` JSON labels (451).
- Text notes are HTML fragments; notes over 32,000 HTML characters become read-only by default unless `#autoReadOnlyDisabled` (453).
- Root note is `root` with branch `none_root`; `_hidden` has position 999999999; branchId = `parentNoteId_noteId` (454).
- Options reference targets v0.110.0 with `dbVersion` 249; deleted rows are erased after 604800 s (7 days) by default (455).
- `syncServerHost`, `syncProxy`, `syncServerTimeout` can be overridden by `config.ini` `[Sync]` or env vars like `TRILIUM_SYNC_SYNCSERVERHOST` (455).
- Custom themes are `text/css` code notes with `#appTheme=<id>`; `#appThemeBase` picks the base theme (449).