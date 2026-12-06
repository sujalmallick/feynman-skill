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
    from scan import MAX_FILE_BYTES, _resolve_module_path, scan_repo, walk_repo_files
    from js_scan import _find_js_functions, _load_tsconfig_aliases, _resolve_js_module, sanitize_js_ts
except ImportError:
    from .scan import MAX_FILE_BYTES, _resolve_module_path, scan_repo, walk_repo_files
    from .js_scan import _find_js_functions, _load_tsconfig_aliases, _resolve_js_module, sanitize_js_ts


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


def _verify_edge_in_caller(
    repo_root: Path,
    caller_path: Path,
    caller_rel: str,
    caller_name: str,
    callee_rel: str,
    callee_name: str,
) -> bool:
    lines, _, err = _read_file_lines(caller_path)
    if err is not None:
        return False
    text = "\n".join(lines)
    ext = caller_path.suffix.lower()
    norm_callee_rel = callee_rel.replace("\\", "/").strip()

    if ext == ".py":
        try:
            tree = ast.parse(text, filename=caller_rel)
        except SyntaxError:
            return False

        # Build import map for caller file
        collected = walk_repo_files(repo_root, [])
        py_files = {rel for fp, rel, _, _ in collected if fp.suffix.lower() == ".py"}
        imports: dict[str, tuple[str, str | None]] = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                target = _resolve_module_path(caller_rel, node.module, node.level, py_files)
                if target:
                    for alias in node.names:
                        imports[alias.asname or alias.name] = (target, alias.name)
                else:
                    for alias in node.names:
                        mod_path = f"{node.module}.{alias.name}" if node.module else alias.name
                        sub = _resolve_module_path(caller_rel, mod_path, node.level, py_files)
                        if sub:
                            imports[alias.asname or alias.name] = (sub, None)

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == caller_name:
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        if isinstance(sub.func, ast.Name) and sub.func.id == callee_name:
                            if norm_callee_rel == caller_rel:
                                return True
                            imp = imports.get(callee_name)
                            if imp and imp[0] == norm_callee_rel:
                                return True
                        if isinstance(sub.func, ast.Attribute) and sub.func.attr == callee_name:
                            if isinstance(sub.func.value, ast.Name):
                                imp = imports.get(sub.func.value.id)
                                if imp and imp[0] == norm_callee_rel and imp[1] is None:
                                    return True
                return False
        return False

    if ext in (".js", ".jsx", ".ts", ".tsx"):
        sanitized, strings_by_start = sanitize_js_ts(text, is_jsx=(ext in (".jsx", ".tsx")))
        collected = walk_repo_files(repo_root, [])
        js_files = {
            rel for fp, rel, _, _ in collected if fp.suffix.lower() in (".js", ".jsx", ".ts", ".tsx")
        }
        tsconfig_aliases = _load_tsconfig_aliases(collected)
        js_imports: dict[str, str] = {}
        for m in re.finditer(r"\bimport\s+([^;]+?)\s+from\s+([\"'])", sanitized):
            spec_lit = strings_by_start.get(m.start(2))
            if not spec_lit:
                continue
            target, _ = _resolve_js_module(caller_rel, spec_lit.value, js_files, tsconfig_aliases)
            if target:
                brace_m = re.search(r"\{([^}]+)\}", m.group(1))
                if brace_m:
                    for part in brace_m.group(1).split(","):
                        item = part.strip()
                        if not item:
                            continue
                        local = item.split(" as ", 1)[1].strip() if " as " in item else item
                        js_imports[local] = target

        for fn in _find_js_functions(sanitized, caller_rel):
            if fn["name"] == caller_name:
                if not re.search(rf"\b{re.escape(callee_name)}\s*\(", fn["body_text"]):
                    return False
                if norm_callee_rel == caller_rel:
                    return True
                return js_imports.get(callee_name) == norm_callee_rel
        return False

    return False


