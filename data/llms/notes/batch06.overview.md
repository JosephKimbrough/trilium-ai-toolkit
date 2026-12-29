# Batch 06 overview

**Themes:** Advanced usage (ETAPI/internal API references, notifications, database & SQL console, config.ini/env vars, CORS, keyring, bulk actions, app links, hidden notes, metrics, safe mode, plugins, read-only DB, OCR), the AI integration (providers, subscription CLIs, privacy, MCP), meeting transcription, and scripting basics.

**Key facts:**
- Data lives in SQLite `document.db` in the data directory; `config.ini` is there too (247, 251).
- Config precedence: env vars > config.ini > defaults; pattern `TRILIUM_[SECTION]_[KEY]`; default port 8080, host 0.0.0.0 (251).
- Backend scripting, SQL console and plugins are disabled by default (`TRILIUM_SECURITY_*`); backend scripts off since v0.104.0 (249, 251).
- Keyring secrets are encrypted in the DB; key in `keyring.json`; protect on servers with `TRILIUM_KEYRING_PASSWORD(_FILE)` (254).
- `trilium://notes/<noteId>`, `trilium://search?q=`, `trilium://calendar/days/today` app links work only in the desktop app (260).
- Prometheus metrics at `GET /etapi/metrics` with an ETAPI token (264).
- `TRILIUM_SAFE_MODE=1` disables startup scripts and custom widgets (266).
- Built-in MCP server (v0.103.0+) is HTTP-only and uses ETAPI Bearer tokens; `#excludeFromLlm` hides notes from AI/MCP (274, 275).
