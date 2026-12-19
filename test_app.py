import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import app
import gpu_adapters


class ReadingTests(unittest.TestCase):
    def test_only_excludes_indirect_adapters_without_render_support(self):
        self.assertTrue(gpu_adapters.is_indirect_display_only(0x40))
        self.assertFalse(gpu_adapters.is_indirect_display_only(0x41))
        self.assertFalse(gpu_adapters.is_indirect_display_only(0x00))

    def test_cpu_uses_kernel_time_including_idle(self):
        self.assertIsNone(app.cpu_percent(None, (10, 20, 30)))
        self.assertEqual(app.cpu_percent((100, 200, 300), (120, 260, 340)), 80.0)
        self.assertIsNone(app.cpu_percent((100, 200, 300), (120, 200, 300)))

    def test_counter_reset_does_not_create_spike(self):
        self.assertIsNone(app.counter_rate(None, 100, 2))
        self.assertIsNone(app.counter_rate(200, 100, 2))
        self.assertIsNone(app.counter_rate(100, 200, 0))
        self.assertEqual(app.counter_rate(100, 200, 2), 50)

    def test_gpu_readings_are_matched_by_adapter_id(self):
        adapters = [{"id": "A", "name": "First"}, {"id": "B", "name": "Second"},
                    {"id": "C", "name": "No counter"}]
        result = app.combine_gpu_readings(adapters, {
            "A": {"3d": {"name": "3D", "usage": 34.54},
                  "copy": {"name": "Copy", "usage": 9}},
            "B": {"3d": {"name": "3D", "usage": 115}},
        })
        self.assertEqual(result[0]["engines"], [
            {"id": "3d", "name": "3D", "usage": 34.5},
            {"id": "copy", "name": "Copy", "usage": 9},
        ])
        self.assertEqual(result[1]["engines"][0]["usage"], 100.0)
        self.assertEqual(result[2]["engines"], [])
        self.assertEqual([gpu["name"] for gpu in result], ["First", "Second", "No counter"])

    def test_gpu_nonfinite_counter_is_unavailable(self):
        result = app.combine_gpu_readings(
            [{"id": "A"}], {"A": {"3d": {"name": "3D", "usage": float("nan")}}}
        )
        self.assertIsNone(result[0]["engines"][0]["usage"])

    def test_gpu_counters_sum_processes_without_combining_engines_or_adapters(self):
        fixture = r"""
function Get-CimInstance {
    @(
        [pscustomobject]@{Name='pid_1_luid_0x00000000_0x00000001_phys_0_eng_0_engtype_3D'; UtilizationPercentage=12}
        [pscustomobject]@{Name='pid_2_luid_0x00000000_0x00000001_phys_0_eng_0_engtype_3D'; UtilizationPercentage=15}
        [pscustomobject]@{Name='pid_1_luid_0x00000000_0x00000001_phys_0_eng_1_engtype_Copy'; UtilizationPercentage=7}
        [pscustomobject]@{Name='pid_1_luid_0x00000000_0x00000002_phys_0_eng_0_engtype_3D'; UtilizationPercentage=31}
    )
}
"""
        engines = app.powershell_json(fixture + app.GPU_SCRIPT)["engines"]
        first = engines["00000000_00000001"]
        second = engines["00000000_00000002"]
        self.assertEqual(first["phys_0_eng_0"], {"name": "3D", "usage": 27})
        self.assertEqual(first["phys_0_eng_1"], {"name": "Copy", "usage": 7})
        self.assertEqual(second["phys_0_eng_0"], {"name": "3D", "usage": 31})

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

    def test_file_dashboard_can_detect_monitor_without_exposing_readings(self):
        status, body = self.request("/monitor-ready.js")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"window.overviewMonitorReady = true;")
        self.assertEqual(self.request("/api/status", {"Origin": "null"})[0], 403)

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


class AutostartTests(unittest.TestCase):
    def test_shortcut_runs_pythonw_hidden_with_quoted_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            python = Path(directory) / "Python's" / "python.exe"
            python.parent.mkdir()
            python.with_name("pythonw.exe").touch()
            with patch.object(app.sys, "executable", str(python)), \
                 patch.dict(os.environ, {"APPDATA": directory}), \
                 patch("app.subprocess.run") as run:
                app.install_autostart()
        script = run.call_args.args[0][-1]
        self.assertIn("pythonw.exe", script)
        self.assertIn("--background", script)
        self.assertIn("Python''s", script)
        self.assertIn("Overview.lnk", script)


class TaskbarIconTests(unittest.TestCase):
    def test_windows_icon_contains_taskbar_sizes(self):
        icon = (Path(__file__).resolve().parent / "overview.ico").read_bytes()
        self.assertEqual(icon[:4], b"\x00\x00\x01\x00")
        count = int.from_bytes(icon[4:6], "little")
        sizes = set()
        for index in range(count):
            entry = 6 + index * 16
            width = icon[entry] or 256
            height = icon[entry + 1] or 256
            sizes.add((width, height))
        self.assertIn((16, 16), sizes)
        self.assertIn((32, 32), sizes)


if __name__ == "__main__":
    unittest.main()
