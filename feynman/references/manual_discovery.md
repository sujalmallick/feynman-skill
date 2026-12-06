# Manual Discovery Fallback (No Python Interpreter)

Use this procedure **only** when `python3`, `python`, `py -3`, and Windows `%LOCALAPPDATA%\Programs\Python\Python3*\python.exe` are all unavailable on the host machine.

## Mandatory Disclosure & Confidence Rule
1. Tell the user in plain language (no internal confidence labels): *"No Python 3.10+ interpreter was found, so I am reading files directly instead of running the static scanner. Findings may miss cross-file wiring until we inspect those files together."*
2. Internally, never treat manually discovered facts as `verified` (record them as `inferred` or `uncertain`).

## Step-by-Step Manual Procedure
1. **Exclusions**: Skip `.git`, `node_modules`, `venv`, `.venv`, `dist`, `build`, `__pycache__`, `.claude`, `.cursor`, `.agents`, `.codex`, `.gemini`, `.feynman`.
2. **Stack & Manifests**: Read `package.json`, `requirements.txt`, `pyproject.toml`, `go.mod`, `pom.xml`, `Cargo.toml`, etc. Note declared frameworks and versions (`inferred`).
3. **Backend Routes (FastAPI)**:
   * Search for `FastAPI(`, `APIRouter(`, `include_router(`, and `@router.` / `@app.` decorators.
   * Read each matching file to compose `include_router` + `APIRouter` + route prefixes manually, noting `file:line` (`inferred`).
4. **Database Models & Operations (SQLAlchemy)**:
   * Search for `__tablename__` and `DeclarativeBase` / `Base` subclasses.
   * Search route/service files for `.query(`, `.scalars(`, `.execute(`, `.add(`, `.commit(`.
5. **Frontend API Calls & UI Events**:
   * Search `src/` for `fetch(`, `axios`, and `onClick=` / `onSubmit=` / `onChange=`.
   * Follow relative imports manually to inspect API wrapper functions.
6. **Trace One Flow at a Time**:
   * Pick one UI handler -> trace its API call -> match method + path to a backend route -> read the handler and service calls -> note DB operations.
   * Record any dynamic dispatch (`getattr`), path aliases, or unmatched calls as `uncertain`.
7. **Verify Every Citation by Reading**: Before citing any `path:line`, read those exact lines directly from disk to confirm line numbers and text.
