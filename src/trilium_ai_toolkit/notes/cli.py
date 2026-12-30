"""Command line: python -m trilium_ai_toolkit notes <command>. Prints one JSON object. Exit 0 = done, 1 = stopped with a reason, or rules that don't hold."""
import json

from ..etapi import ConfigError, EtapiClient, EtapiError
from . import attachments, fetch, fields, pages, places, reading, revisions, rules_file, sources, taxonomy, templates, upkeep, writing
from .tree import Stop

COMMANDS = {
    "types": (reading.types_arguments, reading.types), "find": (reading.find_arguments, reading.find), "read": (reading.read_arguments, reading.read),
    "tree": (reading.tree_arguments, reading.show_tree), "fetch": (fetch.fetch_arguments, fetch.fetch),
    "create": (writing.create_arguments, writing.create), "update": (writing.update_arguments, writing.update),
    "rename": (writing.rename_arguments, writing.rename), "delete": (writing.delete_arguments, writing.delete),
    "undelete": (places.undelete_arguments, places.undelete), "move": (places.move_arguments, places.move),
    "clone": (places.clone_arguments, places.clone), "remove-place": (places.remove_place_arguments, places.remove_place),
    "backup": (upkeep.backup_arguments, upkeep.backup)}
RULES_COMMANDS = {"show": (upkeep.show_arguments, upkeep.show), "create-copy": (upkeep.create_copy_arguments, upkeep.create_copy)}
CATEGORY_COMMANDS = {"create": (taxonomy.create_arguments, taxonomy.create)}
FIELD_COMMANDS = {"set": (fields.set_arguments, fields.set_field)}
TEMPLATE_COMMANDS = {
    "list": (templates.list_arguments, templates.list_templates), "read": (templates.read_arguments, templates.read),
    "create": (templates.create_arguments, templates.create), "update": (templates.update_arguments, templates.update),
    "delete": (templates.delete_arguments, templates.delete)}
REVISION_COMMANDS = {"list": (revisions.list_arguments, revisions.list_revisions), "read": (revisions.read_arguments, revisions.read),
                     "restore": (revisions.restore_arguments, revisions.restore)}
ATTACHMENT_COMMANDS = {
    "list": (attachments.list_arguments, attachments.list_attachments), "download": (attachments.download_arguments, attachments.download),
    "add": (attachments.add_arguments, attachments.add), "delete": (attachments.delete_arguments, attachments.delete)}

PAGE_COMMANDS = {
    "list": (pages.list_arguments, pages.list_pages), "read": (pages.read_arguments, pages.read), "check": (pages.check_arguments, pages.check),
    "update": (pages.update_arguments, pages.update), "publish": (pages.publish_arguments, pages.publish), "create": (pages.create_arguments, pages.create),
    "refresh-fields": (pages.refresh_fields_arguments, pages.refresh_fields), "register": (pages.register_arguments, pages.register), "render": (pages.render_arguments, pages.render), "widget": (pages.widget_arguments, pages.widget)}
SOURCE_COMMANDS = {
    "list": (sources.list_arguments, sources.list_sources), "read": (sources.read_arguments, sources.read),
    "add": (sources.add_arguments, sources.add), "update": (sources.update_arguments, sources.update)}


def register(groups):
    sub = groups.add_parser("notes", help="find, read and change notes within the user's rules").add_subparsers(dest="cmd", required=True)

    def add(to, commands):
        for name, (arguments, action) in commands.items():
            p = to.add_parser(name, help=action.__doc__, description=action.__doc__)
            arguments(p)
            p.set_defaults(notes_fn=action)

    add(sub, COMMANDS)
    add(sub.add_parser("category", help="make the places that hold other notes").add_subparsers(dest="category_cmd", required=True), CATEGORY_COMMANDS)
    add(sub.add_parser("field", help="define the fields of notes").add_subparsers(dest="field_cmd", required=True), FIELD_COMMANDS)
    add(sub.add_parser("template", help="work with templates").add_subparsers(dest="template_cmd", required=True), TEMPLATE_COMMANDS)
    add(sub.add_parser("revision", help="see and restore earlier versions of a note").add_subparsers(dest="revision_cmd", required=True), REVISION_COMMANDS)
    add(sub.add_parser("attachment", help="work with the files and images of a note").add_subparsers(dest="attachment_cmd", required=True), ATTACHMENT_COMMANDS)
    add(sub.add_parser("page", help="work with scripted pages").add_subparsers(dest="page_cmd", required=True), PAGE_COMMANDS)
    add(sub.add_parser("source", help="work with the code that scripted pages share").add_subparsers(dest="source_cmd", required=True), SOURCE_COMMANDS)
    add(sub.add_parser("rules", help="show and check the rules").add_subparsers(dest="rules_cmd", required=True), RULES_COMMANDS)


def run(args):
    """Without a valid rules file, rules is None: every command that changes notes refuses, and the others warn."""
    try:
        rules, warning = rules_file.load(), {}
    except Stop as e:
        rules, warning = None, {"rulesWarning": f"Notes can be read but not changed. {e}"}
    try:
        client = EtapiClient.from_env()
        client.can_write = False  # tree.writable unlocks it once the rules hold, whatever TRILIUM_RAW_WRITES says
        result = args.notes_fn(client, args, rules)
    except (Stop, ConfigError, EtapiError) as e:
        print(json.dumps({"stopped": str(e), **warning}, ensure_ascii=False))
        return 1
    print(json.dumps({**warning, **result}, ensure_ascii=False, indent=1))
    return 1 if result.get("holds") is False else 0
