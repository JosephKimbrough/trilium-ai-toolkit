"""Walks each section's !!!meta.json into a flat, tree-ordered manifest of doc pages."""
import json
from pathlib import Path
from urllib.parse import quote

from .. import paths

SECTIONS = ["User Guide", "Developer Guide", "Release Notes"]


def _alias(node):
    # Some notes carry several shareAlias labels (e.g. a typo kept for old links); the last one is live.
    aliases = [a for a in node.get("attributes", []) if a.get("type") == "label" and a.get("name") == "shareAlias"]
    aliases.sort(key=lambda a: a.get("position", 0))
    return aliases[-1].get("value") or "" if aliases else ""


def build(docs_root: Path, site_base: str, raw_base: str):
    rows = []

    def walk(section, nodes, dir_parts, alias_parts, depth):
        for node in sorted(nodes, key=lambda n: n.get("notePosition", 0)):
            if node.get("isClone"):
                continue
            alias = _alias(node)
            node_aliases = alias_parts + [alias] if alias else alias_parts
            path = ""
            if node.get("dataFileName"):
                path = "\\".join(dir_parts + [node["dataFileName"]])
            file = paths.doc_file(docs_root, path) if path else None
            rows.append({
                "section": section,
                "depth": depth,
                "title": node["title"],
                "type": node.get("type", ""),
                "path": path,
                "url": f"{site_base}/" + "/".join(node_aliases) if alias else "",
                "size": file.stat().st_size if file and file.is_file() else 0,
                "idx": len(rows),
                "raw": raw_base + quote(path.replace("\\", "/")) if path else "",
            })
            if node.get("children"):
                child_dir = dir_parts + [node["dirFileName"]] if node.get("dirFileName") else dir_parts
                walk(section, node["children"], child_dir, node_aliases, depth + 1)

    for section in SECTIONS:
        meta = json.loads((docs_root / section / "!!!meta.json").read_text(encoding="utf-8"))
        walk(section, meta["files"], [section], [], 0)
    return rows


def write(rows, out: Path):
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def load(path: Path = None):
    return json.loads((path or paths.LLMS_DATA / "manifest.json").read_text(encoding="utf-8"))
