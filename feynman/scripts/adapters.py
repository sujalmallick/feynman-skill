#!/usr/bin/env python3
"""Adapter interface and built-in Tier 3 adapters for FEYNMAN (stdlib only, Python 3.10+).

Every framework adapter implements:
  - detect(inventory) -> bool
  - extract(inventory, unresolved) -> dict[str, list]
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class RepoInventory:
    """Tier 1 repository inventory passed to framework adapters."""

    repo_root: Path
    collected: list[tuple[Path, str, bytes, str]]
    files: list[dict[str, Any]]
    stack: dict[str, Any]
    language_counts: dict[str, int]


class FrameworkAdapter(Protocol):
    name: str
    languages: tuple[str, ...]
    tier: int

    def detect(self, inventory: RepoInventory) -> bool:
        ...

    def extract(
        self, inventory: RepoInventory, unresolved: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        ...


class FastAPISQLAlchemyAdapter:
    """Tier 3 Python AST adapter for FastAPI routes and SQLAlchemy models/operations."""

    name = "fastapi_sqlalchemy"
    languages = ("python",)
    tier = 3

    def detect(self, inventory: RepoInventory) -> bool:
        return inventory.language_counts.get("python", 0) > 0

    def extract(
        self, inventory: RepoInventory, unresolved: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        try:
            from scan import analyze_python_files
        except ImportError:
            from .scan import analyze_python_files

        return analyze_python_files(inventory.collected, unresolved)


class ReactViteAdapter:
    """Tier 3 JS/TS tokenizer adapter for React/Vite API calls, UI events, and symbols."""

    name = "react_vite"
    languages = ("javascript", "typescript")
    tier = 3

    def detect(self, inventory: RepoInventory) -> bool:
        return (
            inventory.language_counts.get("javascript", 0) > 0
            or inventory.language_counts.get("typescript", 0) > 0
        )

    def extract(
        self, inventory: RepoInventory, unresolved: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        try:
            from js_scan import analyze_js_ts_files
        except ImportError:
            from .js_scan import analyze_js_ts_files

        return analyze_js_ts_files(inventory.collected, unresolved)


DEFAULT_ADAPTERS: tuple[FrameworkAdapter, ...] = (
    FastAPISQLAlchemyAdapter(),
    ReactViteAdapter(),
)
