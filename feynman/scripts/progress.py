#!/usr/bin/env python3
"""FEYNMAN learner progress manager (stdlib only, Python 3.10+).

Manages .feynman/progress.json with atomic writes, a stdlib schema validator,
and loud corruption recovery (renaming corrupt files rather than resetting).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.1.0"
DEFAULT_TOPICS = (
    "programming_basics",
    "frontend",
    "apis",
    "backend",
    "databases",
    "auth",
    "system_design",
)
REVIEW_DAYS_BY_LEVEL = {0: 1, 1: 1, 2: 3, 3: 7, 4: 14}
PRACTICE_KINDS = frozenset(
    {
        "predict_output",
        "trace_request",
        "find_bug",
        "impact_analysis",
        "explain_decision",
    }
)
SESSION_MODES = frozenset({"discover", "baseline", "teach", "practice", "defend"})


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime | None = None) -> str:
    return (dt or utc_now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_citations(raw_list: list[str] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in raw_list or []:
        m = re.match(r"^(.+?):(\d+)$", item.strip())
        if not m:
            raise ValueError(f"Invalid citation '{item}' (expected path:line)")
        norm_file = m.group(1).replace("\\", "/")
        line = int(m.group(2))
        if line < 1:
            raise ValueError(f"Invalid citation line < 1 in '{item}'")
        out.append({"file": norm_file, "line": line})
    return out


def validate_progress(data: Any) -> None:
    """Stdlib-only validator matching schemas/progress.schema.json."""
    if not isinstance(data, dict):
        raise ValueError("progress must be a JSON object")
    required_top = {"schema_version", "updated_at", "topics", "sessions", "practice_history"}
    allowed_top = required_top | {"project_map_generated_at", "git_commit"}
    missing = required_top - set(data.keys())
    if missing:
        raise ValueError(f"Missing top-level keys: {sorted(missing)}")
    extra = set(data.keys()) - allowed_top
    if extra:
        raise ValueError(f"Unexpected top-level keys: {sorted(extra)}")

    sv = data["schema_version"]
    if not isinstance(sv, str) or not re.match(r"^\d+\.\d+\.\d+$", sv):
        raise ValueError(f"Invalid schema_version: {sv!r}")

    if not isinstance(data["topics"], dict):
        raise ValueError("topics must be an object")
    for tname, tval in data["topics"].items():
        if not isinstance(tval, dict):
            raise ValueError(f"Topic '{tname}' must be an object")
        req_t = {
            "level",
            "last_assessed",
            "next_review",
            "evidence",
            "misconceptions",
            "hints_needed",
        }
        if set(tval.keys()) != req_t:
            raise ValueError(f"Topic '{tname}' keys mismatch: {sorted(tval.keys())}")
        lvl = tval["level"]
        if not isinstance(lvl, int) or isinstance(lvl, bool) or not (0 <= lvl <= 4):
            raise ValueError(f"Topic '{tname}' level must be int 0..4, got {lvl!r}")
        hn = tval["hints_needed"]
        if not isinstance(hn, int) or isinstance(hn, bool) or hn < 0:
            raise ValueError(f"Topic '{tname}' hints_needed must be >= 0")
        if not isinstance(tval["evidence"], list) or not isinstance(tval["misconceptions"], list):
            raise ValueError(f"Topic '{tname}' evidence/misconceptions must be lists")

    if not isinstance(data["sessions"], list):
        raise ValueError("sessions must be a list")
    if not isinstance(data["practice_history"], list):
        raise ValueError("practice_history must be a list")


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    validate_progress(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=".progress_", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _migrate_progress(data: Any) -> bool:
    """Migrate older schema_version progress files (e.g. 1.0.0 -> 1.1.0)."""
    if not isinstance(data, dict):
        return False
    ver = data.get("schema_version")
    if ver == SCHEMA_VERSION:
        return False
    if ver != "1.0.0":
        return False
    data["schema_version"] = SCHEMA_VERSION
    topics = data.get("topics")
    if isinstance(topics, dict):
        for tval in topics.values():
            if isinstance(tval, dict):
                tval.setdefault("next_review", None)
                tval.setdefault("hints_needed", 0)
    return True


def load_progress(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Progress file not found: {path}. Run 'init' first.")
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        migrated = _migrate_progress(data)
        validate_progress(data)
        if migrated:
            atomic_write_json(path, data)
        return data
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        ts = utc_now().strftime("%Y%m%dT%H%M%SZ")
        corrupt_path = path.with_name(f"{path.name}.corrupt-{ts}")
        try:
            os.replace(path, corrupt_path)
        except OSError:
            pass
        raise RuntimeError(
            f"Corrupt progress file moved to '{corrupt_path}': {exc}"
        ) from exc


def _empty_topic() -> dict[str, Any]:
    return {
        "level": 0,
        "last_assessed": None,
        "next_review": None,
        "evidence": [],
        "misconceptions": [],
        "hints_needed": 0,
    }


def cmd_init(progress_path: Path, map_path: Path | None) -> int:
    if progress_path.exists():
        # Validate existing instead of overwriting
        load_progress(progress_path)
        print(f"Already initialized: {progress_path}")
        return 0
    pm_gen = None
    git_commit = None
    if map_path and map_path.is_file():
        try:
            pm = json.loads(map_path.read_text(encoding="utf-8"))
            pm_gen = pm.get("generated_at")
            git_commit = pm.get("git_commit")
        except (OSError, json.JSONDecodeError):
            pass
    data = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": iso_utc(),
        "project_map_generated_at": pm_gen,
        "git_commit": git_commit,
        "topics": {t: _empty_topic() for t in DEFAULT_TOPICS},
        "sessions": [],
        "practice_history": [],
    }
    atomic_write_json(progress_path, data)
    print(f"Initialized progress at {progress_path}")
    return 0


def cmd_show(progress_path: Path, as_json: bool) -> int:
    data = load_progress(progress_path)
    if as_json:
        print(json.dumps(data, indent=2))
        return 0
    print(f"Progress (updated {data['updated_at']}):")
    for t, info in data["topics"].items():
        active_m = sum(1 for m in info["misconceptions"] if m["status"] == "active")
        print(
            f"  {t:20s} level={info['level']}/4  hints={info['hints_needed']}  "
            f"active_misconceptions={active_m}  next_review={info['next_review'] or 'due'}"
        )
    return 0


def cmd_record_assessment(
    progress_path: Path,
    topic: str,
    score: int,
    question: str,
    answer: str,
    citations: list[str] | None,
    hints_used: int = 0,
) -> int:
    if not (0 <= score <= 4):
        print("Error: --score must be between 0 and 4.", file=sys.stderr)
        return 2
    if hints_used < 0:
        print("Error: --hints-used must be >= 0.", file=sys.stderr)
        return 2
    data = load_progress(progress_path)
    now = utc_now()
    t = data["topics"].setdefault(topic, _empty_topic())
    t["level"] = score
    t["last_assessed"] = iso_utc(now)
    t["next_review"] = iso_utc(now + timedelta(days=REVIEW_DAYS_BY_LEVEL[score]))
    t["hints_needed"] = hints_used
    t["evidence"].append(
        {
            "timestamp": iso_utc(now),
            "question_summary": question[:240],
            "user_answer_summary": answer[:240],
            "assessed_level": score,
            "citations": _parse_citations(citations),
        }
    )
    data["updated_at"] = iso_utc(now)
    atomic_write_json(progress_path, data)
    print(f"Recorded {topic}: level={score}/4, next_review={t['next_review']}")
    return 0


def cmd_add_misconception(
    progress_path: Path,
    topic: str,
    misc_id: str,
    description: str,
    citations: list[str] | None,
) -> int:
    data = load_progress(progress_path)
    now = iso_utc()
    t = data["topics"].setdefault(topic, _empty_topic())
    t["misconceptions"].append(
        {
            "id": misc_id,
            "description": description[:300],
            "status": "active",
            "first_seen": now,
            "resolved_at": None,
            "related_citations": _parse_citations(citations),
        }
    )
    data["updated_at"] = now
    atomic_write_json(progress_path, data)
    print(f"Added misconception '{misc_id}' to {topic}")
    return 0


def cmd_resolve_misconception(
    progress_path: Path, topic: str, misc_id: str
) -> int:
    data = load_progress(progress_path)
    t = data["topics"].get(topic)
    if not t:
        print(f"Error: unknown topic '{topic}'.", file=sys.stderr)
        return 1
    now = iso_utc()
    found = False
    for m in t["misconceptions"]:
        if m["id"] == misc_id:
            m["status"] = "resolved"
            m["resolved_at"] = now
            found = True
    if not found:
        print(f"Error: misconception '{misc_id}' not found in '{topic}'.", file=sys.stderr)
        return 1
    data["updated_at"] = now
    atomic_write_json(progress_path, data)
    print(f"Resolved misconception '{misc_id}' in {topic}")
    return 0


def cmd_record_practice(
    progress_path: Path,
    topic: str,
    kind: str,
    passed: bool,
    hints_used: int,
    citations: list[str] | None,
) -> int:
    if kind not in PRACTICE_KINDS:
        print(f"Error: invalid practice kind '{kind}'.", file=sys.stderr)
        return 2
    data = load_progress(progress_path)
    now = iso_utc()
    data["topics"].setdefault(topic, _empty_topic())
    data["practice_history"].append(
        {
            "timestamp": now,
            "kind": kind,
            "topic": topic,
            "passed": passed,
            "hints_used": max(0, hints_used),
            "citations": _parse_citations(citations),
        }
    )
    data["updated_at"] = now
    atomic_write_json(progress_path, data)
    print(f"Recorded practice ({kind}, passed={passed}) for {topic}")
    return 0


def cmd_next(progress_path: Path) -> int:
    data = load_progress(progress_path)
    now_iso = iso_utc()
    due: list[tuple[int, int, str, str]] = []
    for name, info in data["topics"].items():
        nr = info.get("next_review")
        if nr is None or nr <= now_iso:
            due.append((info["level"], -int(info.get("hints_needed", 0)), nr or "", name))
    due.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    if not due:
        print("No topics currently due for review.")
        return 0
    print("Topics due for review (weakest first, then most hints needed):")
    for lvl, neg_hints, nr, name in due:
        print(f"  - {name} (level={lvl}/4, hints={-neg_hints}, next_review={nr or 'never'})")
    return 0


def cmd_end_session(
    progress_path: Path,
    mode: str,
    topics: list[str],
    flows: list[str],
    notes: str | None,
) -> int:
    if mode not in SESSION_MODES:
        print(f"Error: invalid mode '{mode}'.", file=sys.stderr)
        return 2
    data = load_progress(progress_path)
    now = iso_utc()
    sid = f"sess-{len(data['sessions']) + 1}"
    data["sessions"].append(
        {
            "id": sid,
            "started_at": now,
            "ended_at": now,
            "mode": mode,
            "topics_covered": topics,
            "flows_covered": flows,
            "notes": notes[:400] if notes else None,
        }
    )
    data["updated_at"] = now
    atomic_write_json(progress_path, data)
    print(f"Recorded session {sid} (mode={mode})")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="progress.py",
        description="Manage learner progress in .feynman/progress.json.",
    )
    parser.add_argument(
        "--file",
        default=".feynman/progress.json",
        help="Path to progress.json (default: .feynman/progress.json).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize progress.json.")
    p_init.add_argument("--map", dest="map_path", default=".feynman/project_map.json")

    p_show = sub.add_parser("show", help="Show current topic levels.")
    p_show.add_argument("--json", action="store_true", dest="as_json")

    p_rec = sub.add_parser("record-assessment", help="Record topic assessment (0-4).")
    p_rec.add_argument("--topic", required=True)
    p_rec.add_argument("--score", type=int, required=True)
    p_rec.add_argument("--question", required=True)
    p_rec.add_argument("--answer", required=True)
    p_rec.add_argument("--hints-used", type=int, default=0, dest="hints_used")
    p_rec.add_argument("--cite", action="append", default=[])

    p_am = sub.add_parser("add-misconception", help="Record an active misconception.")
    p_am.add_argument("--topic", required=True)
    p_am.add_argument("--id", dest="misc_id", required=True)
    p_am.add_argument("--description", required=True)
    p_am.add_argument("--cite", action="append", default=[])

    p_rm = sub.add_parser("resolve-misconception", help="Mark a misconception resolved.")
    p_rm.add_argument("--topic", required=True)
    p_rm.add_argument("--id", dest="misc_id", required=True)

    p_pr = sub.add_parser("record-practice", help="Record a practice exercise result.")
    p_pr.add_argument("--topic", required=True)
    p_pr.add_argument("--kind", required=True)
    p_pr.add_argument("--passed", choices=["true", "false"], required=True)
    p_pr.add_argument("--hints", type=int, default=0)
    p_pr.add_argument("--cite", action="append", default=[])

    sub.add_parser("next", help="List topics due for review, weakest first.")

    p_end = sub.add_parser("end-session", help="Record a completed learning session.")
    p_end.add_argument("--mode", required=True)
    p_end.add_argument("--topic", action="append", default=[])
    p_end.add_argument("--flow", action="append", default=[])
    p_end.add_argument("--notes", default=None)

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ppath = Path(args.file)
    try:
        if args.command == "init":
            return cmd_init(ppath, Path(args.map_path) if args.map_path else None)
        if args.command == "show":
            return cmd_show(ppath, args.as_json)
        if args.command == "record-assessment":
            return cmd_record_assessment(
                ppath,
                args.topic,
                args.score,
                args.question,
                args.answer,
                args.cite,
                hints_used=args.hints_used,
            )
        if args.command == "add-misconception":
            return cmd_add_misconception(
                ppath, args.topic, args.misc_id, args.description, args.cite
            )
        if args.command == "resolve-misconception":
            return cmd_resolve_misconception(ppath, args.topic, args.misc_id)
        if args.command == "record-practice":
            return cmd_record_practice(
                ppath,
                args.topic,
                args.kind,
                args.passed == "true",
                args.hints,
                args.cite,
            )
        if args.command == "next":
            return cmd_next(ppath)
        if args.command == "end-session":
            return cmd_end_session(ppath, args.mode, args.topic, args.flow, args.notes)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
