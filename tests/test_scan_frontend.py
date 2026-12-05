import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from tests._cache import get_cached_scan
from scan import check_staleness, scan_repo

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


class TestScanFrontend(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = Draft202012Validator(
            json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        )
        cls.golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        cls.scanned = get_cached_scan(FIXTURE_ROOT)

    def test_schema_validates_with_js_extraction(self) -> None:
        self.validator.validate(self.scanned)

    def test_commented_fetch_decoy_not_detected(self) -> None:
        urls = {c["url_pattern"] for c in self.scanned["api_calls"]}
        self.assertNotIn("/api/ghost-commented", urls)

    def test_api_calls_and_ui_events_precision_recall(self) -> None:
        pred_calls = {
            (c["method"], c["url_pattern"], c["file"], c["line"], c["client"], c["confidence"])
            for c in self.scanned["api_calls"]
        }
        gold_calls = {
            (c["method"], c["url_pattern"], c["file"], c["line"], c["client"], c["confidence"])
            for c in self.golden["api_calls"]
        }
        p_c, r_c = compute_pr(pred_calls, gold_calls)
        print(f"[Stage 2b Metrics] api_calls: precision={p_c:.3f}, recall={r_c:.3f}")
        self.assertEqual(p_c, 1.0, f"pred={pred_calls} gold={gold_calls}")
        self.assertEqual(r_c, 1.0, f"pred={pred_calls} gold={gold_calls}")

        pred_events = {
            (e["event"], e["handler"], e["element"], e["file"], e["line"])
            for e in self.scanned["ui_events"]
        }
        gold_events = {
            (e["event"], e["handler"], e["element"], e["file"], e["line"])
            for e in self.golden["ui_events"]
        }
        p_e, r_e = compute_pr(pred_events, gold_events)
        print(f"[Stage 2b Metrics] ui_events: precision={p_e:.3f}, recall={r_e:.3f}")
        self.assertEqual(p_e, 1.0, f"pred={pred_events} gold={gold_events}")
        self.assertEqual(r_e, 1.0, f"pred={pred_events} gold={gold_events}")

    def test_axios_env_alias_and_coverage_safety_net(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "api.ts").write_text(
                'import axios from "axios";\n'
                'import { helper } from "@/lib/helper";\n'
                'const api = axios.create({ baseURL: import.meta.env.VITE_API });\n'
                'export async function load() {\n'
                '  await fetch("/api/literal");\n'
                '  await api.get("/items");\n'
                '  const dyn = helper();\n'
                '  await fetch(dyn);\n'
                '}\n',
                encoding="utf-8",
            )
            data = scan_repo(root)
            self.validator.validate(data)

            calls_by_url = {c["url_pattern"]: c for c in data["api_calls"]}
            self.assertEqual(calls_by_url["/api/literal"]["confidence"], "verified")
            self.assertEqual(calls_by_url["/items"]["confidence"], "inferred")
            self.assertEqual(calls_by_url["/items"]["client"], "axios")

            unres_whats = [u["what"] for u in data["unresolved"]]
            self.assertTrue(any("@/lib/helper" in w for w in unres_whats))
            self.assertTrue(any("fetch" in w for w in unres_whats))

    def test_check_mode_fresh_and_stale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "app"
            shutil.copytree(FIXTURE_ROOT, copy_root)
            map_path = copy_root / ".feynman" / "project_map.json"
            map_path.parent.mkdir(parents=True, exist_ok=True)
            map_path.write_text(json.dumps(scan_repo(copy_root)), encoding="utf-8")

            self.assertEqual(check_staleness(copy_root, map_path), 0)

            (copy_root / "frontend" / "src" / "App.tsx").write_text("// modified\n", encoding="utf-8")
            (copy_root / "frontend" / "src" / "extra.ts").write_text("export const x = 1;\n", encoding="utf-8")
            (copy_root / "backend" / "app" / "legacy_notes.py").unlink()

            self.assertEqual(check_staleness(copy_root, map_path), 1)

    def test_check_mode_scanner_version_mismatch_is_stale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "app"
            shutil.copytree(FIXTURE_ROOT, copy_root)
            map_path = copy_root / ".feynman" / "project_map.json"
            map_path.parent.mkdir(parents=True, exist_ok=True)
            data = scan_repo(copy_root)
            data["scanner_version"] = "0.0.1-old"
            map_path.write_text(json.dumps(data), encoding="utf-8")

            self.assertEqual(check_staleness(copy_root, map_path), 1)

    def test_held_out_sample_app_3_js_extraction(self) -> None:
        fix3 = REPO_ROOT / "fixtures" / "sample_app_3"
        gold3 = json.loads((fix3 / "expected_project_map.json").read_text(encoding="utf-8"))
        pred3 = get_cached_scan(fix3)
        self.validator.validate(pred3)
        self.assertEqual(
            {(c["method"], c["url_pattern"], c["file"], c["line"], c["client"]) for c in pred3["api_calls"]},
            {(c["method"], c["url_pattern"], c["file"], c["line"], c["client"]) for c in gold3["api_calls"]},
        )
        self.assertEqual(
            {(e["event"], e["handler"], e["file"], e["line"]) for e in pred3["ui_events"]},
            {(e["event"], e["handler"], e["file"], e["line"]) for e in gold3["ui_events"]},
        )
        self.assertEqual(len(pred3["unresolved"]), len(gold3["unresolved"]))


if __name__ == "__main__":
    unittest.main()
