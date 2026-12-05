#!/usr/bin/env python3
"""FEYNMAN execution-flow tracer (stdlib only, Python 3.10+).

Traces end-to-end flows from UI events, lifecycle hooks, and backend routes
using a fresh project_map.json and static AST/tokenizer inspection.
Never invents edges or picks among ambiguous candidates.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

try:
    from js_scan import (
        _find_js_functions,
        _load_tsconfig_aliases,
        _resolve_js_module,
        extract_balanced,
        line_at,
        sanitize_js_ts,
    )
    from scan import _resolve_module_path, check_staleness, make_evidence, walk_repo_files
except ImportError:
    from .js_scan import (
        _find_js_functions,
        _load_tsconfig_aliases,
        _resolve_js_module,
        extract_balanced,
        line_at,
        sanitize_js_ts,
    )
    from .scan import _resolve_module_path, check_staleness, make_evidence, walk_repo_files

MAX_DEPTH = 6
MAX_HOPS = 25

CONF_RANK = {"uncertain": 0, "inferred": 1, "verified": 2}
BUILTINS = frozenset(
    {
        "int",
        "str",
        "float",
        "bool",
        "list",
        "dict",
        "set",
        "tuple",
        "len",
        "print",
        "range",
        "enumerate",
        "zip",
        "isinstance",
        "issubclass",
        "any",
        "all",
        "min",
        "max",
        "sum",
        "sorted",
        "reversed",
    }
)


def _min_confidence(steps: list[dict[str, Any]], default: str = "verified") -> str:
    if not steps:
        return default
    return min((s["confidence"] for s in steps), key=lambda c: CONF_RANK.get(c, 0))


def _normalize_path(path: str) -> str:
    norm = re.sub(r"\$\{[^}]+\}", "{param}", path)
    norm = re.sub(r"\{[^}]+\}", "{param}", norm)
    norm = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", "{param}", norm)
    norm = re.sub(r"/{2,}", "/", norm)
    if len(norm) > 1 and norm.endswith("/"):
        norm = norm[:-1]
    return norm


def _compose_base_url(base: str, path: str) -> str:
    if not base or path.startswith(base.rstrip("/")):
        return path
    joined = base.rstrip("/") + "/" + path.lstrip("/")
    return re.sub(r"/{2,}", "/", joined)


def _build_py_index(
    repo_root: Path, collected: list[tuple[Path, str, bytes, str]]
) -> dict[str, Any]:
    py_entries = [
        (rel, text) for fp, rel, _, text in collected if fp.suffix.lower() == ".py"
    ]
    py_files = {rel for rel, _ in py_entries}
    trees: dict[str, ast.Module] = {}
    # defs[file][name] = (ast_node, is_aliased_import_map)
    defs: dict[str, dict[str, ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    # imports[file][local_name] = (target_file, orig_name_or_none, is_aliased)
    imports: dict[str, dict[str, tuple[str, str | None, bool]]] = {}

    for rel, text in py_entries:
        try:
            tree = ast.parse(text, filename=rel)
        except SyntaxError:
            continue
        trees[rel] = tree
        defs[rel] = {}
        imports[rel] = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                target = _resolve_module_path(rel, node.module, node.level, py_files)
                if target:
                    for alias in node.names:
                        local = alias.asname or alias.name
                        imports[rel][local] = (target, alias.name, alias.asname is not None)
                else:
                    for alias in node.names:
                        mod_path = f"{node.module}.{alias.name}" if node.module else alias.name
                        sub = _resolve_module_path(rel, mod_path, node.level, py_files)
                        if sub:
                            local = alias.asname or alias.name
                            imports[rel][local] = (sub, None, alias.asname is not None)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs[rel][node.name] = node

    return {"trees": trees, "defs": defs, "imports": imports}


def _build_js_index(
    collected: list[tuple[Path, str, bytes, str]],
) -> dict[str, Any]:
    js_exts = {".js", ".jsx", ".ts", ".tsx"}
    js_entries = [
        (rel, text) for fp, rel, _, text in collected if fp.suffix.lower() in js_exts
    ]
    js_files = {rel for rel, _ in js_entries}
    tsconfig_aliases = _load_tsconfig_aliases(collected)

    fn_by_file: dict[str, dict[str, dict[str, Any]]] = {}
    imports: dict[str, dict[str, tuple[str, str, bool]]] = {}
    axios_base_by_file: dict[str, dict[str, str]] = {}
    sanitized_by_file: dict[str, str] = {}
    lifecycle_triggers: list[dict[str, Any]] = []

    for rel, text in js_entries:
        is_jsx = Path(rel).suffix.lower() in (".jsx", ".tsx")
        sanitized, strings_by_start = sanitize_js_ts(text, is_jsx=is_jsx)
        sanitized_by_file[rel] = sanitized
        fns = _find_js_functions(sanitized, rel)
        fn_by_file[rel] = {f["name"]: f for f in fns}
        imports[rel] = {}
        axios_base_by_file[rel] = {}

        # Imports
        imp_re = re.compile(r"\bimport\s+([^;]+?)\s+from\s+([\"'])")
        for m in imp_re.finditer(sanitized):
            spec_lit = strings_by_start.get(m.start(2))
            if not spec_lit:
                continue
            target, is_alias = _resolve_js_module(
                rel, spec_lit.value, js_files, tsconfig_aliases
            )
            if target:
                clause = m.group(1)
                brace_m = re.search(r"\{([^}]+)\}", clause)
                if brace_m:
                    for part in brace_m.group(1).split(","):
                        item = part.strip()
                        if not item:
                            continue
                        if " as " in item:
                            orig, alias = [x.strip() for x in item.split(" as ", 1)]
                            imports[rel][alias] = (target, orig, is_alias)
                        else:
                            imports[rel][item] = (target, item, is_alias)

        # axios.create({ baseURL: "/api" })
        ax_re = re.compile(
            r"\b(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*axios\.create\s*\("
        )
        for m in ax_re.finditer(sanitized):
            var_name = m.group(1)
            paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
            if paren:
                bm = re.search(r"\bbaseURL\s*:\s*([\"'])", paren[0])
                if bm:
                    lit = strings_by_start.get(m.end() + bm.start(1))
                    if lit:
                        axios_base_by_file[rel][var_name] = lit.value

        # useEffect(...) lifecycle triggers
        for m in re.finditer(r"\buseEffect\s*\(", sanitized):
            paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
            if not paren:
                continue
            ln = line_at(sanitized, m.start())
            called = re.findall(r"\b([A-Za-z_$][\w$]*)\s*\(", paren[0])
            lifecycle_triggers.append(
                {
                    "label": "useEffect",
                    "file": rel,
                    "line": ln,
                    "body": paren[0],
                    "called": [c for c in called if c not in ("useEffect",)],
                }
            )

        # useMutation({ mutationFn: addTask }) lifecycle triggers
        for m in re.finditer(r"\buseMutation\s*\(", sanitized):
            paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
            if not paren:
                continue
            ln = line_at(sanitized, m.start())
            mut_m = re.search(r"\bmutationFn\s*:\s*([A-Za-z_$][\w$]*)", paren[0])
            called_mut = [mut_m.group(1)] if mut_m else []
            lifecycle_triggers.append(
                {
                    "label": "useMutation",
                    "file": rel,
                    "line": ln,
                    "body": paren[0],
                    "called": called_mut,
                }
            )

    return {
        "fn_by_file": fn_by_file,
        "imports": imports,
        "axios_base": axios_base_by_file,
        "sanitized": sanitized_by_file,
        "lifecycle": lifecycle_triggers,
    }


def _collect_py_calls_in_order(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[tuple[ast.Call, bool]]:
    """Walk statements in source order, tracking whether inside a conditional branch."""
    collected: list[tuple[ast.Call, bool]] = []

    def visit(node: ast.AST, cond: bool) -> None:
        if isinstance(
            node,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.Try,
                ast.With,
                ast.AsyncWith,
                ast.Lambda,
                ast.IfExp,
            ),
        ):
            cond = True
        if isinstance(node, ast.Call):
            for arg in node.args:
                visit(arg, cond)
            for kw in node.keywords:
                visit(kw.value, cond)
            if isinstance(node.func, ast.Attribute):
                visit(node.func.value, cond)
            collected.append((node, cond))
            return
        for child in ast.iter_child_nodes(node):
            visit(child, cond)

    for stmt in fn_node.body:
        visit(stmt, False)
    collected.sort(key=lambda x: (x[0].lineno, x[0].col_offset))
    return collected


def _add_step(
    steps: list[dict[str, Any]],
    kind: str,
    name: str,
    summary: str,
    target: str | None,
    rel_file: str,
    line: int,
    confidence: str,
    order_basis: str = "source_order",
    conditional: bool = False,
    note: str | None = None,
    candidates: list[str] | None = None,
) -> bool:
    if len(steps) >= MAX_HOPS:
        return False
    step: dict[str, Any] = {
        "step_number": len(steps) + 1,
        "kind": kind,
        "name": name,
        "summary": summary,
        "target": target,
        "file": rel_file,
        "line": line,
        "order_basis": order_basis,
        "conditional": conditional,
        "evidence": make_evidence(rel_file, line),
        "confidence": confidence,
    }
    if note:
        step["note"] = note
    if candidates is not None:
        step["candidates"] = candidates
    steps.append(step)
    return True


def _trace_backend_from_route(
    route: dict[str, Any],
    steps: list[dict[str, Any]],
    project_map: dict[str, Any],
    py_idx: dict[str, Any],
    route_step_confidence: str,
) -> tuple[dict[str, Any] | None, bool]:
    """Append route -> dependencies -> handler -> internal calls -> db_ops."""
    if not _add_step(
        steps,
        kind="route",
        name=f"{route['method']} {route['path']}",
        summary=f"FastAPI route {route['method']} {route['path']}",
        target=route["handler"],
        rel_file=route["file"],
        line=route["line"],
        confidence=route_step_confidence,
        order_basis="framework_lifecycle",
    ):
        return {"reason": "hop_cap_exceeded"}, True

    handler_file = route["file"]
    handler_name = route["handler"]
    handler_node = py_idx["defs"].get(handler_file, {}).get(handler_name)
    handler_line = handler_node.lineno if handler_node else route["line"]

    for dep in route.get("dependencies", []):
        if not _add_step(
            steps,
            kind="dependency",
            name=dep,
            summary=f"FastAPI Depends({dep})",
            target=dep,
            rel_file=handler_file,
            line=handler_line,
            confidence="inferred",
            order_basis="framework_lifecycle",
            note="FastAPI dependency runs before handler",
        ):
            return {"reason": "hop_cap_exceeded"}, True

    if not _add_step(
        steps,
        kind="handler",
        name=handler_name,
        summary=f"Handler {handler_name}",
        target=handler_name,
        rel_file=handler_file,
        line=handler_line,
        confidence="verified",
        order_basis="source_order",
    ):
        return {"reason": "hop_cap_exceeded"}, True

    db_ops_by_loc = {
        (op["file"], op["line"]): op for op in project_map.get("db_operations", [])
    }

    visited: set[tuple[str, str]] = set()
    seen_db_ops: set[tuple[str, int]] = set()
    truncated = False
    terminates: dict[str, Any] | None = None

    def walk_py_fn(cur_file: str, cur_fn: str, depth: int, parent_cond: bool) -> None:
        nonlocal truncated, terminates
        if terminates is not None or truncated:
            return
        if depth > MAX_DEPTH:
            terminates = {"reason": "depth_limit_exceeded", "file": cur_file, "line": 1}
            truncated = True
            return
        if (cur_file, cur_fn) in visited:
            terminates = {"reason": "cycle_detected", "file": cur_file, "line": 1}
            truncated = True
            return
        visited.add((cur_file, cur_fn))

        fn_node = py_idx["defs"].get(cur_file, {}).get(cur_fn)
        if fn_node is None:
            return

        file_imports = py_idx["imports"].get(cur_file, {})
        file_defs = py_idx["defs"].get(cur_file, {})
        local_assigned: set[str] = set()
        for sub in ast.walk(fn_node):
            if isinstance(sub, ast.Assign):
                for tgt in sub.targets:
                    if isinstance(tgt, ast.Name):
                        local_assigned.add(tgt.id)
            elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
                local_assigned.add(sub.target.id)

        for call, cond in _collect_py_calls_in_order(fn_node):
            if terminates is not None or truncated:
                break
            eff_cond = parent_cond or cond

            # 1. Dynamic dispatch via getattr
            if isinstance(call.func, ast.Name) and call.func.id == "getattr":
                if not _add_step(
                    steps,
                    kind="unresolved",
                    name="getattr",
                    summary="Dynamic dispatch via getattr()",
                    target=None,
                    rel_file=cur_file,
                    line=call.lineno,
                    confidence="uncertain",
                    conditional=eff_cond,
                    note="Dynamic attribute lookup cannot be resolved statically",
                ):
                    truncated = True
                    terminates = {"reason": "hop_cap_exceeded"}
                    return
                terminates = {
                    "reason": "dynamic_dispatch",
                    "file": cur_file,
                    "line": call.lineno,
                }
                return

            # 2. DB operation recorded on this line (deduplicate nested calls on same line)
            db_op = db_ops_by_loc.get((cur_file, call.lineno))
            if db_op is not None:
                if (cur_file, call.lineno) in seen_db_ops:
                    continue
                seen_db_ops.add((cur_file, call.lineno))
                op_label = (
                    f"{db_op['operation']} {db_op['model']}"
                    if db_op.get("model")
                    else db_op["operation"]
                )
                if not _add_step(
                    steps,
                    kind="db_operation",
                    name=op_label,
                    summary=f"SQLAlchemy {op_label}",
                    target=db_op.get("model"),
                    rel_file=cur_file,
                    line=call.lineno,
                    confidence=db_op["confidence"],
                    conditional=eff_cond,
                ):
                    truncated = True
                    terminates = {"reason": "hop_cap_exceeded"}
                    return
                continue

            # 3. Project-internal call: local fn(...) or imported mod.fn(...)
            target_file: str | None = None
            target_fn: str | None = None
            call_conf = "verified"

            if isinstance(call.func, ast.Name):
                cname = call.func.id
                if cname in file_defs:
                    target_file, target_fn = cur_file, cname
                elif cname in file_imports:
                    tfile, orig, is_aliased = file_imports[cname]
                    if orig and orig in py_idx["defs"].get(tfile, {}):
                        target_file, target_fn = tfile, orig
                        if is_aliased:
                            call_conf = "inferred"
            elif isinstance(call.func, ast.Attribute) and isinstance(
                call.func.value, ast.Name
            ):
                recv = call.func.value.id
                attr = call.func.attr
                if recv in file_imports:
                    tfile, orig, is_aliased = file_imports[recv]
                    if orig is None and attr in py_idx["defs"].get(tfile, {}):
                        target_file, target_fn = tfile, attr
                        if is_aliased:
                            call_conf = "inferred"
                elif recv not in ("db", "session", "self", "cls") and recv not in local_assigned:
                    # Unknown receiver on attribute call -> unresolved, never guess
                    if not _add_step(
                        steps,
                        kind="unresolved",
                        name=f"{recv}.{attr}",
                        summary=f"Unresolved receiver '{recv}' for .{attr}()",
                        target=None,
                        rel_file=cur_file,
                        line=call.lineno,
                        confidence="uncertain",
                        conditional=eff_cond,
                        note=f"Receiver '{recv}' could not be statically resolved to an imported module",
                    ):
                        truncated = True
                        terminates = {"reason": "hop_cap_exceeded"}
                        return
                    terminates = {
                        "reason": "unresolved_receiver",
                        "file": cur_file,
                        "line": call.lineno,
                    }
                    return

            if target_file and target_fn:
                t_node = py_idx["defs"][target_file][target_fn]
                if not _add_step(
                    steps,
                    kind="internal_call",
                    name=target_fn,
                    summary=f"Calls {target_fn}",
                    target=target_fn,
                    rel_file=cur_file,
                    line=call.lineno,
                    confidence=call_conf,
                    conditional=eff_cond,
                ):
                    truncated = True
                    terminates = {"reason": "hop_cap_exceeded"}
                    return
                walk_py_fn(target_file, target_fn, depth + 1, eff_cond)
                continue

            # 4. External library call (skip builtins, Depends, and project-internal imports)
            if isinstance(call.func, ast.Name):
                cname = call.func.id
                if cname not in BUILTINS and cname not in ("Depends",) and cname not in file_imports:
                    if not _add_step(
                        steps,
                        kind="external_call",
                        name=cname,
                        summary=f"External call {cname}",
                        target=cname,
                        rel_file=cur_file,
                        line=call.lineno,
                        confidence="verified",
                        conditional=eff_cond,
                    ):
                        truncated = True
                        terminates = {"reason": "hop_cap_exceeded"}
                        return

    walk_py_fn(handler_file, handler_name, 0, False)
    return terminates or {"reason": "complete"}, truncated


def _find_js_calls_in_body(body_text: str) -> list[tuple[str, int, bool]]:
    """Return list of (callee_name, rel_offset, is_conditional) in a JS function body."""
    out: list[tuple[str, int, bool]] = []
    cond_keywords = ("if", "for", "while", "catch", "switch")
    for m in re.finditer(r"\b([A-Za-z_$][\w$]*)\s*\(", body_text):
        name = m.group(1)
        if name in cond_keywords or name in ("function", "return", "await"):
            continue
        prefix = body_text[: m.start()]
        is_cond = bool(re.search(r"\b(if|for|while|catch)\b", prefix.split("\n")[-1]))
        out.append((name, m.start(), is_cond))
    return out


def _effective_api_url(
    call: dict[str, Any], js_idx: dict[str, Any]
) -> str:
    url = call["url_pattern"]
    if call.get("client") == "axios":
        # Check if any imported/local axios instance has a baseURL in this file
        cfile = call["file"]
        bases = dict(js_idx["axios_base"].get(cfile, {}))
        for local_name, (tfile, orig, _) in js_idx["imports"].get(cfile, {}).items():
            if orig in js_idx["axios_base"].get(tfile, {}):
                bases[local_name] = js_idx["axios_base"][tfile][orig]
        # If there's a baseURL (e.g. /api) and url doesn't start with it, compose
        for base_val in bases.values():
            if base_val:
                return _compose_base_url(base_val, url)
    return url


def _trace_frontend_chain(
    start_file: str,
    initial_callees: list[tuple[str, bool]],
    steps: list[dict[str, Any]],
    project_map: dict[str, Any],
    js_idx: dict[str, Any],
    py_idx: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    api_calls_by_scope: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for ac in project_map.get("api_calls", []):
        if ac.get("enclosing_symbol"):
            api_calls_by_scope.setdefault(
                (ac["file"], ac["enclosing_symbol"]), []
            ).append(ac)

    routes = project_map.get("routes", [])
    visited: set[tuple[str, str]] = set()
    seen_db_ops: set[tuple[str, int]] = set()
    truncated = False
    terminates: dict[str, Any] = {"reason": "complete"}

    def walk_js(cur_file: str, fn_name: str, depth: int, cond: bool) -> bool:
        """Return True if an api_call/terminal state was reached."""
        nonlocal truncated, terminates
        if depth > MAX_DEPTH:
            terminates = {"reason": "depth_limit_exceeded", "file": cur_file, "line": 1}
            truncated = True
            return True
        if (cur_file, fn_name) in visited:
            terminates = {"reason": "cycle_detected", "file": cur_file, "line": 1}
            truncated = True
            return True
        visited.add((cur_file, fn_name))

        fn_info = js_idx["fn_by_file"].get(cur_file, {}).get(fn_name)
        # Check if this function itself contains an api_call
        scoped_calls = api_calls_by_scope.get((cur_file, fn_name), [])
        if scoped_calls:
            ac = scoped_calls[0]
            eff_url = _effective_api_url(ac, js_idx)
            if not _add_step(
                steps,
                kind="api_call",
                name=f"{ac['method']} {ac['url_pattern']}",
                summary=f"{ac['client']} {ac['method']} {ac['url_pattern']}",
                target=f"{ac['method']} {eff_url}",
                rel_file=ac["file"],
                line=ac["line"],
                confidence=ac["confidence"],
                conditional=cond,
            ):
                truncated = True
                terminates = {"reason": "hop_cap_exceeded"}
                return True

            # Match against backend routes
            norm_url = _normalize_path(eff_url)
            matches = [
                r
                for r in routes
                if r["method"].upper() == ac["method"].upper()
                and _normalize_path(r["path"]) == norm_url
            ]
            if not matches:
                terminates = {
                    "reason": "no_matching_route",
                    "file": ac["file"],
                    "line": ac["line"],
                }
                return True
            if len(matches) > 1:
                cands = [f"{m['method']} {m['path']} ({m['file']}:{m['line']})" for m in matches]
                _add_step(
                    steps,
                    kind="unresolved",
                    name=f"Ambiguous route for {ac['method']} {eff_url}",
                    summary="Multiple backend routes matched",
                    target=None,
                    rel_file=ac["file"],
                    line=ac["line"],
                    confidence="uncertain",
                    candidates=cands,
                )
                terminates = {
                    "reason": "ambiguous_route_match",
                    "file": ac["file"],
                    "line": ac["line"],
                }
                return True

            term, back_trunc = _trace_backend_from_route(
                matches[0], steps, project_map, py_idx, route_step_confidence="inferred"
            )
            if term:
                terminates = term
            if back_trunc:
                truncated = True
            return True

        if fn_info is None:
            return False

        # Recurse into called internal JS functions
        file_imports = js_idx["imports"].get(cur_file, {})
        file_fns = js_idx["fn_by_file"].get(cur_file, {})
        for callee, _, c_cond in _find_js_calls_in_body(fn_info["body_text"]):
            tfile = None
            tfn = None
            if callee in file_fns:
                tfile, tfn = cur_file, callee
            elif callee in file_imports:
                imp_file, orig, _ = file_imports[callee]
                if orig in js_idx["fn_by_file"].get(imp_file, {}):
                    tfile, tfn = imp_file, orig
            if tfile and tfn:
                t_info = js_idx["fn_by_file"][tfile][tfn]
                if not _add_step(
                    steps,
                    kind="internal_call",
                    name=tfn,
                    summary=f"Calls {tfn}",
                    target=tfn,
                    rel_file=tfile,
                    line=t_info["line_start"],
                    confidence="inferred",
                    conditional=cond or c_cond,
                ):
                    truncated = True
                    terminates = {"reason": "hop_cap_exceeded"}
                    return True
                if walk_js(tfile, tfn, depth + 1, cond or c_cond):
                    return True
        return False

    for callee_name, is_cond in initial_callees:
        file_imports = js_idx["imports"].get(start_file, {})
        file_fns = js_idx["fn_by_file"].get(start_file, {})
        tfile = None
        tfn = None
        if callee_name in file_fns:
            tfile, tfn = start_file, callee_name
        elif callee_name in file_imports:
            imp_file, orig, _ = file_imports[callee_name]
            if orig in js_idx["fn_by_file"].get(imp_file, {}):
                tfile, tfn = imp_file, orig
        if tfile and tfn:
            t_info = js_idx["fn_by_file"][tfile][tfn]
            if not _add_step(
                steps,
                kind="internal_call",
                name=tfn,
                summary=f"Calls {tfn}",
                target=tfn,
                rel_file=tfile,
                line=t_info["line_start"],
                confidence="inferred",
                conditional=is_cond,
            ):
                return {"reason": "hop_cap_exceeded"}, True
            if walk_js(tfile, tfn, 1, is_cond):
                return terminates, truncated

    return terminates, truncated


def trace_all_flows(repo_root: Path, project_map: dict[str, Any]) -> list[dict[str, Any]]:
    collected = walk_repo_files(repo_root, [])
    py_idx = _build_py_index(repo_root, collected)
    js_idx = _build_js_index(collected)

    flows: list[dict[str, Any]] = []

    # 1. UI Event triggers
    for ev in project_map.get("ui_events", []):
        fid = f"ui_event:{ev['file']}:{ev['line']}:{ev['event']}"
        steps: list[dict[str, Any]] = []
        _add_step(
            steps,
            kind="ui_event",
            name=ev["event"],
            summary=f"{ev.get('element') or 'element'} {ev['event']} -> {ev['handler']}",
            target=ev["handler"],
            rel_file=ev["file"],
            line=ev["line"],
            confidence=ev["confidence"],
            order_basis="framework_lifecycle",
        )
        term, trunc = _trace_frontend_chain(
            ev["file"], [(ev["handler"], False)], steps, project_map, js_idx, py_idx
        )
        flows.append(
            {
                "id": fid,
                "name": f"{ev['event']} -> {ev['handler']}",
                "trigger": {
                    "kind": "ui_event",
                    "label": ev["event"],
                    "file": ev["file"],
                    "line": ev["line"],
                    "evidence": make_evidence(ev["file"], ev["line"]),
                    "confidence": ev["confidence"],
                },
                "steps": steps,
                "terminates": term,
                "truncated": trunc,
                "unresolved_notes": [],
                "evidence": make_evidence(ev["file"], ev["line"]),
                "confidence": _min_confidence(steps, ev["confidence"]),
            }
        )

    # 2. Lifecycle triggers (useEffect, useMutation)
    for lc in js_idx["lifecycle"]:
        fid = f"lifecycle:{lc['file']}:{lc['line']}"
        steps = []
        _add_step(
            steps,
            kind="lifecycle",
            name=lc["label"],
            summary=f"React {lc['label']}",
            target=lc["called"][0] if lc["called"] else None,
            rel_file=lc["file"],
            line=lc["line"],
            confidence="inferred",
            order_basis="framework_lifecycle",
        )
        term, trunc = _trace_frontend_chain(
            lc["file"],
            [(c, False) for c in lc["called"]],
            steps,
            project_map,
            js_idx,
            py_idx,
        )
        flows.append(
            {
                "id": fid,
                "name": f"{lc['label']} ({lc['file']}:{lc['line']})",
                "trigger": {
                    "kind": "lifecycle",
                    "label": lc["label"],
                    "file": lc["file"],
                    "line": lc["line"],
                    "evidence": make_evidence(lc["file"], lc["line"]),
                    "confidence": "inferred",
                },
                "steps": steps,
                "terminates": term,
                "truncated": trunc,
                "unresolved_notes": [],
                "evidence": make_evidence(lc["file"], lc["line"]),
                "confidence": _min_confidence(steps, "inferred"),
            }
        )

    # 2b. Orphan api_call triggers not covered by any ui_event or lifecycle flow
    covered_api_locs = {
        (s["file"], s["line"])
        for f in flows
        for s in f["steps"]
        if s["kind"] == "api_call"
    }
    routes = project_map.get("routes", [])
    for ac in project_map.get("api_calls", []):
        if (ac["file"], ac["line"]) in covered_api_locs:
            continue
        fid = f"api_call:{ac['file']}:{ac['line']}"
        steps = []
        eff_url = _effective_api_url(ac, js_idx)
        _add_step(
            steps,
            kind="api_call",
            name=f"{ac['method']} {ac['url_pattern']}",
            summary=f"{ac['client']} {ac['method']} {ac['url_pattern']}",
            target=f"{ac['method']} {eff_url}",
            rel_file=ac["file"],
            line=ac["line"],
            confidence=ac["confidence"],
        )
        norm_url = _normalize_path(eff_url)
        matches = [
            r
            for r in routes
            if r["method"].upper() == ac["method"].upper()
            and _normalize_path(r["path"]) == norm_url
        ]
        if not matches:
            term: dict[str, Any] = {
                "reason": "no_matching_route",
                "file": ac["file"],
                "line": ac["line"],
            }
            trunc = False
        elif len(matches) > 1:
            cands = [f"{m['method']} {m['path']} ({m['file']}:{m['line']})" for m in matches]
            _add_step(
                steps,
                kind="unresolved",
                name=f"Ambiguous route for {ac['method']} {eff_url}",
                summary="Multiple backend routes matched",
                target=None,
                rel_file=ac["file"],
                line=ac["line"],
                confidence="uncertain",
                candidates=cands,
            )
            term = {"reason": "ambiguous_route_match", "file": ac["file"], "line": ac["line"]}
            trunc = False
        else:
            term_b, trunc = _trace_backend_from_route(
                matches[0], steps, project_map, py_idx, route_step_confidence="inferred"
            )
            term = term_b or {"reason": "complete"}
        flows.append(
            {
                "id": fid,
                "name": f"{ac['method']} {ac['url_pattern']}",
                "trigger": {
                    "kind": "api_call",
                    "label": f"{ac['method']} {ac['url_pattern']}",
                    "file": ac["file"],
                    "line": ac["line"],
                    "evidence": make_evidence(ac["file"], ac["line"]),
                    "confidence": ac["confidence"],
                },
                "steps": steps,
                "terminates": term,
                "truncated": trunc,
                "unresolved_notes": [],
                "evidence": make_evidence(ac["file"], ac["line"]),
                "confidence": _min_confidence(steps, ac["confidence"]),
            }
        )

    # 3. Backend external_request triggers (every route)
    for r in project_map.get("routes", []):
        fid = f"route:{r['method']}:{r['path']}"
        steps = []
        term, trunc = _trace_backend_from_route(
            r, steps, project_map, py_idx, route_step_confidence=r["confidence"]
        )
        flows.append(
            {
                "id": fid,
                "name": f"{r['method']} {r['path']}",
                "trigger": {
                    "kind": "external_request",
                    "label": f"{r['method']} {r['path']}",
                    "file": r["file"],
                    "line": r["line"],
                    "evidence": make_evidence(r["file"], r["line"]),
                    "confidence": r["confidence"],
                },
                "steps": steps,
                "terminates": term or {"reason": "complete"},
                "truncated": trunc,
                "unresolved_notes": [],
                "evidence": make_evidence(r["file"], r["line"]),
                "confidence": _min_confidence(steps, r["confidence"]),
            }
        )

    flows.sort(key=lambda f: f["id"])
    return flows


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="trace_flows.py",
        description="Trace execution flows from a fresh project_map.json.",
    )
    parser.add_argument("--root", default=".", help="Repository root (default: .).")
    parser.add_argument(
        "--map",
        dest="map_path",
        default=None,
        help="Path to project_map.json (default: <root>/.feynman/project_map.json).",
    )
    parser.add_argument(
        "--list-flows",
        action="store_true",
        help="List traced flow IDs, confidence, and termination reason.",
    )
    parser.add_argument(
        "--flow",
        dest="flow_id",
        default=None,
        help="Print a single flow by ID.",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Write updated project_map.json with traced flows[] to this path.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo_root = Path(args.root)
    if not repo_root.exists() or not repo_root.is_dir():
        print(f"Error: --root '{args.root}' does not exist.", file=sys.stderr)
        return 2

    map_path = (
        Path(args.map_path)
        if args.map_path
        else (repo_root / ".feynman" / "project_map.json")
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        stale_code = check_staleness(repo_root, map_path)
    if stale_code != 0:
        print(
            f"Refusing to trace: {map_path} is stale or missing. Run scan.py first.\n{buf.getvalue()}",
            file=sys.stderr,
        )
        return 1

    project_map = json.loads(map_path.read_text(encoding="utf-8"))
    flows = trace_all_flows(repo_root, project_map)
    project_map["flows"] = flows

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(project_map, indent=2) + "\n", encoding="utf-8")

    if args.list_flows:
        for f in flows:
            term = (f.get("terminates") or {}).get("reason", "complete")
            print(f"{f['id']} | steps={len(f['steps'])} | confidence={f['confidence']} | terminates={term}")
        return 0

    if args.flow_id:
        for f in flows:
            if f["id"] == args.flow_id:
                print(json.dumps(f, indent=2))
                return 0
        print(f"Error: flow '{args.flow_id}' not found.", file=sys.stderr)
        return 1

    if not args.out:
        print(json.dumps(flows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
