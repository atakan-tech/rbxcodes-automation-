import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
for name in ("playwright", "playwright.sync_api"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["playwright.sync_api"].sync_playwright = lambda: None
if "requests" not in sys.modules:
    try:
        import requests  # noqa: F401
    except ImportError:
        sys.modules["requests"] = types.ModuleType("requests")

import website_check as wc  # noqa: E402


class FakeResponse:
    def __init__(self, body, status=200):
        self.status = status
        self._body = body

    def text(self):
        return self._body


class WebsiteCheckPrecursorTest(unittest.TestCase):
    def test_ignores_injected_cloudflare_scripts(self):
        body = ('<html><script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>'
                '<script src="/cdn-cgi/challenge-platform/h/b/scripts/precursor/main.js"></script>'
                '<script src="/cdn-cgi/challenge-platform/scripts/precursor/main.js"></script></html>')
        self.assertEqual(wc.check_response(FakeResponse(body)), body)

    def test_real_challenge_still_fails(self):
        for body in ("<title>Just a moment...</title>",
                     '<div id="cf-chl-widget"></div>',
                     '<script src="/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1"></script>',
                     '<script src="/cdn-cgi/challenge-platform/scripts/precursor/main.js"></script>'
                     '<script src="/cdn-cgi/challenge-platform/h/g/orchestrate/jsch/v1"></script>'):
            with self.assertRaises(AssertionError):
                wc.check_response(FakeResponse(body))

    def test_bad_status_or_missing_response_fails(self):
        with self.assertRaises(AssertionError):
            wc.check_response(FakeResponse("ok", status=500))
        with self.assertRaises(AssertionError):
            wc.check_response(None)


if __name__ == "__main__":
    unittest.main()
