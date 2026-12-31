---
name: trilium-llms
description: Rebuild and maintain the Trilium Notes llms.txt and llms-full.txt (dist/llms/) from the upstream docs in Trilium/docs. Use when asked to update, refresh, regenerate, or check the llms files, or after pulling new Trilium docs.
---

# trilium-llms

Maintains `dist/llms/llms.txt` (curated index, https://llmstxt.org/) and `dist/llms/llms-full.txt` (full text) for Trilium Notes.

All commands run from the toolkit root: `python -m trilium_ai_toolkit llms <command>`. `python` is `.venv/bin/python` on Linux and macOS, `.venv\Scripts\python` on Windows. If there is no `.venv`, create it first: see Setup in the README.

## Inputs (data/llms/)

- `manifest.json`: every node in `Trilium/docs/{User Guide,Developer Guide,Release Notes}/!!!meta.json` in tree order, with raw GitHub URL and docs-site URL (from `shareAlias` labels). Generated, do not hand-edit.
- `summaries.jsonl`: one line per page with `path`, `title`, `desc` (≤30 words), `tier` (`core`/`optional`), `stub` and the `sha1` of the page when it was summarized. Written by LLM sub-agents.
- `config.json`: URL bases, how many recent release notes to include, `force_core` paths, and the folder → `##` section maps.
- `intro.md` / `full_header.md`: hand-written header of each output. `intro.md` has key facts (version, ports, data dir, ETAPI, and so on); re-check them against the docs when Trilium has a new release.
- `prompts/summarize.md`: prompt for summarizer sub-agents. `notes/`: research notes from the original summarization.

## Refresh workflow

1. Update the docs: `git -C Trilium pull`.
2. `llms manifest`: rebuild the manifest.
3. `llms status`: lists `new`/`changed` pages (hash mismatch) and `orphan` summaries. If nothing is new or changed, skip to step 6.
4. `llms plan`: writes `data/llms/work/batchNN.txt` (40 pages each). For each batch launch a `general-purpose` sub-agent (in parallel) with the contents of `prompts/summarize.md`, replacing `BATCHFILE`, `OUTFILE` and `OVERVIEWFILE` with that batch's paths. The agents write `batchNN.jsonl` next to the batch file.
5. `llms merge`: merges the JSONL into `summaries.jsonl`, stamps fresh hashes and prunes orphans. Fix any rejected lines it reports and merge again. Then `llms status` must report 0 pages to (re)summarize.
6. `llms build`: writes both outputs. It must report `0 missing summaries`.
7. `llms check-links`: HEAD-checks every link in `llms.txt`; must report 0 failures.
8. If a new version was released, review `intro.md` facts and the release-note count in `config.json`, then rebuild.

## Rules

- Never edit files under `Trilium/` (upstream clone).
- Don't hand-edit `dist/llms/llms*.txt`; change the inputs and rebuild.
- Spot-check a few new `desc` lines against their pages before committing.
