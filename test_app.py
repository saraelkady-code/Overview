import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import app


class ReadingTests(unittest.TestCase):
    def test_cpu_uses_kernel_time_including_idle(self):
        self.assertIsNone(app.cpu_percent(None, (10, 20, 30)))
        self.assertEqual(app.cpu_percent((100, 200, 300), (120, 260, 340)), 80.0)
        self.assertIsNone(app.cpu_percent((100, 200, 300), (120, 200, 300)))

    def test_counter_reset_does_not_create_spike(self):
        self.assertIsNone(app.counter_rate(None, 100, 2))
        self.assertIsNone(app.counter_rate(200, 100, 2))
        self.assertIsNone(app.counter_rate(100, 200, 0))
        self.assertEqual(app.counter_rate(100, 200, 2), 50)

    def test_network_rates_and_interface_changes(self):
        monitor = app.Monitor()
        with patch.object(monitor, "read_interfaces", side_effect=[
            {1: (100, 200)}, {1: (300, 260)}, {2: (500, 300)}, {2: (400, 310)}
        ]), patch("app.time.monotonic", side_effect=[1, 3, 5, 7]):
            self.assertIsNone(monitor.read_network()["download"])
            self.assertEqual(monitor.read_network(), {"connected": True, "download": 100, "upload": 30})
            self.assertIsNone(monitor.read_network()["download"])
            self.assertIsNone(monitor.read_network()["download"])


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class FakeMonitor:
            def snapshot(self):
                return {"cpu": None, "memory": {"total": 123}}

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(FakeMonitor()))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        try:
            connection.request("GET", path, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_status_and_allowlisted_assets(self):
        status, body = self.request("/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"cpu": None, "memory": {"total": 123}})
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/app.py")[0], 404)

    def test_rejects_unexpected_host(self):
        self.assertEqual(self.request("/api/status", {"Host": "example.com"})[0], 403)

    def test_allows_github_pages_origin(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        try:
            connection.request(
                "GET", "/api/status", headers={"Origin": app.GITHUB_PAGES_ORIGIN}
            )
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("Access-Control-Allow-Origin"),
                             app.GITHUB_PAGES_ORIGIN)
            response.read()
        finally:
            connection.close()

    def test_allows_local_dashboard_origin(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        self.assertEqual(self.request(
            "/api/status", {"Origin": origin}
        )[0], 200)

    def test_handles_github_pages_preflight(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        try:
            connection.request(
                "OPTIONS", "/api/status",
                headers={
                    "Origin": app.GITHUB_PAGES_ORIGIN,
                    "Access-Control-Request-Method": "GET",
                },
            )
            response = connection.getresponse()
            self.assertEqual(response.status, 204)
            self.assertEqual(response.getheader("Access-Control-Allow-Origin"),
                             app.GITHUB_PAGES_ORIGIN)
            self.assertIn("GET", response.getheader("Access-Control-Allow-Methods"))
            response.read()
        finally:
            connection.close()

    def test_rejects_other_browser_origins(self):
        self.assertEqual(self.request(
            "/api/status", {"Origin": "https://example.com"}
        )[0], 403)


if __name__ == "__main__":
    unittest.main()
