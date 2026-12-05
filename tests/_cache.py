"""Test-only session cache for scan_repo() to avoid redundant subprocess spawns."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "feynman" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from scan import scan_repo  # noqa: E402

_SCAN_CACHE: dict[Path, dict] = {}


def get_cached_scan(root: Path) -> dict:
    resolved = root.resolve()
    if resolved not in _SCAN_CACHE:
        _SCAN_CACHE[resolved] = scan_repo(resolved)
    return copy.deepcopy(_SCAN_CACHE[resolved])
