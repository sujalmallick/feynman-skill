#!/usr/bin/env python3
"""FEYNMAN read-only project_map.json query tool (stdlib only, Python 3.10+).

Provides compact views of routes, models, symbols, flows, unresolved items,
and coverage so the agent never needs to load the full JSON into context.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _load_map(map_path: Path) -> dict[str, Any]:
    if not map_path.is_file():
        raise FileNotFoundError(f"project_map.json not found: {map_path}")
    return json.loads(map_path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="map_query.py",
        description="Compact read-only queries against .feynman/project_map.json.",
    )
    parser.add_argument(
        "--map",
        dest="map_path",
        default=".feynman/project_map.json",
        help="Path to project_map.json (default: .feynman/project_map.json).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("routes", help="List backend routes with file:line and confidence.")
    sub.add_parser("models", help="List DB models, tables, fields, and relations.")
    p_sym = sub.add_parser("symbols", help="List symbols, optionally filtered by --file.")
    p_sym.add_argument("--file", default=None, help="Filter symbols by repo-relative file path.")
    sub.add_parser("flows", help="List traced execution flows.")
    sub.add_parser("unresolved", help="List unresolved items and reasons.")
    p_cov = sub.add_parser("coverage", help="Show language support tiers and LOC coverage.")
    p_cov.add_argument(
        "--plain",
        action="store_true",
        help="Print a plain-language summary without internal tier or adapter jargon.",
    )
    p_show = sub.add_parser("show", help="Show full compact details of a flow by ID.")
    p_show.add_argument("flow_id", help="Flow ID to display.")

    args = parser.parse_args(argv)
    try:
        pm = _load_map(Path(args.map_path))
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.command == "routes":
        for r in pm.get("routes", []):
            ev = r["evidence"]
            print(f"{r['method']:7s} {r['path']} -> {r['handler']} ({ev['file']}:{ev['line']}) [{r['confidence']}]")
        return 0

    if args.command == "models":
        for m in pm.get("db_models", []):
            ev = m["evidence"]
            fields = ", ".join(f"{f['name']}:{f['type']}" for f in m.get("fields", []))
            rels = ", ".join(f"{r['name']}->{r['target']}" for r in m.get("relations", []))
            print(f"{m['name']} (table={m['table']}) ({ev['file']}:{ev['line']}) [{m['confidence']}]")
            print(f"  fields: {fields or '(none)'}")
            if rels:
                print(f"  relations: {rels}")
        return 0

    if args.command == "symbols":
        target_file = args.file.replace("\\", "/") if args.file else None
        for s in pm.get("symbols", []):
            if target_file and s["file"] != target_file:
                continue
            print(
                f"{s['file']}:{s['line_start']}-{s['line_end']} | "
                f"{s['kind']} {s['name']} [{s['confidence']}]"
            )
        return 0

    if args.command == "flows":
        for f in pm.get("flows", []):
            term = (f.get("terminates") or {}).get("reason", "complete")
            print(
                f"{f['id']} | steps={len(f.get('steps', []))} | "
                f"confidence={f['confidence']} | terminates={term}"
            )
        return 0

    if args.command == "unresolved":
        for u in pm.get("unresolved", []):
            ev = u["evidence"]
            print(f"{ev['file']}:{ev['line']} | {u['what']} | {u['why']}")
        return 0

    if args.command == "coverage":
        sup = pm.get("support", {})
        cov = sup.get("coverage", {})
        if args.plain:
            langs = sup.get("languages", {})
            supported = [k for k, v in langs.items() if v.get("tier", 1) >= 2]
            unsupported = pm.get("unsupported_languages", [])
            unres_count = len(pm.get("unresolved", []))
            print(
                f"Analyzed {cov.get('total_code_loc', 0)} lines of code across "
                f"{', '.join(supported) if supported else 'no supported languages'}."
            )
            if unsupported:
                print(
                    f"Could not follow code details in: {', '.join(unsupported)} "
                    "(only file and dependency lists were collected)."
                )
            if unres_count:
                print(
                    f"{unres_count} dynamic or external part(s) could not be followed automatically."
                )
            return 0
        print(f"total_code_loc: {cov.get('total_code_loc', 0)}")
        print(f"by_tier: {cov.get('by_tier', {})}")
        for lang, info in sup.get("languages", {}).items():
            print(
                f"  {lang}: files={info['files']}, loc={info['loc']}, "
                f"tier={info['tier']}, adapters={info['adapters_used']}"
            )
        if pm.get("unsupported_languages"):
            print(f"unsupported_languages: {pm['unsupported_languages']}")
        return 0

    if args.command == "show":
        flow = next((f for f in pm.get("flows", []) if f.get("id") == args.flow_id), None)
        if flow is None:
            print(f"Error: flow '{args.flow_id}' not found.", file=sys.stderr)
            return 1
        print(f"Flow: {flow['id']} ({flow['name']}) [confidence={flow['confidence']}]")
        for s in flow.get("steps", []):
            ev = s["evidence"]
            cond = " [conditional]" if s.get("conditional") else ""
            print(
                f"  {s['step_number']}. [{s['kind']}] {s.get('name') or s.get('summary')} "
                f"({ev['file']}:{ev['line']}) [{s['confidence']}]{cond}"
            )
        term = flow.get("terminates")
        if term:
            print(f"  terminates: {term.get('reason')}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
