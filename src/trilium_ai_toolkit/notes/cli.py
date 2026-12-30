"""Command line: python -m trilium_ai_toolkit notes <command>. Prints one JSON object. Exit 0 = done, 1 = stopped with a reason."""
import json

from ..etapi import ConfigError, EtapiClient, EtapiError
from . import reading, templates, writing
from .tree import Stop

COMMANDS = {
    "types": (reading.types_arguments, reading.types), "find": (reading.find_arguments, reading.find), "read": (reading.read_arguments, reading.read),
    "create": (writing.create_arguments, writing.create), "update": (writing.update_arguments, writing.update),
    "rename": (writing.rename_arguments, writing.rename), "delete": (writing.delete_arguments, writing.delete)}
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


def run(args, rules=None):
    """rules stays None until there is a rules file to load, so every writing command refuses."""
    try:
        result = args.notes_fn(EtapiClient.from_env(), args, rules)
    except (Stop, ConfigError, EtapiError) as e:
        print(json.dumps({"stopped": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0
