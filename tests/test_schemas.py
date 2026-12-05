import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = REPO_ROOT / "feynman" / "schemas"
GOLDEN_PATH = REPO_ROOT / "fixtures" / "sample_app" / "expected_project_map.json"


class TestSchemas(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.project_map_schema = json.loads(
            (SCHEMAS_DIR / "project_map.schema.json").read_text(encoding="utf-8")
        )
        cls.progress_schema = json.loads(
            (SCHEMAS_DIR / "progress.schema.json").read_text(encoding="utf-8")
        )
        cls.golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        cls.validator = Draft202012Validator(cls.project_map_schema)

    def test_both_schemas_are_valid_draft_2020_12(self) -> None:
        Draft202012Validator.check_schema(self.project_map_schema)
        Draft202012Validator.check_schema(self.progress_schema)

    def test_golden_project_map_validates(self) -> None:
        self.validator.validate(self.golden)

    def test_negative_missing_evidence_fails(self) -> None:
        bad = copy.deepcopy(self.golden)
        del bad["routes"][0]["evidence"]
        with self.assertRaises(ValidationError):
            self.validator.validate(bad)

    def test_negative_bad_confidence_fails(self) -> None:
        bad = copy.deepcopy(self.golden)
        bad["routes"][0]["confidence"] = "certain"
        with self.assertRaises(ValidationError):
            self.validator.validate(bad)

    def test_negative_backslash_path_fails(self) -> None:
        bad = copy.deepcopy(self.golden)
        bad["routes"][0]["evidence"]["file"] = "backend\\app\\main.py"
        with self.assertRaises(ValidationError):
            self.validator.validate(bad)

    def test_negative_line_zero_fails(self) -> None:
        bad = copy.deepcopy(self.golden)
        bad["routes"][0]["evidence"]["line"] = 0
        with self.assertRaises(ValidationError):
            self.validator.validate(bad)

    def test_negative_verified_in_manual_mode_fails(self) -> None:
        bad = copy.deepcopy(self.golden)
        bad["mode"] = "manual"
        # Convert all confidences to inferred except one left as verified
        for r in bad["routes"]:
            r["confidence"] = "inferred"
        # files[0] still has confidence == "verified"
        with self.assertRaises(ValidationError):
            self.validator.validate(bad)

    def test_manual_mode_without_verified_passes(self) -> None:
        good_manual = copy.deepcopy(self.golden)
        good_manual["mode"] = "manual"

        def downgrade(obj: object) -> None:
            if isinstance(obj, dict):
                if obj.get("confidence") == "verified":
                    obj["confidence"] = "inferred"
                for v in obj.values():
                    downgrade(v)
            elif isinstance(obj, list):
                for item in obj:
                    downgrade(item)

        downgrade(good_manual)
        self.validator.validate(good_manual)


if __name__ == "__main__":
    unittest.main()
