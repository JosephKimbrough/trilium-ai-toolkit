"""Guarded work on notes: every change is checked against the user's rules before anything is written.

The raw client in trilium_ai_toolkit.etapi has no such checks.
"""
from .rules import Guard, Rules
from .tree import Stop, Tree, version

__all__ = ["Guard", "Rules", "Stop", "Tree", "version"]
