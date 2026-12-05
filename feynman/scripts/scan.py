#!/usr/bin/env python3
"""FEYNMAN static codebase scanner (stdlib only, Python 3.10+).

Reads repository files without executing any repository code and emits an
evidence-backed project_map.json conforming to schemas/project_map.schema.json.

Confidence rules:
- verified: every part of the fact (including composed prefixes and resolved
  imports) came from literal AST reads with unambiguous resolution.
- inferred: heuristic match, variable-resolved constant, aliased import, or
  tokenizer/pattern-based extraction.
- uncertain: dynamic dispatch, unresolved alias/target, or parse failure.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from adapters import DEFAULT_ADAPTERS, RepoInventory
except ImportError:
    from .adapters import DEFAULT_ADAPTERS, RepoInventory

SCHEMA_VERSION = "1.0.0"
SCANNER_VERSION = "0.1.0"
MAX_FILE_BYTES = 1_048_576  # 1 MiB cap per file

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "venv",
        ".venv",
        "dist",
        "build",
        "__pycache__",
        ".claude",
        ".cursor",
        ".agents",
        ".codex",
        ".gemini",
        ".feynman",
    }
)

HTTP_METHODS = frozenset(
    {"get", "post", "put", "patch", "delete", "options", "head", "websocket"}
)

EXTENSION_LANGUAGES = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".go": "go",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".rs": "rust",
    ".php": "php",
    ".rb": "ruby",
    ".cs": "csharp",
    ".dart": "dart",
    ".sh": "shell",
    ".sql": "sql",
    ".json": "json",
    ".html": "html",
    ".css": "css",
    ".md": "markdown",
    ".txt": "text",
    ".toml": "toml",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".xml": "xml",
}

CODE_LANGUAGES = frozenset(
    {
        "python",
        "typescript",
        "javascript",
        "go",
        "java",
        "kotlin",
        "rust",
        "php",
        "ruby",
        "csharp",
        "dart",
        "shell",
    }
)


def make_evidence(rel_path: str, line: int) -> dict[str, Any]:
    return {"file": rel_path, "line": max(1, int(line))}


def detect_line_ending(raw: bytes) -> str:
    has_crlf = b"\r\n" in raw
    stripped = raw.replace(b"\r\n", b"")
    has_lf = b"\n" in stripped
    if has_crlf and has_lf:
        return "mixed"
    if has_crlf:
        return "CRLF"
    if has_lf:
        return "LF"
    return "none"


def detect_language(path: Path) -> str:
    return EXTENSION_LANGUAGES.get(path.suffix.lower(), "other")


def get_git_commit(repo_root: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            commit = proc.stdout.strip()
            return commit or None
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def is_within_root(candidate: Path, resolved_root: Path) -> bool:
    try:
        resolved = candidate.resolve()
        return resolved == resolved_root or resolved.is_relative_to(resolved_root)
    except OSError:
        return False


def walk_repo_files(
    repo_root: Path, unresolved: list[dict[str, Any]]
) -> list[tuple[Path, str, bytes, str]]:
    """Safely walk repo_root, skipping excluded dirs, external symlinks, and oversized files."""
    resolved_root = repo_root.resolve()
    collected: list[tuple[Path, str, bytes, str]] = []

    for dirpath, dirnames, filenames in os.walk(repo_root, followlinks=False):
        current_dir = Path(dirpath)
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d in EXCLUDED_DIRS:
                continue
            sub = current_dir / d
            if sub.is_symlink() and not is_within_root(sub, resolved_root):
                continue
            if not sub.is_symlink():
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            fpath = current_dir / fname
            if fpath.is_symlink() and not is_within_root(fpath, resolved_root):
                continue
            try:
                rel_path = fpath.relative_to(repo_root).as_posix()
            except ValueError:
                continue

            try:
                size = fpath.stat().st_size
            except OSError as exc:
                unresolved.append(
                    {
                        "what": f"Unreadable file: {rel_path}",
                        "where": rel_path,
                        "why": f"stat() failed: {exc}",
                        "file": rel_path,
                        "line": 1,
                        "evidence": make_evidence(rel_path, 1),
                        "confidence": "uncertain",
                    }
                )
                continue

            if size > MAX_FILE_BYTES:
                unresolved.append(
                    {
                        "what": f"Skipped oversized file ({size} bytes)",
                        "where": rel_path,
                        "why": f"File exceeds {MAX_FILE_BYTES} byte cap",
                        "file": rel_path,
                        "line": 1,
                        "evidence": make_evidence(rel_path, 1),
                        "confidence": "uncertain",
                    }
                )
                continue

            try:
                raw = fpath.read_bytes()
            except OSError as exc:
                unresolved.append(
                    {
                        "what": f"Unreadable file: {rel_path}",
                        "where": rel_path,
                        "why": f"read_bytes() failed: {exc}",
                        "file": rel_path,
                        "line": 1,
                        "evidence": make_evidence(rel_path, 1),
                        "confidence": "uncertain",
                    }
                )
                continue

            text = raw.decode("utf-8", errors="replace")
            collected.append((fpath, rel_path, raw, text))

    return collected


def build_files_inventory(
    collected: list[tuple[Path, str, bytes, str]],
) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for fpath, rel_path, raw, text in collected:
        sha256 = hashlib.sha256(raw).hexdigest()
        loc = len(text.splitlines())
        files.append(
            {
                "path": rel_path,
                "language": detect_language(fpath),
                "loc": loc,
                "sha256": sha256,
                "line_ending": detect_line_ending(raw),
                "evidence": make_evidence(rel_path, 1),
                "confidence": "verified",
            }
        )
    files.sort(key=lambda x: x["path"])
    return files


def find_line_for_key(text: str, key: str) -> int:
    pattern = re.compile(rf'"{re.escape(key)}"\s*:')
    for idx, line in enumerate(text.splitlines(), start=1):
        if pattern.search(line):
            return idx
    return 1


def detect_stack(
    collected: list[tuple[Path, str, bytes, str]],
    files_inventory: list[dict[str, Any]],
) -> dict[str, Any]:
    lang_counts: dict[str, int] = {}
    lang_first_file: dict[str, str] = {}
    for f in files_inventory:
        lang = f["language"]
        if lang in CODE_LANGUAGES:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
            lang_first_file.setdefault(lang, f["path"])

    frameworks: list[dict[str, Any]] = []
    package_managers: list[dict[str, Any]] = []
    ts_version: str | None = None
    ts_evidence: dict[str, Any] | None = None

    known_js_frameworks = {
        "react": "frontend",
        "vite": "build",
        "axios": "other",
    }
    known_py_frameworks = {
        "fastapi": "backend",
        "sqlalchemy": "orm",
        "pydantic": "other",
        "uvicorn": "other",
    }

    for _, rel_path, _, text in collected:
        name = Path(rel_path).name
        if name == "package.json":
            package_managers.append(
                {
                    "name": "npm",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            try:
                pkg = json.loads(text)
            except json.JSONDecodeError:
                continue
            all_deps: dict[str, str] = {}
            for section in ("dependencies", "devDependencies"):
                sec_val = pkg.get(section)
                if isinstance(sec_val, dict):
                    for k, v in sec_val.items():
                        if isinstance(v, str):
                            all_deps[k] = v
            for dep, role in known_js_frameworks.items():
                if dep in all_deps:
                    frameworks.append(
                        {
                            "name": dep,
                            "version": all_deps[dep],
                            "role": role,
                            "evidence": make_evidence(
                                rel_path, find_line_for_key(text, dep)
                            ),
                            "confidence": "verified",
                        }
                    )
            if "typescript" in all_deps and ts_version is None:
                ts_version = all_deps["typescript"]
                ts_evidence = make_evidence(
                    rel_path, find_line_for_key(text, "typescript")
                )

        elif name == "requirements.txt":
            package_managers.append(
                {
                    "name": "pip",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            for idx, line in enumerate(text.splitlines(), start=1):
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                m = re.match(r"^([A-Za-z0-9_.\-]+)\s*([=<>!~]+.*)?$", stripped)
                if not m:
                    continue
                pkg_name = m.group(1).lower()
                raw_ver = (m.group(2) or "").strip()
                version = raw_ver.lstrip("=") if raw_ver.startswith("==") else (raw_ver or None)
                if pkg_name in known_py_frameworks:
                    frameworks.append(
                        {
                            "name": pkg_name,
                            "version": version,
                            "role": known_py_frameworks[pkg_name],
                            "evidence": make_evidence(rel_path, idx),
                            "confidence": "verified",
                        }
                    )

        elif name == "pyproject.toml":
            package_managers.append(
                {
                    "name": "pip",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "inferred",
                }
            )
            for idx, line in enumerate(text.splitlines(), start=1):
                for pkg_name, role in known_py_frameworks.items():
                    if re.search(rf'["\']{re.escape(pkg_name)}([^"\']*)["\']', line, re.I):
                        frameworks.append(
                            {
                                "name": pkg_name,
                                "version": None,
                                "role": role,
                                "evidence": make_evidence(rel_path, idx),
                                "confidence": "inferred",
                            }
                        )

        elif name == "go.mod":
            package_managers.append(
                {
                    "name": "go",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            for idx, line in enumerate(text.splitlines(), start=1):
                m = re.match(r"^\s*(?:require\s+)?([a-zA-Z0-9.\-_~/]+)\s+(v[^\s]+)", line)
                if m:
                    frameworks.append(
                        {
                            "name": m.group(1),
                            "version": m.group(2),
                            "role": "other",
                            "evidence": make_evidence(rel_path, idx),
                            "confidence": "inferred",
                        }
                    )

        elif name == "pom.xml":
            package_managers.append(
                {
                    "name": "maven",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            try:
                root_el = ET.fromstring(text)
                for dep_el in root_el.iter():
                    if dep_el.tag.endswith("dependency"):
                        art = None
                        ver = None
                        for child in dep_el:
                            if child.tag.endswith("artifactId") and child.text:
                                art = child.text.strip()
                            elif child.tag.endswith("version") and child.text:
                                ver = child.text.strip()
                        if art:
                            ln = 1
                            for idx, line in enumerate(text.splitlines(), start=1):
                                if art in line:
                                    ln = idx
                                    break
                            frameworks.append(
                                {
                                    "name": art,
                                    "version": ver,
                                    "role": "other",
                                    "evidence": make_evidence(rel_path, ln),
                                    "confidence": "inferred",
                                }
                            )
            except ET.ParseError:
                pass

        elif name in ("build.gradle", "build.gradle.kts"):
            package_managers.append(
                {
                    "name": "gradle",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            for idx, line in enumerate(text.splitlines(), start=1):
                m = re.search(
                    r"(?:implementation|api|testImplementation)\s*\(?\s*[\"']([^:\"']+):([^:\"']+)(?::([^\"']+))?[\"']",
                    line,
                )
                if m:
                    frameworks.append(
                        {
                            "name": m.group(2),
                            "version": m.group(3),
                            "role": "other",
                            "evidence": make_evidence(rel_path, idx),
                            "confidence": "inferred",
                        }
                    )

        elif name == "Cargo.toml":
            package_managers.append(
                {
                    "name": "cargo",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            in_deps = False
            for idx, line in enumerate(text.splitlines(), start=1):
                s = line.strip()
                if s.startswith("["):
                    in_deps = s == "[dependencies]"
                    continue
                if in_deps and "=" in s and not s.startswith("#"):
                    dep_name = s.split("=", 1)[0].strip()
                    ver_m = re.search(r'["\']([^"\']+)["\']', s.split("=", 1)[1])
                    frameworks.append(
                        {
                            "name": dep_name,
                            "version": ver_m.group(1) if ver_m else None,
                            "role": "other",
                            "evidence": make_evidence(rel_path, idx),
                            "confidence": "inferred",
                        }
                    )

        elif name == "composer.json":
            package_managers.append(
                {
                    "name": "composer",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            try:
                comp = json.loads(text)
                req = comp.get("require")
                if isinstance(req, dict):
                    for k, v in req.items():
                        if k != "php" and isinstance(v, str):
                            frameworks.append(
                                {
                                    "name": k,
                                    "version": v,
                                    "role": "other",
                                    "evidence": make_evidence(
                                        rel_path, find_line_for_key(text, k)
                                    ),
                                    "confidence": "inferred",
                                }
                            )
            except json.JSONDecodeError:
                pass

        elif name == "Gemfile":
            package_managers.append(
                {
                    "name": "bundler",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            for idx, line in enumerate(text.splitlines(), start=1):
                m = re.match(r"^\s*gem\s+[\"']([^\"']+)[\"'](?:\s*,\s*[\"']([^\"']+)[\"'])?", line)
                if m:
                    frameworks.append(
                        {
                            "name": m.group(1),
                            "version": m.group(2),
                            "role": "other",
                            "evidence": make_evidence(rel_path, idx),
                            "confidence": "inferred",
                        }
                    )

        elif name.endswith(".csproj"):
            package_managers.append(
                {
                    "name": "nuget",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            try:
                root_el = ET.fromstring(text)
                for pkg_el in root_el.iter():
                    if pkg_el.tag.endswith("PackageReference"):
                        inc = pkg_el.attrib.get("Include")
                        ver = pkg_el.attrib.get("Version")
                        if inc:
                            frameworks.append(
                                {
                                    "name": inc,
                                    "version": ver,
                                    "role": "other",
                                    "evidence": make_evidence(rel_path, 1),
                                    "confidence": "inferred",
                                }
                            )
            except ET.ParseError:
                pass

        elif name == "pubspec.yaml":
            package_managers.append(
                {
                    "name": "pub",
                    "manifest_file": rel_path,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "verified",
                }
            )
            in_deps = False
            for idx, line in enumerate(text.splitlines(), start=1):
                if re.match(r"^dependencies:\s*$", line):
                    in_deps = True
                    continue
                if in_deps and line and not line.startswith(" "):
                    in_deps = False
                elif in_deps:
                    m = re.match(r"^\s{2}([A-Za-z0-9_]+):\s*(.*)$", line)
                    if m and m.group(1) != "flutter":
                        frameworks.append(
                            {
                                "name": m.group(1),
                                "version": m.group(2).strip() or None,
                                "role": "other",
                                "evidence": make_evidence(rel_path, idx),
                                "confidence": "inferred",
                            }
                        )

    languages: list[dict[str, Any]] = []
    for lang in sorted(lang_counts):
        ev = (
            ts_evidence
            if lang == "typescript" and ts_evidence is not None
            else make_evidence(lang_first_file[lang], 1)
        )
        ver = ts_version if lang == "typescript" else None
        languages.append(
            {
                "name": lang,
                "version": ver,
                "files_count": lang_counts[lang],
                "evidence": ev,
                "confidence": "verified",
            }
        )

    frameworks.sort(key=lambda x: (x["name"], x["evidence"]["file"], x["evidence"]["line"]))
    package_managers.sort(key=lambda x: (x["name"], x["manifest_file"]))
    return {
        "languages": languages,
        "frameworks": frameworks,
        "package_managers": package_managers,
    }


def _unparse_safe(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:
        return None


def _get_str_literal(
    node: ast.AST | None, str_vars: dict[str, tuple[str, bool]]
) -> tuple[str | None, bool]:
    """Return (string_value, is_literal). is_literal=False if resolved via variable."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, True
    if isinstance(node, ast.Name) and node.id in str_vars:
        val, _ = str_vars[node.id]
        return val, False
    return None, False


