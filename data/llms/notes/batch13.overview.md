# Batch 13 overview (idx 456–482)

**Themes:** Developer Guide interoperability specs — the SQLite database format (options, protected-note encryption, reading/writing rules, tables/schema, values, sorted children) and the ZIP export format (layout, `!!!meta.json`, note content, links, import behavior incl. Safe import, static website export, JSON Schemas for canvas, collections, handwriting, mind maps, relation maps, spreadsheets, AI chats, transcripts, icon packs).

**Key facts:**
- Docs describe database version 249 (`dbVersion`) as of Trilium v0.110.0; database has 18 tables, no foreign keys/triggers (460, 462).
- Close Trilium before writing to the DB; use `BEGIN IMMEDIATE`, write entity changes, never modify blobs (463).
- Note/attribute IDs are 12 random chars `[0-9A-Za-z]`; `branchId` = `parentNoteId_noteId`; empty-content blobId is `z4PhNX7vuL3xVChQ1m2A` (461, 458).
- ETAPI token stored only as `base64(sha256(token))`; shown once as `<etapiTokenId>_<token>` (460).
- ZIP `formatVersion` is 2 since v0.60.0; export via `GET /etapi/notes/<id>/export?format=html|markdown|share` (464).
- ETAPI import: `POST /etapi/notes/<id>/import`, body `application/zip`, max 524,288,000 bytes, never uses Safe import (464, 466).
- Safe import prefixes risky attributes like `#run`, `~runOnNoteCreation` with `disabled:` (466).
- Static website archives' `!!!meta.json` can expose `#shareCredentials` passwords in plain text — delete before publishing (480).
