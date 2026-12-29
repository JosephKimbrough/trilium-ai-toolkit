"""Per-page summaries (desc/tier/stub) used by llms.txt, keyed by doc path with a content hash for change detection."""
import hashlib
import json
import re
from pathlib import Path

from .. import paths

VERSION = re.compile(r"^v(\d+)\.(\d+)(?:\.(\d+))?$")


def sha1(file: Path) -> str:
    return hashlib.sha1(file.read_bytes()).hexdigest()


def load(path: Path = None) -> dict:
    path = path or paths.LLMS_DATA / "summaries.jsonl"
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            s = json.loads(line)
            out[s["path"]] = s
    return out


def save(summaries: dict, rows, path: Path = None):
    path = path or paths.LLMS_DATA / "summaries.jsonl"
    order = {r["path"]: r["idx"] for r in rows}
    items = sorted(summaries.values(), key=lambda s: order.get(s["path"], 1 << 30))
    path.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in items), encoding="utf-8", newline="\n")


def latest_release_notes(rows, count: int) -> set:
    """Titles of the newest `count` final releases (pre-releases such as -beta are ignored)."""
    versions = []
    for r in rows:
        m = VERSION.match(r["title"]) if r["section"] == "Release Notes" else None
        if m:
            versions.append((tuple(int(g or 0) for g in m.groups()), r["title"]))
    return {title for _, title in sorted(versions, reverse=True)[:count]}


def wanted(rows, cfg):
    """Manifest rows that need a summary: every Markdown guide page plus the latest release notes."""
    recent = latest_release_notes(rows, cfg["recent_release_notes"])
    for r in rows:
        if not r["path"].endswith(".md"):
            continue
        if r["section"] == "Release Notes" and r["title"] not in recent:
            continue
        yield r


def stale(rows, summaries, cfg, docs_root: Path):
    """Rows whose summary is missing or whose page changed since it was summarized."""
    out = []
    for r in wanted(rows, cfg):
        s = summaries.get(r["path"])
        if s is None or s.get("sha1") != sha1(paths.doc_file(docs_root, r["path"])):
            out.append(r)
    return out


def orphans(rows, summaries, cfg):
    keep = {r["path"] for r in wanted(rows, cfg)}
    return sorted(p for p in summaries if p not in keep)


def write_batches(rows, work: Path, docs_root: Path, batch_size: int = 40):
    """Writes work/batchNN.txt files (path TAB size TAB absolute path) for summarizer sub-agents."""
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob("batch*.*"):
        old.unlink()
    files = []
    for i in range(0, len(rows), batch_size):
        f = work / f"batch{i // batch_size + 1:02d}.txt"
        f.write_text("".join(f"{r['path']}\t{r['size']}\t{paths.doc_file(docs_root, r['path'])}\n" for r in rows[i:i + batch_size]),
                     encoding="utf-8")
        files.append(f)
    return files


def merge(summaries: dict, results, docs_root: Path, rows):
    """Merges sub-agent JSONL results (path/title/desc/tier/stub) into summaries, stamping the current hash."""
    known = {r["path"] for r in rows}
    merged, bad = 0, []
    for file in results:
        for n, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            s = json.loads(line)
            if s.get("path") not in known or s.get("tier") not in ("core", "optional") or not s.get("desc"):
                bad.append(f"{file.name}:{n}")
                continue
            summaries[s["path"]] = {
                "path": s["path"], "title": s.get("title", ""), "desc": " ".join(s["desc"].split()),
                "tier": s["tier"], "stub": bool(s.get("stub")), "sha1": sha1(paths.doc_file(docs_root, s["path"])),
            }
            merged += 1
    return merged, bad