def verify_single_claim(
    claim: str,
    repo_root: Path,
    map_hashes: dict[str, str] | None = None,
    cached_routes: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]] | None]:
    raw = claim.strip()
    if not raw:
        return {"claim": claim, "status": "invalid", "detail": "Empty claim"}, cached_routes

    # 0. edge path::caller -> path::callee
    edge_m = re.match(
        r"^edge\s+(.+?)::([A-Za-z_$][\w$]*)\s*->\s*(.+?)::([A-Za-z_$][\w$]*)$",
        raw,
    )
    if edge_m:
        c_raw, c_name, callee_raw, callee_name = (
            edge_m.group(1),
            edge_m.group(2),
            edge_m.group(3),
            edge_m.group(4),
        )
        abs_path, norm_rel, err_status = _resolve_safe_path(repo_root, c_raw)
        if err_status is not None or abs_path is None:
            return {"claim": raw, "status": err_status, "file": norm_rel}, cached_routes
        if _verify_edge_in_caller(repo_root, abs_path, norm_rel, c_name, callee_raw, callee_name):
            return {
                "claim": raw,
                "status": "ok",
                "file": norm_rel,
                "detail": f"Verified call {c_name} -> {callee_name}",
            }, cached_routes
        return {
            "claim": raw,
            "status": "missing",
            "file": norm_rel,
            "detail": f"Caller '{c_name}' in {norm_rel} does not call '{callee_name}'",
        }, cached_routes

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


_CITATION_RE = re.compile(
    r"(?<![A-Za-z0-9_:/\\])([A-Za-z0-9_.\-/\\]+\.[A-Za-z0-9]{1,8}:\d+(?:-\d+)?)"
)


def _extract_sentence_identifiers(sentence: str, citation: str) -> list[str]:
    """Extract code identifiers from the span adjacent to `citation` in `sentence`."""
    idx = sentence.find(citation)
    if idx != -1:
        # Anchor to the local clause/span between adjacent citations.
        cit_spans = [(m.start(), m.end()) for m in _CITATION_RE.finditer(sentence)]
        prev_end = 0
        next_start = len(sentence)
        cit_end = idx + len(citation)
        for s_pos, e_pos in cit_spans:
            if e_pos <= idx:
                prev_end = max(prev_end, e_pos)
            elif s_pos >= cit_end:
                next_start = min(next_start, s_pos)
                break
        # Limit lookback/lookahead around the citation so distant clauses don't leak in.
        lo = max(prev_end, idx - 120)
        hi = min(next_start, cit_end + 80)
        span = sentence[lo:idx] + " " + sentence[cit_end:hi]
    else:
        span = sentence

    # Strip any remaining file paths / citations so filename stems aren't treated as symbols.
    cleaned = _CITATION_RE.sub(" ", span)
    cleaned = re.sub(r"[A-Za-z0-9_.\-/\\]+/[A-Za-z0-9_.\-/\\]+", " ", cleaned)
    ids: list[str] = []
    # 1. Backticked code tokens (including calls like `db.commit()` or `fn(arg)`)
    for bt in re.findall(r"`([A-Za-z_][A-Za-z0-9_.]*(?:\([^`]*\))?)`", cleaned):
        tok = bt.split("(")[0].split(".")[-1]
        if len(tok) >= 2 and tok not in ids:
            ids.append(tok)
    # 2. snake_case or camelCase/PascalCase identifiers in prose
    for tok in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", cleaned):
        if "_" in tok or (any(c.isupper() for c in tok[1:]) and any(c.islower() for c in tok)):
            if len(tok) >= 3 and tok not in ids:
                ids.append(tok)
    return ids


def extract_citations_with_context(text: str) -> list[tuple[str, list[str]]]:
    """Extract (citation, expected_identifiers) pairs from markdown/transcript text."""
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    seen: dict[str, list[str]] = {}
    for sent in sentences:
        for m in _CITATION_RE.finditer(sent):
            cit = m.group(1)
            ids = _extract_sentence_identifiers(sent, cit)
            if cit not in seen:
                seen[cit] = ids
            else:
                for ident in ids:
                    if ident not in seen[cit]:
                        seen[cit].append(ident)
    return list(seen.items())


def extract_citations_from_text(text: str) -> list[str]:
    """Extract path:line and path:start-end citations from markdown/transcript text."""
    return [cit for cit, _ in extract_citations_with_context(text)]


