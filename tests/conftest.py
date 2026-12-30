import pytest

from trilium_ai_toolkit.etapi import RAW_WRITES
from trilium_ai_toolkit.notes import rules_file


@pytest.fixture(autouse=True)
def rules_path(tmp_path, monkeypatch):
    """Where the tests keep a rules file. Never the user's own, and never the user's Trilium either."""
    monkeypatch.setenv("TRILIUM_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("TRILIUM_ETAPI_TOKEN", raising=False)
    monkeypatch.delenv(RAW_WRITES, raising=False)
    path = tmp_path / "trilium-rules.toml"
    monkeypatch.setattr(rules_file, "PATH", path)
    return path
