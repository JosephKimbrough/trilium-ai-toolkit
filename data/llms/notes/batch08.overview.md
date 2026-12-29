# Batch 08 overview

**Themes:** Developer Guide internals — environment setup and pnpm monorepo structure, architecture (Becca/Froca/Shaca caches, entities, backend/frontend services, security), per-table database schema reference, building/Docker/releasing, dependency notes (better-sqlite3, CKEditor, ZIP libraries), i18n, adding note types and options, share subsystem, trilium:// app links, notification channels, and the sync protocol (content hashing, tombstones). Plus the AGPL-3.0 license.

**Key facts:**
- Dev server runs via `pnpm server:start` on port 8080; custom port via `TRILIUM_PORT`; safe mode via `TRILIUM_SAFE_MODE=1` (idx 352).
- Sync protocol version is 42; login is HMAC-SHA256 of a timestamp with the document secret, rejected if clocks differ by >5 minutes (idx 402).
- Auto-sync runs 5 s after start then every 60 s; `syncServerTimeout` defaults to 120 s; conflicts are last-write-wins per row (idx 402).
- Deleted rows are erased after 7 days by default (`eraseEntitiesAfterTimeInSeconds`); entity-change tombstones are never collected (idx 402, 404).
- New options need `OptionDefinitions`, `defaultOptions` and `ALLOWED_OPTIONS` entries (idx 398).
- Server sessions are stored in the SQLite `sessions` table with a 7-day cookie; protected session default timeout 10 minutes (idx 348).
- Docker images publish to `ghcr.io/triliumnext/trilium` and Docker Hub `triliumnext/trilium` (tags `main`, `v<version>`, `stable`, `latest`) (idx 354).
- App links use `trilium://notes/<noteId or path>`, `trilium://search?q=`, `trilium://calendar/days/today`; dev builds use `trilium-dev` (idx 368).
