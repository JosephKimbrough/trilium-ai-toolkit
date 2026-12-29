# Batch 01 overview

**Themes:** desktop and server installation (Docker, Linux, NixOS, Kubernetes), reverse proxies, TLS, authentication (TOTP, OIDC); sync, backup, data directory, upgrading; mobile frontend, Web Clipper; core UI elements and the Note concept.

**Key facts:**
- Server default port is 8080; the desktop app's built-in server uses 37840 and since v0.104.0 listens only on localhost unless Network access is enabled (idx 4, 7, 12).
- Docker image `triliumnext/trilium`; mount data at `/home/node/trilium-data`; avoid the `latest` tag (idx 14).
- Default data dir `trilium-data` in `~/.local/share` (Linux), `%APPDATA%` (Windows), `~/Library/Application Support` (macOS); override with `TRILIUM_DATA_DIR` (idx 37).
- `config.ini` lives in the data dir; every key can be supplied as `TRILIUM_<SECTION>_<KEY>` env vars (idx 10, 24).
- Sync needs matching sync versions and clocks within 5 minutes; conflicts keep the newer change (idx 30, 32).
- Login rate limit: 10 failed attempts per IP per 15 min; set `trustedReverseProxy` behind proxies (idx 22, 25).
- Automatic backups are daily, weekly, monthly and before migration; disable them with `noBackup=true` (idx 36).
- Deleted notes can be undeleted for 7 days by default (idx 67).