def _compose_url(*parts: str) -> str:
    cleaned = [p for p in parts if p]
    if not cleaned:
        return "/"
    joined = "".join(cleaned)
    joined = re.sub(r"/{2,}", "/", joined)
    if not joined.startswith("/"):
        joined = "/" + joined
    return joined


def _resolve_module_path(
    current_rel: str, module: str | None, level: int, py_files_set: set[str]
) -> str | None:
    current_parts = Path(current_rel).parts[:-1]
    if level > 0:
        up = level - 1
        if up > len(current_parts):
            return None
        base_parts = current_parts[: len(current_parts) - up]
    else:
        base_parts = ()

    mod_parts = tuple(module.split(".")) if module else ()
    candidate_parts = base_parts + mod_parts
    if not candidate_parts:
        return None

    as_file = "/".join(candidate_parts) + ".py"
    if as_file in py_files_set:
        return as_file
    as_pkg = "/".join(candidate_parts) + "/__init__.py"
    if as_pkg in py_files_set:
        return as_pkg

    if level == 0 and len(current_parts) > 0:
        for i in range(len(current_parts)):
            prefixed = "/".join(current_parts[: i + 1] + mod_parts) + ".py"
            if prefixed in py_files_set:
                return prefixed
    return None


def analyze_python_files(
    collected: list[tuple[Path, str, bytes, str]],
    unresolved: list[dict[str, Any]],
) -> dict[str, Any]:
    py_entries = [
        (rel_path, text)
        for fpath, rel_path, _, text in collected
        if fpath.suffix.lower() == ".py"
    ]
    py_files_set = {rel for rel, _ in py_entries}

    symbols: list[dict[str, Any]] = []
    entrypoints: list[dict[str, Any]] = []
    db_models: list[dict[str, Any]] = []
    db_operations: list[dict[str, Any]] = []

    routers_by_file: dict[str, dict[str, tuple[str, bool]]] = {}
    raw_routes_by_file: dict[str, list[dict[str, Any]]] = {}
    # imports_by_file[file][local_name] = (target_file, original_name, is_aliased_or_module)
    imports_by_file: dict[str, dict[str, tuple[str, str | None, bool]]] = {}
    # include_routers: (source_file, router_ref, prefix_str, is_literal, line)
    # router_ref is either ("name", var) or ("attr", module_var, attr_name)
    include_routers: list[tuple[str, tuple[str, ...], str, bool, int]] = []

    for rel_path, text in py_entries:
        try:
            tree = ast.parse(text, filename=rel_path)
        except SyntaxError as exc:
            unresolved.append(
                {
                    "what": f"Python SyntaxError in {rel_path}",
                    "where": rel_path,
                    "why": str(exc),
                    "file": rel_path,
                    "line": exc.lineno or 1,
                    "evidence": make_evidence(rel_path, exc.lineno or 1),
                    "confidence": "uncertain",
                }
            )
            continue

        str_vars: dict[str, tuple[str, bool]] = {}
        file_routers: dict[str, tuple[str, bool]] = {}
        file_imports: dict[str, tuple[str, str | None, bool]] = {}
        file_routes: list[dict[str, Any]] = []

        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                # Case 1: from app.routers.items import router [as r]
                target_file = _resolve_module_path(
                    rel_path, node.module, node.level, py_files_set
                )
                if target_file:
                    for alias in node.names:
                        local_name = alias.asname or alias.name
                        is_aliased = alias.asname is not None
                        file_imports[local_name] = (target_file, alias.name, is_aliased)
                else:
                    # Case 2: from app.routers import items [as item_routes]
                    for alias in node.names:
                        mod_path = (
                            f"{node.module}.{alias.name}" if node.module else alias.name
                        )
                        sub_file = _resolve_module_path(
                            rel_path, mod_path, node.level, py_files_set
                        )
                        if sub_file:
                            local_name = alias.asname or alias.name
                            is_aliased = alias.asname is not None
                            file_imports[local_name] = (sub_file, None, is_aliased)

            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name):
                    if isinstance(node.value, ast.Constant) and isinstance(
                        node.value.value, str
                    ):
                        str_vars[target.id] = (node.value.value, True)
                    elif isinstance(node.value, ast.Call):
                        func_name = _unparse_safe(node.value.func) or ""
                        base_func = func_name.split(".")[-1]
                        if base_func == "FastAPI":
                            entrypoints.append(
                                {
                                    "kind": "backend",
                                    "path": rel_path,
                                    "symbol": target.id,
                                    "evidence": make_evidence(rel_path, node.lineno),
                                    "confidence": "verified",
                                }
                            )
                            file_routers[target.id] = ("", True)
                        elif base_func == "APIRouter":
                            prefix_val = ""
                            prefix_lit = True
                            for kw in node.value.keywords:
                                if kw.arg == "prefix":
                                    p_str, p_lit = _get_str_literal(kw.value, str_vars)
                                    if p_str is not None:
                                        prefix_val = p_str
                                        prefix_lit = p_lit
                                    else:
                                        prefix_lit = False
                            file_routers[target.id] = (prefix_val, prefix_lit)

        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                call = node.value
                if (
                    isinstance(call.func, ast.Attribute)
                    and call.func.attr == "include_router"
                    and call.args
                ):
                    router_arg = call.args[0]
                    inc_prefix = ""
                    inc_lit = True
                    for kw in call.keywords:
                        if kw.arg == "prefix":
                            p_str, p_lit = _get_str_literal(kw.value, str_vars)
                            if p_str is not None:
                                inc_prefix = p_str
                                inc_lit = p_lit
                            else:
                                inc_lit = False
                    if isinstance(router_arg, ast.Name):
                        include_routers.append(
                            (rel_path, ("name", router_arg.id), inc_prefix, inc_lit, node.lineno)
                        )
                    elif isinstance(router_arg, ast.Attribute) and isinstance(
                        router_arg.value, ast.Name
                    ):
                        include_routers.append(
                            (
                                rel_path,
                                ("attr", router_arg.value.id, router_arg.attr),
                                inc_prefix,
                                inc_lit,
                                node.lineno,
                            )
                        )

            elif isinstance(node, ast.ClassDef):
                symbols.append(
                    {
                        "kind": "class",
                        "name": node.name,
                        "file": rel_path,
                        "line_start": node.lineno,
                        "line_end": node.end_lineno or node.lineno,
                        "enclosing_symbol": None,
                        "evidence": make_evidence(rel_path, node.lineno),
                        "confidence": "verified",
                    }
                )
                _extract_sqlalchemy_model(node, rel_path, db_models)
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        symbols.append(
                            {
                                "kind": "method",
                                "name": child.name,
                                "file": rel_path,
                                "line_start": child.lineno,
                                "line_end": child.end_lineno or child.lineno,
                                "enclosing_symbol": node.name,
                                "evidence": make_evidence(rel_path, child.lineno),
                                "confidence": "verified",
                            }
                        )
                        _extract_db_ops_and_unresolved(
                            child,
                            rel_path,
                            f"{node.name}.{child.name}",
                            db_operations,
                            unresolved,
                        )

            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = (
                    "async_function"
                    if isinstance(node, ast.AsyncFunctionDef)
                    else "function"
                )
                start_line = min(
                    (d.lineno for d in node.decorator_list), default=node.lineno
                )
                symbols.append(
                    {
                        "kind": kind,
                        "name": node.name,
                        "file": rel_path,
                        "line_start": start_line,
                        "line_end": node.end_lineno or node.lineno,
                        "enclosing_symbol": None,
                        "evidence": make_evidence(rel_path, node.lineno),
                        "confidence": "verified",
                    }
                )
                _extract_route_decorator(
                    node, rel_path, file_routers, str_vars, file_routes
                )
                _extract_db_ops_and_unresolved(
                    node, rel_path, node.name, db_operations, unresolved
                )

        routers_by_file[rel_path] = file_routers
        raw_routes_by_file[rel_path] = file_routes
        imports_by_file[rel_path] = file_imports

    # Compose routes with include_router prefixes across files
    # mounted_prefixes[(target_file, router_symbol)] = list of (include_prefix, is_unambiguous_literal)
    mounted_prefixes: dict[tuple[str, str], list[tuple[str, bool]]] = {}
    for src_file, router_ref, inc_prefix, inc_lit, _ in include_routers:
        src_imports = imports_by_file.get(src_file, {})
        if router_ref[0] == "name":
            local_name = router_ref[1]
            imp = src_imports.get(local_name)
            if imp is not None:
                target_file, orig_name, is_aliased = imp
                if orig_name is not None:
                    mounted_prefixes.setdefault((target_file, orig_name), []).append(
                        (inc_prefix, inc_lit and not is_aliased)
                    )
            elif local_name in routers_by_file.get(src_file, {}):
                mounted_prefixes.setdefault((src_file, local_name), []).append(
                    (inc_prefix, inc_lit)
                )
        elif router_ref[0] == "attr":
            mod_var, attr_name = router_ref[1], router_ref[2]
            imp = src_imports.get(mod_var)
            if imp is not None:
                target_file, orig_name, is_aliased = imp
                if orig_name is None:
                    mounted_prefixes.setdefault((target_file, attr_name), []).append(
                        (inc_prefix, inc_lit and not is_aliased)
                    )

    routes: list[dict[str, Any]] = []
    for rel_path, file_routes in raw_routes_by_file.items():
        for r in file_routes:
            router_var = r["router_var"]
            router_prefix, router_lit = routers_by_file.get(rel_path, {}).get(
                router_var, ("", True)
            )
            mounts = mounted_prefixes.get((rel_path, router_var), [("", True)])
            for inc_prefix, inc_lit in mounts:
                full_prefix = (
                    _compose_url(inc_prefix, router_prefix)
                    if (inc_prefix or router_prefix)
                    else None
                )
                full_path = _compose_url(inc_prefix, router_prefix, r["sub_path"])
                is_verified = r["path_lit"] and router_lit and inc_lit
                routes.append(
                    {
                        "method": r["method"],
                        "path": full_path,
                        "handler": r["handler"],
                        "file": rel_path,
                        "line": r["line"],
                        "router_prefix": full_prefix,
                        "dependencies": r["dependencies"],
                        "evidence": make_evidence(rel_path, r["line"]),
                        "confidence": "verified" if is_verified else "inferred",
                    }
                )

    entrypoints.sort(key=lambda x: (x["kind"], x["path"], x["evidence"]["line"]))
    symbols.sort(key=lambda x: (x["file"], x["line_start"], x["name"]))
    routes.sort(key=lambda x: (x["file"], x["line"], x["method"], x["path"]))
    db_models.sort(key=lambda x: (x["file"], x["line"], x["name"]))
    db_operations.sort(key=lambda x: (x["file"], x["line"], x["operation"]))

    return {
        "entrypoints": entrypoints,
        "symbols": symbols,
        "routes": routes,
        "db_models": db_models,
        "db_operations": db_operations,
    }


