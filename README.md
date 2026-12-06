<div align="center">

<pre align="center">
 ███████╗███████╗██╗   ██╗███╗   ██╗███╗   ███╗ █████╗ ███╗   ██╗
 ██╔════╝██╔════╝╚██╗ ██╔╝████╗  ██║████╗ ████║██╔══██╗████╗  ██║
 █████╗  █████╗   ╚████╔╝ ██╔██╗ ██║██╔████╔██║███████║██╔██╗ ██║
 ██╔══╝  ██╔══╝    ╚██╔╝  ██║╚██╗██║██║╚██╔╝██║██╔══██║██║╚██╗██║
 ██║     ███████╗   ██║   ██║ ╚████║██║ ╚═╝ ██║██║  ██║██║ ╚████║
 ╚═╝     ╚══════╝   ╚═╝   ╚═╝  ╚═══╝╚═╝     ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝
           ███████╗██╗  ██╗██╗██╗     ██╗
           ██╔════╝██║ ██╔╝██║██║     ██║
           ███████╗█████╔╝ ██║██║     ██║
           ╚════██║██╔═██╗ ██║██║     ██║
           ███████║██║  ██╗██║███████╗███████╗
           ╚══════╝╚═╝  ╚═╝╚═╝╚══════╝╚══════╝
</pre>

