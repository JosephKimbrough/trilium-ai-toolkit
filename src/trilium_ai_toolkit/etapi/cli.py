"""Command line: python -m trilium_ai_toolkit etapi <resource> <action>. Prints JSON to stdout.

Reads always work. Anything that changes Trilium is refused by the client unless TRILIUM_RAW_WRITES is 1.
"""
import json
import sys
from pathlib import Path

from .client import RAW_WRITES, EtapiClient, backup_name

DRY_RUN_EXIT = 2


def _print(obj):
    if obj is None:
        print(json.dumps({"ok": True}))
    else:
        print(json.dumps(obj, ensure_ascii=False, indent=2))


def _note_label(client, note_id):
    try:
        note = client.get_note(note_id)
        return f"note {note_id} '{note.get('title')}' ({len(note.get('childNoteIds') or [])} children)"
    except Exception:
        return f"note {note_id}"


def _guard(args, action: str) -> bool:
    """Returns True if the destructive action may run; otherwise prints a dry-run notice."""
    if args.yes:
        return True
    print(json.dumps({"dryRun": True, "wouldDo": action, "hint": f"re-run with --yes to execute; needs {RAW_WRITES}=1 and checks no rules"},
                     ensure_ascii=False, indent=2))
    return False


def _content_arg(args):
    if args.file:
        return Path(args.file).read_bytes(), True
    return args.text, args.binary


def _write_or_print(data: bytes, out):
    if out:
        Path(out).write_bytes(data)
        _print({"written": str(out), "bytes": len(data)})
        return
    try:
        sys.stdout.write(data.decode("utf-8"))
        if not data.endswith(b"\n"):
            sys.stdout.write("\n")
    except UnicodeDecodeError:
        raise SystemExit("content is binary; use --out FILE")


# -- handlers ----------------------------------------------------------------------------------------

def app_info(c, a): _print(c.app_info())


def backup(c, a):
    try:
        name = backup_name(a.name)
    except ValueError as e:
        raise SystemExit(str(e))
    c.create_backup(name)
    _print({"backup": f"backup-{name}.db"})


def search(c, a):
    res = c.search_notes(a.query, fast_search=a.fast or None, include_archived=a.archived or None,
                         ancestor_note_id=a.ancestor, ancestor_depth=a.depth, order_by=a.order_by,
                         order_direction="desc" if a.desc else None, limit=a.limit)
    if a.brief:
        res = [{"noteId": n["noteId"], "title": n.get("title"), "type": n.get("type")} for n in res["results"]]
    _print(res)


def note_get(c, a): _print(c.get_note(a.note_id))


def note_create(c, a):
    content = Path(a.content_file).read_text(encoding="utf-8") if a.content_file else (a.content or "")
    _print(c.create_note(a.parent, a.title, a.type, content, mime=a.mime, notePosition=a.position,
                         prefix=a.prefix))


def note_update(c, a):
    fields = {k: v for k, v in {"title": a.title, "type": a.type, "mime": a.mime}.items() if v is not None}
    if not fields:
        raise SystemExit("nothing to update: pass --title, --type or --mime")
    _print(c.patch_note(a.note_id, **fields))


def note_delete(c, a):
    if _guard(a, f"DELETE {_note_label(c, a.note_id)} (restore with 'note undelete')"):
        _print(c.delete_note(a.note_id))
    else:
        return DRY_RUN_EXIT


def note_undelete(c, a): _print(c.undelete_note(a.note_id))


def note_content(c, a): _write_or_print(c.get_note_content(a.note_id), a.out)


def note_set_content(c, a):
    content, binary = _content_arg(a)
    if _guard(a, f"REPLACE the content of {_note_label(c, a.note_id)} ({len(content)} bytes/chars)"):
        _print(c.put_note_content(a.note_id, content, binary))
    else:
        return DRY_RUN_EXIT


def note_export(c, a):
    data = c.export_subtree(a.note_id, a.format)
    Path(a.out).write_bytes(data)
    _print({"written": a.out, "bytes": len(data)})


