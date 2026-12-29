# Batch 07 overview

**Themes:** Frontend scripting (custom widgets, launch bar widgets, Preact/JSX), backend scripts and events, script bundles, Script API references (Frontend/Backend/Electron), notifications and secrets in scripts, scripting security and breaking changes (v0.102–v0.107), privacy policy, knowledge-organization patterns.

**Key facts:**
- Custom widgets need a `#widget` label; `parentWidget`/`parent` is `left-pane`, `center-pane`, `note-detail-pane` (export a class, static getter) or `right-pane` (279).
- Preact/JSX scripting since v0.101.0; enable JSX in Options → Code Notes; import from `trilium:api` / `trilium:preact` (293).
- Frontend events: `#run=frontendStartup` / `#run=mobileStartup`; backend: `#run=backendStartup|hourly|daily`, `#runAtHour`, `#runOnInstance`, `~runOnNoteCreation` etc.; none fire in safe mode (299, 302).
- Since v0.104.0 backend scripts, SQL Console and desktop network access are off by default; enable via Options → Security, config.ini `Security`, or `TRILIUM_SECURITY_BACKEND_SCRIPTING_ENABLED=true` (320).
- Child code notes form a bundle, exposed as globals named after the note; `#disableInclusion` excludes (304).
- `api.secrets` is backend-only, needs per-device approval; 64 KiB per secret, 50 secrets per script (312).
- `api.axios` removed v0.103.0 (use `fetch`); `api.cheerio` removed v0.106.0 (use `api.htmlParser`) (317, 315).
- Script notifications: 30/min and 500/day per backend script, max 8 KiB, up to 5 action buttons (311).
