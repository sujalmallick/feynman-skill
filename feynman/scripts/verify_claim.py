#!/usr/bin/env python3
"""FEYNMAN citation & claim verifier (stdlib only, Python 3.10+).

Verifies path:line, path:start-end, path:line "expected text", symbol path::name,
and route METHOD /path claims directly against files on disk under --root.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

try:
    from scan import MAX_FILE_BYTES, scan_repo
    from js_scan import _find_js_functions, sanitize_js_ts
except ImportError:
    from .scan import MAX_FILE_BYTES, scan_repo
    from .js_scan import _find_js_functions, sanitize_js_ts


def _normalize_ws(s: str) -> str:
    return " ".join(s.split())


def _normalize_route_path(path: str) -> str:
    # Normalize ${id}, :id, {task_id} -> {param}, and strip trailing slash (except root "/")
    norm = re.sub(r"\$\{[^}]+\}", "{param}", path)
    norm = re.sub(r"\{[^}]+\}", "{param}", norm)
    norm = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", "{param}", norm)
    norm = re.sub(r"/{2,}", "/", norm)
    if len(norm) > 1 and norm.endswith("/"):
        norm = norm[:-1]
    return norm


def _resolve_safe_path(
    repo_root: Path, raw_rel: str
) -> tuple[Path | None, str, str | None]:
    """Resolve raw_rel under repo_root safely. Returns (abs_path, norm_rel, error_status)."""
    norm_rel = raw_rel.replace("\\", "/").strip()
    if not norm_rel:
        return None, norm_rel, "invalid"

    p_obj = Path(norm_rel)
    if p_obj.is_absolute() or ".." in p_obj.parts:
        return None, norm_rel, "outside_root"

    resolved_root = repo_root.resolve()
    candidate = repo_root / norm_rel
    try:
        resolved_cand = candidate.resolve()
    except OSError:
        return None, norm_rel, "missing"

    if not (resolved_cand == resolved_root or resolved_cand.is_relative_to(resolved_root)):
        return None, norm_rel, "outside_root"

    if not resolved_cand.exists() or not resolved_cand.is_file():
        return None, norm_rel, "missing"

    return resolved_cand, norm_rel, None


def _read_file_lines(
    abs_path: Path,
) -> tuple[list[str], str, str | None]:
    try:
        size = abs_path.stat().st_size
    except OSError as exc:
        return [], "", f"stat failed: {exc}"
    if size > MAX_FILE_BYTES:
        return [], "", f"file exceeds {MAX_FILE_BYTES} byte cap"
    try:
        raw = abs_path.read_bytes()
    except OSError as exc:
        return [], "", f"read failed: {exc}"
    sha = hashlib.sha256(raw).hexdigest()
    lines = raw.decode("utf-8", errors="replace").splitlines()
    return lines, sha, None


def _find_symbol_in_file(abs_path: Path, norm_rel: str, sym_name: str) -> tuple[int, int] | None:
    lines, _, err = _read_file_lines(abs_path)
    if err is not None:
        return None
    text = "\n".join(lines)
    ext = abs_path.suffix.lower()

    if ext == ".py":
        try:
            tree = ast.parse(text, filename=norm_rel)
        except SyntaxError:
            return None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name == sym_name:
                    start = min(
                        (d.lineno for d in getattr(node, "decorator_list", [])),
                        default=node.lineno,
                    )
                    return start, (node.end_lineno or node.lineno)
        return None

    if ext in (".js", ".jsx", ".ts", ".tsx"):
        is_jsx = ext in (".jsx", ".tsx")
        sanitized, _ = sanitize_js_ts(text, is_jsx=is_jsx)
        for fn in _find_js_functions(sanitized, norm_rel):
            if fn["name"] == sym_name:
                return fn["line_start"], fn["line_end"]
        # Also check class Name
        cls_m = re.search(rf"\bclass\s+{re.escape(sym_name)}\b", sanitized)
        if cls_m:
            ln = sanitized[: cls_m.start()].count("\n") + 1
            return ln, ln
    return None


def verify_single_claim(
    claim: str,
    repo_root: Path,
    map_hashes: dict[str, str] | None = None,
    cached_routes: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]] | None]:
    raw = claim.strip()
    if not raw:
        return {"claim": claim, "status": "invalid", "detail": "Empty claim"}, cached_routes

    # 1. route METHOD /path
    route_m = re.match(r"^route\s+([A-Za-z]+)\s+(/\S*)$", raw)
    if route_m:
        method = route_m.group(1).upper()
        req_path = _normalize_route_path(route_m.group(2))
        if cached_routes is None:
            cached_routes = scan_repo(repo_root)["routes"]
        for r in cached_routes:
            if r["method"].upper() == method and _normalize_route_path(r["path"]) == req_path:
                ev = r["evidence"]
                return (
                    {
                        "claim": raw,
                        "status": "ok",
                        "file": ev["file"],
                        "line": ev["line"],
                        "detail": f"Matched route {r['method']} {r['path']} ({r['handler']})",
                    },
                    cached_routes,
                )
        return (
            {
                "claim": raw,
                "status": "missing",
                "detail": f"Route {method} {route_m.group(2)} not found in repo",
            },
            cached_routes,
        )

    # 2. symbol path::name
    sym_m = re.match(r"^symbol\s+(.+?)::([A-Za-z_$][\w$]*)$", raw)
    if sym_m:
        raw_path, sym_name = sym_m.group(1), sym_m.group(2)
        abs_path, norm_rel, err_status = _resolve_safe_path(repo_root, raw_path)
        if err_status is not None or abs_path is None:
            return {"claim": raw, "status": err_status, "file": norm_rel}, cached_routes
        lines, sha, read_err = _read_file_lines(abs_path)
        if read_err is not None:
            return {"claim": raw, "status": "invalid", "file": norm_rel, "detail": read_err}, cached_routes
        if map_hashes is not None and norm_rel in map_hashes and map_hashes[norm_rel] != sha:
            return {
                "claim": raw,
                "status": "file_changed",
                "file": norm_rel,
                "detail": "File sha256 differs from project_map.json",
            }, cached_routes
        span = _find_symbol_in_file(abs_path, norm_rel, sym_name)
        if span is None:
            return {
                "claim": raw,
                "status": "missing",
                "file": norm_rel,
                "detail": f"Symbol '{sym_name}' not found in {norm_rel}",
            }, cached_routes
        return {
            "claim": raw,
            "status": "ok",
            "file": norm_rel,
            "line_start": span[0],
            "line_end": span[1],
            "detail": f"Found {sym_name} at {norm_rel}:{span[0]}-{span[1]}",
        }, cached_routes

    # 3. path:line "expected text" | path:start-end | path:line
    loc_m = re.match(
        r'^(.+?):(\d+)(?:-(\d+))?(?:\s+"([^"]*)")?$',
        raw,
    )
    if not loc_m:
        return {"claim": raw, "status": "invalid", "detail": "Unrecognized claim format"}, cached_routes

    raw_path = loc_m.group(1)
    start_line = int(loc_m.group(2))
    end_line = int(loc_m.group(3)) if loc_m.group(3) else start_line
    expected_text = loc_m.group(4)

    abs_path, norm_rel, err_status = _resolve_safe_path(repo_root, raw_path)
    if err_status is not None or abs_path is None:
        return {"claim": raw, "status": err_status, "file": norm_rel}, cached_routes

    lines, sha, read_err = _read_file_lines(abs_path)
    if read_err is not None:
        return {"claim": raw, "status": "invalid", "file": norm_rel, "detail": read_err}, cached_routes

    if map_hashes is not None and norm_rel in map_hashes and map_hashes[norm_rel] != sha:
        return {
            "claim": raw,
            "status": "file_changed",
            "file": norm_rel,
            "detail": "File sha256 differs from project_map.json",
        }, cached_routes

    if start_line < 1 or end_line < start_line or end_line > len(lines):
        return {
            "claim": raw,
            "status": "out_of_range",
            "file": norm_rel,
            "line": start_line,
            "detail": f"Requested {start_line}-{end_line} outside 1-{len(lines)}",
        }, cached_routes

    if expected_text is not None:
        needle = _normalize_ws(expected_text)
        target_slice = _normalize_ws(" ".join(lines[start_line - 1 : end_line]))
        if needle in target_slice:
            return {
                "claim": raw,
                "status": "ok",
                "file": norm_rel,
                "line": start_line,
            }, cached_routes
        # Check if expected text moved elsewhere in the same file
        for idx, ln_text in enumerate(lines, start=1):
            if needle in _normalize_ws(ln_text):
                return {
                    "claim": raw,
                    "status": "moved",
                    "file": norm_rel,
                    "line": start_line,
                    "new_line": idx,
                    "detail": f"Expected text moved from line {start_line} to line {idx}",
                }, cached_routes
        return {
            "claim": raw,
            "status": "missing",
            "file": norm_rel,
            "line": start_line,
            "detail": f"Expected text not found in {norm_rel}",
        }, cached_routes

    return {
        "claim": raw,
        "status": "ok",
        "file": norm_rel,
        "line": start_line,
        "line_end": end_line,
    }, cached_routes


def extract_citations_from_text(text: str) -> list[str]:
    """Extract path:line and path:start-end citations from markdown/transcript text."""
    # Match relative-looking file paths with an extension followed by :line(-end)?
    pat = re.compile(
        r"(?<![A-Za-z0-9_:/\\])([A-Za-z0-9_.\-/\\]+\.[A-Za-z0-9]{1,8}:\d+(?:-\d+)?)"
    )
    seen: list[str] = []
    for m in pat.finditer(text):
        cit = m.group(1)
        if cit not in seen:
            seen.append(cit)
    return seen


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="verify_claim.py",
        description="Verify code citations and claims directly against files on disk.",
    )
    parser.add_argument(
        "claims",
        nargs="*",
        help='Claims to verify (e.g. path:line, path:start-end, path:line "text", symbol path::name, route METHOD /path).',
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Repository root directory (default: current directory).",
    )
    parser.add_argument(
        "--map",
        dest="map_path",
        default=None,
        help="Optional project_map.json to detect file_changed via sha256.",
    )
    parser.add_argument(
        "--claims",
        dest="claims_file",
        default=None,
        help="JSON file containing a list of claim strings.",
    )
    parser.add_argument(
        "--text",
        dest="text_file",
        default=None,
        help="Markdown/transcript file from which to extract and verify path:line citations.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit structured JSON output.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo_root = Path(args.root)
    if not repo_root.exists() or not repo_root.is_dir():
        print(f"Error: --root '{args.root}' does not exist or is not a directory.", file=sys.stderr)
        return 2

    map_hashes: dict[str, str] | None = None
    if args.map_path:
        mp = Path(args.map_path)
        if not mp.is_file():
            print(f"Error: --map '{args.map_path}' not found.", file=sys.stderr)
            return 2
        try:
            mdata = json.loads(mp.read_text(encoding="utf-8"))
            map_hashes = {f["path"]: f["sha256"] for f in mdata.get("files", [])}
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            print(f"Error: invalid --map file: {exc}", file=sys.stderr)
            return 2

    claims: list[str] = list(args.claims)
    if args.claims_file:
        cf = Path(args.claims_file)
        if not cf.is_file():
            print(f"Error: --claims '{args.claims_file}' not found.", file=sys.stderr)
            return 2
        try:
            loaded = json.loads(cf.read_text(encoding="utf-8"))
            if not isinstance(loaded, list):
                raise ValueError("claims JSON must be a list of strings")
            claims.extend(str(c) for c in loaded)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"Error: invalid --claims file: {exc}", file=sys.stderr)
            return 2

    if args.text_file:
        tf = Path(args.text_file)
        if not tf.is_file():
            print(f"Error: --text '{args.text_file}' not found.", file=sys.stderr)
            return 2
        txt = tf.read_bytes().decode("utf-8", errors="replace")
        claims.extend(extract_citations_from_text(txt))

    if not claims:
        print("Error: no claims provided (pass positional claims, --claims, or --text).", file=sys.stderr)
        return 2

    results: list[dict[str, Any]] = []
    cached_routes: list[dict[str, Any]] | None = None
    for c in claims:
        res, cached_routes = verify_single_claim(c, repo_root, map_hashes, cached_routes)
        results.append(res)

    ok_count = sum(1 for r in results if r["status"] == "ok")
    total = len(results)
    pct = (ok_count / total * 100.0) if total else 0.0

    if args.as_json:
        print(
            json.dumps(
                {
                    "total": total,
                    "ok": ok_count,
                    "resolved_percent": round(pct, 2),
                    "results": results,
                },
                indent=2,
            )
        )
    else:
        for r in results:
            extra = f" (new_line={r['new_line']})" if "new_line" in r else ""
            detail = f" - {r['detail']}" if "detail" in r and r["status"] != "ok" else ""
            print(f"[{r['status']}] {r['claim']}{extra}{detail}")
        print(f"Summary: {ok_count}/{total} ok ({pct:.1f}%)")

    return 0 if ok_count == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
