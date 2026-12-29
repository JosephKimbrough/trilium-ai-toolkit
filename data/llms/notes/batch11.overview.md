# Batch 11 overview

**Themes:** Developer Guide › Interoperability › Trilium database format: sync bookkeeping (`entity_changes`, hashes) and the storage formats of note types (overview, AI chats, Canvas/Excalidraw, code/Markdown/Mermaid/scripts, collections, files/images, handwriting).

**Key facts:**
- Every write to a synced table must also write an `entity_changes` row in the same transaction, with a new `changeId`, per-run `instanceId`, `componentId` `NA`; omit `id` so it autoincrements (439).
- Conflicts: later `utcDateChanged` wins; rows are replaced wholesale, not merged (439).
- `type`/`mime` are case-sensitive; Markdown (`text/x-markdown`) and handwriting notes are `code` notes distinguished by MIME (440).
- Empty content is valid for every type; writers must not write `{}` or `null` (`null` in a canvas/mind map breaks full-text search) (440).
- Scripts: MIME `application/javascript;env=frontend|backend` or `text/jsx`; triggered by `#run=frontendStartup|backendStartup|hourly|daily`, `#widget`, `~runOn*` relations; child notes become modules named from their titles (443).
- Backend scripts and SQL consoles run only if allowed in the installation config, not the database (443).
- Collections are type `book`; `#viewType` picks list/grid/table/board/calendar/geoMap/presentation/dashboard/tasks (default grid); UI settings live in `viewConfig` attachments like `board.json` (444).
- AI chat (`llmChat`) `permissionMode`: `always_ask`, `ask_before_changes`, `dont_ask` (441).
