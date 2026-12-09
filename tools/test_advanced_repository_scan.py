import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from advanced_repository_scan import check_external_link, extract_links, resolve_internal_link, scan


class RepositoryScannerTests(unittest.TestCase):
    @patch("advanced_repository_scan.urllib.request.urlopen")
    def test_head_405_retries_with_get(self, urlopen):
        response = MagicMock()
        response.status = 200
        response.getcode.return_value = 200
        urlopen.side_effect = [
            urllib.error.HTTPError("https://example.com", 405, "Method Not Allowed", {}, None),
            MagicMock(__enter__=MagicMock(return_value=response)),
        ]

        self.assertEqual(check_external_link("https://example.com", 2.0), (True, "HTTP 200"))
        self.assertEqual([call.args[0].get_method() for call in urlopen.call_args_list], ["HEAD", "GET"])
        self.assertTrue(all(call.kwargs["timeout"] == 2.0 for call in urlopen.call_args_list))

    @patch("advanced_repository_scan.urllib.request.urlopen")
    def test_head_405_get_failure_is_broken(self, urlopen):
        for status in (404, 405):
            with self.subTest(status=status):
                urlopen.reset_mock()
                urlopen.side_effect = [
                    urllib.error.HTTPError("https://example.com", 405, "Method Not Allowed", {}, None),
                    urllib.error.HTTPError("https://example.com", status, "Error", {}, None),
                ]
                self.assertEqual(check_external_link("https://example.com", 1.0), (False, f"HTTP {status}"))
                self.assertEqual([call.args[0].get_method() for call in urlopen.call_args_list], ["HEAD", "GET"])

    @patch("advanced_repository_scan.urllib.request.urlopen")
    def test_head_405_get_network_error_is_broken(self, urlopen):
        urlopen.side_effect = [
            urllib.error.HTTPError("https://example.com", 405, "Method Not Allowed", {}, None),
            urllib.error.URLError("unreachable"),
        ]
        self.assertEqual(check_external_link("https://example.com", 1.0), (False, "network error: unreachable"))
        self.assertEqual([call.args[0].get_method() for call in urlopen.call_args_list], ["HEAD", "GET"])

    @patch("advanced_repository_scan.urllib.request.urlopen")
    def test_other_head_errors_are_not_retried(self, urlopen):
        for status, expected in ((404, (False, "HTTP 404")), (403, (True, "HTTP 403 (not treated as broken)"))):
            with self.subTest(status=status):
                urlopen.reset_mock()
                urlopen.side_effect = urllib.error.HTTPError("https://example.com", status, "Error", {}, None)
                self.assertEqual(check_external_link("https://example.com", 1.0), expected)
                self.assertEqual(urlopen.call_count, 1)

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
