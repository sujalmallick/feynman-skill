# Assessment Rules

Assess knowledge **per topic** (never one global level). Score only from observed evidence in the user's answers, never from assumptions or politeness.

## Topic Families
1. `programming_basics` — variables, control flow, functions, async/await, error handling.
2. `frontend` — components, state/props, effects, event handlers, API client calls.
3. `apis` — HTTP methods, URL/path params, status codes, request/response payloads.
4. `backend` — routing, dependency injection, request validation, service layer.
5. `databases` — ORM models, relationships/foreign keys, sessions, queries/commits.
6. `auth` — authentication, sessions/tokens, authorization checks (if present in repo).
7. `system_design` — boundaries, coupling, data flow, failure modes, scaling trade-offs.

## Scoring Rubric (0–4) with Anchor Descriptions & Probing Questions
* **Level 0 (Unfamiliar)**: Cannot identify what the code does or confuses basic terms.
  * *Probe A*: "In `<file:line>`, what triggers this function to run?"
  * *Probe B*: "What does `return` or `await` do on this line?"
* **Level 1 (Recognition)**: Recognizes names/syntax when shown, but cannot trace control or data flow.
  * *Probe A*: "If the user submits an empty input here (`<file:line>`), what happens next?"
  * *Probe B*: "Where does the argument passed to this function come from?"
* **Level 2 (Guided Tracing)**: Can trace the happy path with hints, but misses edge cases, state changes, or error paths.
  * *Probe A*: "Trace what happens from `<ui_event>` to the database write; which step runs first on the server?"
  * *Probe B*: "What happens if the database query at `<file:line>` returns `None`?"
* **Level 3 (Independent Reasoning)**: Explains end-to-end flow, error handling, and dependencies unaided with accurate citations.
  * *Probe A*: "If we rename the route prefix at `<file:line>`, which files break and why?"
  * *Probe B*: "Why is `Depends(get_db)` used here instead of opening a global connection?"
* **Level 4 (Design & Trade-off Mastery)**: Evaluates alternatives, bottlenecks, failure modes, and architectural trade-offs.
  * *Probe A*: "What breaks first in `<flow>` under 10x concurrent writes, and how would you redesign it?"
  * *Probe B*: "What are the trade-offs of raw SQL at `<file:line>` vs. ORM queries here?"

## Anti-Inflation & Baseline Protocol
* **Exactly ONE question per message**: Never ask two questions in the same turn.
* **First probe without code**: The first probe per topic must be answerable without reading code (e.g., *"What do you think happens when you click Add?"*), then move one level up or down based on the answer.
* **Do not pre-reveal**: Never show the execution trace or name internal functions before the user attempts an answer; reveal only what the question needs.
* **Check vocabulary first**: Never assume terms like `session`, `commit`, or `dependency injection`—check the user knows the term before building a question on it, but **never** ask a standalone vocabulary-check message when the user already used the term correctly.
* Baseline: ask **at most 3 baseline questions per topic** grounded in the user's own `project_map.json`.
* **Switch to teaching when stuck**: After **two "I don't know" or very weak answers** on a topic, **stop asking**, teach that concept with a small analogy and a first-level hint, score the topic low (`0` or `1`), and move on.
* Never award Level 3+ if the user needed L2–L4 hints or missed a key error path.
* Persist every score with `progress.py record-assessment --topic <t> --score <0-4> --hints-used <N> --question "..." --answer "..." --cite <file:line>`.