def note_import(c, a):
    data = Path(a.file).read_bytes()
    if _guard(a, f"IMPORT {a.file} ({len(data)} bytes) under {_note_label(c, a.parent)}"):
        _print(c.import_zip(a.parent, data))
    else:
        return DRY_RUN_EXIT


def note_revisions(c, a): _print(c.get_note_revisions(a.note_id))
def note_snapshot(c, a): _print(c.create_revision(a.note_id, a.format))
def note_attachments(c, a): _print(c.get_note_attachments(a.note_id))
def note_history(c, a): _print(c.get_note_history(a.ancestor))
def note_reorder(c, a): _print(c.refresh_note_ordering(a.parent_id))
def revision_get(c, a): _print(c.get_revision(a.revision_id))
def revision_content(c, a): _write_or_print(c.get_revision_content(a.revision_id), a.out)


def branch_create(c, a):
    _print(c.create_branch(a.note, a.parent, prefix=a.prefix, notePosition=a.position))


def branch_get(c, a): _print(c.get_branch(a.branch_id))


def branch_update(c, a):
    fields = {k: v for k, v in {"prefix": a.prefix, "notePosition": a.position, "isExpanded": a.expanded}.items()
              if v is not None}
    if not fields:
        raise SystemExit("nothing to update: pass --prefix, --position, --expanded or --collapsed")
    _print(c.patch_branch(a.branch_id, **fields))


def branch_delete(c, a):
    try:
        b = c.get_branch(a.branch_id)
        what = f"branch {a.branch_id} placing {_note_label(c, b['noteId'])} under {b['parentNoteId']}"
    except Exception:
        what = f"branch {a.branch_id}"
    if _guard(a, f"DELETE {what}; if it is the note's last branch, the note is deleted too"):
        _print(c.delete_branch(a.branch_id))
    else:
        return DRY_RUN_EXIT


def attribute_create(c, a):
    _print(c.create_attribute(a.note, a.type, a.name, a.value or "", isInheritable=a.inheritable or None,
                              position=a.position))


def attribute_get(c, a): _print(c.get_attribute(a.attribute_id))


def attribute_update(c, a):
    fields = {k: v for k, v in {"value": a.value, "position": a.position}.items() if v is not None}
    if not fields:
        raise SystemExit("nothing to update: pass --value or --position")
    _print(c.patch_attribute(a.attribute_id, **fields))


def attribute_delete(c, a):
    if _guard(a, f"DELETE attribute {a.attribute_id}"):
        _print(c.delete_attribute(a.attribute_id))
    else:
        return DRY_RUN_EXIT


def attachment_create(c, a):
    att = c.create_attachment(a.owner, a.role, a.mime, a.title, a.text or "", position=a.position)
    if a.file:
        c.put_attachment_content(att["attachmentId"], Path(a.file).read_bytes(), binary=True)
        att = c.get_attachment(att["attachmentId"])
    _print(att)


def attachment_get(c, a): _print(c.get_attachment(a.attachment_id))


def attachment_update(c, a):
    fields = {k: v for k, v in {"title": a.title, "role": a.role, "mime": a.mime, "position": a.position}.items()
              if v is not None}
    if not fields:
        raise SystemExit("nothing to update: pass --title, --role, --mime or --position")
    _print(c.patch_attachment(a.attachment_id, **fields))


def attachment_delete(c, a):
    if _guard(a, f"DELETE attachment {a.attachment_id}"):
        _print(c.delete_attachment(a.attachment_id))
    else:
        return DRY_RUN_EXIT


def attachment_content(c, a): _write_or_print(c.get_attachment_content(a.attachment_id), a.out)


def attachment_set_content(c, a):
    content, binary = _content_arg(a)
    if _guard(a, f"REPLACE the content of attachment {a.attachment_id} ({len(content)} bytes/chars)"):
        _print(c.put_attachment_content(a.attachment_id, content, binary))
    else:
        return DRY_RUN_EXIT


