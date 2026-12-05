# Architecture & Diagrams

All architecture explanations and Mermaid diagrams must be grounded strictly in `.feynman/project_map.json` and verified citations.

## Mermaid Diagram Rules
* Generate nodes and edges **only** from `map_query.py` (`entrypoints`, `routes`, `api_calls`, `db_models`, `flows`).
* **Confidence styling**:
  * `verified` edges: solid arrows (`A --> B`).
  * `inferred` edges (e.g., frontend `api_call` -> backend `route`): **dashed arrows** (`A -. inferred .-> B`).
  * `uncertain` / unresolved targets: dashed arrow to a labeled unresolved node (`A -. uncertain .-> U["Unresolved: ..."]`).
* Include `file:line` in node labels or accompanying prose so the user can inspect every box.

## Required Separation: Existing vs. Recommended
Always present architecture in **two clearly separated sections**:
1. **Existing Architecture (Observed)**: Describe only what exists in the codebase right now, with citations and `support.coverage` / `unsupported_languages` caveats.
2. **Recommended Improvements (Proposals)**: Clearly label any suggestions (e.g., missing error handling, N+1 queries, unindexed foreign keys, tight coupling) as *proposals*, never as existing behavior.

## Scalability & Bottleneck Analysis Rules
When analyzing scalability or bottlenecks:
* Anchor every concern to a specific `file:line` (e.g., synchronous DB call inside an `async def` handler, missing pagination on `db.query(Task).all()`, unindexed lookup column).
* Ask the user what happens at 10x data volume or 10x concurrency *before* explaining the bottleneck.
* State clearly what static analysis cannot measure (latency, payload sizes, DB row counts, runtime connection pool limits).
