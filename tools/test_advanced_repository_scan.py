import tempfile
import unittest
from pathlib import Path

from advanced_repository_scan import extract_links, resolve_internal_link, scan


class RepositoryScannerTests(unittest.TestCase):
    def test_extracts_markdown_html_and_external_links(self):
        text = (
            "[guide](docs/guide.md)\n"
            '<a href="https://example.com">Example</a>\n'
            "https://example.org/page"
        )
        links = extract_links(text)
        self.assertIn("docs/guide.md", links)
        self.assertIn("https://example.com", links)
        self.assertIn("https://example.org/page", links)

    def test_detects_missing_internal_link(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "README.md"
            source.write_text("[missing](missing.md)\n", encoding="utf-8")
            report = scan(root, timeout=1.0, external=False)
            self.assertEqual(report["broken_count"], 1)
            self.assertEqual(report["findings"][0]["target"], "missing.md")

    def test_accepts_existing_relative_link(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "README.md"
            (root / "guide.md").write_text("# Guide\n", encoding="utf-8")
            ok, detail = resolve_internal_link(root, source, "guide.md")
            self.assertTrue(ok)
            self.assertEqual(detail, "guide.md")


if __name__ == "__main__":
    unittest.main()
