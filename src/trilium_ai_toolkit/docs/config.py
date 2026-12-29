import json
from collections import OrderedDict

from .. import paths


def load_config():
    cfg = json.loads((paths.LLMS_DATA / "config.json").read_text(encoding="utf-8"))
    cfg["user_guide_sections"] = OrderedDict(cfg["user_guide_sections"])
    cfg["developer_guide_sections"] = OrderedDict(cfg["developer_guide_sections"])
    return cfg