def _extract_route_decorator(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    file_routers: dict[str, tuple[str, bool]],
    str_vars: dict[str, tuple[str, bool]],
    file_routes: list[dict[str, Any]],
) -> None:
    deps = _extract_depends(node)
    for dec in node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        if not isinstance(dec.func, ast.Attribute):
            continue
        method_attr = dec.func.attr.lower()
        if method_attr not in HTTP_METHODS and method_attr != "api_route":
            continue
        if not isinstance(dec.func.value, ast.Name):
            continue
        router_var = dec.func.value.id
        if router_var not in file_routers:
            continue

        sub_path = "/"
        path_lit = True
        if dec.args:
            p_str, p_lit = _get_str_literal(dec.args[0], str_vars)
            if p_str is not None:
                sub_path = p_str
                path_lit = p_lit
            else:
                path_lit = False
        else:
            for kw in dec.keywords:
                if kw.arg == "path":
                    p_str, p_lit = _get_str_literal(kw.value, str_vars)
                    if p_str is not None:
                        sub_path = p_str
                        path_lit = p_lit
                    else:
                        path_lit = False

        methods: list[str] = []
        methods_lit = True
        if method_attr == "api_route":
            found_methods = False
            for kw in dec.keywords:
                if kw.arg == "methods":
                    found_methods = True
                    if isinstance(kw.value, (ast.List, ast.Tuple, ast.Set)):
                        for elt in kw.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(
                                elt.value, str
                            ):
                                methods.append(elt.value.upper())
                            else:
                                methods_lit = False
                    else:
                        methods_lit = False
            if not found_methods or not methods:
                methods = ["GET"]
                if found_methods:
                    methods_lit = False
        else:
            methods = [method_attr.upper()]

        for m in methods:
            file_routes.append(
                {
                    "router_var": router_var,
                    "method": m,
                    "sub_path": sub_path,
                    "path_lit": path_lit and methods_lit,
                    "handler": node.name,
                    "line": dec.lineno,
                    "dependencies": deps,
                }
            )


