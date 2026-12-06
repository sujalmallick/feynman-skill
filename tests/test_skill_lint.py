import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / "feynman"
SKILL_MD = SKILL_DIR / "SKILL.md"
REFS_DIR = SKILL_DIR / "references"
SCRIPTS_DIR = SKILL_DIR / "scripts"


def _parse_frontmatter(text: str) -> tuple[dict[str, object], str]:
    m = re.match(r"^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$", text)
    if not m:
        raise ValueError("Missing YAML frontmatter in SKILL.md")
    fm_lines = m.group(1).splitlines()
    fm: dict[str, object] = {}
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        if not line.strip():
            i += 1
            continue
        if ":" in line and not line.startswith(" "):
            key, val = line.split(":", 1)
            key = key.strip()
            val = val.strip()
            if val in (">-", "|"):
                block: list[str] = []
                i += 1
                while i < len(fm_lines) and (fm_lines[i].startswith("  ") or not fm_lines[i].strip()):
                    block.append(fm_lines[i].strip())
                    i += 1
                fm[key] = " ".join(x for x in block if x)
                continue
            elif val == "":
                nested: dict[str, str] = {}
                i += 1
                while i < len(fm_lines) and fm_lines[i].startswith("  "):
                    nk, nv = fm_lines[i].strip().split(":", 1)
                    nested[nk.strip()] = nv.strip().strip('"')
                    i += 1
                fm[key] = nested
                continue
            else:
                fm[key] = val.strip('"')
        i += 1
    return fm, m.group(2)


class TestSkillLint(unittest.TestCase):
    def test_frontmatter_size_and_agent_neutrality(self) -> None:
        raw = SKILL_MD.read_text(encoding="utf-8")
        lines = raw.splitlines()
        self.assertLess(len(lines), 500, f"SKILL.md has {len(lines)} lines (must be < 500)")

        fm, body = _parse_frontmatter(raw)
        self.assertEqual(set(fm.keys()), {"name", "description", "compatibility", "metadata"})
        self.assertEqual(fm["name"], SKILL_DIR.name)
        desc = str(fm["description"])
        self.assertTrue(len(desc) > 0)
        self.assertLessEqual(len(desc), 1024, f"description length {len(desc)} > 1024")

        forbidden = [
            "allowed-tools",
            "/feynman",
            "/goal",
            "/plan",
            "run_command",
            "read_file",
            "write_file",
            "edit_file",
            "ask_question",
            "invoke_subagent",
        ]
        all_docs = [SKILL_MD] + sorted(REFS_DIR.glob("*.md"))
        for doc in all_docs:
            content = doc.read_text(encoding="utf-8")
            for tok in forbidden:
                self.assertNotIn(tok, content, f"Forbidden token {tok!r} found in {doc.name}")

    def test_skill_md_contains_one_question_rule(self) -> None:
        skill_text = SKILL_MD.read_text(encoding="utf-8")
        self.assertIn("Exactly ONE question per message", skill_text)
        self.assertIn("Premise check before asking", skill_text)
        self.assertIn("Confirm target repository", skill_text)
        self.assertIn("max **3 baseline questions per topic**", skill_text)
        self.assertIn("Stop interrogating when stuck", skill_text)
        self.assertIn("standalone vocabulary-check message", skill_text)

    def test_all_references_under_200_lines_and_linked_from_skill_md(self) -> None:
        skill_text = SKILL_MD.read_text(encoding="utf-8")
        ref_files = sorted(REFS_DIR.glob("*.md"))
        self.assertEqual(len(ref_files), 7)
        for rf in ref_files:
            line_count = len(rf.read_text(encoding="utf-8").splitlines())
            self.assertLess(line_count, 200, f"{rf.name} has {line_count} lines (must be < 200)")
            self.assertIn(f"references/{rf.name}", skill_text, f"{rf.name} not linked from SKILL.md")

    def test_referenced_scripts_and_cli_flags_match_help(self) -> None:
        docs = [SKILL_MD] + sorted(REFS_DIR.glob("*.md"))
        help_cache: dict[str, str] = {}
        for s in SCRIPTS_DIR.glob("*.py"):
            if s.name in ("adapters.py", "js_scan.py"):
                continue
            proc = subprocess.run(
                [sys.executable, str(s), "--help"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"{s.name} --help failed: {proc.stderr}")
            help_cache[s.name] = proc.stdout + proc.stderr

        for doc in docs:
            text = doc.read_text(encoding="utf-8")
            # Check <skill_dir>/scripts/<name>.py invocations and their --flags
            for m in re.finditer(r"scripts/([a-z_]+\.py)([^\n`]*)", text):
                sname = m.group(1)
                self.assertTrue((SCRIPTS_DIR / sname).is_file(), f"Missing script {sname} referenced in {doc.name}")
                tail = m.group(2)
                for flag in re.findall(r"--[a-z][a-z0-9-]*", tail):
                    # Subcommand flags appear in subcommand --help; top-level flags appear in main --help
                    if sname in help_cache and flag not in help_cache[sname]:
                        # Try subcommand --help if first word after script is a subcommand
                        first_tok = tail.strip().split()[0] if tail.strip() else ""
                        if first_tok and not first_tok.startswith("-"):
                            sub_proc = subprocess.run(
                                [sys.executable, str(SCRIPTS_DIR / sname), first_tok, "--help"],
                                capture_output=True,
                                text=True,
                                check=False,
                            )
                            self.assertIn(
                                flag,
                                sub_proc.stdout + sub_proc.stderr,
                                f"Flag {flag} not in {sname} {first_tok} --help (from {doc.name})",
                            )
                        else:
                            self.fail(f"Flag {flag} not in {sname} --help (from {doc.name})")


if __name__ == "__main__":
    unittest.main()
