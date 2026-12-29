# Batch 02 overview

**Themes:** note-level features (titles, icons/colors, attachments, cloning, protection, revisions, sorting, printing, read-only, inbox), navigation and search (quick search, jump-to/command palette, full search language, hoisting, workspaces, bookmarks), keyboard shortcuts, themes/fonts/icon packs, import/export (Markdown and app-specific importers), Zen mode, and notifications with email/webhook channels.

**Key facts:**
- Protected notes use scrypt plus AES-128-CBC. The protected session times out after 10 minutes of inactivity by default. Attributes and tree structure are not encrypted (73).
- Deleted notes are permanently erased after 7 days by default (81).
- Search: `#label`, `~relation`, `note.*` properties, `%=` regex, `~=`/`~*` fuzzy, `orderBy`/`limit`. A URL like `http://localhost:8080/#?searchString=abc` runs a search automatically (90).
- Searched note content is capped at 10MB per note. Fuzzy fallback starts when there are fewer than 5 exact results (90, 91).
- A single imported item is limited to about 374 MiB by the sync protocol. The 250 MiB upload limit was removed in v0.104.0 (104).
- `#sorted` levels must use `#` before label names since v0.107.0 (76).
- Custom themes use `#appTheme` and custom CSS uses `#appCss`. Print styles come from a `~printCss` relation (100, 77).
- Webhooks can be kept off the local network with `allowLocalNetworkWebhooks=false` in the `[Notifications]` section of config.ini, or with `TRILIUM_NOTIFICATIONS_ALLOW_LOCAL_NETWORK_WEBHOOKS` (119).
