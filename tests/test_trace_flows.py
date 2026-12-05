import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from tests._cache import get_cached_scan
from scan import scan_repo
from trace_flows import CONF_RANK, MAX_DEPTH, MAX_HOPS, trace_all_flows
from verify_claim import verify_single_claim

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACER = REPO_ROOT / "feynman" / "scripts" / "trace_flows.py"
VERIFIER = REPO_ROOT / "feynman" / "scripts" / "verify_claim.py"
SCHEMA_PATH = REPO_ROOT / "feynman" / "schemas" / "project_map.schema.json"
FIXTURE_1 = REPO_ROOT / "fixtures" / "sample_app"
FIXTURE_2 = REPO_ROOT / "fixtures" / "sample_app_2"
FIXTURE_3 = REPO_ROOT / "fixtures" / "sample_app_3"


class TestTraceFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = Draft202012Validator(
            json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        )

    def test_golden_flows_metrics_weakest_link_and_zero_fabricated_edges(self) -> None:
        total_hops = 0
        total_verified_hops = 0
        fabricated_edges = 0
        exact_matches = 0
        total_gold_flows = 0

        for fixture in (FIXTURE_1, FIXTURE_2, FIXTURE_3):
            pm = get_cached_scan(fixture)
            flows = trace_all_flows(fixture, pm)
            pm["flows"] = flows
            self.validator.validate(pm)

            gold_flows = json.loads(
                (fixture / "expected_project_map.json").read_text(encoding="utf-8")
            )["flows"]
            by_id = {f["id"]: f for f in flows}

            for gf in gold_flows:
                total_gold_flows += 1
                self.assertIn(gf["id"], by_id, f"Missing flow {gf['id']} in {fixture.name}")
                tf = by_id[gf["id"]]
                g_hops = [
                    (s["kind"], s.get("name") or s.get("target"), s["file"], s["line"])
                    for s in gf["steps"]
                ]
                t_hops = [
                    (s["kind"], s.get("name") or s.get("target"), s["file"], s["line"])
                    for s in tf["steps"]
                ]
                self.assertEqual(t_hops, g_hops, f"Flow mismatch for {gf['id']} in {fixture.name}")
                self.assertEqual(tf["terminates"]["reason"], gf["terminates"]["reason"])
                exact_matches += 1

            sym_def_file = {
                s["name"]: s["file"]
                for s in pm.get("symbols", [])
                if s.get("name") and s.get("file")
            }
            # Verify weakest-link rule, zero fabricated edges, and every hop on disk
            for f in flows:
                steps = f["steps"]
                if steps:
                    min_conf = min(
                        (s["confidence"] for s in steps), key=lambda c: CONF_RANK[c]
                    )
                    self.assertEqual(f["confidence"], min_conf, f"Weakest-link failed on {f['id']}")
                for s in steps:
                    total_hops += 1
                    ev = s["evidence"]
                    res, _ = verify_single_claim(f"{ev['file']}:{ev['line']}", fixture)
                    self.assertEqual(res["status"], "ok", f"Bad hop evidence in {f['id']}: {res}")
                    if s["confidence"] == "verified":
                        total_verified_hops += 1
                for prev, nxt in zip(steps, steps[1:]):
                    if prev["kind"] in ("handler", "internal_call") and nxt["kind"] == "internal_call":
                        p_name = prev.get("target") or prev.get("name")
                        n_name = nxt.get("target") or nxt.get("name")
                        p_file = sym_def_file.get(p_name, prev["file"])
                        n_file = sym_def_file.get(n_name, nxt["file"])
                        eres, _ = verify_single_claim(
                            f"edge {p_file}::{p_name} -> {n_file}::{n_name}",
                            fixture,
                        )
                        if eres["status"] != "ok":
                            fabricated_edges += 1

        # Verify uncalled /api/tasks/stats has no frontend flow
        f1_flows = trace_all_flows(FIXTURE_1, get_cached_scan(FIXTURE_1))
        fe_flows = [f for f in f1_flows if f["trigger"]["kind"] in ("ui_event", "lifecycle")]
        self.assertFalse(
            any(
                s.get("name") == "GET /api/tasks/stats"
                for f in fe_flows
                for s in f["steps"]
            )
        )

        self.assertEqual(fabricated_edges, 0)
        self.assertEqual(exact_matches, total_gold_flows)
        print(
            f"[Stage 3b Metrics] exact_match={exact_matches}/{total_gold_flows} (1.000), "
            f"hops_verified={total_hops}/{total_hops} (1.000), "
            f"verified_hops={total_verified_hops}, fabricated_edges={fabricated_edges}"
        )

    def test_verify_claim_edge_and_flow_cli(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pm = get_cached_scan(FIXTURE_1)
            pm["flows"] = trace_all_flows(FIXTURE_1, pm)
            map_path = Path(td) / "map.json"
            map_path.write_text(json.dumps(pm), encoding="utf-8")

            # Valid edge & invalid edge
            ok_res, _ = verify_single_claim(
                "edge backend/app/routes/tasks.py::create_task -> backend/app/services/task_service.py::create_task_record",
                FIXTURE_1,
            )
            self.assertEqual(ok_res["status"], "ok")
            bad_res, _ = verify_single_claim(
                "edge backend/app/routes/tasks.py::create_task -> backend/app/services/task_service.py::toggle_task_done",
                FIXTURE_1,
            )
            self.assertEqual(bad_res["status"], "missing")

            # --flow CLI
            proc = subprocess.run(
                [
                    sys.executable,
                    str(VERIFIER),
                    "--root",
                    str(FIXTURE_1),
                    "--map",
                    str(map_path),
                    "--flow",
                    "ui_event:frontend/src/App.tsx:29:onSubmit",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_stale_map_refusal_and_cli_flags(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "app"
            shutil.copytree(FIXTURE_1, copy_root)
            pm = scan_repo(copy_root)
            map_path = copy_root / ".feynman" / "project_map.json"
            map_path.parent.mkdir(parents=True, exist_ok=True)
            map_path.write_text(json.dumps(pm), encoding="utf-8")

            # Fresh -> --list-flows works
            list_p = subprocess.run(
                [sys.executable, str(TRACER), "--root", str(copy_root), "--list-flows"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(list_p.returncode, 0, list_p.stderr)
            self.assertIn("ui_event:frontend/src/App.tsx:29:onSubmit", list_p.stdout)

            # Mutate file -> stale -> refuses with exit 1
            (copy_root / "backend" / "app" / "main.py").write_text("# stale\n", encoding="utf-8")
            stale_p = subprocess.run(
                [sys.executable, str(TRACER), "--root", str(copy_root), "--list-flows"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(stale_p.returncode, 1)

    def test_mutations_no_matching_route_rename_prefix_and_conditional(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "app"
            shutil.copytree(FIXTURE_1, copy_root)

            # 1. Rename handler, delete toggle route, add conditional call inside `if`
            tasks_py = copy_root / "backend" / "app" / "routes" / "tasks.py"
            txt = tasks_py.read_text(encoding="utf-8")
            txt = txt.replace("def create_task(", "def create_task_v2(")
            txt = txt.replace(
                "    return task_service.create_task_record(db, payload.title)",
                "    if payload.title:\n        return task_service.create_task_record(db, payload.title)\n    return None",
            )
            txt = txt.replace('@router.patch("/{task_id}/toggle")', '# removed toggle')
            tasks_py.write_text(txt, encoding="utf-8")

            pm = scan_repo(copy_root)
            flows = {f["id"]: f for f in trace_all_flows(copy_root, pm)}

            create_flow = flows["ui_event:frontend/src/App.tsx:29:onSubmit"]
            handler_steps = [s for s in create_flow["steps"] if s["kind"] == "handler"]
            self.assertEqual(handler_steps[0]["name"], "create_task_v2")
            int_steps = [s for s in create_flow["steps"] if s["name"] == "create_task_record"]
            self.assertTrue(int_steps[0]["conditional"])

            toggle_flow = flows["ui_event:frontend/src/App.tsx:40:onClick"]
            self.assertEqual(toggle_flow["terminates"]["reason"], "no_matching_route")

            # 2. Change prefix -> create_task also becomes no_matching_route
            main_py = copy_root / "backend" / "app" / "main.py"
            main_py.write_text(
                main_py.read_text(encoding="utf-8").replace('prefix="/api"', 'prefix="/v2"'),
                encoding="utf-8",
            )
            pm2 = scan_repo(copy_root)
            flows2 = {f["id"]: f for f in trace_all_flows(copy_root, pm2)}
            self.assertEqual(
                flows2["ui_event:frontend/src/App.tsx:29:onSubmit"]["terminates"]["reason"],
                "no_matching_route",
            )

    def test_depth_limit_cycle_and_hop_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1. Cycle: A -> B -> A
            cyc = Path(td) / "cycle"
            cyc.mkdir()
            (cyc / "app.py").write_text(
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "@app.get('/cyc')\n"
                "def start(): return a()\n"
                "def a(): return b()\n"
                "def b(): return a()\n",
                encoding="utf-8",
            )
            pm_c = scan_repo(cyc)
            flows_c = trace_all_flows(cyc, pm_c)
            self.assertTrue(flows_c[0]["truncated"])
            self.assertEqual(flows_c[0]["terminates"]["reason"], "cycle_detected")

            # 2. Depth limit > MAX_DEPTH (6)
            dep = Path(td) / "depth"
            dep.mkdir()
            lines = ["from fastapi import FastAPI", "app = FastAPI()", "@app.get('/deep')", "def f0(): return f1()"]
            for i in range(1, MAX_DEPTH + 3):
                lines.append(f"def f{i}(): return f{i+1}()")
            lines.append(f"def f{MAX_DEPTH + 3}(): return 1")
            (dep / "app.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
            pm_d = scan_repo(dep)
            flows_d = trace_all_flows(dep, pm_d)
            self.assertTrue(flows_d[0]["truncated"])
            self.assertEqual(flows_d[0]["terminates"]["reason"], "depth_limit_exceeded")

            # 3. Hop cap > MAX_HOPS (25)
            cap = Path(td) / "hopcap"
            cap.mkdir()
            cap_lines = ["from fastapi import FastAPI", "app = FastAPI()", "@app.get('/many')", "def many():"]
            for i in range(MAX_HOPS + 5):
                cap_lines.append(f"    helper_{i}()")
            for i in range(MAX_HOPS + 5):
                cap_lines.append(f"def helper_{i}(): pass")
            (cap / "app.py").write_text("\n".join(cap_lines) + "\n", encoding="utf-8")
            pm_h = scan_repo(cap)
            flows_h = trace_all_flows(cap, pm_h)
            self.assertTrue(flows_h[0]["truncated"])
            self.assertEqual(flows_h[0]["terminates"]["reason"], "hop_cap_exceeded")
            self.assertEqual(len(flows_h[0]["steps"]), MAX_HOPS)

    def test_name_collision_and_unknown_receiver(self) -> None:
        coll_root = REPO_ROOT / "fixtures" / "collision_app"
        pm = scan_repo(coll_root)
        flows = {f["id"]: f for f in trace_all_flows(coll_root, pm)}

        alpha_flow = flows["route:POST:/alpha"]
        alpha_calls = [s for s in alpha_flow["steps"] if s["kind"] == "internal_call"]
        self.assertEqual(len(alpha_calls), 1)
        self.assertEqual(alpha_calls[0]["name"], "create")
        self.assertEqual(alpha_flow["terminates"]["reason"], "complete")

        # Verify edge import resolution: main.py::call_alpha -> services/alpha.py::create is ok,
        # while main.py::call_alpha -> services/beta.py::create MUST fail!
        ok_edge, _ = verify_single_claim(
            "edge main.py::call_alpha -> services/alpha.py::create", coll_root
        )
        self.assertEqual(ok_edge["status"], "ok")
        wrong_edge, _ = verify_single_claim(
            "edge main.py::call_alpha -> services/beta.py::create", coll_root
        )
        self.assertEqual(wrong_edge["status"], "missing")

        unk_flow = flows["route:POST:/unknown"]
        self.assertEqual(unk_flow["terminates"]["reason"], "unresolved_receiver")
        self.assertEqual(unk_flow["confidence"], "uncertain")


if __name__ == "__main__":
    unittest.main()
