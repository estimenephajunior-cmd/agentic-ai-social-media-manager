from __future__ import annotations

import unittest
import base64
import time
from unittest.mock import MagicMock, patch

import requests
from pydantic import ValidationError

from backend.api.schemas.agent import AgentCreateRequest, AgentUpdateRequest
from backend.content_engine.providers.fallback_provider import FallbackProvider
from backend.media_engine.models import MediaGenerateRequest
from backend.media_engine.providers.openai_images import OpenAIImagesProvider
from backend.security.http import _PinnedAdapter, public_destination, safe_get
from backend.security.rate_limit import FixedWindowRateLimiter
from backend.topics.discovery import _extract_feed_links_from_html
from backend.video_engine.veo import VeoClient, VeoConfig


def dns(ip):
    return [(2, 1, 6, "", (ip, 443))]


class OutboundSecurityTests(unittest.TestCase):
    def test_total_download_deadline_also_bounds_resolution(self):
        def delayed_resolution(*args, **kwargs):
            time.sleep(0.25)
            return ('example.com', 443, '8.8.8.8')

        with patch('backend.security.http.public_destination', side_effect=delayed_resolution):
            start = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, 'deadline exceeded'):
                safe_get('https://example.com/file', timeout=0.02)
            self.assertLess(time.monotonic() - start, 0.2)

    def test_private_and_mixed_dns_are_rejected(self):
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1", "224.0.0.1"):
            with self.subTest(ip=ip), patch("backend.security.http.socket.getaddrinfo", return_value=dns(ip)):
                with self.assertRaises(RuntimeError):
                    public_destination("https://example.com/file")
        with patch("backend.security.http.socket.getaddrinfo", return_value=dns("8.8.8.8") + dns("10.0.0.1")):
            with self.assertRaises(RuntimeError):
                public_destination("https://example.com/file")

    def test_credentials_schemes_ports_and_provider_hosts_are_rejected(self):
        for url in ("file:///etc/passwd", "http://user:pass@example.com", "http://example.com:8080/",
                    "https://example.com\\@localhost/", "https://example.com/#secret"):
            with self.subTest(url=url), self.assertRaises(RuntimeError):
                public_destination(url)
        with self.assertRaises(RuntimeError):
            public_destination("https://attacker.invalid/", allowed_hosts={"generativelanguage.googleapis.com"})

    def test_adapter_pins_ip_but_preserves_tls_identity(self):
        adapter = _PinnedAdapter("example.com", 443, "8.8.8.8")
        request = requests.Request("GET", "https://example.com/path").prepare()
        pool = adapter.get_connection_with_tls_context(request, True)
        self.assertEqual(pool.host, "8.8.8.8")
        self.assertEqual(pool.assert_hostname, "example.com")
        self.assertEqual(pool.conn_kw["server_hostname"], "example.com")
        adapter.close()

    def test_redirect_to_private_address_is_blocked_before_second_request(self):
        response = MagicMock(status_code=302, headers={"location": "http://localhost/internal"})
        response.__enter__.return_value = response
        session = MagicMock()
        session.__enter__.return_value = session
        session.get.return_value = response
        with patch("backend.security.http.requests.Session", return_value=session), patch(
            "backend.security.http.socket.getaddrinfo", side_effect=[dns("8.8.8.8"), dns("127.0.0.1")]
        ):
            with self.assertRaises(RuntimeError):
                safe_get("https://example.com/")
        self.assertEqual(session.get.call_count, 1)

    def test_response_limit_is_enforced(self):
        response = MagicMock(status_code=200, headers={})
        response.__enter__.return_value = response
        response.iter_content.return_value = iter([b"123", b"456"])
        session = MagicMock()
        session.__enter__.return_value = session
        session.get.return_value = response
        with patch("backend.security.http.requests.Session", return_value=session), patch(
            "backend.security.http.socket.getaddrinfo", return_value=dns("8.8.8.8")
        ):
            with self.assertRaises(RuntimeError):
                safe_get("https://example.com/", max_bytes=4)

    def test_veo_rejects_external_operation_without_sending_key(self):
        with patch("backend.video_engine.veo.safe_get") as fetch:
            with self.assertRaises(RuntimeError):
                VeoClient(VeoConfig(api_key="fake", model="test")).get_operation(
                    operation_name="https://attacker.invalid/key"
                )
            fetch.assert_not_called()

    def test_veo_download_restricts_key_to_google(self):
        with patch("backend.security.http.socket.getaddrinfo") as resolve:
            with self.assertRaises(RuntimeError):
                VeoClient(VeoConfig(api_key="fake", model="test")).download_video(
                    video_uri="https://attacker.invalid/video.mp4"
                )
            resolve.assert_not_called()


