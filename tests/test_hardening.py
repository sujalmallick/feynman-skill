import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parent.parent
SCANNER = REPO_ROOT / "feynman" / "scripts" / "scan.py"
SCHEMA_PATH = REPO_ROOT / "feynman" / "schemas" / "project_map.schema.json"
FIXTURE_1 = REPO_ROOT / "fixtures" / "sample_app"
FIXTURE_2 = REPO_ROOT / "fixtures" / "sample_app_2"


def run_scan(root: Path, out: Path) -> dict:
    proc = subprocess.run(
        [sys.executable, str(SCANNER), "--root", str(root), "--out", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"scan.py failed: {proc.stderr}")
    return json.loads(out.read_text(encoding="utf-8"))


class TestHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = Draft202012Validator(
            json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        )

    def test_held_out_sample_app_2_matches_golden(self) -> None:
        gold = json.loads(
            (FIXTURE_2 / "expected_project_map.json").read_text(encoding="utf-8")
        )
        with tempfile.TemporaryDirectory() as td:
            pred = run_scan(FIXTURE_2, Path(td) / "out.json")
        self.validator.validate(pred)

        self.assertEqual(
            {(r["method"], r["path"], r["handler"], r["confidence"]) for r in pred["routes"]},
            {(r["method"], r["path"], r["handler"], r["confidence"]) for r in gold["routes"]},
        )
        self.assertEqual(
            {(m["name"], m["table"]) for m in pred["db_models"]},
            {(m["name"], m["table"]) for m in gold["db_models"]},
        )
        self.assertEqual(
            {(o["operation"], o["model"], o["line"]) for o in pred["db_operations"]},
            {(o["operation"], o["model"], o["line"]) for o in gold["db_operations"]},
        )
        self.assertEqual(
            {(s["kind"], s["name"], s["line_start"]) for s in pred["symbols"]},
            {(s["kind"], s["name"], s["line_start"]) for s in gold["symbols"]},
        )

    def test_syntax_error_file_recorded_in_unresolved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "broken.py").write_text("def bad(:\n    pass\n", encoding="utf-8")
            (root / "ok.py").write_text("def good():\n    return 1\n", encoding="utf-8")
            data = run_scan(root, root / "out.json")
            self.validator.validate(data)
            self.assertTrue(
                any("SyntaxError" in u["what"] and u["file"] == "broken.py" for u in data["unresolved"])
            )
            self.assertTrue(any(s["name"] == "good" for s in data["symbols"]))

    def test_empty_repo_and_no_python_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            empty_root = Path(td) / "empty"
            empty_root.mkdir()
            data = run_scan(empty_root, Path(td) / "empty.json")
            self.validator.validate(data)
            self.assertEqual(data["files"], [])
            self.assertEqual(data["routes"], [])

            js_only = Path(td) / "js_only"
            js_only.mkdir()
            (js_only / "readme.md").write_text("# Hello\n", encoding="utf-8")
            data2 = run_scan(js_only, Path(td) / "js_only.json")
            self.validator.validate(data2)
            self.assertEqual(len(data2["files"]), 1)
            self.assertEqual(data2["routes"], [])

    def test_determinism_identical_except_generated_at(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / "out1.json"
            out2 = Path(td) / "out2.json"
            d1 = run_scan(FIXTURE_1, out1)
            time.sleep(1.05)
            d2 = run_scan(FIXTURE_1, out2)
            d1["generated_at"] = "FIXED"
            d2["generated_at"] = "FIXED"
            self.assertEqual(d1, d2)

    def test_mutation_of_fixture_changes_map_accurately(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "app"
            shutil.copytree(FIXTURE_1, copy_root)
            before = run_scan(copy_root, Path(td) / "before.json")

            # 1. Add a route & rename a handler
            tasks_py = copy_root / "backend" / "app" / "routes" / "tasks.py"
            txt = tasks_py.read_text(encoding="utf-8")
            txt = txt.replace("def get_task_stats(", "def get_task_summary(")
            txt += '\n\n@router.get("/ping")\ndef ping_tasks():\n    return {"pong": True}\n'
            tasks_py.write_text(txt, encoding="utf-8")

            # 2. Change prefix in main.py
            main_py = copy_root / "backend" / "app" / "main.py"
            main_py.write_text(
                main_py.read_text(encoding="utf-8").replace('prefix="/api"', 'prefix="/v2"'),
                encoding="utf-8",
            )

            # 3. Delete User model from models.py
            models_py = copy_root / "backend" / "app" / "models.py"
            models_py.write_text(
                "from sqlalchemy import Boolean, Integer, String\n"
                "from sqlalchemy.orm import Mapped, mapped_column\n"
                "from .database import Base\n\n"
                "class Task(Base):\n"
                '    __tablename__ = "tasks"\n'
                "    id: Mapped[int] = mapped_column(Integer, primary_key=True)\n"
                "    title: Mapped[str] = mapped_column(String, nullable=False)\n",
                encoding="utf-8",
            )

            after = run_scan(copy_root, Path(td) / "after.json")
            self.validator.validate(after)

            after_paths = {(r["method"], r["path"], r["handler"]) for r in after["routes"]}
            self.assertIn(("GET", "/v2/tasks/ping", "ping_tasks"), after_paths)
            self.assertIn(("GET", "/v2/tasks/stats", "get_task_summary"), after_paths)
            self.assertNotIn(("GET", "/api/tasks/stats", "get_task_stats"), after_paths)

            before_models = {m["name"] for m in before["db_models"]}
            after_models = {m["name"] for m in after["db_models"]}
            self.assertEqual(before_models, {"User", "Task"})
            self.assertEqual(after_models, {"Task"})

    def test_smoke_summary_mode(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCANNER), "--root", str(FIXTURE_1), "--summary"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("FEYNMAN Scan Summary", proc.stdout)
        self.assertIn("Unresolved Items", proc.stdout)
        self.assertIn("Sampled Routes", proc.stdout)


if __name__ == "__main__":
    unittest.main()
