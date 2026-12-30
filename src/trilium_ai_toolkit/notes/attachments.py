"""List, save, add and delete the files and images attached to a note.

Trilium keeps things of its own in attachments too, such as the layout of a table. Those have other roles, and are off limits.
"""
import mimetypes
from html import escape
from pathlib import Path
from urllib.parse import quote

from ..etapi import EtapiError
from .tree import Stop, Tree, digest, is_markdown, reads, version, writable
from .upkeep import back_up_first

ROLES = ("file", "image")


def describe(x, text):
    return {"id": x["attachmentId"], "title": x["title"], "role": x["role"], "mime": x["mime"], "size": x.get("contentLength"),
            "inText": x["attachmentId"] in text, **({"madeByTrilium": True} if x["role"] not in ROLES else {}),
            **({"unusedSince": x["utcDateScheduledForErasureSince"][:19]} if x.get("utcDateScheduledForErasureSince") else {})}


def text_of(tree, n):
    return tree.content(n["noteId"]) if n["type"] in ("text", "code") else ""


def get(tree, attachment_id):
    x = tree.client.get_attachment(attachment_id)
    return x, tree.get(x["ownerId"])


def list_arguments(p):
    p.add_argument("id", help="note ID")


@reads
def list_attachments(tree, a, rules):
    """List the attachments of a note. Trilium erases the ones marked unusedSince after a while."""
    n = tree.get(a.id)
    text = text_of(tree, n)
    return {"note": tree.path(a.id), "version": version(n), "attachments": [describe(x, text) for x in tree.client.get_note_attachments(a.id)]}


def download_arguments(p):
    p.add_argument("attachment", help="attachment ID, from attachment list")
    p.add_argument("--out", required=True, metavar="FILE", help="a new file; one that exists is never replaced")


@reads
def download(tree, a, rules):
    """Save an attachment to a file."""
    x, n = get(tree, a.attachment)
    data = tree.client.get_attachment_content(a.attachment)
    try:
        with open(a.out, "xb") as f:
            f.write(data)
    except OSError as e:
        raise Stop(f"Can't write {a.out}: {e}")
    return {"written": a.out, "bytes": len(data), "title": x["title"], "note": tree.path(n["noteId"])}


def changeable(tree, rules, n, wanted):
    why = rules.why(tree, n["noteId"], "update")
    if why:
        raise Stop(f"{n['title']!r} can't be updated: {why}.")
    if version(n) != wanted:
        raise Stop("The note changed since you read it. Read it again.")


def add_arguments(p):
    p.add_argument("id", help="note ID")
    p.add_argument("--file", required=True, help="the file to attach")
    p.add_argument("--version", required=True, help="the version read printed")
    p.add_argument("--title", help="default: the name of the file")
    p.add_argument("--mime", help="the kind of file, such as application/pdf; default: guessed from its name")
    p.add_argument("--dry-run", action="store_true")


def mention(note_id, attachment_id, title, role, markdown):
    """How the note's text shows the attachment."""
    image, link = f"api/attachments/{attachment_id}/image/{quote(title, safe='')}", f"#root/{note_id}?viewMode=attachments&attachmentId={attachment_id}"
    if markdown:
        name = "".join("\\" + c if c in "\\[]" else c for c in title)
        return f"![{name}]({image})" if role == "image" else f"[{name}]({link})"
    return f'<figure class="image"><img src="{escape(image)}"></figure>' if role == "image" else f'<p><a class="reference-link" href="{escape(link)}">{escape(title)}</a></p>'


def add(client, a, rules):
    """Attach a file or image to a note, and add it to the end of the text: Trilium erases attachments the text doesn't show."""
    tree = writable(client, rules)
    n = tree.get(a.id)
    changeable(tree, rules, n, a.version)
    if n["type"] != "text" and not is_markdown(n):
        raise Stop("Files can only be attached to text and Markdown notes.")
    try:
        data = Path(a.file).read_bytes()
    except OSError as e:
        raise Stop(f"Can't read {a.file}: {e}")
    title = (Path(a.file).name if a.title is None else a.title).strip()
    mime = (a.mime or mimetypes.MimeTypes().guess_type(a.file)[0] or "application/octet-stream").strip()  # not the system's list, which differs per computer
    role = "image" if mime.startswith("image/") else "file"
    if not title or not mime:
        raise Stop("The title and the kind of file can't be empty.")
    if any(x["title"].lower() == title.lower() for x in client.get_note_attachments(a.id)):
        raise Stop(f"This note already has an attachment titled {title!r}. Choose another title.")
    if a.dry_run:
        return {"wouldAttach": title, "role": role, "mime": mime, "bytes": len(data), "note": tree.path(a.id)}
    old, markdown = tree.content(a.id), is_markdown(n)
    new = client.create_attachment(a.id, role, mime, title)["attachmentId"]
    try:
        client.put_attachment_content(new, data, binary=True)
    except EtapiError as e:
        try:
            client.delete_attachment(new)
        except EtapiError as e2:
            raise Stop(f"Uploading failed ({e}), and the empty attachment {new} may still be there: {e2}")
        raise Stop(f"Nothing was attached. Uploading failed: {e}")
    try:
        client.put_note_content(a.id, old + ("\n\n" if markdown else "\n") + mention(a.id, new, title, role, markdown))
        now = Tree(client, rules.top).get(a.id)
    except EtapiError as e:
        raise Stop(f"The file was attached as {new}, but the note's text may not show it yet. Read the note before trying again. {e}")
    return {"attached": {"id": new, "title": title, "role": role, "mime": mime, "bytes": len(data)}, "note": tree.path(a.id), "version": version(now)}


def delete_arguments(p):
    p.add_argument("attachment", help="attachment ID, from attachment list")
    p.add_argument("--version", required=True, help="the version of the note that read or attachment list printed")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to delete this file")


def delete(client, a, rules):
    """Delete an attached file or image that the text no longer shows. The toolkit can't undo this. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    x, n = get(tree, a.attachment)
    changeable(tree, rules, n, a.version)
    if x["role"] not in ROLES:
        raise Stop(f"{x['title']!r} is not a file or image but something Trilium keeps for itself ({x['role']}).")
    if a.attachment in text_of(tree, n):
        raise Stop(f"The text of {n['title']!r} still shows {x['title']!r}. Take it out first, with update --replace and --drop-embeds.")
    plan = digest([a.attachment, x["blobId"], x["title"], a.version])
    report = {"attachment": x["title"], "size": x.get("contentLength"), "note": tree.path(n["noteId"])}
    if not a.confirm:
        return {"nothingDeleted": "Ask the user, then rerun with --confirm PLAN. To keep a copy, download it first.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    saved = back_up_first(client, rules, "attachment")
    client.delete_attachment(a.attachment)
    return {"deleted": x["title"], **report, "backup": saved}