CALENDAR = {
    "inbox": ("get_inbox_note", "date", "YYYY-MM-DD"),
    "day": ("get_day_note", "date", "YYYY-MM-DD"),
    "week-first-day": ("get_week_first_day_note", "date", "YYYY-MM-DD"),
    "week": ("get_week_note", "week", "ISO week, e.g. 2025-W01"),
    "month": ("get_month_note", "month", "YYYY-MM"),
    "year": ("get_year_note", "year", "YYYY"),
}


# -- parser ------------------------------------------------------------------------------------------

def _yes(p):
    p.add_argument("--yes", action="store_true", help="actually perform this destructive action")


def _content_opts(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--text", help="text content (sent as text/plain)")
    g.add_argument("--file", help="read content from a file (sent as raw bytes)")
    p.add_argument("--binary", action="store_true", help="send --text as application/octet-stream")
    _yes(p)


def register(groups):
    root = groups.add_parser("etapi", help="talk to a Trilium server through ETAPI, without the user's rules "
                                           f"(env: TRILIUM_URL, TRILIUM_ETAPI_TOKEN; {RAW_WRITES}=1 allows changes)")
    res = root.add_subparsers(dest="resource", required=True)

    def cmd(sub, name, fn, help, *positional):
        p = sub.add_parser(name, help=help)
        for arg in positional:
            p.add_argument(arg)
        p.set_defaults(etapi_fn=fn)
        return p

    cmd(res, "app-info", app_info, "server version, database/sync versions, data directory")
    cmd(res, "backup", backup, "create backup-<name>-<timestamp>.db on the server; 'notes backup' also saves the rules", "name")

    p = cmd(res, "search", search, "search notes with Trilium search syntax", "query")
    p.add_argument("--fast", action="store_true", help="fast search (does not look into content)")
    p.add_argument("--archived", action="store_true", help="include archived notes")
    p.add_argument("--ancestor", help="only notes under this noteId")
    p.add_argument("--depth", help="ancestor depth, e.g. eq1, lt4, gt2")
    p.add_argument("--order-by", help="property to order by, e.g. title, dateModified")
    p.add_argument("--desc", action="store_true", help="descending order")
    p.add_argument("--limit", type=int)
    p.add_argument("--brief", action="store_true", help="print only noteId, title and type")

    note = res.add_parser("note", help="notes").add_subparsers(dest="action", required=True)
    cmd(note, "get", note_get, "note metadata (title, type, attributes, parents, children)", "note_id")
    p = cmd(note, "create", note_create, "create a note")
    p.add_argument("--parent", required=True, help="parent noteId ('root' for the top level)")
    p.add_argument("--title", required=True)
    p.add_argument("--type", default="text", help="text, code, file, image, search, book, relationMap, render, ...")
    p.add_argument("--mime", help="required for code/file/image, e.g. application/json")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--content", help="initial content (HTML for text notes)")
    g.add_argument("--content-file", help="read initial content from a UTF-8 file")
    p.add_argument("--position", type=int, help="notePosition among siblings (10, 20, ...)")
    p.add_argument("--prefix", help="branch prefix")
    p = cmd(note, "update", note_update, "change title/type/mime", "note_id")
    p.add_argument("--title")
    p.add_argument("--type")
    p.add_argument("--mime")
    _yes(cmd(note, "delete", note_delete, "delete a note (guarded)", "note_id"))
    cmd(note, "undelete", note_undelete, "restore a deleted note", "note_id")
    cmd(note, "content", note_content, "print note content (or --out FILE)", "note_id").add_argument("--out")
    _content_opts(cmd(note, "set-content", note_set_content, "replace note content (guarded)", "note_id"))
    p = cmd(note, "export", note_export, "export a subtree as ZIP ('root' for everything)", "note_id")
    p.add_argument("--format", choices=["html", "markdown", "share"], default="html")
    p.add_argument("--out", required=True)
    p = cmd(note, "import", note_import, "import a ZIP under a parent note (guarded)", "parent")
    p.add_argument("--file", required=True)
    _yes(p)
    cmd(note, "revisions", note_revisions, "list a note's revisions", "note_id")
    p = cmd(note, "snapshot", note_snapshot, "save a revision of the note now", "note_id")
    p.add_argument("--format", choices=["html", "markdown"], default="html")
    cmd(note, "attachments", note_attachments, "list a note's attachments", "note_id")
    cmd(note, "history", note_history, "recent changes").add_argument("--ancestor")
    cmd(note, "reorder", note_reorder, "push child note ordering to clients", "parent_id")

    rev = res.add_parser("revision", help="note revisions").add_subparsers(dest="action", required=True)
    cmd(rev, "get", revision_get, "revision metadata", "revision_id")
    cmd(rev, "content", revision_content, "print revision content (or --out FILE)", "revision_id").add_argument("--out")

    br = res.add_parser("branch", help="tree placements (clone/move)").add_subparsers(dest="action", required=True)
    p = cmd(br, "create", branch_create, "place a note under another parent (clone)")
    p.add_argument("--note", required=True)
    p.add_argument("--parent", required=True)
    p.add_argument("--prefix")
    p.add_argument("--position", type=int)
    cmd(br, "get", branch_get, "branch metadata", "branch_id")
    p = cmd(br, "update", branch_update, "change prefix/position/expanded", "branch_id")
    p.add_argument("--prefix")
    p.add_argument("--position", type=int)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--expanded", dest="expanded", action="store_const", const=True)
    g.add_argument("--collapsed", dest="expanded", action="store_const", const=False)
    _yes(cmd(br, "delete", branch_delete, "remove a placement; deletes the note if last (guarded)", "branch_id"))

    at = res.add_parser("attribute", help="labels and relations").add_subparsers(dest="action", required=True)
    p = cmd(at, "create", attribute_create, "add a label or relation")
    p.add_argument("--note", required=True)
    p.add_argument("--type", choices=["label", "relation"], required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--value", help="label value, or target noteId for a relation")
    p.add_argument("--inheritable", action="store_true")
    p.add_argument("--position", type=int)
    cmd(at, "get", attribute_get, "attribute metadata", "attribute_id")
    p = cmd(at, "update", attribute_update, "change value/position", "attribute_id")
    p.add_argument("--value")
    p.add_argument("--position", type=int)
    _yes(cmd(at, "delete", attribute_delete, "delete an attribute (guarded)", "attribute_id"))

    att = res.add_parser("attachment", help="note attachments").add_subparsers(dest="action", required=True)
    p = cmd(att, "create", attachment_create, "attach text or a file to a note")
    p.add_argument("--owner", required=True, help="owner noteId")
    p.add_argument("--role", choices=["file", "image"], default="file")
    p.add_argument("--mime", required=True)
    p.add_argument("--title", required=True)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--text", help="text content")
    g.add_argument("--file", help="upload this file's bytes")
    p.add_argument("--position", type=int)
    cmd(att, "get", attachment_get, "attachment metadata", "attachment_id")
    p = cmd(att, "update", attachment_update, "change title/role/mime/position", "attachment_id")
    p.add_argument("--title")
    p.add_argument("--role", choices=["file", "image"])
    p.add_argument("--mime")
    p.add_argument("--position", type=int)
    _yes(cmd(att, "delete", attachment_delete, "delete an attachment (guarded)", "attachment_id"))
    cmd(att, "content", attachment_content, "print content (or --out FILE)", "attachment_id").add_argument("--out")
    _content_opts(cmd(att, "set-content", attachment_set_content, "replace content (guarded)", "attachment_id"))

    cal = res.add_parser("calendar", help="journal notes (created on demand)").add_subparsers(
        dest="action", required=True)
    for name, (method, arg, fmt) in CALENDAR.items():
        p = cal.add_parser(name, help=f"{name} note for {fmt}")
        p.add_argument("value", metavar=arg.upper(), help=fmt)
        p.set_defaults(etapi_fn=lambda c, a, m=method: _print(getattr(c, m)(a.value)))


def run(args, client=None):
    from .client import ConfigError, EtapiError
    try:
        client = client or EtapiClient.from_env()
        return args.etapi_fn(client, args) or 0
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except EtapiError as e:
        print(json.dumps({"error": {"status": e.status, "code": e.code, "message": e.message}}), file=sys.stderr)
        return 1
