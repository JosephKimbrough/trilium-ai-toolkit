"""See and restore earlier versions of a note. Trilium keeps them itself; its API can't restore one, so that is done here."""
import re

from ..etapi import EtapiError
from .reading import plain
from .tree import Stop, Tree, digest, is_markdown, reads, version, writable
from .writing import embeds

ATTACHMENT = re.compile(r'api/attachments/(\w+)|\battachmentId=(\w+)|data-attachment-id="(\w+)"')
NOTE = re.compile(r'#root/(?:\w+/)*(\w+)|data-note-id="(\w+)"')


def mentioned(pattern, text):
    return {next(filter(None, m.groups())) for m in pattern.finditer(text)}


def describe(rev):
    return {"id": rev["revisionId"], "lastEdited": rev["dateLastEdited"][:19], "saved": rev["dateCreated"][:19], "title": rev["title"],
            **{k: rev[k] for k in ("source", "description") if rev.get(k)}, "size": rev.get("contentLength")}


def list_arguments(p):
    p.add_argument("id", help="note ID")


@reads
def list_revisions(tree, a, rules):
    """List the earlier versions of a note, newest first."""
    n = tree.get(a.id)
    found = sorted(tree.client.get_note_revisions(a.id), key=lambda r: r["utcDateCreated"], reverse=True)
    return {"note": tree.path(n["noteId"]), "version": version(n), "revisions": [describe(r) for r in found]}


def get(tree, revision_id):
    rev = tree.client.get_revision(revision_id)
    return rev, tree.get(rev["noteId"])


def text_of(tree, rev):
    if rev.get("isProtected"):
        raise Stop("This revision is encrypted, so the API can't read it.")
    if rev["type"] not in ("text", "code"):
        raise Stop(f"Only text and code notes can be shown or restored. This is a {rev['type']} note.")
    return tree.client.get_revision_content(rev["revisionId"]).decode("utf-8", "replace")


def read_arguments(p):
    p.add_argument("revision", help="revision ID, from revision list")
    p.add_argument("--html", action="store_true", help="the stored HTML instead of plain text")


@reads
def read(tree, a, rules):
    """Read one earlier version of a note."""
    rev, n = get(tree, a.revision)
    text = text_of(tree, rev)
    return {"note": tree.path(n["noteId"]), **describe(rev), "text": text if a.html or rev["type"] == "code" else plain(text)}


def restore_arguments(p):
    p.add_argument("revision", help="revision ID, from revision list")
    p.add_argument("--version", required=True, help="the version of the note that read or revision list printed")
    p.add_argument("--drop-embeds", action="store_true", help="the user also agreed to lose embedded notes, images or attachments that the old text doesn't have")
    p.add_argument("--confirm", metavar="PLAN", help="the plan the preview printed; only after the user agreed to bring back this text")


def restore(client, a, rules):
    """Bring back the text of an earlier version, not its title or fields. The text of now is kept as a revision. Shows the effect unless --confirm is given."""
    tree = writable(client, rules)
    rev, n = get(tree, a.revision)
    i, why = n["noteId"], rules.why(tree, n["noteId"], "update")
    if why:
        raise Stop(f"{n['title']!r} can't be updated: {why}.")
    if version(n) != a.version:
        raise Stop("The note changed since you read it. Read it again.")
    if rev["type"] != n["type"] or n["type"] == "code" and rev["mime"] != n["mime"]:
        raise Stop("The note was of another type then, so its text doesn't fit it now.")
    if rev.get("source") == "fragment":
        raise Stop("This revision holds only a part of the note.")
    old, new = tree.content(i), text_of(tree, rev)
    if new == old:
        return {"unchanged": "The note already has this text."}
    # A revision has its own copies of the attachments, and links to those. They go when Trilium cleans up its revisions.
    if mentioned(ATTACHMENT, new) - {x["attachmentId"] for x in client.get_note_attachments(i)}:
        raise Stop("The old text shows files or images that belong to the revision, and the API can't bring those back. Ask the user to restore it in Trilium.")
    lost = embeds(old) - embeds(new)
    broken = sorted(mentioned(NOTE, new) - set(tree.notes)) if n["type"] == "text" or is_markdown(n) else []
    plan = digest([i, a.version, a.revision, rev["blobId"]])
    report = {"note": tree.path(i), "textFrom": rev["dateLastEdited"][:19], "characters": f"{len(old)} -> {len(new)}", "losesEmbeds": sorted(lost), "linksToMissingNotes": broken}
    if not a.confirm:
        return {"nothingRestored": "Ask the user, then rerun with --confirm PLAN.", "plan": plan, **report}
    if a.confirm != plan:
        raise Stop("This is not what was previewed. Run without --confirm and show the user the result.")
    if lost and not a.drop_embeds:
        raise Stop(f"This would remove {len(lost)} embedded note(s), image(s) or attachment(s): {', '.join(sorted(lost)[:5])}. Needs --drop-embeds.")
    keep_current(client, n)
    client.put_note_content(i, new)
    try:
        return {"restored": tree.path(i), **report, "version": version(Tree(client, rules.top).get(i))}
    except EtapiError as e:
        return {"restored": tree.path(i), **report, "problem": f"The text was saved, but the note couldn't be read back: {e}"}


def keep_current(client, n, what="restored"):
    """Save the text of now as a revision, and make sure that it is there: a note can be set to keep none."""
    i = n["noteId"]
    before = {r["revisionId"] for r in client.get_note_revisions(i)}
    client.create_revision(i)
    after = client.get_note_revisions(i)
    if not any(r["revisionId"] not in before or r["blobId"] == n["blobId"] for r in after):
        raise Stop(f"Nothing was {what}, because Trilium didn't keep the current text as a revision. The note may be set to keep none.")
