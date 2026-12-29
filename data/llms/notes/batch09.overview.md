# Batch 09 overview

**Themes:** Developer Guide internals — the sync protocol for notifications and reminders, a multi-language example sync client (login, pull, push, hashes), sync tracing, syntax highlighting, themes, the Web Clipper, testing (unit, E2E, test database), dev troubleshooting, and notification storage at the SQLite level.

**Key facts:**
- Sync protocol version 42 added the four notification tables; mismatched versions get `400` at login (405).
- Sync login signs the current time with the document secret via HMAC-SHA256; clocks more than 5 minutes apart fail (409).
- Notification dates are UTC in the format `2026-12-01 09:30:00.000Z`; other formats are refused by sync (427).
- Programs may write notifications to `document.db` only while Trilium is closed (427).
- Web Clipper default port: 37840 in production, 37743 in development (415).
- Two processes sharing one data directory (both default to `%APPDATA%\trilium-data`) cause notes missing from the tree; use separate `TRILIUM_DATA_DIR` (419).
- The integration-test fixture DB is `packages/trilium-core/src/test/fixtures/document.db`, edited via `pnpm --filter server run edit-integration-db` on port 8086 (423).
- Reminder answers are stored in `reminder:state` labels that sync merges by value rather than date (406).
