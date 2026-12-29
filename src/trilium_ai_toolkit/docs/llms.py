"""Assembles llms.txt from the manifest, the per-page summaries and the hand-written intro."""
from collections import Counter, OrderedDict
from pathlib import Path

from . import summaries as summ


def area(row, cfg):
    if row["section"] == "Release Notes":
        return "Release Notes"
    parts = row["path"].split("\\")
    sub = parts[2] if len(parts) > 3 else ""
    # A top-level page such as "Note Types.md" belongs to the "Note Types" folder's section.
    if len(parts) == 3:
        sub = parts[2][:-3]
    table = cfg["user_guide_sections"] if row["section"] == "User Guide" else cfg["developer_guide_sections"]
    return table.get(sub, table[""])


def render(rows, summaries, cfg, intro: str):
    """Returns (text, stats)."""
    title_counts = Counter(r["title"] for r in rows)
    parent, stack = {}, []
    for r in rows:
        stack = stack[: r["depth"]]
        parent[r["idx"]] = stack[-1]["title"] if stack else ""
        stack.append(r)

    sections = OrderedDict((name, []) for name in
                           list(cfg["user_guide_sections"].values()) + list(cfg["developer_guide_sections"].values()))
    sections["Release Notes (latest)"] = []
    optional, missing = [], []
    force_core = set(cfg["force_core"])
    for r in summ.wanted(rows, cfg):
        s = summaries.get(r["path"])
        if s is None:
            missing.append(r["path"])
            continue
        if s.get("stub"):
            continue
        name = r["title"]
        if title_counts[name] > 1 and parent[r["idx"]]:
            name = f"{parent[r['idx']]}: {name}"
        name = name.replace("[", "\\[").replace("]", "\\]")
        desc = " ".join(s["desc"].split())
        sec = area(r, cfg)
        tier = "core" if r["path"] in force_core else s["tier"]
        if r["section"] == "Release Notes":
            sections["Release Notes (latest)"].append(f"- [{name}]({r['raw']}): {desc}")
        elif tier == "core":
            sections[sec].append(f"- [{name}]({r['raw']}): {desc}")
        else:
            label = sec.replace("Developer Guide: ", "Dev Guide / ")
            optional.append(f"- [{label} / {name}]({r['raw']}): {desc}")
    sections["Release Notes (latest)"].append(
        f"- [All release notes]({cfg['release_notes_url']}): "
        "Release notes for every version back to v0.48 (Markdown, one file per version).")

    out = [intro.strip()]
    for name, items in sections.items():
        if items:
            out.append(f"## {name}\n\n" + "\n".join(items))
    out.append("## Optional\n\n" + "\n".join(optional))
    stats = {"core": sum(len(v) for v in sections.values()), "optional": len(optional), "missing": missing}
    return "\n\n".join(out) + "\n", stats


def build(rows, summaries, cfg, intro: str, out: Path):
    text, stats = render(rows, summaries, cfg, intro)
    out.write_text(text, encoding="utf-8", newline="\n")
    return stats