def apply_weak_citation_check(
    result: dict[str, Any], repo_root: Path, identifiers: list[str]
) -> dict[str, Any]:
    if result.get("status") != "ok" or not identifiers:
        return result
    rel = result.get("file")
    ln = result.get("line")
    if not rel or not isinstance(ln, int):
        return result
    abs_path, _, err = _resolve_safe_path(repo_root, rel)
    if err is not None or abs_path is None:
        return result
    lines, _, read_err = _read_file_lines(abs_path)
    if read_err is not None:
        return result
    lo = max(0, ln - 6)
    hi = min(len(lines), ln + 5)
    window = "\n".join(lines[lo:hi])
    if not any(re.search(rf"\b{re.escape(ident)}\b", window) for ident in identifiers):
        updated = dict(result)
        updated["status"] = "weak"
        updated["detail"] = (
            f"Line {rel}:{ln} exists, but none of {identifiers} appear within +/-5 lines"
        )
        return updated
    return result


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
        "--flow",
        dest="flow_id",
        default=None,
        help="Flow ID in --map project_map.json whose hops and internal edges should be verified.",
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
    map_data: dict[str, Any] | None = None
    if args.map_path:
        mp = Path(args.map_path)
        if not mp.is_file():
            print(f"Error: --map '{args.map_path}' not found.", file=sys.stderr)
            return 2
        try:
            map_data = json.loads(mp.read_text(encoding="utf-8"))
            map_hashes = {f["path"]: f["sha256"] for f in map_data.get("files", [])}
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            print(f"Error: invalid --map file: {exc}", file=sys.stderr)
            return 2

    claims: list[str] = list(args.claims)
    if args.flow_id:
        if map_data is None:
            print("Error: --flow requires --map <project_map.json>.", file=sys.stderr)
            return 2
        target_flow = next(
            (f for f in map_data.get("flows", []) if f.get("id") == args.flow_id), None
        )
        if target_flow is None:
            print(f"Error: flow '{args.flow_id}' not found in --map.", file=sys.stderr)
            return 2
        steps = target_flow.get("steps", [])
        for s in steps:
            ev = s["evidence"]
            claims.append(f"{ev['file']}:{ev['line']}")
        sym_def_file = {
            s["name"]: s["file"] for s in map_data.get("symbols", []) if s.get("name") and s.get("file")
        }
        for prev, nxt in zip(steps, steps[1:]):
            if prev["kind"] in ("handler", "internal_call") and nxt["kind"] == "internal_call":
                p_name = prev.get("target") or prev.get("name")
                n_name = nxt.get("target") or nxt.get("name")
                if p_name and n_name:
                    p_file = sym_def_file.get(p_name, prev["file"])
                    n_file = sym_def_file.get(n_name, nxt["file"])
                    claims.append(f"edge {p_file}::{p_name} -> {n_file}::{n_name}")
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

    text_cit_ids: dict[str, list[str]] = {}
    if args.text_file:
        tf = Path(args.text_file)
        if not tf.is_file():
            print(f"Error: --text '{args.text_file}' not found.", file=sys.stderr)
            return 2
        txt = tf.read_bytes().decode("utf-8", errors="replace")
        for cit, ids in extract_citations_with_context(txt):
            claims.append(cit)
            text_cit_ids[cit] = ids

    if not claims:
        print("Error: no claims provided (pass positional claims, --claims, or --text).", file=sys.stderr)
        return 2

    results: list[dict[str, Any]] = []
    cached_routes: list[dict[str, Any]] | None = None
    for c in claims:
        res, cached_routes = verify_single_claim(c, repo_root, map_hashes, cached_routes)
        if c in text_cit_ids:
            res = apply_weak_citation_check(res, repo_root, text_cit_ids[c])
        results.append(res)

    ok_count = sum(1 for r in results if r["status"] == "ok")
    weak_count = sum(1 for r in results if r["status"] == "weak")
    missing_count = sum(1 for r in results if r["status"] == "missing")
    oor_count = sum(1 for r in results if r["status"] == "out_of_range")
    total = len(results)
    pct = (ok_count / total * 100.0) if total else 0.0

    if args.as_json:
        print(
            json.dumps(
                {
                    "total": total,
                    "ok": ok_count,
                    "weak": weak_count,
                    "missing": missing_count,
                    "out_of_range": oor_count,
                    "resolved_percent": round(pct, 2),
                    "breakdown_percent": {
                        "ok": round(ok_count / total * 100.0, 2) if total else 0.0,
                        "weak": round(weak_count / total * 100.0, 2) if total else 0.0,
                        "missing": round(missing_count / total * 100.0, 2) if total else 0.0,
                        "out_of_range": round(oor_count / total * 100.0, 2) if total else 0.0,
                    },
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
        print(
            f"Summary: {ok_count}/{total} ok ({pct:.1f}%), "
            f"weak={weak_count}, missing={missing_count}, out_of_range={oor_count}"
        )

    return 0 if ok_count == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
