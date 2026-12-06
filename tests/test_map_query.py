import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tests._cache import get_cached_scan
from trace_flows import trace_all_flows

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "feynman" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import map_query  # noqa: E402

FIXTURE_1 = REPO_ROOT / "fixtures" / "sample_app"


class TestMapQuery(unittest.TestCase):
    def test_all_subcommands_compact_output(self) -> None:
        pm = get_cached_scan(FIXTURE_1)
        pm["flows"] = trace_all_flows(FIXTURE_1, pm)

        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / "project_map.json"
            mpath.write_text(json.dumps(pm), encoding="utf-8")

            for args, expected in [
                (["routes"], "/api/tasks/"),
                (["models"], "Task (table=tasks)"),
                (["symbols", "--file", "backend/app/models.py"], "class Task"),
                (["flows"], "ui_event:frontend/src/App.tsx:29:onSubmit"),
                (["unresolved"], "getattr"),
                (["coverage"], "total_code_loc:"),
                (["coverage", "--plain"], "Analyzed 249 lines of code"),
                (["show", "ui_event:frontend/src/App.tsx:29:onSubmit"], "handleCreateTask"),
            ]:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = map_query.main(["--map", str(mpath), *args])
                self.assertEqual(rc, 0, args)
                self.assertIn(expected, buf.getvalue())

            # Missing flow returns 1
            self.assertEqual(
                map_query.main(["--map", str(mpath), "show", "nonexistent"]),
                1,
            )

            # --search and --limit filtering
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_f = map_query.main(["--map", str(mpath), "routes", "--search", "toggle", "--limit", "1"])
            self.assertEqual(rc_f, 0)
            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 1)
            self.assertIn("toggle", lines[0])


if __name__ == "__main__":
    unittest.main()