**Evidence-Backed Codebase Tutor — Static Scanner & Citation Verifier**

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Stdlib Only](https://img.shields.io/badge/core-stdlib%20only-brightgreen.svg)
![Agent Skills Standard](https://img.shields.io/badge/standard-agentskills.io-purple.svg)

</div>

---

## What is FEYNMAN?

FEYNMAN is a portable **Agent Skill** (`feynman/`) that scans a React (Vite) + FastAPI + SQLAlchemy repository statically, produces an evidence-backed `project_map.json` where every fact carries `evidence: {file, line}` and a `confidence` tag (`verified`, `inferred`, or `uncertain`), and verifies citations directly against files on disk.

### Core Principles
1. **Static, read-only analysis** — never executes repository code; no network access.
2. **Honest confidence tags** — `verified` (literal parsed AST/code), `inferred` (heuristic match, variable prefix, aliased import, or tokenizer extraction), `uncertain` (dynamic or unresolved).
3. **Zero silent misses** — dynamic dispatch (`getattr`), undeclared path aliases, and unclassified `fetch`/`axios` calls are recorded in `unresolved`.
4. **Stdlib-only core** — all scripts under `feynman/scripts/` use Python 3.10+ standard library only.

---

## Implemented & Tested Capabilities

* **Schemas (`feynman/schemas/`)**: Draft 2020-12 JSON Schemas for `project_map.json` (including `mode: "script" | "manual"` enforcement) and `progress.json`.
* **Scanner (`feynman/scripts/scan.py` & `js_scan.py`)**:
  * Safe repo walker (excludes `.git`, `node_modules`, `venv`, `.venv`, `dist`, `build`, `__pycache__`, `.claude`, `.cursor`, `.agents`, `.codex`, `.gemini`, `.feynman`; blocks external symlinks; caps files at 1 MiB; tolerates invalid UTF-8; preserves CRLF/LF line numbers; records `sha256`).
  * Stack detection from `package.json`, `requirements.txt`, `pyproject.toml`.
  * Python `ast` extraction: symbols, FastAPI routes (`@app.*`, `@router.*`, `@router.api_route`, cross-file `include_router` prefix composition), SQLAlchemy 1.x/2.0 models & relationships, and session DB operations (`query`, `scalars`, `execute(select(...))`, `add`, `commit`, `delete`).
  * JS/TS comment-, string-, and JSX-prose-aware tokenizer: `fetch`, `axios`, cross-file `axios.create` instances, function & arrow-const API wrappers, JSX `ui_events`, JS/TS function/hook/component symbols, and literal `tsconfig.json` `paths` resolution.
  * `--summary` smoke mode and `--check` staleness check (`sha256` + `scanner_version`).
* **Citation Verifier (`feynman/scripts/verify_claim.py`)**:
  * Verifies `path:line`, `path:start-end`, `path:line "expected text"`, `symbol path::name`, and `route METHOD /path` (with parameter normalization) against files on disk, plus `--claims`, `--text`, and `--map` (`file_changed`).

---

## Tiered Support & Supported Adapters

| Tier | What FEYNMAN Extracts | Languages / Manifests |
| :--- | :--- | :--- |
| **Tier 1 (Universal)** | Language by extension, LOC, `sha256`, manifest & dependency detection (`package.json`, `requirements.txt`, `pyproject.toml`, `pom.xml`, `build.gradle(.kts)`, `go.mod`, `Cargo.toml`, `composer.json`, `Gemfile`, `*.csproj`, `pubspec.yaml`), `inferred` entrypoint heuristics (`main.*`, `Dockerfile`, CI workflows) | Any repository |
| **Tier 2 (Partial)** | Generic Tree-sitter symbols (planned, not implemented) | *(planned, not implemented)* |
| **Tier 3 (Full Adapter)** | Symbols, routes/API calls/UI events, DB models & operations, confidence-tagged evidence | `fastapi_sqlalchemy` (Python), `react_vite` (JS/TS) |

### Supported Adapters (Benchmark-Verified)
* `fastapi_sqlalchemy` — FastAPI routes (`@app.*`, `@router.*`, `api_route`, cross-file `include_router`), SQLAlchemy 1.x/2.0 models, and session DB operations (`precision=1.000, recall=1.000` on `sample_app` and `sample_app_2`).
* `react_vite` — React + Vite JS/TS `fetch`, `axios`, `axios.create`, wrapper functions, JSX `ui_events`, and literal `tsconfig.json` `paths` (`precision=1.000, recall=1.000` on `sample_app` and `sample_app_3`).

For languages without an adapter (e.g., Go, Java, Rust), the scanner completes Tier 1 inventory cleanly and records them in `support.languages.<lang>.not_analyzed` and `unsupported_languages` without inventing routes or models.

## Known Limitations

* **In progress (not yet implemented)**: `SKILL.md` / `references/*.md` / `progress.py` (Stage 4), and evaluation harness (Stage 5).
* **Lifecycle triggers**: React `useEffect` and `useMutation` lifecycle triggers are discovered by `trace_flows.py` re-parsing files on disk and are not stored in `project_map.json`.
* **Python `include_router` & dynamic dispatch**: Dynamic router lists, factory-created routers, and `getattr(...)` dispatch land in `unresolved` rather than being guessed.
* **JS/TS extraction**:
  * Dynamic URL expressions (e.g. `fetch(url)` where `url` is a variable) and non-relative imports not declared in `tsconfig.json` `paths` land in `unresolved`.
  * `axios({ method, url })` single-object config calls without a literal URL/method pattern hit the `axios` coverage safety net (`unresolved`).
  * Wrapper detection requires the URL parameter to be passed directly to `fetch(...)` or `axios(...)` inside a named function or `const`/`let`/`var` arrow function.

---

## Installation Across Agents

Install the `feynman/` skill directory into any supported agent with `install.py` (uses symlinks with copy fallback):

```bash
python3 feynman/scripts/install.py --agent all --scope project
```

| Agent | Project Path | User Path | Install Tested | Behavior Verified | Official Docs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | `.agents/skills/feynman` | `~/.gemini/antigravity/skills/feynman` | Yes (`test_install.py`) | Not yet (Stage 5) | [Antigravity Skills](https://antigravity.google/docs) |
| **Claude Code** | `.claude/skills/feynman` | `~/.claude/skills/feynman` | Yes (`test_install.py`) | Not yet (Stage 5) | [Claude Code Skills](https://code.claude.com/docs/en/skills) |
| **Cursor** | `.cursor/skills/feynman` | `~/.cursor/skills/feynman` | Yes (`test_install.py`) | Not yet (Stage 5) | [Cursor Skills](https://cursor.com/docs/context/skills) |
| **Codex CLI** | `.codex/skills/feynman` | `~/.codex/skills/feynman` | Yes (`test_install.py`) | Not yet (Stage 5) | [Codex Skills](https://developers.openai.com/codex/skills/) |
| **Gemini CLI** | `.gemini/skills/feynman` | `~/.gemini/skills/feynman` | Yes (`test_install.py`) | Not yet (Stage 5) | [Gemini CLI Skills](https://geminicli.com/docs/cli/skills/) |

---

## How to Use

1. **Install into your agent** (user-wide or inside a project):
   ```bash
   python3 feynman/scripts/install.py --agent antigravity --scope user
   # or: --agent claude|cursor|codex|gemini|all --scope project --project /path/to/repo
   ```
2. **Start a tutoring session in chat** on any codebase by asking naturally:
   - `"Help me understand this codebase using FEYNMAN."`
   - `"Walk me through what happens when a user submits a task and how it saves to the database."`
   - `"Quiz me on the backend API and database layer in this repo."`
3. **Optional direct CLI workflow** (all scripts are Python 3.10+ stdlib-only):
   ```bash
   python3 feynman/scripts/scan.py --root path/to/repo --out path/to/repo/.feynman/project_map.json
   python3 feynman/scripts/trace_flows.py --root path/to/repo --map path/to/repo/.feynman/project_map.json --out path/to/repo/.feynman/project_map.json
   python3 feynman/scripts/map_query.py --map path/to/repo/.feynman/project_map.json coverage --plain
   python3 feynman/scripts/verify_claim.py --root path/to/repo --claim "backend/app/services/task_service.py:14"
   python3 feynman/scripts/progress.py --file path/to/repo/.feynman/progress.json show
   ```

---

## Repository Layout

```text
feynman-skill/
├── feynman/                    # Installable Agent Skill package
│   ├── schemas/                # JSON Schema Draft 2020-12 contracts
│   └── scripts/                # Stdlib-only Python 3.10+ tools (scan.py, js_scan.py, verify_claim.py)
├── fixtures/                   # Sample apps + hand-written golden maps
│   ├── sample_app/             # React (Vite) + FastAPI + SQLAlchemy
│   ├── sample_app_2/           # Held-out FastAPI + SQLAlchemy 2.0 backend
│   └── sample_app_3/           # Held-out React + axios + react-query + tsconfig paths
├── tests/                      # Schema, scanner, hardening, and verifier tests
└── .github/workflows/          # Cross-platform CI (Ubuntu & Windows, Python 3.10–3.13)
```

---

## Running Tests & CLI

Core scripts under `feynman/` use **Python 3.10+ standard library only**. Test validation uses `jsonschema` (dev-only):

```bash
python3 -m pip install -r tests/requirements-dev.txt
python3 -m unittest discover -s tests -v
```

```bash
python3 feynman/scripts/scan.py --root path/to/repo --out .feynman/project_map.json
python3 feynman/scripts/scan.py --root path/to/repo --summary
python3 feynman/scripts/scan.py --root path/to/repo --check --out .feynman/project_map.json
python3 feynman/scripts/verify_claim.py --root path/to/repo "backend/app/main.py:18"
```