class ContentValidationTests(unittest.TestCase):
    def test_mcp_transport_ambiguity_stays_uncertain(self):
        from backend.integrations.facebook.results import decode_result, FacebookAPIError
        with self.assertRaises(RuntimeError) as caught:
            decode_result({"ok": False, "ambiguous": True, "error": {"message": "Network error"}})
        self.assertNotIsInstance(caught.exception, FacebookAPIError)

    def test_image_provider_uses_generation_endpoint_and_decodes_bytes(self):
        response = MagicMock(status_code=200)
        response.json.return_value = {"data": [{"b64_json": base64.b64encode(b"image").decode()}]}
        with patch("backend.media_engine.providers.openai_images.requests.post", return_value=response) as post:
            result = OpenAIImagesProvider(api_key="fake", model="gpt-image-1").generate(prompt="test")
        self.assertEqual(result, b"image")
        self.assertEqual(post.call_args.args[0], "https://api.openai.com/v1/images/generations")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_image_provider_model_fallback_and_url_results(self):
        failure = MagicMock(status_code=404)
        failure.json.return_value = {"error": {"code": "model_not_found"}}
        success = MagicMock(status_code=200)
        success.json.return_value = {"data": [{"url": "https://example.com/image.png"}]}
        downloaded = MagicMock(content=b"image")
        with patch("backend.media_engine.providers.openai_images.requests.post", side_effect=[failure, success]), patch(
            "backend.media_engine.providers.openai_images.safe_get", return_value=downloaded
        ):
            result = OpenAIImagesProvider(api_key="fake", model="missing-model").generate(prompt="test")
        self.assertEqual(result, b"image")

    def test_invalid_agent_configuration_is_rejected(self):
        for payload in ({"posting_frequency": -1}, {"posting_frequency": 2.5}, {"tone": None},
                        {"content_mix": {"meme": float("nan")}}, {"status": "typo"},
                        {"posting_schedule": {"timezone": "not/a/timezone"}},
                        {"posting_schedule": {"type": "custom", "times": ["99:00"]}},
                        {"posting_schedule": {"type": "custom", "times": []}}):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                AgentUpdateRequest(**payload)

    def test_valid_partial_updates_and_custom_schedule(self):
        AgentUpdateRequest(tone="friendly")
        AgentCreateRequest(user_id=1, page_id=1, name="Example", posting_schedule={
            "type": "custom", "timezone": "America/New_York", "times": ["09:00", "17:00"]
        })

    def test_render_dimensions_are_bounded(self):
        for size in ("100000x100000", "-1x1024", "1024", "0x0"):
            with self.subTest(size=size), self.assertRaises(ValidationError):
                MediaGenerateRequest(agent_id=1, kind="meme", size=size)

    def test_timeout_and_connection_errors_try_the_next_provider(self):
        for failure in (requests.Timeout("timeout"), requests.ConnectionError("offline")):
            first, second = MagicMock(), MagicMock()
            first.generate_json.side_effect = failure
            second.generate_json.return_value = {"body": "success"}
            self.assertEqual(FallbackProvider([first, second]).generate_json(system_prompt="", user_prompt=""),
                             {"body": "success"})
            second.generate_json.assert_called_once()

    def test_auth_failure_does_not_fall_back(self):
        first, second = MagicMock(), MagicMock()
        first.generate_json.side_effect = RuntimeError("OpenAI auth error: 401")
        with self.assertRaises(RuntimeError):
            FallbackProvider([first, second]).generate_json(system_prompt="", user_prompt="")
        second.generate_json.assert_not_called()

    def test_rss_link_parsing(self):
        html = '''<link href='/custom.xml' type='application/rss+xml' rel='alternate'>
                  <LINK rel='alternate' type='application/atom+xml' href='/atom.xml'>'''
        self.assertEqual(_extract_feed_links_from_html(html, "https://example.com/"),
                         ["https://example.com/custom.xml", "https://example.com/atom.xml"])

    def test_rate_limit_expires_and_memory_is_bounded(self):
        limiter = FixedWindowRateLimiter(max_per_minute=1)
        with patch("backend.security.rate_limit.time.time", return_value=120):
            self.assertTrue(limiter.allow("client"))
            self.assertFalse(limiter.allow("client"))
        with patch("backend.security.rate_limit.time.time", return_value=180):
            self.assertTrue(limiter.allow("client"))
            for n in range(11000):
                limiter.allow(str(n))
            self.assertLessEqual(len(limiter._buckets), 10000)


if __name__ == "__main__":
    unittest.main()
