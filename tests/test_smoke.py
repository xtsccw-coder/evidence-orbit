import json
import pathlib
import subprocess
import sys
import unittest
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PublicPackageSmokeTest(unittest.TestCase):
    def run_python(self, *args):
        return subprocess.run(
            [sys.executable, *args],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_public_state_files_are_valid_json(self):
        for relative in (
            "data/events.json",
            "data/sources.json",
            "data/candidates.json",
            "checkpoints/checkpoint_final.json",
            "site/data/site_data.json",
            "llm_config.example.json",
        ):
            with self.subTest(relative=relative):
                json.loads((ROOT / relative).read_text(encoding="utf-8"))

    def test_build_site(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.run_python("build_site.py", "--out-dir", temp)
            self.assertTrue((pathlib.Path(temp) / "site_data.json").exists())
            self.assertTrue((pathlib.Path(temp) / "site_data.js").exists())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((ROOT / "site/data/site_data.json").is_file())
        self.assertTrue((ROOT / "site/data/site_data.js").is_file())

    def test_no_private_path_in_public_text(self):
        blocked = ("Z:\\private-example\\", "C:\\Users\\", "llm_config.local.json")
        text_extensions = {".py", ".pyw", ".md", ".json", ".js", ".css", ".html", ".sh", ".yml"}
        for path in ROOT.rglob("*"):
            if any(name in path.relative_to(ROOT).parts for name in (".git", ".venv", "dist", "build", "logs")):
                continue
            if path.is_file() and path.suffix.lower() in text_extensions:
                text = path.read_text(encoding="utf-8", errors="ignore")
                for marker in blocked[:2]:
                    self.assertNotIn(marker, text, f"private path leaked in {path}")


if __name__ == "__main__":
    unittest.main()
