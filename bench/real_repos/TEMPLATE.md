# Real-Repo Evaluation Template

Use this template **before** tuning `scan.py` or `trace_flows.py` on a newly cloned open-source FastAPI + React repository.

## 1. Run Unmodified Tools
```bash
python3 feynman/scripts/scan.py --root /path/to/repo --summary
python3 feynman/scripts/scan.py --root /path/to/repo --out .feynman/project_map.json
python3 feynman/scripts/trace_flows.py --root /path/to/repo --map .feynman/project_map.json --list-flows
```

## 2. Repo Metadata
* **Repo URL / Commit**: `<url> @ <sha>`
* **Total Files / Code LOC / Coverage**: `<paste from --summary>`
* **Unresolved Count**: `<count>`

## 3. Hand-Checked Sample of 10 Routes (`correct` / `wrong` / `missing`)
| # | Method & Path (Ground Truth in Code) | Scanner Output | Verdict (`correct`/`wrong`/`missing`) | Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |
| 5 | | | | |
| 6 | | | | |
| 7 | | | | |
| 8 | | | | |
| 9 | | | | |
| 10 | | | | |

## 4. Hand-Checked Sample of 3 Flows (`correct` / `wrong` / `missing`)
| # | Flow ID / User Action | Hops Verdict | Termination Verdict | Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
