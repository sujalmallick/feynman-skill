import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parent.parent
SCANNER = REPO_ROOT / "feynman" / "scripts" / "scan.py"
SCHEMA_PATH = REPO_ROOT / "feynman" / "schemas" / "project_map.schema.json"
FIXTURE_ROOT = REPO_ROOT / "fixtures" / "sample_app"
GOLDEN_PATH = FIXTURE_ROOT / "expected_project_map.json"


def compute_pr(predicted: set[tuple], gold: set[tuple]) -> tuple[float, float]:
    tp = len(predicted & gold)
    precision = tp / len(predicted) if predicted else (1.0 if not gold else 0.0)
    recall = tp / len(gold) if gold else 1.0
    return precision, recall


class TestScanBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.validator = Draft202012Validator(cls.schema)
        cls.golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "project_map.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCANNER),
                    "--root",
                    str(FIXTURE_ROOT),
                    "--out",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"scan.py failed: {proc.stderr}")
            cls.scanned = json.loads(out_path.read_text(encoding="utf-8"))

    def test_output_validates_against_schema(self) -> None:
        self.validator.validate(self.scanned)

    def test_decoys_not_detected(self) -> None:
        route_paths = {r["path"] for r in self.scanned["routes"]}
        route_handlers = {r["handler"] for r in self.scanned["routes"]}
        self.assertNotIn("/api/tasks/commented-out", route_paths)
        self.assertNotIn("/commented-out", route_paths)
        self.assertNotIn("/api/tasks/ghost", route_paths)
        self.assertNotIn("/ghost", route_paths)
        self.assertNotIn("commented_out_route", route_handlers)

    def test_precision_and_recall_against_golden(self) -> None:
        pred_routes = {
            (r["method"], r["path"], r["handler"], r["file"], r["line"])
            for r in self.scanned["routes"]
        }
        gold_routes = {
            (r["method"], r["path"], r["handler"], r["file"], r["line"])
            for r in self.golden["routes"]
        }

        pred_models = {
            (m["name"], m["table"], m["file"], m["line"])
            for m in self.scanned["db_models"]
        }
        gold_models = {
            (m["name"], m["table"], m["file"], m["line"])
            for m in self.golden["db_models"]
        }

        pred_ops = {
            (o["operation"], o["model"], o["file"], o["line"], o["enclosing_symbol"])
            for o in self.scanned["db_operations"]
        }
        gold_ops = {
            (o["operation"], o["model"], o["file"], o["line"], o["enclosing_symbol"])
            for o in self.golden["db_operations"]
        }

        pred_syms = {
            (s["kind"], s["name"], s["file"], s["line_start"], s["line_end"])
            for s in self.scanned["symbols"]
            if s["file"].endswith(".py")
        }
        gold_syms = {
            (s["kind"], s["name"], s["file"], s["line_start"], s["line_end"])
            for s in self.golden["symbols"]
            if s["file"].endswith(".py")
        }

        metrics = {
            "routes": compute_pr(pred_routes, gold_routes),
            "db_models": compute_pr(pred_models, gold_models),
            "db_operations": compute_pr(pred_ops, gold_ops),
            "symbols": compute_pr(pred_syms, gold_syms),
        }
        for category, (p, r) in metrics.items():
            print(f"[Stage 2a Metrics] {category}: precision={p:.3f}, recall={r:.3f}")
            self.assertEqual(p, 1.0, f"{category} precision < 1.0: pred={pred_routes}")
            self.assertEqual(r, 1.0, f"{category} recall < 1.0")

    def test_crlf_and_invalid_utf8_handling(self) -> None:
        files_by_path = {f["path"]: f for f in self.scanned["files"]}
        self.assertEqual(
            files_by_path["backend/app/services/task_service.py"]["line_ending"],
            "CRLF",
        )
        self.assertIn("backend/app/legacy_notes.py", files_by_path)
        sym_names = {s["name"]: s for s in self.scanned["symbols"]}
        self.assertEqual(sym_names["legacy_noop"]["line_start"], 2)
        self.assertEqual(sym_names["count_tasks_raw"]["line_start"], 29)

    def test_variable_prefix_is_inferred_not_verified(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "app.py").write_text(
                'from fastapi import FastAPI, APIRouter\n'
                'API_PREFIX = "/v1"\n'
                'app = FastAPI()\n'
                'router = APIRouter(prefix=API_PREFIX)\n'
                '@router.get("/ping")\n'
                'def ping():\n'
                '    return {"ok": True}\n'
                'app.include_router(router)\n',
                encoding="utf-8",
            )
            out_path = root / "out.json"
            proc = subprocess.run(
                [sys.executable, str(SCANNER), "--root", str(root), "--out", str(out_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.validator.validate(data)
            self.assertEqual(len(data["routes"]), 1)
            self.assertEqual(data["routes"][0]["path"], "/v1/ping")
            self.assertEqual(data["routes"][0]["confidence"], "inferred")

    def test_excluded_directories_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for d in (
                ".git",
                "node_modules",
                "venv",
                ".venv",
                "dist",
                "build",
                ".claude",
                ".cursor",
                ".agents",
                ".codex",
                ".gemini",
                ".feynman",
            ):
                (root / d).mkdir()
                (root / d / "ignored.py").write_text("def x(): pass\n", encoding="utf-8")
            (root / "main.py").write_text("def real(): pass\n", encoding="utf-8")
            out_path = root / "out.json"
            proc = subprocess.run(
                [sys.executable, str(SCANNER), "--root", str(root), "--out", str(out_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual([f["path"] for f in data["files"]], ["main.py"])

    def test_cli_help_and_invalid_root_exit_code(self) -> None:
        help_proc = subprocess.run(
            [sys.executable, str(SCANNER), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_proc.returncode, 0)
        self.assertIn("--root", help_proc.stdout)

        bad_proc = subprocess.run(
            [sys.executable, str(SCANNER), "--root", str(REPO_ROOT / "does_not_exist_xyz")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(bad_proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
