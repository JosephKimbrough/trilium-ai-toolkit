"""Builds llms-full.txt: every User Guide / Developer Guide page plus the latest release notes, in tree order."""
import html
import posixpath
import re
from pathlib import Path
from urllib.parse import quote, unquote

from .. import paths
from . import summaries as summ

FIGURE = re.compile(r"<figure\b[^>]*>.*?</figure>", re.S | re.I)
FIGCAPTION = re.compile(r"<figcaption\b[^>]*>(.*?)</figcaption>", re.S | re.I)
IMG = re.compile(r"<img\b[^>]*>", re.I)
MD_IMG = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
A_TAG = re.compile(r"<a\b[^>]*?href=\"([^\"]+)\"[^>]*>(.*?)</a>", re.S | re.I)
MD_LINK = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)\)")
TAG = re.compile(r"<[^>]+>")


def absolutize(href: str, page_rel: str, raw_base: str) -> str:
    if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I) or href.startswith("#"):
        return href
    path, _, frag = href.partition("#")
    base = posixpath.dirname(page_rel.replace("\\", "/"))
    target = posixpath.normpath(posixpath.join(base, unquote(path)))
    return raw_base + quote(target) + ("#" + frag if frag else "")


def clean(text: str, page_rel: str, raw_base: str) -> str:
    def figure(m):
        cap = FIGCAPTION.search(m.group(0))
        return f"*{html.unescape(TAG.sub('', cap.group(1))).strip()}*" if cap else ""

    text = FIGURE.sub(figure, text)
    text = IMG.sub("", text)
    text = MD_IMG.sub("", text)
    text = A_TAG.sub(
        lambda m: f"[{TAG.sub('', m.group(2)).strip()}]({absolutize(m.group(1), page_rel, raw_base)})", text)
    text = MD_LINK.sub(lambda m: f"[{m.group(1)}]({absolutize(m.group(2), page_rel, raw_base)})", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def build(rows, cfg, header: str, docs_root: Path, out: Path):
    parts = [header.strip()]
    section = None
    count = 0
    for r in summ.wanted(rows, cfg):
        if r["section"] != section:
            section = r["section"]
            parts.append(f"<!-- ===== {section} ===== -->")
        body = clean(paths.doc_file(docs_root, r["path"]).read_text(encoding="utf-8"), r["path"], cfg["raw_base"])
        lines = body.split("\n", 1)
        if lines[0].startswith("# "):
            h1, rest = lines[0], (lines[1] if len(lines) > 1 else "")
        else:
            h1, rest = f"# {r['title']}", body
        meta = f"Source: {r['raw']}"
        if r.get("url"):
            meta += f"\nWeb: {r['url']}"
        parts.append(f"{h1}\n\n{meta}\n\n{rest.strip()}".rstrip())
        count += 1
    out.write_text("\n\n---\n\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    return count
