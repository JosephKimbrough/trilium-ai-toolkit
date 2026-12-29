"""Workspace locations. Override with TRILIUM_WORKSPACE / TRILIUM_DOCS environment variables."""
import os
from pathlib import Path

ROOT = Path(os.environ.get("TRILIUM_WORKSPACE") or Path(__file__).resolve().parents[2])
TRILIUM_DOCS = Path(os.environ.get("TRILIUM_DOCS") or ROOT / "Trilium" / "docs")
LLMS_DATA = ROOT / "data" / "llms"
OUTPUT_DIR = ROOT / "dist" / "llms"
