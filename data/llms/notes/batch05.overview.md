# Batch 05 overview

**Themes:** Collection view types (Kanban Board, Geo Map incl. shapes/image maps, Presentation, Grid, List, Dashboard, Task List); troubleshooting and logs; theme development (custom themes, app CSS, icon packs); attributes (labels, relations, inheritance, promoted attributes, templates, snippets); sharing (static export, raw content, share templates, reverse proxy); showcases (Day Notes, Weight Tracker, Task Manager); custom request handlers/resource providers; ETAPI.

**Key facts:**
- `TRILIUM_START_NOTE_ID=root` recovers from a crashing note; `TRILIUM_SAFE_MODE=true` disables custom scripts (206).
- Backend logs live in the data directory's `log/` folder; retention defaults to 90 days, set via `[Logging] retentionDays` or `TRILIUM_LOGGING_RETENTION_DAYS` (210).
- Sharing requires a server installation; notes are served under `/share/<noteId>` or `#shareAlias`; `#shareCredentials="user:pass"` adds password protection (231).
- `/custom/<regex>` endpoints come from `#customRequestHandler` notes and are unauthenticated by default (241).
- Desktop app without a server serves custom resources at `http://localhost:37840` (242).
- ETAPI (since v0.50) accepts `Authorization: <token>`, `Bearer <token>`, or Basic auth with username `etapi` (243).
- Geo Map stores marker positions in `#geolocation="lat,lng"` and needs WebGL (MapLibre GL since v0.105.0) (197).
- Copying inheritance uses `child:` prefixes; templates use `#template` + `~template`/`~child:template` (224, 226).
