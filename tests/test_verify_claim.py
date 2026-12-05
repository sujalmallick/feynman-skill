import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCANNER = REPO_ROOT / "feynman" / "scripts" / "scan.py"
VERIFIER = REPO_ROOT / "feynman" / "scripts" / "verify_claim.py"
FIXTURE_1 = REPO_ROOT / "fixtures" / "sample_app"
FIXTURE_2 = REPO_ROOT / "fixtures" / "sample_app_2"
FIXTURE_3 = REPO_ROOT / "fixtures" / "sample_app_3"


def run_verify(root: Path, *extra_args: str) -> tuple[int, dict | str]:
    proc = subprocess.run(
        [sys.executable, str(VERIFIER), "--root", str(root), "--json", *extra_args],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return proc.returncode, json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.returncode, proc.stdout + proc.stderr


def collect_all_evidence(obj: object) -> list[dict]:
    found: list[dict] = []
    if isinstance(obj, dict):
        if "evidence" in obj and isinstance(obj["evidence"], dict):
            ev = obj["evidence"]
            if "file" in ev and "line" in ev:
                found.append(ev)
        for v in obj.values():
            found.extend(collect_all_evidence(v))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(collect_all_evidence(item))
    return found


class TestVerifyClaim(unittest.TestCase):
    def test_all_statuses_and_claim_forms(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "app"
            shutil.copytree(FIXTURE_1, copy_root)
            map_path = copy_root / ".feynman" / "project_map.json"
            subprocess.run(
                [sys.executable, str(SCANNER), "--root", str(copy_root), "--out", str(map_path)],
                check=True,
                capture_output=True,
            )

            # ok: path:line, path:start-end, path:line "text", symbol, route with param normalization
            code, out = run_verify(
                copy_root,
                "backend/app/main.py:18",
                "backend/app/main.py:18-20",
                'backend/app/main.py:19 "def health_check():"',
                "symbol backend/app/models.py::Task",
                "route PATCH /api/tasks/${id}/toggle",
                "route PATCH /api/tasks/:id/toggle",
            )
            self.assertEqual(code, 0, out)
            self.assertTrue(all(r["status"] == "ok" for r in out["results"]))

            # moved: expected text on wrong line but present elsewhere in file
            code_m, out_m = run_verify(
                copy_root, 'backend/app/main.py:1 "def health_check():"'
            )
            self.assertEqual(code_m, 1)
            self.assertEqual(out_m["results"][0]["status"], "moved")
            self.assertEqual(out_m["results"][0]["new_line"], 19)

            # missing: file missing, symbol missing, route missing
            code_miss, out_miss = run_verify(
                copy_root,
                "backend/app/nonexistent.py:1",
                "symbol backend/app/models.py::GhostModel",
                "route DELETE /api/tasks/${id}",
            )
            self.assertEqual(code_miss, 1)
            self.assertEqual([r["status"] for r in out_miss["results"]], ["missing", "missing", "missing"])

            # out_of_range
            code_oor, out_oor = run_verify(copy_root, "backend/app/main.py:999")
            self.assertEqual(code_oor, 1)
            self.assertEqual(out_oor["results"][0]["status"], "out_of_range")

            # outside_root (path traversal and absolute path)
            code_tr, out_tr = run_verify(
                copy_root,
                "../../etc/passwd:1",
                str(REPO_ROOT / "README.md") + ":1",
            )
            self.assertEqual(code_tr, 1)
            self.assertEqual([r["status"] for r in out_tr["results"]], ["outside_root", "outside_root"])

            # invalid
            code_inv, out_inv = run_verify(copy_root, "not_a_valid_claim")
            self.assertEqual(code_inv, 1)
            self.assertEqual(out_inv["results"][0]["status"], "invalid")

            # file_changed via --map
            (copy_root / "backend" / "app" / "main.py").write_text("# changed\n", encoding="utf-8")
            code_fc, out_fc = run_verify(
                copy_root, "--map", str(map_path), "backend/app/main.py:1"
            )
            self.assertEqual(code_fc, 1)
            self.assertEqual(out_fc["results"][0]["status"], "file_changed")

    def test_crlf_invalid_utf8_and_windows_backslashes(self) -> None:
        code, out = run_verify(
            FIXTURE_1,
            r"backend\app\services\task_service.py:29",
            "backend/app/legacy_notes.py:2",
            "symbol backend/app/legacy_notes.py::legacy_noop",
            "symbol frontend/src/api/client.ts::request",
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(out["results"][0]["file"], "backend/app/services/task_service.py")
        self.assertTrue(all(r["status"] == "ok" for r in out["results"]))

    def test_arrow_const_symbol_in_sample_app_3(self) -> None:
        code, out = run_verify(FIXTURE_3, "symbol src/api/client.js::request")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["results"][0]["line_start"], 5)

    def test_markdown_text_citation_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            md_path = Path(td) / "notes.md"
            md_path.write_text(
                "See backend/app/main.py:18 and backend/app/models.py:15 "
                "and frontend/src/App.tsx:29. Also check backend/app/main.py:999 "
                "and backend/app/fake.py:5.\n",
                encoding="utf-8",
            )
            code, out = run_verify(
                FIXTURE_1, "--text", str(md_path), "symbol backend/app/models.py::FakeFn"
            )
            self.assertEqual(code, 1)
            by_claim = {r["claim"]: r["status"] for r in out["results"]}
            self.assertEqual(by_claim["backend/app/main.py:18"], "ok")
            self.assertEqual(by_claim["backend/app/models.py:15"], "ok")
            self.assertEqual(by_claim["frontend/src/App.tsx:29"], "ok")
            self.assertEqual(by_claim["backend/app/main.py:999"], "out_of_range")
            self.assertEqual(by_claim["backend/app/fake.py:5"], "missing")
            self.assertEqual(by_claim["symbol backend/app/models.py::FakeFn"], "missing")
            self.assertEqual(out["ok"], 3)
            self.assertEqual(out["total"], 6)
            self.assertEqual(out["resolved_percent"], 50.0)

    def test_cross_check_all_scanned_evidence_across_all_three_fixtures(self) -> None:
        total_verified = 0
        for fixture in (FIXTURE_1, FIXTURE_2, FIXTURE_3):
            with tempfile.TemporaryDirectory() as td:
                map_path = Path(td) / "map.json"
                claims_path = Path(td) / "claims.json"
                subprocess.run(
                    [sys.executable, str(SCANNER), "--root", str(fixture), "--out", str(map_path)],
                    check=True,
                    capture_output=True,
                )
                data = json.loads(map_path.read_text(encoding="utf-8"))
                evs = collect_all_evidence(data)
                claims = [f"{ev['file']}:{ev['line']}" for ev in evs]
                claims_path.write_text(json.dumps(claims), encoding="utf-8")

                code, out = run_verify(fixture, "--claims", str(claims_path))
                self.assertEqual(code, 0, f"Cross-check failed for {fixture.name}: {out}")
                self.assertEqual(out["ok"], len(claims))
                total_verified += out["ok"]
        print(f"[Stage 3a Cross-Check] Verified {total_verified} evidence citations across 3 fixtures (100.0% ok)")

    def test_cli_help_and_usage_error(self) -> None:
        help_p = subprocess.run(
            [sys.executable, str(VERIFIER), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_p.returncode, 0)
        err_p = subprocess.run(
            [sys.executable, str(VERIFIER), "--root", str(FIXTURE_1)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(err_p.returncode, 2)


if __name__ == "__main__":
    unittest.main()
