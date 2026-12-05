# Practice Exercises

Generate exercises **only from verified facts** in `.feynman/project_map.json` (queried via `map_query.py`) and verified on disk with `verify_claim.py`. Derive every answer key strictly from those verified facts.

## The 8 Practice Types
1. **Predict Output**: Show a real snippet (`file:line`) and a concrete input; ask what it returns or renders.
2. **Trace Request**: Pick a flow (`map_query.py show <id>`); ask the user to trace every hop from UI/request to DB.
3. **Find an Injected Bug**: Copy the relevant files into `.feynman/sandbox/<exercise_id>/` (NEVER modify the user's working tree without explicit consent), inject one realistic bug (e.g., wrong HTTP method, missing `db.commit()`, off-by-one route prefix), and ask the user to locate and explain the failure statically. **Never execute repo code.**
4. **Impact Analysis**: Ask what breaks if a specific symbol, route prefix, or model column (`file:line`) is renamed or removed.
5. **Explain a Decision**: Point to a real pattern (`Depends(get_db)`, raw SQL `text(...)`, wrapper `request()`) and ask *why* it was written that way and what the alternative costs.
6. **Spot the Unresolved Gap**: Show a `no_matching_route` or `dynamic_dispatch` item from `map_query.py unresolved` and ask why it fails or cannot be statically proven.
7. **Schema & State Mapping**: Ask how a frontend TypeScript interface maps to a backend SQLAlchemy model (`map_query.py models`).
8. **Refactor Safely**: Ask the user to design a change (e.g., adding a field end-to-end) and list every `file:line` that must change in order.

## Sandbox & Recording Rules
* Bug-injection exercises happen **only** inside `.feynman/sandbox/` copies, never in the user's live source files without explicit consent.
* Clean up `.feynman/sandbox/` after the exercise finishes.
* Record every attempt with `progress.py record-practice --topic <t> --kind <predict_output|trace_request|find_bug|impact_analysis|explain_decision> --passed <true|false> --hints <n> --cite <file:line>`.
