#!/usr/bin/env python3
"""Comment-, string-, and JSX-text-aware JS/TS extractor for FEYNMAN (stdlib only, Python 3.10+).

Sanitizes comments, string/template contents, and JSX prose while preserving exact
character offsets and line numbers, then extracts JS/TS symbols, API wrappers,
cross-file axios instances, api_calls, JSX ui_events, tsconfig/relative imports,
and coverage-safety-net unresolved items.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class StringLiteral:
    start: int
    end: int
    line: int
    value: str
    is_template: bool


def make_evidence(rel_path: str, line: int) -> dict[str, Any]:
    return {"file": rel_path, "line": max(1, int(line))}


def line_at(text: str, offset: int) -> int:
    return text[:offset].count("\n") + 1


def _blank_jsx_prose(sanitized: str) -> str:
    """Blank plain JSX text between '>' and '<' outside '{...}' expressions."""
    chars = list(sanitized)
    n = len(chars)
    i = 0
    # Heuristic: look for JSX opening/closing tag ends '>' that are not '=>' or '>='
    # followed by text before '<' or '{'.
    while i < n:
        if chars[i] == ">" and (i == 0 or chars[i - 1] not in ("=", "-", "<")):
            # Check if this '>' closes a JSX tag (look back on same/prev lines for '<tag' or '</tag')
            j = i - 1
            while j >= 0 and chars[j] not in ("<", ";", "{", "}"):
                j -= 1
            if j >= 0 and chars[j] == "<":
                # Skip TypeScript generics like useState<Task>() or request<Task[]>()
                if j > 0 and (chars[j - 1].isalnum() or chars[j - 1] in ("_", "$")):
                    i += 1
                    continue
                # We are entering JSX children after '>'
                k = i + 1
                brace_depth = 0
                while k < n:
                    ck = chars[k]
                    if ck == "{":
                        brace_depth += 1
                    elif ck == "}":
                        if brace_depth == 0:
                            break
                        brace_depth -= 1
                    elif ck == "<" and brace_depth == 0:
                        break
                    elif brace_depth == 0 and ck != "\n":
                        chars[k] = " "
                    k += 1
                i = k
                continue
        i += 1
    return "".join(chars)


def sanitize_js_ts(text: str, is_jsx: bool = False) -> tuple[str, dict[int, StringLiteral]]:
    """Blank comments, string contents, and (optionally) JSX prose while preserving offsets/newlines."""
    n = len(text)
    out: list[str] = []
    strings_by_start: dict[int, StringLiteral] = {}
    i = 0

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        if ch == "/" and nxt == "/":
            out.append("  ")
            i += 2
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
            continue

        if ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n:
                if text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            continue

        if ch in ("'", '"'):
            quote = ch
            start = i
            ln = line_at(text, start)
            out.append(quote)
            i += 1
            chars: list[str] = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    chars.append(text[i + 1])
                    out.append(" ")
                    out.append("\n" if text[i + 1] == "\n" else " ")
                    i += 2
                    continue
                if c == quote:
                    out.append(quote)
                    i += 1
                    break
                chars.append(c)
                out.append("\n" if c == "\n" else " ")
                i += 1
            strings_by_start[start] = StringLiteral(
                start=start,
                end=i,
                line=ln,
                value="".join(chars),
                is_template=False,
            )
            continue

        if ch == "`":
            start = i
            ln = line_at(text, start)
            out.append("`")
            i += 1
            parts: list[str] = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    parts.append(text[i + 1])
                    out.append(" ")
                    out.append("\n" if text[i + 1] == "\n" else " ")
                    i += 2
                    continue
                if c == "$" and i + 1 < n and text[i + 1] == "{":
                    out.append("  ")
                    i += 2
                    depth = 1
                    while i < n and depth > 0:
                        ic = text[i]
                        if ic == "{":
                            depth += 1
                        elif ic == "}":
                            depth -= 1
                        out.append("\n" if ic == "\n" else " ")
                        i += 1
                    parts.append("{param}")
                    continue
                if c == "`":
                    out.append("`")
                    i += 1
                    break
                parts.append(c)
                out.append("\n" if c == "\n" else " ")
                i += 1
            strings_by_start[start] = StringLiteral(
                start=start,
                end=i,
                line=ln,
                value="".join(parts),
                is_template=True,
            )
            continue

        out.append(ch)
        i += 1

    sanitized = "".join(out)
    if is_jsx:
        sanitized = _blank_jsx_prose(sanitized)
    return sanitized, strings_by_start


def extract_balanced(text: str, open_idx: int, open_ch: str, close_ch: str) -> tuple[str, int] | None:
    if open_idx >= len(text) or text[open_idx] != open_ch:
        return None
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        c = text[i]
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i], i + 1
        i += 1
    return None


def split_top_level_args(args_str: str, base_offset: int) -> list[tuple[str, int]]:
    args: list[tuple[str, int]] = []
    depth_paren = 0
    depth_brace = 0
    depth_bracket = 0
    start = 0
    for i, c in enumerate(args_str):
        if c == "(":
            depth_paren += 1
        elif c == ")":
            depth_paren = max(0, depth_paren - 1)
        elif c == "{":
            depth_brace += 1
        elif c == "}":
            depth_brace = max(0, depth_brace - 1)
        elif c == "[":
            depth_bracket += 1
        elif c == "]":
            depth_bracket = max(0, depth_bracket - 1)
        elif c == "," and depth_paren == 0 and depth_brace == 0 and depth_bracket == 0:
            args.append((args_str[start:i], base_offset + start))
            start = i + 1
    tail = args_str[start:]
    if tail.strip():
        args.append((tail, base_offset + start))
    return args


def _find_js_functions(
    sanitized: str, rel_path: str
) -> list[dict[str, Any]]:
    """Find named functions, exported defaults, and arrow const functions with spans."""
    results: list[dict[str, Any]] = []
    seen_starts: set[int] = set()

    # 1. function declarations
    fn_re = re.compile(
        r"\b(?:export\s+(?:default\s+)?)?(async\s+)?function\s+([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\("
    )
    for m in fn_re.finditer(sanitized):
        is_async = bool(m.group(1))
        name = m.group(2)
        paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
        if not paren:
            continue
        params_raw, after_paren = paren
        brace_idx = sanitized.find("{", after_paren)
        if brace_idx == -1:
            continue
        body = extract_balanced(sanitized, brace_idx, "{", "}")
        if not body:
            continue
        body_text, end_idx = body
        seen_starts.add(m.start())
        results.append(
            {
                "name": name,
                "is_async": is_async,
                "params": params_raw,
                "start": m.start(),
                "end": end_idx,
                "body_start": brace_idx + 1,
                "body_text": body_text,
                "line_start": line_at(sanitized, m.start()),
                "line_end": line_at(sanitized, max(m.start(), end_idx - 1)),
            }
        )

    # 2. const/let/var Name = (async)? (...) => { ... } or => expr;
    arrow_re = re.compile(
        r"\b(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(async\s+)?(?:\(([^)]*)\)|([A-Za-z_$][\w$]*))\s*=>"
    )
    for m in arrow_re.finditer(sanitized):
        if m.start() in seen_starts:
            continue
        name = m.group(1)
        is_async = bool(m.group(2))
        params_raw = m.group(3) if m.group(3) is not None else (m.group(4) or "")
        after_arrow = m.end()
        ws_skipped = after_arrow
        while ws_skipped < len(sanitized) and sanitized[ws_skipped] in (" ", "\t", "\r", "\n"):
            ws_skipped += 1
        if ws_skipped < len(sanitized) and sanitized[ws_skipped] == "{":
            body = extract_balanced(sanitized, ws_skipped, "{", "}")
            if not body:
                continue
            body_text, end_idx = body
            body_start = ws_skipped + 1
        else:
            # Expression arrow body up to ';' at depth 0
            depth_p = depth_b = depth_k = 0
            k = ws_skipped
            while k < len(sanitized):
                ck = sanitized[k]
                if ck == "(":
                    depth_p += 1
                elif ck == ")":
                    depth_p = max(0, depth_p - 1)
                elif ck == "{":
                    depth_b += 1
                elif ck == "}":
                    depth_b = max(0, depth_b - 1)
                elif ck == "[":
                    depth_k += 1
                elif ck == "]":
                    depth_k = max(0, depth_k - 1)
                elif ck == ";" and depth_p == 0 and depth_b == 0 and depth_k == 0:
                    k += 1
                    break
                k += 1
            end_idx = k
            body_start = ws_skipped
            body_text = sanitized[body_start:end_idx]

        results.append(
            {
                "name": name,
                "is_async": is_async,
                "params": params_raw,
                "start": m.start(),
                "end": end_idx,
                "body_start": body_start,
                "body_text": body_text,
                "line_start": line_at(sanitized, m.start()),
                "line_end": line_at(sanitized, max(m.start(), end_idx - 1)),
            }
        )

    return results


def _enclosing_at(spans: list[tuple[int, int, str]], offset: int) -> str | None:
    best: tuple[int, str] | None = None
    for start, end, name in spans:
        if start <= offset <= end:
            width = end - start
            if best is None or width < best[0]:
                best = (width, name)
    return best[1] if best else None


def _extract_string_at(
    arg_slice: str, arg_offset: int, strings_by_start: dict[int, StringLiteral]
) -> StringLiteral | None:
    stripped = arg_slice.lstrip()
    if not stripped:
        return None
    leading = len(arg_slice) - len(stripped)
    return strings_by_start.get(arg_offset + leading)


def _extract_method_from_options(
    opt_slice: str, opt_offset: int, strings_by_start: dict[int, StringLiteral]
) -> tuple[str, bool]:
    m = re.search(r"\bmethod\s*:\s*([\"'`])", opt_slice)
    if not m:
        return "GET", True
    lit = strings_by_start.get(opt_offset + m.start(1))
    if lit and lit.value.strip():
        return lit.value.strip().upper(), True
    return "GET", False


def _load_tsconfig_aliases(
    collected: list[tuple[Path, str, bytes, str]]
) -> list[tuple[str, str, str]]:
    """Return list of (tsconfig_dir, alias_prefix, target_prefix) for literal tsconfig paths."""
    aliases: list[tuple[str, str, str]] = []
    for _, rel_path, _, text in collected:
        if Path(rel_path).name not in ("tsconfig.json", "jsconfig.json"):
            continue
        # Strip // and /* */ comments before json.loads
        cleaned, _ = sanitize_js_ts(text, is_jsx=False)
        # Re-read original without comment-blanking strings: actually sanitize_js_ts blanks strings too!
        # So strip only comments for tsconfig JSON:
        no_comments = re.sub(r"//[^\n]*", "", text)
        no_comments = re.sub(r"/\*[\s\S]*?\*/", "", no_comments)
        try:
            cfg = json.loads(no_comments)
        except json.JSONDecodeError:
            continue
        comp = cfg.get("compilerOptions")
        if not isinstance(comp, dict):
            continue
        base_url = comp.get("baseUrl", ".")
        if not isinstance(base_url, str):
            base_url = "."
        paths = comp.get("paths")
        if not isinstance(paths, dict):
            continue
        cfg_dir = Path(rel_path).parent.as_posix()
        if cfg_dir == ".":
            cfg_dir = ""
        for pat, targets in paths.items():
            if not isinstance(pat, str) or not isinstance(targets, list) or not targets:
                continue
            target0 = targets[0]
            if not isinstance(target0, str):
                continue
            if pat.endswith("*") and target0.endswith("*"):
                alias_prefix = pat[:-1]
                target_prefix = (Path(base_url) / target0[:-1]).as_posix()
                if cfg_dir:
                    target_prefix = f"{cfg_dir}/{target_prefix}".lstrip("./")
                aliases.append((cfg_dir, alias_prefix, target_prefix.lstrip("./")))
    return aliases


def _resolve_js_module(
    current_rel: str,
    spec: str,
    js_files_set: set[str],
    tsconfig_aliases: list[tuple[str, str, str]],
) -> tuple[str | None, bool]:
    """Return (resolved_rel_path, is_alias). Only relative and literal tsconfig paths resolve."""
    candidates: list[str] = []
    is_alias = False

    if spec.startswith("./") or spec.startswith("../"):
        base_dir = Path(current_rel).parent
        joined = (base_dir / spec).as_posix()
        norm_parts: list[str] = []
        for part in joined.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not norm_parts:
                    return None, False
                norm_parts.pop()
            else:
                norm_parts.append(part)
        candidates.append("/".join(norm_parts))
    else:
        for _, alias_prefix, target_prefix in tsconfig_aliases:
            if spec.startswith(alias_prefix):
                rest = spec[len(alias_prefix) :]
                cand = (target_prefix.rstrip("/") + "/" + rest.lstrip("/")).lstrip("/")
                candidates.append(cand)
                is_alias = True

    for norm in candidates:
        if norm in js_files_set:
            return norm, is_alias
        for ext in (".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx", "/index.js", "/index.jsx"):
            if (norm + ext) in js_files_set:
                return norm + ext, is_alias
    return None, is_alias


def analyze_js_ts_files(
    collected: list[tuple[Path, str, bytes, str]],
    unresolved: list[dict[str, Any]],
) -> dict[str, Any]:
    js_exts = {".ts", ".tsx", ".js", ".jsx"}
    js_entries = [
        (rel_path, text)
        for fpath, rel_path, _, text in collected
        if fpath.suffix.lower() in js_exts
    ]
    js_files_set = {rel for rel, _ in js_entries}
    tsconfig_aliases = _load_tsconfig_aliases(collected)

    sanitized_map: dict[str, tuple[str, dict[int, StringLiteral], list[tuple[int, int, str]]]] = {}
    imports_map: dict[str, dict[str, tuple[str, bool]]] = {}
    # wrappers_by_file[file][fn_name] = (param_idx, internal_fetch_offset)
    wrappers_by_file: dict[str, dict[str, tuple[int, int]]] = {}
    axios_instances: dict[str, dict[str, bool]] = {}
    js_symbols: list[dict[str, Any]] = []

    for rel_path, text in js_entries:
        is_jsx = Path(rel_path).suffix.lower() in (".jsx", ".tsx")
        sanitized, strings_by_start = sanitize_js_ts(text, is_jsx=is_jsx)
        fn_infos = _find_js_functions(sanitized, rel_path)
        spans = [(f["start"], f["end"], f["name"]) for f in fn_infos]
        sanitized_map[rel_path] = (sanitized, strings_by_start, spans)
        imports_map[rel_path] = {}
        wrappers_by_file[rel_path] = {}
        axios_instances[rel_path] = {}

        for f in fn_infos:
            name = f["name"]
            if name.startswith("use") and len(name) > 3 and name[3].isupper():
                kind = "hook"
            elif is_jsx and name[0].isupper():
                kind = "component"
            elif f["is_async"]:
                kind = "async_function"
            else:
                kind = "function"
            js_symbols.append(
                {
                    "kind": kind,
                    "name": name,
                    "file": rel_path,
                    "line_start": f["line_start"],
                    "line_end": f["line_end"],
                    "enclosing_symbol": None,
                    "evidence": make_evidence(rel_path, f["line_start"]),
                    "confidence": "inferred",
                }
            )

        # Imports (relative + literal tsconfig paths; undeclared aliases -> unresolved)
        imp_re = re.compile(r"\bimport\s+([^;]+?)\s+from\s+([\"'])")
        for m in imp_re.finditer(sanitized):
            spec_lit = strings_by_start.get(m.start(2))
            if not spec_lit:
                continue
            spec = spec_lit.value
            target, is_alias = _resolve_js_module(
                rel_path, spec, js_files_set, tsconfig_aliases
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
                            _, alias = [x.strip() for x in item.split(" as ", 1)]
                            imports_map[rel_path][alias] = (target, is_alias)
                        else:
                            imports_map[rel_path][item] = (target, is_alias)
            elif (
                spec.startswith("@/")
                or spec.startswith("~/")
                or spec.startswith("src/")
            ):
                ln = line_at(sanitized, m.start())
                unresolved.append(
                    {
                        "what": f"import from '{spec}'",
                        "where": rel_path,
                        "why": "Undeclared non-relative alias cannot be resolved statically",
                        "file": rel_path,
                        "line": ln,
                        "evidence": make_evidence(rel_path, ln),
                        "confidence": "uncertain",
                    }
                )

        # axios.create({ baseURL: ... })
        ax_create_re = re.compile(
            r"\b(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*axios\.create\s*\("
        )
        for m in ax_create_re.finditer(sanitized):
            var_name = m.group(1)
            paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
            has_env = False
            if paren and ("import.meta.env" in paren[0] or "process.env" in paren[0]):
                has_env = True
            axios_instances[rel_path][var_name] = has_env

        # Wrapper detection on both function declarations and arrow functions
        for f in fn_infos:
            params = [
                p.strip().split(":")[0].split("=")[0].strip()
                for p in f["params"].split(",")
                if p.strip()
            ]
            if not params:
                continue
            body_text = f["body_text"]
            body_start = f["body_start"]
            for idx, p_name in enumerate(params):
                if not p_name:
                    continue
                fm = re.search(rf"\bfetch\s*\(\s*{re.escape(p_name)}\b", body_text)
                if fm:
                    wrappers_by_file[rel_path][f["name"]] = (idx, body_start + fm.start())
                    break
                am = re.search(
                    rf"\baxios(?:\.(?:get|post|put|patch|delete|request))?\s*\(\s*{re.escape(p_name)}\b",
                    body_text,
                )
                if am:
                    wrappers_by_file[rel_path][f["name"]] = (idx, body_start + am.start())
                    break

    # Track which wrappers are actually called so uncalled wrappers don't hide unresolved fetch(url)
    used_wrappers: set[tuple[str, str]] = set()
    api_calls: list[dict[str, Any]] = []
    ui_events: list[dict[str, Any]] = []
    classified_offsets_by_file: dict[str, set[int]] = {rel: set() for rel, _ in js_entries}

    for rel_path, _ in js_entries:
        sanitized, strings_by_start, spans = sanitized_map[rel_path]
        classified_offsets = classified_offsets_by_file[rel_path]

        # 1. Direct fetch(...) calls
        for m in re.finditer(r"\bfetch\s*\(", sanitized):
            paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
            if not paren:
                continue
            args_str, _ = paren
            args = split_top_level_args(args_str, m.end())
            if not args:
                continue
            url_lit = _extract_string_at(args[0][0], args[0][1], strings_by_start)
            if url_lit is not None:
                ln = line_at(sanitized, m.start())
                enclosing = _enclosing_at(spans, m.start())
                method = "GET"
                method_lit = True
                if len(args) > 1:
                    method, method_lit = _extract_method_from_options(
                        args[1][0], args[1][1], strings_by_start
                    )
                conf = (
                    "verified"
                    if (not url_lit.is_template and method_lit)
                    else "inferred"
                )
                api_calls.append(
                    {
                        "method": method,
                        "url_pattern": url_lit.value,
                        "file": rel_path,
                        "line": ln,
                        "enclosing_symbol": enclosing,
                        "client": "fetch",
                        "evidence": make_evidence(rel_path, ln),
                        "confidence": conf,
                    }
                )
                classified_offsets.add(m.start())

        # 2. axios.<method>(url, ...) or <imported/local instance>.<method>(url, ...)
        available_ax: dict[str, tuple[bool, bool]] = {
            "axios": (False, False),
            **{k: (v, False) for k, v in axios_instances[rel_path].items()},
        }
        for local_name, (target_file, is_alias) in imports_map[rel_path].items():
            if local_name in axios_instances.get(target_file, {}):
                available_ax[local_name] = (
                    axios_instances[target_file][local_name],
                    True or is_alias,
                )

        ax_pattern = "|".join(re.escape(c) for c in available_ax)
        ax_method_re = re.compile(
            rf"\b({ax_pattern})\.(get|post|put|patch|delete|head|options)\s*(?:<[^>]*>)?\s*\("
        )
        for m in ax_method_re.finditer(sanitized):
            client_var = m.group(1)
            method = m.group(2).upper()
            paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
            if not paren:
                continue
            args_str, _ = paren
            args = split_top_level_args(args_str, m.end())
            if not args:
                continue
            url_lit = _extract_string_at(args[0][0], args[0][1], strings_by_start)
            if url_lit is not None:
                ln = line_at(sanitized, m.start())
                enclosing = _enclosing_at(spans, m.start())
                has_env, is_imported_inst = available_ax[client_var]
                conf = (
                    "verified"
                    if (not url_lit.is_template and not has_env and not is_imported_inst)
                    else "inferred"
                )
                api_calls.append(
                    {
                        "method": method,
                        "url_pattern": url_lit.value,
                        "file": rel_path,
                        "line": ln,
                        "enclosing_symbol": enclosing,
                        "client": "axios",
                        "evidence": make_evidence(rel_path, ln),
                        "confidence": conf,
                    }
                )
                classified_offsets.add(m.start())

        # 3. Wrapper calls (imported or local)
        available_wrappers: dict[str, tuple[str, int]] = {
            w: (rel_path, info[0]) for w, info in wrappers_by_file[rel_path].items()
        }
        for local_name, (target_file, _) in imports_map[rel_path].items():
            if local_name in wrappers_by_file.get(target_file, {}):
                available_wrappers[local_name] = (
                    target_file,
                    wrappers_by_file[target_file][local_name][0],
                )

        for w_name, (owner_file, param_idx) in available_wrappers.items():
            w_re = re.compile(rf"\b{re.escape(w_name)}\s*(?:<[^>]*>)?\s*\(")
            for m in w_re.finditer(sanitized):
                prefix_window = sanitized[max(0, m.start() - 25) : m.start()]
                if re.search(r"\bfunction\s+$", prefix_window):
                    continue
                paren = extract_balanced(sanitized, m.end() - 1, "(", ")")
                if not paren:
                    continue
                args_str, _ = paren
                args = split_top_level_args(args_str, m.end())
                if len(args) <= param_idx:
                    continue
                url_lit = _extract_string_at(
                    args[param_idx][0], args[param_idx][1], strings_by_start
                )
                if url_lit is None:
                    continue
                method = "GET"
                if len(args) > param_idx + 1:
                    method, _ = _extract_method_from_options(
                        args[param_idx + 1][0], args[param_idx + 1][1], strings_by_start
                    )
                ln = line_at(sanitized, m.start())
                enclosing = _enclosing_at(spans, m.start())
                api_calls.append(
                    {
                        "method": method,
                        "url_pattern": url_lit.value,
                        "file": rel_path,
                        "line": ln,
                        "enclosing_symbol": enclosing,
                        "client": "wrapper",
                        "evidence": make_evidence(rel_path, ln),
                        "confidence": "inferred",
                    }
                )
                used_wrappers.add((owner_file, w_name))

        # 4. UI events in JSX/TSX
        if Path(rel_path).suffix.lower() in (".tsx", ".jsx"):
            ev_re = re.compile(r"\b(on[A-Z][A-Za-z0-9_]*)\s*=\s*\{")
            for m in ev_re.finditer(sanitized):
                ev_name = m.group(1)
                brace_res = extract_balanced(sanitized, m.end() - 1, "{", "}")
                if not brace_res:
                    continue
                expr = brace_res[0].strip()
                handler: str | None = None
                if re.fullmatch(r"[A-Za-z_$][\w$]*", expr):
                    handler = expr
                else:
                    arrow_m = re.search(
                        r"=>\s*(?:await\s+)?([A-Za-z_$][\w$.]*)\s*\(", expr
                    )
                    if arrow_m:
                        handler = arrow_m.group(1)
                if not handler:
                    continue
                before = sanitized[: m.start()]
                tag_matches = list(re.finditer(r"<([A-Za-z][A-Za-z0-9_.]*)\b", before))
                element = tag_matches[-1].group(1) if tag_matches else None
                ln = line_at(sanitized, m.start())
                enclosing = _enclosing_at(spans, m.start())
                ui_events.append(
                    {
                        "event": ev_name,
                        "handler": handler,
                        "element": element,
                        "file": rel_path,
                        "line": ln,
                        "enclosing_symbol": enclosing,
                        "evidence": make_evidence(rel_path, ln),
                        "confidence": "inferred",
                    }
                )

    # Mark internal fetch/axios offsets ONLY for wrappers that were actually used
    for owner_file, w_name in used_wrappers:
        if w_name in wrappers_by_file.get(owner_file, {}):
            _, internal_off = wrappers_by_file[owner_file][w_name]
            classified_offsets_by_file[owner_file].add(internal_off)

    # 5. Coverage safety net across all JS/TS files
    for rel_path, _ in js_entries:
        sanitized, _, spans = sanitized_map[rel_path]
        classified_offsets = classified_offsets_by_file[rel_path]
        for m in re.finditer(r"\bfetch\s*\(", sanitized):
            if m.start() not in classified_offsets:
                ln = line_at(sanitized, m.start())
                unresolved.append(
                    {
                        "what": "fetch(...)",
                        "where": _enclosing_at(spans, m.start()) or rel_path,
                        "why": "Unclassified fetch() call (dynamic URL or non-literal arguments)",
                        "file": rel_path,
                        "line": ln,
                        "evidence": make_evidence(rel_path, ln),
                        "confidence": "uncertain",
                    }
                )
        for m in re.finditer(r"\baxios\s*(?:\(|\.[A-Za-z_]\w*\s*\()", sanitized):
            if sanitized[m.start() :].startswith("axios.create"):
                continue
            if m.start() not in classified_offsets:
                ln = line_at(sanitized, m.start())
                unresolved.append(
                    {
                        "what": "axios(...)",
                        "where": _enclosing_at(spans, m.start()) or rel_path,
                        "why": "Unclassified axios call (dynamic URL or options object)",
                        "file": rel_path,
                        "line": ln,
                        "evidence": make_evidence(rel_path, ln),
                        "confidence": "uncertain",
                    }
                )

    api_calls.sort(key=lambda x: (x["file"], x["line"], x["method"], x["url_pattern"]))
    ui_events.sort(key=lambda x: (x["file"], x["line"], x["event"], x["handler"]))
    js_symbols.sort(key=lambda x: (x["file"], x["line_start"], x["name"]))
    return {"api_calls": api_calls, "ui_events": ui_events, "symbols": js_symbols}
