import tempfile
import unittest
from unittest.mock import MagicMock, patch
from types import ModuleType

from backend.browser_automation.playwright_capture import capture_screenshot
from config.settings import settings


class CaptureSecurityTests(unittest.TestCase):
    def test_every_page_uses_intercepted_context_and_javascript_is_disabled(self):
        manager = MagicMock()
        browser = manager.__enter__.return_value.chromium.launch.return_value
        context = browser.new_context.return_value
        fake_package = ModuleType("playwright")
        fake_api = ModuleType("playwright.sync_api")
        fake_api.sync_playwright = MagicMock(return_value=manager)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(settings, "media_local_dir", directory), patch("backend.browser_automation.playwright_capture._validate_url"), patch.dict("sys.modules", {"playwright": fake_package, "playwright.sync_api": fake_api}):
                capture_screenshot(url="https://example.com", agent_id=1, wait_ms=0)
        self.assertFalse(browser.new_context.call_args.kwargs["java_script_enabled"])
        self.assertEqual(context.route.call_args.args[0], "**/*")
        self.assertEqual(context.route_web_socket.call_args.args[0], "**/*")
        context.new_page.return_value.route.assert_not_called()


if __name__ == "__main__": unittest.main()
