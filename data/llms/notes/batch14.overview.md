# Trilium v0.105.0 – v0.109.0 overview

Recent development turns text notes into a block editor (transclusion, excerpts, block references, columns), expands collections (Kanban, calendar, geo map, Presentation, Task List), adds new note types and inputs (Handwriting, tablets, E-ink, mobile apps), deepens AI/MCP integration, and hardens security across sync, sign-in and sharing.

## Breaking changes and migration notes

- MCP requires authentication; general HTML preservation in text notes off by default; `<div>`s unwrapped; single-tilde Markdown strikethrough dropped; ARM64 Docker image on Debian 13 (v0.105.0).
- Server entry point is `main.mjs` (ESM); `cheerio` no longer bundled; `#label=value` is strict full-value equality (v0.106.0).
- Old layout removed; multi-level `#sorted` must prefix labels with `#`; `POST /etapi/auth/login` requires a TOTP code when TOTP is enabled; Docker image can run as non-root (v0.107.0).
- `--background-material` CSS variable and `setBackgroundMaterial()`/`setVibrancy()` removed (v0.108.0).
- Docker volumes must mount at `/home/node/trilium-data`, not `/home/node/.local/share/trilium-data` (v0.108.1/v0.109.0).
- `#reminder`/`#due` labels define reminders; code blocks lose `hljs` classes and some languages' highlighting; Android 8.0+ required (v0.109.0).

## Sync/database compatibility

- v0.107.0: sync protocol 41, database 242. v0.109.0: sync protocol 42, database 249. Update server and all clients together; migrated databases can't be opened by older versions.
- v0.108.1 syncs with v0.108.0.

## Notable new features

- Encrypted backups and restore, content manager, in-editor LLM (v0.105.0).
- `~template:newNoteDefaultParent` (v0.106.0).
- AI tool-call approval (v0.107.0).
- Handwriting notes, Vim mode, collapsible headings, stable Android app (v0.108.0).
- Notifications, reminders, Task List, `trilium://` links, ETAPI notifications (v0.109.0).
