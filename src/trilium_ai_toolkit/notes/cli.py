"""Command line: python -m trilium_ai_toolkit notes <command>. Prints one JSON object. Exit 0 = done, 1 = stopped with a reason, or rules that don't hold."""
import json

from ..etapi import ConfigError, EtapiClient, EtapiError
from . import reading, rules_file, templates, upkeep, writing
from .tree import Stop

COMMANDS = {
    "types": (reading.types_arguments, reading.types), "find": (reading.find_arguments, reading.find), "read": (reading.read_arguments, reading.read),
    "create": (writing.create_arguments, writing.create), "update": (writing.update_arguments, writing.update),
    "rename": (writing.rename_arguments, writing.rename), "delete": (writing.delete_arguments, writing.delete),
    "backup": (upkeep.backup_arguments, upkeep.backup)}
RULES_COMMANDS = {"show": (upkeep.show_arguments, upkeep.show), "create-copy": (upkeep.create_copy_arguments, upkeep.create_copy)}
TEMPLATE_COMMANDS = {
    "list": (templates.list_arguments, templates.list_templates), "read": (templates.read_arguments, templates.read),
    "create": (templates.create_arguments, templates.create), "update": (templates.update_arguments, templates.update),
    "delete": (templates.delete_arguments, templates.delete)}


def register(groups):
    sub = groups.add_parser("notes", help="find, read and change notes within the user's rules").add_subparsers(dest="cmd", required=True)

    def add(to, commands):
        for name, (arguments, action) in commands.items():
            p = to.add_parser(name, help=action.__doc__, description=action.__doc__)
            arguments(p)
            p.set_defaults(notes_fn=action)

    add(sub, COMMANDS)
    add(sub.add_parser("template", help="work with templates").add_subparsers(dest="template_cmd", required=True), TEMPLATE_COMMANDS)
    add(sub.add_parser("rules", help="show and check the rules").add_subparsers(dest="rules_cmd", required=True), RULES_COMMANDS)


def run(args):
    """Without a valid rules file, rules is None: every command that changes notes refuses, and the others warn."""
    try:
        rules, warning = rules_file.load(), {}
    except Stop as e:
        rules, warning = None, {"rulesWarning": f"Notes can be read but not changed. {e}"}
    try:
        result = args.notes_fn(EtapiClient.from_env(), args, rules)
    except (Stop, ConfigError, EtapiError) as e:
        print(json.dumps({"stopped": str(e), **warning}, ensure_ascii=False))
        return 1
    print(json.dumps({**warning, **result}, ensure_ascii=False, indent=1))
    return 1 if result.get("holds") is False else 0
