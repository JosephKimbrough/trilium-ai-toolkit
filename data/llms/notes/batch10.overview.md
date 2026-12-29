# Batch 10 overview

**Themes:** Developer Guide interoperability specs — the SQLite database format (attributes, built-in notes, content/blob storage, deletion/erasure, calendars/tasks/reminders), the `.tnbackup` backup container, Markdown block-reference anchors, and how reminder notifications are produced and answered.

**Key facts:**
- Docs describe database version 249 and sync protocol 42 (Trilium v0.110.0); DBs older than 214 must first be opened with v0.60.4 (431).
- Data directory: `TRILIUM_DATA_DIR`, else `~/trilium-data` if it exists, else `trilium-data` in `%APPDATA%` / `~/.local/share` / `~/Library/Application Support`; Docker uses `/home/node/trilium-data` (437).
- `document.db` is SQLite in WAL mode; always copy `document.db-wal` with it; stop Trilium before writing (437).
- `TRILIUM_SYNC_SYNCSERVERHOST=disabled` prevents a copied DB from syncing (437).
- Deleted rows are erased after 7 days (`eraseEntitiesAfterTimeInSeconds`=604800); unused attachments after 30 days (438).
- `blobId` = first 20 chars of base64(sha512(content)) with +→X, /→Y; empty blob is `z4PhNX7vuL3xVChQ1m2A` (436).
- `.tnbackup`: magic `Trilium Notes Backup`, gzip and/or AES-256-GCM with scrypt (recommended log2N=17, r=8, p=1), 1 MiB frames, 40-byte SHA-256 trailer (430).
- Reminders without a time fire at `reminderAllDayTime` (default 09:00); nothing fires while `reminderTimeZone` is empty (435).
