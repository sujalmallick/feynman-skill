#!/usr/bin/env python3
"""FEYNMAN cross-agent skill installer (stdlib only, Python 3.10+).

Installs the feynman/ skill folder into project or user skill discovery paths
for Antigravity, Claude Code, Cursor, Codex CLI, and Gemini CLI.
Uses symlinks when permitted, falling back to directory copy.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

SKILL_NAME = "feynman"
SKILL_SOURCE = Path(__file__).resolve().parent.parent

# Official workspace (project) and global (user) skill discovery paths
AGENT_PATHS = {
    "antigravity": {
        "project": ".agents/skills/feynman",
        "user": "~/.gemini/config/skills/feynman",
        "invoke": "Ask naturally (e.g. 'explain my project') or run /feynman in Antigravity",
    },
    "claude": {
        "project": ".claude/skills/feynman",
        "user": "~/.claude/skills/feynman",
        "invoke": "Ask naturally or run /feynman in Claude Code",
    },
    "cursor": {
        "project": ".cursor/skills/feynman",
        "user": "~/.cursor/skills/feynman",
        "invoke": "Ask naturally or run /feynman in Cursor Agent",
    },
    "codex": {
        "project": ".codex/skills/feynman",
        "user": "~/.codex/skills/feynman",
        "invoke": "Ask naturally or invoke $feynman in Codex CLI",
    },
    "gemini": {
        "project": ".gemini/skills/feynman",
        "user": "~/.gemini/skills/feynman",
        "invoke": "Ask naturally; Gemini CLI activates feynman via activate_skill",
    },
}


def resolve_target(
    agent: str, scope: str, project_root: Path, home_dir: Path | None = None
) -> Path:
    spec = AGENT_PATHS[agent][scope]
    if scope == "project":
        allowed_base = project_root.resolve()
        raw_target = Path(os.path.abspath(allowed_base / spec))
    else:
        allowed_base = (home_dir or Path.home()).resolve()
        rel_user = spec[2:] if spec.startswith("~/") else spec
        raw_target = Path(os.path.abspath(allowed_base / rel_user))

    if not raw_target.is_relative_to(allowed_base):
        raise ValueError(f"Refusing to write outside allowed base: {raw_target}")
    if raw_target.name != SKILL_NAME:
        raise ValueError(f"Target must end with '{SKILL_NAME}': {raw_target}")
    return raw_target


def _remove_existing(target: Path) -> None:
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)


def install_for_agent(
    agent: str,
    scope: str,
    project_root: Path,
    dry_run: bool,
    force: bool,
    uninstall: bool,
    home_dir: Path | None = None,
) -> tuple[bool, str]:
    target = resolve_target(agent, scope, project_root, home_dir=home_dir)

    if uninstall:
        if not target.exists() and not target.is_symlink():
            return True, f"[{agent}] not installed at {target}"
        if dry_run:
            return True, f"[{agent}] dry-run: would remove {target}"
        _remove_existing(target)
        return True, f"[{agent}] uninstalled from {target}"

    if target.exists() or target.is_symlink():
        if not force:
            return False, f"[{agent}] already exists at {target} (pass --force to overwrite)"
        if not dry_run:
            _remove_existing(target)

    if dry_run:
        return True, f"[{agent}] dry-run: would install {SKILL_SOURCE} -> {target}"

    target.parent.mkdir(parents=True, exist_ok=True)
    method = "symlink"
    try:
        os.symlink(SKILL_SOURCE, target, target_is_directory=True)
    except OSError:
        method = "copy"
        shutil.copytree(SKILL_SOURCE, target)

    return (
        True,
        f"[{agent}] installed ({method}) -> {target}\n  Invoke: {AGENT_PATHS[agent]['invoke']}",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Install or uninstall the feynman skill for target coding agents.",
    )
    parser.add_argument(
        "--agent",
        choices=["claude", "cursor", "antigravity", "codex", "gemini", "all"],
        required=True,
        help="Target agent (or 'all').",
    )
    parser.add_argument(
        "--scope",
        choices=["project", "user"],
        default="project",
        help="Install at project scope or user global scope (default: project).",
    )
    parser.add_argument(
        "--project-root",
        default=".",
        help="Project root for --scope project (default: current directory).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without writing.")
    parser.add_argument("--force", action="store_true", help="Overwrite existing installation.")
    parser.add_argument("--uninstall", action="store_true", help="Remove installed skill.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    agents = list(AGENT_PATHS.keys()) if args.agent == "all" else [args.agent]
    project_root = Path(args.project_root)
    if args.scope == "project" and (not project_root.exists() or not project_root.is_dir()):
        print(f"Error: --project-root '{args.project_root}' does not exist.", file=sys.stderr)
        return 2

    all_ok = True
    for agent in agents:
        try:
            ok, msg = install_for_agent(
                agent,
                args.scope,
                project_root,
                dry_run=args.dry_run,
                force=args.force,
                uninstall=args.uninstall,
            )
            print(msg)
            if not ok:
                all_ok = False
        except (OSError, ValueError) as exc:
            print(f"[{agent}] Error: {exc}", file=sys.stderr)
            all_ok = False

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
