# Batch 04 overview

**Themes:** Note types beyond rich text (Vim mode for text/code, Code, Saved Search, Relation/Note Map, Render Note, Mermaid, Canvas, Handwriting, Web View, Mind Map, File/PDF/media/Office previews, Spreadsheets, Markdown, type conversion) and Collections (overview, Calendar, Table).

**Key facts:**
- A single file note cannot exceed 374 MiB (186).
- Markdown notes are Code notes with MIME `text/markdown`, `text/x-markdown` or `text/x-gfm`; links use `[[noteId]]`, optionally `?block=`/`?bookmark=` (191).
- Render notes point a `~renderNote` relation at an HTML or JSX code note; frontend scripts use `api.$container` (178).
- Web views use `#webViewSrc` with a full http(s) URL; browsers are subject to X-Frame-Options, while desktop uses Electron webview (184).
- Calendar events use `#startDate`/`#endDate` (YYYY-MM-DD), `#startTime`/`#endTime` (HH:MM) and `#recurrence` RRULE without DTSTART (194).
- Saved searches are stored in the day note unless `#searchHome`/`#workspaceSearchHome` is set (175).
- Handwriting notes are stored as Code notes with MIME `application/vnd.triliumnotes.handwriting+json` (183).
- Office previews skip documents over 20 MB; legacy .doc/.xls/.ppt are not supported (189).
