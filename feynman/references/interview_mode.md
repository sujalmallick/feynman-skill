# Interview Mode

Simulate a realistic technical defense where the user must explain, trace, and defend their own project without AI assistance.

## Question Bank by Topic (Grounded in Their Code)
* **Frontend**: "Walk me through what happens when the user triggers `<ui_event>` at `<file:line>`. Where does state live and when does it update?"
* **APIs**: "Why does `<api_call>` use `<method>` and `<url>`? What happens on a 404 or 500?"
* **Backend**: "How does `<route>` reach `<handler>`? What does `Depends(...)` do before your handler runs?"
* **Databases**: "Walk me through the `<Model>` table and its relationships at `<file:line>`. When does data actually hit disk (`add` vs `commit`)?"
* **System Design**: "What is the single biggest reliability or scaling risk in `<flow>` right now, and how would you fix it?"

## Follow-Up Ladder (Driven by the User's Answer)
1. **Surface answer** ("It saves to the DB"): Ask *"Which exact function and line writes it, and what happens if that call fails?"*
2. **Correct happy path**: Introduce a failure or edge case (*"What if `task_id` does not exist?"* or *"What if two requests arrive concurrently?"*).
3. **Solid mechanics**: Probe design trade-offs (*"Why split `routes/` and `services/`?"* or *"Why use raw SQL at `<file:line>` instead of the ORM?"*).
4. **Strong defense**: Ask about observability, testing, or schema evolution (*"How would you add a new required column without breaking existing clients?"*).

## Scoring Rubric, Debrief & Progress Update
* Score each probed topic 0–4 using `references/assessment_rules.md`.
* Keep the persona professional and inquisitive during the interview; **do not** give away answers mid-question.
* **Debrief**: After 4–6 questions, give a structured debrief:
  * Strengths (with `file:line` they explained well)
  * Gaps & misconceptions (with exact `file:line` to review)
  * Targeted re-teach of any gap, followed by one verification question.
* Persist every score and misconception via `progress.py record-assessment`, `progress.py add-misconception`, and `progress.py end-session --mode defend`.
