import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from tests._cache import get_cached_scan
from scan import scan_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
SCANNER = REPO_ROOT / "feynman" / "scripts" / "scan.py"
SCHEMA_PATH = REPO_ROOT / "feynman" / "schemas" / "project_map.schema.json"
FIXTURE_1 = REPO_ROOT / "fixtures" / "sample_app"


class TestTieredSupport(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = Draft202012Validator(
            json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        )

    def test_unsupported_go_and_java_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "go.mod").write_text(
                "module example.com/svc\n\ngo 1.22\n\nrequire github.com/gin-gonic/gin v1.10.0\n",
                encoding="utf-8",
            )
            (root / "main.go").write_text(
                'package main\n\nimport "fmt"\n\nfunc main() {\n\tfmt.Println("hi")\n}\n',
                encoding="utf-8",
            )
            (root / "pom.xml").write_text(
                "<project><dependencies><dependency>"
                "<artifactId>spring-boot-starter-web</artifactId><version>3.3.0</version>"
                "</dependency></dependencies></project>\n",
                encoding="utf-8",
            )
            (root / "Main.java").write_text(
                "public class Main {\n  public static void main(String[] args) {}\n}\n",
                encoding="utf-8",
            )
            (root / "Dockerfile").write_text("FROM golang:1.22\n", encoding="utf-8")

            data = scan_repo(root)
            self.validator.validate(data)

            self.assertEqual(data["unsupported_languages"], ["go", "java"])
            go_sup = data["support"]["languages"]["go"]
            java_sup = data["support"]["languages"]["java"]
            self.assertEqual(go_sup["tier"], 1)
            self.assertEqual(go_sup["files"], 1)
            self.assertEqual(go_sup["loc"], 7)
            self.assertEqual(go_sup["adapters_used"], [])
            self.assertTrue(any("no adapter" in item["reason"] for item in go_sup["not_analyzed"]))

            self.assertEqual(java_sup["tier"], 1)
            self.assertEqual(java_sup["files"], 1)
            self.assertEqual(java_sup["adapters_used"], [])
            self.assertTrue(any("no adapter" in item["reason"] for item in java_sup["not_analyzed"]))

            pms = {pm["name"] for pm in data["stack"]["package_managers"]}
            self.assertEqual(pms, {"go", "maven"})
            ep_paths = {ep["path"]: ep["confidence"] for ep in data["entrypoints"]}
            self.assertEqual(ep_paths["main.go"], "inferred")
            self.assertEqual(ep_paths["Dockerfile"], "inferred")

            # Zero routes, models, or api_calls invented
            self.assertEqual(data["routes"], [])
            self.assertEqual(data["db_models"], [])
            self.assertEqual(data["api_calls"], [])

    def test_sample_app_reports_tier3_adapters(self) -> None:
        data = get_cached_scan(FIXTURE_1)
        self.validator.validate(data)
        self.assertEqual(data["unsupported_languages"], [])
        self.assertEqual(data["support"]["languages"]["python"]["tier"], 3)
        self.assertEqual(data["support"]["languages"]["python"]["adapters_used"], ["fastapi_sqlalchemy"])
        self.assertEqual(data["support"]["languages"]["typescript"]["tier"], 3)
        self.assertEqual(data["support"]["languages"]["typescript"]["adapters_used"], ["react_vite"])

    def test_tier1_additional_manifests_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "Cargo.toml").write_text('[package]\nname = "app"\n[dependencies]\nserde = "1.0"\n', encoding="utf-8")
            (root / "Gemfile").write_text('gem "rails", "~> 7.1"\n', encoding="utf-8")
            (root / "composer.json").write_text('{"require": {"laravel/framework": "^11.0"}}\n', encoding="utf-8")
            (root / "build.gradle").write_text('dependencies { implementation "org.springframework.boot:spring-boot:3.3.0" }\n', encoding="utf-8")
            (root / "App.csproj").write_text('<Project><ItemGroup><PackageReference Include="Newtonsoft.Json" Version="13.0.3" /></ItemGroup></Project>\n', encoding="utf-8")
            (root / "pubspec.yaml").write_text("name: app\ndependencies:\n  http: ^1.2.0\n", encoding="utf-8")

            data = scan_repo(root)
            self.validator.validate(data)
            pms = {pm["name"] for pm in data["stack"]["package_managers"]}
            self.assertEqual(pms, {"cargo", "bundler", "composer", "gradle", "nuget", "pub"})


if __name__ == "__main__":
    unittest.main()