def _extract_depends(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    deps: list[str] = []
    all_defaults = list(node.args.defaults) + [
        d for d in node.args.kw_defaults if d is not None
    ]
    for default in all_defaults:
        if isinstance(default, ast.Call):
            fn = _unparse_safe(default.func) or ""
            if fn.split(".")[-1] == "Depends" and default.args:
                dep_name = _unparse_safe(default.args[0])
                if dep_name:
                    deps.append(dep_name)
    return deps


def _extract_sqlalchemy_model(
    node: ast.ClassDef, rel_path: str, db_models: list[dict[str, Any]]
) -> None:
    tablename: str | None = None
    fields: list[dict[str, Any]] = []
    relations: list[dict[str, Any]] = []

    for stmt in node.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            t = stmt.targets[0]
            if isinstance(t, ast.Name) and t.id == "__tablename__":
                if isinstance(stmt.value, ast.Constant) and isinstance(
                    stmt.value.value, str
                ):
                    tablename = stmt.value.value
            elif isinstance(t, ast.Name) and isinstance(stmt.value, ast.Call):
                _parse_model_call(t.id, stmt.value, fields, relations)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if isinstance(stmt.value, ast.Call):
                _parse_model_call(stmt.target.id, stmt.value, fields, relations)

    if tablename is None:
        return

    db_models.append(
        {
            "name": node.name,
            "table": tablename,
            "fields": fields,
            "relations": relations,
            "file": rel_path,
            "line": node.lineno,
            "evidence": make_evidence(rel_path, node.lineno),
            "confidence": "verified",
        }
    )


def _parse_model_call(
    attr_name: str,
    call: ast.Call,
    fields: list[dict[str, Any]],
    relations: list[dict[str, Any]],
) -> None:
    fn = (_unparse_safe(call.func) or "").split(".")[-1]
    if fn in ("mapped_column", "Column"):
        col_type = "Unknown"
        fk: str | None = None
        for arg in call.args:
            if (
                isinstance(arg, ast.Call)
                and (_unparse_safe(arg.func) or "").split(".")[-1] == "ForeignKey"
            ):
                if (
                    arg.args
                    and isinstance(arg.args[0], ast.Constant)
                    and isinstance(arg.args[0].value, str)
                ):
                    fk = arg.args[0].value
            elif col_type == "Unknown":
                parsed = _unparse_safe(arg)
                if parsed:
                    col_type = parsed.split("(")[0].split(".")[-1]
        pk = False
        nullable = True
        for kw in call.keywords:
            if kw.arg == "primary_key" and isinstance(kw.value, ast.Constant):
                pk = bool(kw.value.value)
                if pk:
                    nullable = False
            elif kw.arg == "nullable" and isinstance(kw.value, ast.Constant):
                nullable = bool(kw.value.value)
        fields.append(
            {
                "name": attr_name,
                "type": col_type,
                "primary_key": pk,
                "nullable": nullable,
                "foreign_key": fk,
            }
        )
    elif fn == "relationship":
        target = "Unknown"
        if (
            call.args
            and isinstance(call.args[0], ast.Constant)
            and isinstance(call.args[0].value, str)
        ):
            target = call.args[0].value
        relations.append(
            {
                "name": attr_name,
                "target": target,
                "kind": "relationship",
            }
        )


def _extract_model_from_select(arg_node: ast.AST) -> str | None:
    """Extract Model name from SQLAlchemy 2.0 select(Model)... expressions."""
    for sub in ast.walk(arg_node):
        if isinstance(sub, ast.Call):
            fn = (_unparse_safe(sub.func) or "").split(".")[-1]
            if fn == "select" and sub.args:
                return _unparse_safe(sub.args[0])
    return None


def _extract_db_ops_and_unresolved(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    enclosing_symbol: str,
    db_operations: list[dict[str, Any]],
    unresolved: list[dict[str, Any]],
) -> None:
    session_names = {"db", "session"}
    for arg in fn_node.args.args + fn_node.args.kwonlyargs:
        ann = _unparse_safe(arg.annotation) or ""
        if "Session" in ann:
            session_names.add(arg.arg)

    op_map = {
        "query": "query",
        "scalars": "select",
        "scalar": "select",
        "add": "insert",
        "add_all": "insert",
        "commit": "commit",
        "delete": "delete",
        "execute": "execute",
    }

    for node in ast.walk(fn_node):
        if not isinstance(node, ast.Call):
            continue

        if isinstance(node.func, ast.Name) and node.func.id == "getattr":
            call_str = _unparse_safe(node) or "getattr(...)"
            unresolved.append(
                {
                    "what": call_str,
                    "where": enclosing_symbol,
                    "why": "Dynamic attribute lookup via getattr() cannot be statically resolved",
                    "file": rel_path,
                    "line": node.lineno,
                    "evidence": make_evidence(rel_path, node.lineno),
                    "confidence": "uncertain",
                }
            )
            continue

        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            recv = node.func.value.id
            attr = node.func.attr
            if recv in session_names and attr in op_map:
                model_name: str | None = None
                if attr == "query" and node.args:
                    model_name = _unparse_safe(node.args[0])
                elif attr in ("scalars", "scalar", "execute") and node.args:
                    model_name = _extract_model_from_select(node.args[0])
                elif attr in ("add", "delete") and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Name):
                        for stmt in fn_node.body:
                            if (
                                isinstance(stmt, ast.Assign)
                                and len(stmt.targets) == 1
                                and isinstance(stmt.targets[0], ast.Name)
                                and stmt.targets[0].id == arg0.id
                                and isinstance(stmt.value, ast.Call)
                            ):
                                model_name = _unparse_safe(stmt.value.func)
                db_operations.append(
                    {
                        "operation": op_map[attr],
                        "model": model_name,
                        "file": rel_path,
                        "line": node.lineno,
                        "enclosing_symbol": enclosing_symbol,
                        "evidence": make_evidence(rel_path, node.lineno),
                        "confidence": "verified",
                    }
                )


