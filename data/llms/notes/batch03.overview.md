# Batch 03 overview (idx 121–168)

**Themes:** reminders and the reminder list (121–122); active content and safe import (123); Quick Start and FAQ (124–125); the Note Types overview (126); and most of the Text note editor documentation (127–168), covering formatting, blocks, links, images, lists, math, layout, sorting, spell check and tables.

**Key facts:**
- Reminders use `#reminder="2027-03-16 14:30 notifyBeforeStart=30m | text"`; date-only reminders fire at 09:00 by default (121).
- Safe import renames `#widget` to `#disabled:widget` (123).
- `TRILIUM_DATA_DIR` and `TRILIUM_PORT` allow multiple instances; Dropbox/OneDrive can corrupt the SQLite DB, so use a sync server (125).
- Heading 1 is reserved for the note title; text headings run from 2 to 6 (143).
- Images: PNG, JPEG, GIF, BMP, WebP, AVIF, SVG; auto-downloads over 50 MB stay linked (145).
- Ctrl+K inserts an external link, Ctrl+L an internal link, Alt+T the date (152).
- Math uses KaTeX via Ctrl+M with an optional MathLive editor (160).
- Insert table form allows up to 100 columns, 1000 rows and 5000 cells; header rows stay sticky while scrolling (168).