import pytest

from trilium_ai_toolkit.notes import rules_file


@pytest.fixture(autouse=True)
def rules_path(tmp_path, monkeypatch):
    """Where the tests keep a rules file. Never the user's own."""
    path = tmp_path / "trilium-rules.toml"
    monkeypatch.setattr(rules_file, "PATH", path)
    return path