def detect_frontend_entrypoints(
    collected: list[tuple[Path, str, bytes, str]],
) -> list[dict[str, Any]]:
    eps: list[dict[str, Any]] = []
    script_re = re.compile(r'<script[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
    for _, rel_path, _, text in collected:
        if Path(rel_path).name == "index.html":
            base_dir = Path(rel_path).parent
            for idx, line in enumerate(text.splitlines(), start=1):
                m = script_re.search(line)
                if m:
                    src = m.group(1).lstrip("/")
                    ep_path = (base_dir / src).as_posix() if str(base_dir) != "." else src
                    eps.append(
                        {
                            "kind": "frontend",
                            "path": ep_path,
                            "symbol": None,
                            "evidence": make_evidence(rel_path, idx),
                            "confidence": "inferred",
                        }
                    )
    return eps


def detect_tier1_entrypoints(
    collected: list[tuple[Path, str, bytes, str]],
    existing_paths: set[str],
) -> list[dict[str, Any]]:
    eps: list[dict[str, Any]] = []
    main_names = {"main.go", "main.rs", "lib.rs", "Main.java", "Program.cs"}
    config_names = {"Dockerfile", "docker-compose.yml", "docker-compose.yaml"}
    for _, rel_path, _, _ in collected:
        if rel_path in existing_paths:
            continue
        name = Path(rel_path).name
        if name in main_names:
            eps.append(
                {
                    "kind": "cli",
                    "path": rel_path,
                    "symbol": None,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "inferred",
                }
            )
        elif name in config_names or name.startswith("vite.config.") or rel_path.startswith(".github/workflows/"):
            eps.append(
                {
                    "kind": "build",
                    "path": rel_path,
                    "symbol": None,
                    "evidence": make_evidence(rel_path, 1),
                    "confidence": "inferred",
                }
            )
    return eps


def scan_repo(repo_root: Path) -> dict[str, Any]:
    unresolved: list[dict[str, Any]] = []
    collected = walk_repo_files(repo_root, unresolved)
    files_inventory = build_files_inventory(collected)
    stack = detect_stack(collected, files_inventory)

    lang_files: dict[str, int] = {}
    lang_loc: dict[str, int] = {}
    for f in files_inventory:
        lang = f["language"]
        if lang in CODE_LANGUAGES:
            lang_files[lang] = lang_files.get(lang, 0) + 1
            lang_loc[lang] = lang_loc.get(lang, 0) + f["loc"]

    inventory = RepoInventory(
        repo_root=repo_root,
        collected=collected,
        files=files_inventory,
        stack=stack,
        language_counts=lang_files,
    )

    entrypoints: list[dict[str, Any]] = detect_frontend_entrypoints(collected)
    symbols: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    api_calls: list[dict[str, Any]] = []
    ui_events: list[dict[str, Any]] = []
    db_models: list[dict[str, Any]] = []
    db_operations: list[dict[str, Any]] = []

    adapters_by_lang: dict[str, list[tuple[str, int]]] = {}
    for adapter in DEFAULT_ADAPTERS:
        if adapter.detect(inventory):
            res = adapter.extract(inventory, unresolved)
            entrypoints.extend(res.get("entrypoints", []))
            symbols.extend(res.get("symbols", []))
            routes.extend(res.get("routes", []))
            api_calls.extend(res.get("api_calls", []))
            ui_events.extend(res.get("ui_events", []))
            db_models.extend(res.get("db_models", []))
            db_operations.extend(res.get("db_operations", []))
            for lang in adapter.languages:
                if lang_files.get(lang, 0) > 0:
                    adapters_by_lang.setdefault(lang, []).append(
                        (adapter.name, adapter.tier)
                    )

    existing_ep_paths = {e["path"] for e in entrypoints}
    entrypoints.extend(detect_tier1_entrypoints(collected, existing_ep_paths))

    support_langs: dict[str, Any] = {}
    unsupported_languages: list[str] = []
    tier_loc = {1: 0, 2: 0, 3: 0}
    total_code_loc = sum(lang_loc.values())
    for lang in sorted(lang_files):
        used = adapters_by_lang.get(lang, [])
        if used:
            tier = max(t for _, t in used)
            adapter_names = sorted({n for n, _ in used})
            not_analyzed: list[dict[str, str]] = []
        else:
            tier = 1
            adapter_names = []
            not_analyzed = [
                {"reason": f"no adapter for language '{lang}' (Tier 1 inventory only)"}
            ]
            unsupported_languages.append(lang)
        tier_loc[tier] += lang_loc[lang]
        support_langs[lang] = {
            "files": lang_files[lang],
            "loc": lang_loc[lang],
            "tier": tier,
            "adapters_used": adapter_names,
            "not_analyzed": not_analyzed,
        }

    if total_code_loc > 0:
        by_tier = {
            "tier_1": round(tier_loc[1] / total_code_loc, 4),
            "tier_2": round(tier_loc[2] / total_code_loc, 4),
            "tier_3": round(tier_loc[3] / total_code_loc, 4),
        }
        by_language = {
            lang: round(lang_loc[lang] / total_code_loc, 4)
            for lang in sorted(lang_loc)
        }
    else:
        by_tier = {"tier_1": 0.0, "tier_2": 0.0, "tier_3": 0.0}
        by_language = {}

    entrypoints.sort(key=lambda x: (x["kind"], x["path"], x["evidence"]["line"]))
    symbols.sort(key=lambda x: (x["file"], x["line_start"], x["name"]))
    routes.sort(key=lambda x: (x["file"], x["line"], x["method"], x["path"]))
    api_calls.sort(key=lambda x: (x["file"], x["line"], x["method"], x["url_pattern"]))
    ui_events.sort(key=lambda x: (x["file"], x["line"], x["event"], x["handler"]))
    db_models.sort(key=lambda x: (x["file"], x["line"], x["name"]))
    db_operations.sort(key=lambda x: (x["file"], x["line"], x["operation"]))
    unresolved.sort(key=lambda x: (x["file"], x["line"], x["what"]))

    return {
        "schema_version": SCHEMA_VERSION,
        "scanner_version": SCANNER_VERSION,
        "mode": "script",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_commit": get_git_commit(repo_root),
        "support": {
            "coverage": {
                "total_code_loc": total_code_loc,
                "by_tier": by_tier,
                "by_language": by_language,
            },
            "languages": support_langs,
        },
        "unsupported_languages": unsupported_languages,
        "stack": stack,
        "entrypoints": entrypoints,
        "files": files_inventory,
        "symbols": symbols,
        "routes": routes,
        "api_calls": api_calls,
        "ui_events": ui_events,
        "db_models": db_models,
        "db_operations": db_operations,
        "external_services": [],
        "flows": [],
        "unresolved": unresolved,
    }


def check_staleness(repo_root: Path, map_path: Path) -> int:
    """Compare existing project_map.json scanner_version and sha256 hashes against disk."""
    if not map_path.is_file():
        print(f"Error: project_map not found at '{map_path}'.", file=sys.stderr)
        return 2
    try:
        existing = json.loads(map_path.read_text(encoding="utf-8"))
        recorded = {f["path"]: f["sha256"] for f in existing.get("files", [])}
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        print(f"Error: invalid project_map '{map_path}': {exc}", file=sys.stderr)
        return 2

    recorded_scanner_ver = existing.get("scanner_version")
    version_mismatch = recorded_scanner_ver != SCANNER_VERSION

    collected = walk_repo_files(repo_root, [])
    current = {
        rel_path: hashlib.sha256(raw).hexdigest()
        for _, rel_path, raw, _ in collected
    }

    changed = sorted(p for p in (set(recorded) & set(current)) if recorded[p] != current[p])
    added = sorted(set(current) - set(recorded))
    removed = sorted(set(recorded) - set(current))

    if not version_mismatch and not changed and not added and not removed:
        print("FRESH: project_map.json matches disk.")
        return 0

    print("STALE: project_map.json is out of date.")
    if version_mismatch:
        print(f"  scanner_version mismatch: map={recorded_scanner_ver!r}, current={SCANNER_VERSION!r}")
    for p in changed:
        print(f"  changed: {p}")
    for p in added:
        print(f"  added:   {p}")
    for p in removed:
        print(f"  removed: {p}")
    return 1


def print_summary(project_map: dict[str, Any]) -> None:
    print("=== FEYNMAN Scan Summary ===")
    print(f"files:          {len(project_map['files'])}")
    print(f"entrypoints:    {len(project_map['entrypoints'])}")
    print(f"symbols:        {len(project_map['symbols'])}")
    print(f"routes:         {len(project_map['routes'])}")
    print(f"api_calls:      {len(project_map['api_calls'])}")
    print(f"ui_events:      {len(project_map['ui_events'])}")
    print(f"db_models:      {len(project_map['db_models'])}")
    print(f"db_operations:  {len(project_map['db_operations'])}")
    print(f"unresolved:     {len(project_map['unresolved'])}")

    print("\n--- Unresolved Items ---")
    if not project_map["unresolved"]:
        print("(none)")
    else:
        for item in project_map["unresolved"]:
            ev = item["evidence"]
            print(f"- {ev['file']}:{ev['line']} | {item['what']} | {item['why']}")

    routes = project_map["routes"]
    sample_count = min(15, len(routes))
    sampled = random.sample(routes, sample_count) if sample_count > 0 else []
    print(f"\n--- Sampled Routes ({sample_count}/{len(routes)}) ---")
    if not sampled:
        print("(none)")
    else:
        for r in sampled:
            ev = r["evidence"]
            print(f"- {r['method']} {r['path']} -> {r['handler']} ({ev['file']}:{ev['line']}) [{r['confidence']}]")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scan.py",
        description="Scan a repository statically and write an evidence-backed project_map.json.",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Path to the repository root to scan (default: current directory).",
    )
    parser.add_argument(
        "--out",
        default=".feynman/project_map.json",
        help="Output path for project_map.json (default: .feynman/project_map.json).",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print category counts, full unresolved list, and up to 15 randomly sampled routes.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check whether an existing project_map.json (--out) matches disk sha256 hashes (exit 1 if stale).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo_root = Path(args.root)
    if not repo_root.exists() or not repo_root.is_dir():
        print(
            f"Error: --root '{args.root}' does not exist or is not a directory.",
            file=sys.stderr,
        )
        return 2

    if args.check:
        return check_staleness(repo_root, Path(args.out))

    try:
        project_map = scan_repo(repo_root)
        if args.summary:
            print_summary(project_map)
        else:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(project_map, indent=2) + "\n", encoding="utf-8"
            )
            print(
                f"Scanned {len(project_map['files'])} files -> {args.out} "
                f"({len(project_map['routes'])} routes, {len(project_map['db_models'])} models, "
                f"{len(project_map['unresolved'])} unresolved)"
            )
    except OSError as exc:
        print(f"Error: I/O failure during scan: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
