import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "feynman" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import install  # noqa: E402


class TestInstall(unittest.TestCase):
    def test_dry_run_install_force_and_uninstall_project_scope(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)

            # Dry run does not write
            rc_dry = install.main(
                ["--agent", "all", "--scope", "project", "--project-root", str(proj), "--dry-run"]
            )
            self.assertEqual(rc_dry, 0)
            self.assertFalse((proj / ".claude" / "skills" / "feynman").exists())

            # Real install (symlink or copy fallback)
            rc_ins = install.main(
                ["--agent", "all", "--scope", "project", "--project-root", str(proj)]
            )
            self.assertEqual(rc_ins, 0)
            for agent_dir in (".agents", ".claude", ".cursor", ".codex", ".gemini"):
                target = proj / agent_dir / "skills" / "feynman"
                self.assertTrue((target / "SKILL.md").is_file(), f"Missing SKILL.md in {target}")

            # Re-install without --force refuses (exit 1)
            rc_noforce = install.main(
                ["--agent", "claude", "--scope", "project", "--project-root", str(proj)]
            )
            self.assertEqual(rc_noforce, 1)

            # Re-install with --force succeeds
            rc_force = install.main(
                ["--agent", "claude", "--scope", "project", "--project-root", str(proj), "--force"]
            )
            self.assertEqual(rc_force, 0)

            # Uninstall removes
            rc_un = install.main(
                ["--agent", "all", "--scope", "project", "--project-root", str(proj), "--uninstall"]
            )
            self.assertEqual(rc_un, 0)
            for agent_dir in (".agents", ".claude", ".cursor", ".codex", ".gemini"):
                target = proj / agent_dir / "skills" / "feynman"
                self.assertFalse(target.exists())

    def test_user_scope_with_temp_home(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            ok, msg = install.install_for_agent(
                "antigravity",
                "user",
                fake_home,
                dry_run=False,
                force=False,
                uninstall=False,
                home_dir=fake_home,
            )
            self.assertTrue(ok, msg)
            self.assertTrue(
                (fake_home / ".gemini" / "antigravity" / "skills" / "feynman" / "SKILL.md").is_file()
            )

    def test_refuses_path_escape_outside_project(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "proj"
            proj.mkdir()
            orig = install.AGENT_PATHS["claude"]["project"]
            try:
                install.AGENT_PATHS["claude"]["project"] = "../../escape/feynman"
                with self.assertRaises(ValueError):
                    install.resolve_target("claude", "project", proj)
            finally:
                install.AGENT_PATHS["claude"]["project"] = orig


if __name__ == "__main__":
    unittest.main()
