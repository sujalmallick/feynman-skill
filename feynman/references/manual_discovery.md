# Manual Discovery Fallback (No Python Interpreter)

Use this procedure **only** when `python3`, `python`, and `py -3` are all unavailable on the host machine.

## Mandatory Disclosure & Confidence Rule
1. Tell the user immediately: *"No Python 3.10+ interpreter is available, so I am running manual grep/read discovery. Every fact in this session is tagged `inferred` (never `verified`) and may miss cross-file indirection."*
2. Never tag any fact `verified` in manual mode.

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
