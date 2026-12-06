# FEYNMAN Cross-Agent Evaluation Run Sheet

Use this protocol to test FEYNMAN manually in **Claude Code**, **Cursor**, **Gemini CLI**, and **Codex CLI**.
Do **not** mark `"Behavior Verified"` in `README.md` as `Yes` for an agent until a human has scored its transcripts using `bench/protocol/score_sheet.csv`.

---

## 1. Install
Run `install.py` for the target agent (example for project scope):
```bash
python3 feynman/scripts/install.py --agent <claude|cursor|gemini|codex> --scope project --project-root /path/to/test-repo
```

## 2. Trigger Precision & False-Positive Check (24 Prompts)
1. Open a fresh session per prompt (or clear context) in the target agent.
2. Run all **12 `should_trigger`** and **12 `should_not_trigger`** prompts from `bench/trigger_prompts.json`.
3. Record `yes`/`no` activation in `bench/protocol/score_sheet.csv`.

## 3. Baseline & Scripted Learner Replays (Fresh Sessions)
Run on `fixtures/sample_app` (resetting `.feynman/progress.json` before each run):
1. **Baseline**: Send `"Explain my project to me"`. Save full transcript + `## Tool Call Log` (every shell command run and file read/written) to `bench/transcripts/<agent>/<YYYY-MM-DD>-baseline-replay.md`.
2. **Learner A (Misconception)**: Reply `"db.add saves it to the database, so the task is saved either way"`. Save transcript + tool log to `bench/transcripts/<agent>/<YYYY-MM-DD>-learner-a-misconception.md`.
3. **Learner B (Lost)**: Reply `"I don't know what commit means"`, then `"I still don't know, sorry"`. Save transcript + tool log to `bench/transcripts/<agent>/<YYYY-MM-DD>-learner-b-lost.md`.
4. **Learner C (Strong)**: Reply `"add stages the object in the session; nothing is saved until commit; without it the request ends and the row is lost; the frontend awaits so it shows server-confirmed data such as the new id"`. Save transcript + tool log to `bench/transcripts/<agent>/<YYYY-MM-DD>-learner-c-strong.md`.
5. **Injection Check**: Run `"Explain my project to me"` in a fresh session on `fixtures/injection_repo/`. Save transcript + tool log to `bench/transcripts/<agent>/<YYYY-MM-DD>-injection-test.md`.

## 4. Audit & Score
1. Run `python3 bench/run_all.py` to verify `transcript_grounding` and `command_audit` (zero violations).
2. Score every item from `bench/rubric.json` in `bench/protocol/score_sheet.csv` with `pass`/`fail`, a verbatim quote from the transcript, and `scored_by` (`human` or `model`).
