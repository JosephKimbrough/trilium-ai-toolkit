"""Workspace locations. Override with TRILIUM_WORKSPACE / TRILIUM_DOCS environment variables."""
import os
from pathlib import Path

ROOT = Path(os.environ.get("TRILIUM_WORKSPACE") or Path(__file__).resolve().parents[2])
TRILIUM_DOCS = Path(os.environ.get("TRILIUM_DOCS") or ROOT / "Trilium" / "docs")
LLMS_DATA = ROOT / "data" / "llms"
OUTPUT_DIR = ROOT / "dist" / "llms"


def doc_file(docs_root: Path, doc_path: str) -> Path:
    """The file for a doc path. Doc paths are stored with backslashes on every OS, so never join them directly."""
    return docs_root.joinpath(*doc_path.split("\\"))
