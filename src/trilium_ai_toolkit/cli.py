"""Command line: python -m trilium_ai_toolkit {llms|etapi|notes} <command>."""
import argparse
import sys
from pathlib import Path

from . import paths
from .docs import full, links, llms, manifest, summaries
from .docs.config import load_config
from .etapi import cli as etapi_cli
from .notes import cli as notes_cli

WORK = paths.LLMS_DATA / "work"


def cmd_manifest(args, cfg):
    rows = manifest.build(paths.TRILIUM_DOCS, cfg["site_base"], cfg["raw_base"])
    manifest.write(rows, paths.LLMS_DATA / "manifest.json")
    print(f"manifest: {len(rows)} nodes, {sum(r['path'].endswith('.md') for r in rows)} Markdown pages")


def cmd_status(args, cfg):
    rows = manifest.load()
    summ = summaries.load()
    stale = summaries.stale(rows, summ, cfg, paths.TRILIUM_DOCS)
    orphans = summaries.orphans(rows, summ, cfg)
    print(f"summaries: {len(summ)}, need (re)summarizing: {len(stale)}, orphaned: {len(orphans)}")
    for r in stale:
        print(f"  {'changed' if r['path'] in summ else 'new':8} {r['path']}")
    for p in orphans:
        print(f"  orphan   {p}")
    return 1 if args.strict and (stale or orphans) else 0


def cmd_plan(args, cfg):
    rows = manifest.load()
    stale = summaries.stale(rows, summaries.load(), cfg, paths.TRILIUM_DOCS)
    files = summaries.write_batches(stale, WORK, paths.TRILIUM_DOCS, args.batch_size)
    print(f"{len(stale)} pages in {len(files)} batch file(s) under {WORK}")
    print(f"prompt template: {paths.LLMS_DATA / 'prompts' / 'summarize.md'}")
    for f in files:
        print(f"  {f}")


def cmd_merge(args, cfg):
    rows = manifest.load()
    summ = summaries.load()
    results = sorted(WORK.glob("batch*.jsonl"))
    merged, bad = summaries.merge(summ, results, paths.TRILIUM_DOCS, rows)
    pruned = summaries.orphans(rows, summ, cfg)
    for p in pruned:
        del summ[p]
    summaries.save(summ, rows)
    print(f"merged {merged} summaries from {len(results)} file(s), pruned {len(pruned)} orphan(s)")
    for b in bad:
        print(f"  rejected line {b}")
    return 1 if bad else 0


def cmd_build(args, cfg):
    rows = manifest.load()
    paths.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    rc = 0
    if args.only in (None, "llms"):
        out = paths.OUTPUT_DIR / "llms.txt"
        intro = (paths.LLMS_DATA / "intro.md").read_text(encoding="utf-8")
        stats = llms.build(rows, summaries.load(), cfg, intro, out)
        print(f"llms.txt: {stats['core']} core links, {stats['optional']} optional, "
              f"{len(stats['missing'])} missing summaries, {out.stat().st_size // 1024} KB")
        for m in stats["missing"]:
            print(f"  missing: {m}")
        rc = 1 if stats["missing"] else 0
    if args.only in (None, "full"):
        out = paths.OUTPUT_DIR / "llms-full.txt"
        header = (paths.LLMS_DATA / "full_header.md").read_text(encoding="utf-8")
        count = full.build(rows, cfg, header, paths.TRILIUM_DOCS, out)
        print(f"llms-full.txt: {count} pages, {out.stat().st_size // 1024} KB")
    return rc


def cmd_check_links(args, cfg):
    file = Path(args.file) if args.file else paths.OUTPUT_DIR / "llms.txt"
    urls = links.links_in(file)
    failures = links.check(urls)
    print(f"{len(set(urls))} unique links, {len(failures)} failure(s)")
    for url, status in failures:
        print(f"  {status}  {url}")
    return 1 if failures else 0


class Parser(argparse.ArgumentParser):
    """Takes options only when they are written in full. The permission rules in .claude/settings.json look for --confirm, so --conf must not work."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **{"allow_abbrev": False, **kw})


def build_parser():
    parser = Parser(prog="trilium_ai_toolkit")  # its subcommands are of the same class
    groups = parser.add_subparsers(dest="group", required=True)
    sub = groups.add_parser("llms", help="maintain dist/llms/llms.txt and llms-full.txt").add_subparsers(
        dest="cmd", required=True)
    sub.add_parser("manifest", help="rebuild data/llms/manifest.json from Trilium/docs").set_defaults(fn=cmd_manifest)
    p = sub.add_parser("status", help="list pages whose summary is missing, outdated or orphaned")
    p.add_argument("--strict", action="store_true", help="exit 1 if anything needs attention")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("plan", help="write batch files of pages to (re)summarize into data/llms/work")
    p.add_argument("--batch-size", type=int, default=40)
    p.set_defaults(fn=cmd_plan)
    sub.add_parser("merge", help="merge data/llms/work/batch*.jsonl into summaries.jsonl").set_defaults(fn=cmd_merge)
    p = sub.add_parser("build", help="write dist/llms/llms.txt and llms-full.txt")
    p.add_argument("--only", choices=["llms", "full"])
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("check-links", help="verify every link in llms.txt resolves")
    p.add_argument("file", nargs="?")
    p.set_defaults(fn=cmd_check_links)
    etapi_cli.register(groups)
    notes_cli.register(groups)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if (sys.stdout.encoding or "").lower() != "utf-8" and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.group == "etapi":
        return etapi_cli.run(args)
    if args.group == "notes":
        return notes_cli.run(args)
    return args.fn(args, load_config()) or 0


if __name__ == "__main__":
    sys.exit(main())
