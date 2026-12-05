import json
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read_lines(root: Path, rel_file: str) -> list[str]:
    fpath = root / rel_file
    return fpath.read_bytes().decode("utf-8", errors="replace").splitlines()


def _check_golden_self(test: unittest.TestCase, root: Path, golden_path: Path) -> None:
    golden = json.loads(golden_path.read_text(encoding="utf-8"))

    def assert_line_contains(evidence: dict, needle: str, ctx: str) -> None:
        lines = _read_lines(root, evidence["file"])
        ln = evidence["line"]
        test.assertGreaterEqual(ln, 1, f"{ctx}: line < 1")
        test.assertLessEqual(ln, len(lines), f"{ctx}: line {ln} > {len(lines)} in {evidence['file']}")
        line_text = lines[ln - 1]
        test.assertIn(
            needle,
            line_text,
            f"{ctx}: expected {needle!r} on {evidence['file']}:{ln}, got {line_text!r}",
        )

    for fw in golden["stack"]["frameworks"]:
        assert_line_contains(fw["evidence"], fw["name"], f"framework {fw['name']}")

    for ep in golden["entrypoints"]:
        if ep["symbol"]:
            assert_line_contains(ep["evidence"], ep["symbol"], f"entrypoint {ep['symbol']}")
        else:
            assert_line_contains(ep["evidence"], Path(ep["path"]).name, f"entrypoint {ep['path']}")

    for f in golden["files"]:
        lines = _read_lines(root, f["path"])
        test.assertGreaterEqual(len(lines), f["evidence"]["line"], f"file {f['path']}")

    for sym in golden["symbols"]:
        assert_line_contains(sym["evidence"], sym["name"], f"symbol {sym['name']}")

    for route in golden["routes"]:
        # Route decorator line contains the method (e.g. .get( or .api_route()
        assert_line_contains(route["evidence"], "@", f"route {route['method']} {route['path']}")

    for call in golden["api_calls"]:
        # Either URL fragment (e.g. /api/ or /tasks) or wrapper/fetch call
        frag = call["url_pattern"].split("{")[0].rstrip("/") or call["url_pattern"]
        assert_line_contains(call["evidence"], frag, f"api_call {call['url_pattern']}")

    for ev in golden["ui_events"]:
        assert_line_contains(ev["evidence"], ev["event"], f"ui_event {ev['event']}")
        assert_line_contains(ev["evidence"], ev["handler"], f"ui_event {ev['handler']}")

    for model in golden["db_models"]:
        assert_line_contains(model["evidence"], model["name"], f"db_model {model['name']}")

    for op in golden["db_operations"]:
        assert_line_contains(op["evidence"], ".", f"db_op {op['operation']}")

    for unres in golden["unresolved"]:
        parts = unres["what"].split()
        if parts and parts[0] in ("GET", "POST", "PUT", "PATCH", "DELETE") and len(parts) > 1:
            token = parts[1].split("${")[0]
        else:
            token = unres["what"].split("(")[0].split()[0]
        assert_line_contains(unres["evidence"], token, f"unresolved {unres['what']}")

    for flow in golden["flows"]:
        if flow["trigger"]["kind"] == "external_request":
            assert_line_contains(flow["trigger"]["evidence"], "@", f"flow trigger {flow['id']}")
        elif flow["trigger"]["kind"] == "api_call":
            frag = flow["trigger"]["label"].split()[1].split("{")[0].rstrip("/")
            assert_line_contains(flow["trigger"]["evidence"], frag, f"flow trigger {flow['id']}")
        else:
            assert_line_contains(flow["trigger"]["evidence"], flow["trigger"]["label"], f"flow trigger {flow['id']}")
        for step in flow["steps"]:
            lines = _read_lines(root, step["evidence"]["file"])
            test.assertLessEqual(step["evidence"]["line"], len(lines))


class TestGoldenSelfCheck(unittest.TestCase):
    def test_sample_app_golden_self_check(self) -> None:
        root = REPO_ROOT / "fixtures" / "sample_app"
        _check_golden_self(self, root, root / "expected_project_map.json")

    def test_sample_app_2_golden_self_check(self) -> None:
        root = REPO_ROOT / "fixtures" / "sample_app_2"
        _check_golden_self(self, root, root / "expected_project_map.json")

    def test_sample_app_3_golden_self_check(self) -> None:
        root = REPO_ROOT / "fixtures" / "sample_app_3"
        _check_golden_self(self, root, root / "expected_project_map.json")


if __name__ == "__main__":
    unittest.main()
