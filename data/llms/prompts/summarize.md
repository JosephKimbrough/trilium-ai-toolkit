You are helping maintain an llms.txt (https://llmstxt.org/) for the Trilium Notes documentation.

Your input: the batch file BATCHFILE. Each line is: <doc path>TAB<sizeBytes>TAB<absolute path of a Markdown doc page>. The doc path is relative to the Trilium docs root and uses backslashes, e.g. `User Guide\User Guide\Note Types\Text.md`. Read EVERY listed page, in order, using the view tool. For pages larger than 60000 bytes (mostly generated API references and long format specs), do not read them fully: read the first ~250 lines and grep the file for its headings (pattern ^#{1,3} ) to understand its structure. Skip image files. Do not modify anything under the Trilium folder.

For every page produce one JSON object (one per line, JSONL, UTF-8) with keys:
- "path": the doc path exactly as given in the first column of the batch file
- "title": the page's title (from its H1 or file name)
- "desc": ONE plain-English sentence, max 30 words, describing what a reader/LLM learns from the page. Be concrete and information-dense: name the specific features, labels (#label / ~relation names), options, config keys, env vars, commands, API objects or file formats the page covers. No marketing language, no "This page...". Do not start with the title.
- "tier": "core" or "optional". "core" = a page an AI assistant would most likely need to answer common questions about using, deploying, scripting, integrating with or developing Trilium (feature overviews, install/setup, main note types, attributes, search, sync, scripting & API references, ETAPI, configuration, architecture overviews, top-level format specs, recent release notes). "optional" = sub-details, niche topics, near-empty stubs, single troubleshooting items, deep spec sub-pages, license/legal. Aim for roughly 30-40% core.
- "stub": true if the page has essentially no content (under ~3 sentences of real text), else false.

Write the JSONL to OUTFILE (the batch file path with .txt replaced by .jsonl). Then write OVERVIEWFILE (the batch file path with .txt replaced by .overview.md): a Markdown note of at most 200 words with (a) the main themes of this batch and (b) a bullet list of up to 8 high-value concrete facts an AI should know (e.g. default ports, data directory locations, key constraints, version requirements, important labels), each with the doc path it came from. Only state facts you actually read.

Validate the JSONL by running: python -c "import json,sys;[json.loads(l) for l in open(sys.argv[1],encoding='utf-8')];print('ok')" OUTFILE, and make sure every path from the batch file appears exactly once. Your final reply should be just: the number of pages processed and any pages you could not read.
