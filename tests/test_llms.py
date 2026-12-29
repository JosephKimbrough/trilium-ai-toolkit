import json
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from trilium_ai_toolkit import paths
from trilium_ai_toolkit.docs import full, manifest, summaries

RAW = "https://raw.example/docs/"
CFG = {"recent_release_notes": 2}


def _row(idx, section, title, path, depth=1):
    return {"section": section, "depth": depth, "title": title, "type": "text", "path": path,
            "url": "", "size": 0, "idx": idx, "raw": RAW + path}


def _docs(tmp_path):
    for section in manifest.SECTIONS:
        (tmp_path / section).mkdir()
        (tmp_path / section / "!!!meta.json").write_text(json.dumps({"files": []}), encoding="utf-8")
    ug = tmp_path / "User Guide"
    (ug / "User Guide").mkdir()
    (ug / "User Guide" / "Preact.md").write_text("# Preact\n", encoding="utf-8")
    (ug / "User Guide.md").write_text("# User Guide\n", encoding="utf-8")
    meta = {"files": [{
        "title": "User Guide", "notePosition": 1, "dataFileName": "User Guide.md", "dirFileName": "User Guide",
        "attributes": [{"type": "label", "name": "shareAlias", "value": "user-guide", "position": 10}],
        "children": [
            {"title": "Clone", "isClone": True, "notePosition": 5, "dataFileName": "Preact.md"},
            {"title": "Preact", "notePosition": 10, "dataFileName": "Preact.md", "attributes": [
                {"type": "label", "name": "shareAlias", "value": "preact", "position": 70},
                {"type": "label", "name": "shareAlias", "value": "preac", "position": 60}]},
        ]}]}
    (ug / "!!!meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return tmp_path


def test_manifest_uses_last_alias_and_skips_clones(tmp_path):
    rows = manifest.build(_docs(tmp_path), "https://site", RAW)
    assert [r["title"] for r in rows] == ["User Guide", "Preact"]
    assert rows[1]["url"] == "https://site/user-guide/preact"
    assert rows[1]["path"] == "User Guide\\User Guide\\Preact.md"
    assert rows[1]["raw"] == RAW + "User%20Guide/User%20Guide/Preact.md"


def test_stale_detects_new_and_changed_pages(tmp_path):
    docs = _docs(tmp_path)
    rows = manifest.build(docs, "https://site", RAW)
    page = rows[1]["path"]
    summ = {page: {"path": page, "sha1": summaries.sha1(paths.doc_file(docs, page))}}
    assert [r["path"] for r in summaries.stale(rows, summ, CFG, docs)] == [rows[0]["path"]]
    paths.doc_file(docs, page).write_text("# Preact\n\nchanged\n", encoding="utf-8")
    assert len(summaries.stale(rows, summ, CFG, docs)) == 2


@pytest.mark.parametrize("root, expected", [
    (PureWindowsPath("Y:\\docs"), "Y:\\docs\\User Guide\\Note Types\\Text.md"),
    (PurePosixPath("/docs"), "/docs/User Guide/Note Types/Text.md"),
])
def test_doc_file_uses_the_separator_of_each_os(root, expected):
    assert str(paths.doc_file(root, "User Guide\\Note Types\\Text.md")) == expected


def test_manifest_batches_and_full_text_find_the_files(tmp_path):
    docs = _docs(tmp_path)
    rows = manifest.build(docs, "https://site", RAW)
    assert all(r["size"] > 0 for r in rows)
    batch = summaries.write_batches(rows, tmp_path / "work", docs)[0].read_text(encoding="utf-8")
    assert all(Path(line.split("\t")[2]).is_file() for line in batch.splitlines())
    out = tmp_path / "full.txt"
    assert full.build(rows, {**CFG, "raw_base": RAW}, "# Header", docs, out) == 2
    assert "# Preact" in out.read_text(encoding="utf-8")


def test_latest_release_notes_sorts_versions_and_ignores_prereleases():
    rows = [_row(i, "Release Notes", t, f"RN\\{t}.md") for i, t in
            enumerate(["v0.99.0", "v0.100.0-beta", "v0.100.0", "v0.9.1", "Release Template"])]
    assert summaries.latest_release_notes(rows, 2) == {"v0.100.0", "v0.99.0"}


def test_merge_rejects_invalid_lines_and_stamps_hash(tmp_path):
    docs = _docs(tmp_path)
    rows = manifest.build(docs, "https://site", RAW)
    page = rows[1]["path"]
    result = tmp_path / "batch01.jsonl"
    result.write_text("\n".join(json.dumps(s) for s in [
        {"path": page, "title": "Preact", "desc": "Uses  Preact\ncomponents.", "tier": "core", "stub": False},
        {"path": "nope.md", "title": "x", "desc": "x", "tier": "core"},
        {"path": page, "title": "x", "desc": "x", "tier": "maybe"},
    ]), encoding="utf-8")
    summ = {}
    merged, bad = summaries.merge(summ, [result], docs, rows)
    assert (merged, bad) == (1, ["batch01.jsonl:2", "batch01.jsonl:3"])
    assert summ[page]["desc"] == "Uses Preact components."
    assert summ[page]["sha1"] == summaries.sha1(paths.doc_file(docs, page))


def test_clean_strips_images_and_absolutizes_relative_links():
    page = "User Guide\\User Guide\\Note Types\\Text.md"
    text = ('<figure class="image"><img src="a.png"><figcaption>A &amp; B</figcaption></figure>\n'
            '![x](b.png) <a href="../Notes.md#top">Notes</a> [ext](https://x.org) [up](../../User%20Guide.md)')
    assert full.clean(text, page, RAW) == (
        f"*A & B*\n [Notes]({RAW}User%20Guide/User%20Guide/Notes.md#top) [ext](https://x.org) "
        f"[up]({RAW}User%20Guide/User%20Guide.md)")
