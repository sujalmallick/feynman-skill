import json
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "feynman" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import progress  # noqa: E402

PROGRESS_SCHEMA = REPO_ROOT / "feynman" / "schemas" / "progress.schema.json"


class TestProgress(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = Draft202012Validator(
            json.loads(PROGRESS_SCHEMA.read_text(encoding="utf-8"))
        )

    def test_all_subcommands_and_schema_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / ".feynman" / "progress.json"
            self.assertEqual(progress.main(["--file", str(pfile), "init"]), 0)
            data = json.loads(pfile.read_text(encoding="utf-8"))
            self.validator.validate(data)

            self.assertEqual(
                progress.main(
                    [
                        "--file",
                        str(pfile),
                        "record-assessment",
                        "--topic",
                        "apis",
                        "--score",
                        "3",
                        "--question",
                        "How does POST /api/tasks work?",
                        "--answer",
                        "Form submits to createTask which posts JSON.",
                        "--cite",
                        "frontend/src/api/tasks.ts:17",
                    ]
                ),
                0,
            )
            self.assertEqual(
                progress.main(
                    [
                        "--file",
                        str(pfile),
                        "record-assessment",
                        "--topic",
                        "databases",
                        "--score",
                        "1",
                        "--question",
                        "What does commit do?",
                        "--answer",
                        "Saves immediately on add().",
                    ]
                ),
                0,
            )
            self.assertEqual(
                progress.main(
                    [
                        "--file",
                        str(pfile),
                        "add-misconception",
                        "--topic",
                        "databases",
                        "--id",
                        "add_vs_commit",
                        "--description",
                        "Thought db.add() flushes/commits automatically.",
                        "--cite",
                        "backend/app/services/task_service.py:13",
                    ]
                ),
                0,
            )
            self.assertEqual(
                progress.main(
                    [
                        "--file",
                        str(pfile),
                        "resolve-misconception",
                        "--topic",
                        "databases",
                        "--id",
                        "add_vs_commit",
                    ]
                ),
                0,
            )
            self.assertEqual(
                progress.main(
                    [
                        "--file",
                        str(pfile),
                        "record-practice",
                        "--topic",
                        "databases",
                        "--kind",
                        "trace_request",
                        "--passed",
                        "true",
                        "--hints",
                        "1",
                        "--cite",
                        "backend/app/services/task_service.py:14",
                    ]
                ),
                0,
            )
            self.assertEqual(
                progress.main(
                    [
                        "--file",
                        str(pfile),
                        "end-session",
                        "--mode",
                        "teach",
                        "--topic",
                        "databases",
                        "--flow",
                        "ui_event:frontend/src/App.tsx:29:onSubmit",
                        "--notes",
                        "Resolved add vs commit.",
                    ]
                ),
                0,
            )
            self.assertEqual(progress.main(["--file", str(pfile), "show"]), 0)

            final_data = json.loads(pfile.read_text(encoding="utf-8"))
            self.validator.validate(final_data)
            self.assertEqual(final_data["topics"]["apis"]["level"], 3)
            self.assertIsNotNone(final_data["topics"]["apis"]["next_review"])
            self.assertEqual(
                final_data["topics"]["databases"]["misconceptions"][0]["status"],
                "resolved",
            )

    def test_next_ordering_weakest_first(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "progress.json"
            progress.main(["--file", str(pfile), "init"])
            data = json.loads(pfile.read_text(encoding="utf-8"))
            data["topics"]["apis"]["level"] = 2
            data["topics"]["apis"]["next_review"] = "2020-01-01T00:00:00Z"
            data["topics"]["databases"]["level"] = 1
            data["topics"]["databases"]["next_review"] = "2020-01-02T00:00:00Z"
            data["topics"]["frontend"]["level"] = 4
            data["topics"]["frontend"]["next_review"] = "2099-01-01T00:00:00Z"
            progress.atomic_write_json(pfile, data)

            import io
            from contextlib import redirect_stdout

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = progress.main(["--file", str(pfile), "next"])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertNotIn("frontend", out)
            # level 0 topics come before databases (level 1) which comes before apis (level 2)
            self.assertLess(out.index("databases"), out.index("apis"))

    def test_corrupt_progress_renamed_and_fails_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "progress.json"
            pfile.write_text("{corrupt json", encoding="utf-8")
            rc = progress.main(["--file", str(pfile), "show"])
            self.assertEqual(rc, 1)
            self.assertFalse(pfile.exists())
            corrupt_files = list(Path(td).glob("progress.json.corrupt-*"))
            self.assertEqual(len(corrupt_files), 1)

    def test_schema_failure_on_bad_score_or_invalid_citation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "progress.json"
            progress.main(["--file", str(pfile), "init"])
            rc = progress.main(
                [
                    "--file",
                    str(pfile),
                    "record-assessment",
                    "--topic",
                    "apis",
                    "--score",
                    "9",
                    "--question",
                    "q",
                    "--answer",
                    "a",
                ]
            )
            self.assertEqual(rc, 2)

            with self.assertRaises(ValueError):
                progress.validate_progress({"bad": True})

    def test_record_assessment_hints_used_and_negative_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "progress.json"
            progress.main(["--file", str(pfile), "init"])

            # Default --hints-used is 0 even when score is 0 or 1
            rc0 = progress.main(
                [
                    "--file",
                    str(pfile),
                    "record-assessment",
                    "--topic",
                    "apis",
                    "--score",
                    "1",
                    "--question",
                    "q",
                    "--answer",
                    "a",
                ]
            )
            self.assertEqual(rc0, 0)
            data0 = json.loads(pfile.read_text(encoding="utf-8"))
            self.assertEqual(data0["topics"]["apis"]["hints_needed"], 0)

            # Explicit --hints-used 2 records 2 regardless of score
            rc1 = progress.main(
                [
                    "--file",
                    str(pfile),
                    "record-assessment",
                    "--topic",
                    "apis",
                    "--score",
                    "3",
                    "--hints-used",
                    "2",
                    "--question",
                    "q2",
                    "--answer",
                    "a2",
                ]
            )
            self.assertEqual(rc1, 0)
            data1 = json.loads(pfile.read_text(encoding="utf-8"))
            self.assertEqual(data1["topics"]["apis"]["hints_needed"], 2)

            # Negative --hints-used rejected
            rc_bad = progress.main(
                [
                    "--file",
                    str(pfile),
                    "record-assessment",
                    "--topic",
                    "apis",
                    "--score",
                    "2",
                    "--hints-used",
                    "-1",
                    "--question",
                    "q3",
                    "--answer",
                    "a3",
                ]
            )
            self.assertEqual(rc_bad, 2)

    def test_schema_migration_from_1_0_0_to_1_1_0(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "progress.json"
            old_data = {
                "schema_version": "1.0.0",
                "updated_at": "2026-12-01T00:00:00Z",
                "project_map_generated_at": None,
                "git_commit": None,
                "topics": {
                    "databases": {
                        "level": 2,
                        "last_assessed": "2026-12-01T00:00:00Z",
                        "evidence": [],
                        "misconceptions": [],
                    }
                },
                "sessions": [],
                "practice_history": [],
            }
            pfile.write_text(json.dumps(old_data), encoding="utf-8")
            self.assertEqual(progress.main(["--file", str(pfile), "show"]), 0)
            migrated = json.loads(pfile.read_text(encoding="utf-8"))
            self.assertEqual(migrated["schema_version"], "1.1.0")
            self.assertEqual(migrated["topics"]["databases"]["hints_needed"], 0)
            self.assertIsNone(migrated["topics"]["databases"]["next_review"])
            self.validator.validate(migrated)

    def test_next_ordering_prioritizes_higher_hints_needed_at_same_level(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "progress.json"
            progress.main(["--file", str(pfile), "init"])
            data = json.loads(pfile.read_text(encoding="utf-8"))
            for t in data["topics"]:
                data["topics"][t]["level"] = 4
                data["topics"][t]["next_review"] = "2099-01-01T00:00:00Z"
            data["topics"]["apis"]["level"] = 2
            data["topics"]["apis"]["hints_needed"] = 0
            data["topics"]["apis"]["next_review"] = "2020-01-01T00:00:00Z"
            data["topics"]["databases"]["level"] = 2
            data["topics"]["databases"]["hints_needed"] = 3
            data["topics"]["databases"]["next_review"] = "2020-01-05T00:00:00Z"
            progress.atomic_write_json(pfile, data)

            import io
            from contextlib import redirect_stdout

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = progress.main(["--file", str(pfile), "next"])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            # Same level=2, but databases had more hints_needed (3 > 0), so it comes first
            self.assertLess(out.index("databases"), out.index("apis"))


if __name__ == "__main__":
    unittest.main()
