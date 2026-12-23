import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from hamnet_hoip_bridge.config import DashboardConfig, load_dashboard
from hamnet_hoip_bridge.dashboard import CallLog, DashboardServer, serve_dashboard


class DashboardTests(unittest.TestCase):
    def test_disabled_by_default(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text("[gateway]\n")
            self.assertEqual(load_dashboard(path).mode, "off")
            path.write_text('[dashboard]\nmode="private"\n')
            self.assertEqual(load_dashboard(path).bind, "127.0.0.1")
        with patch.object(DashboardServer, "__init__") as init, serve_dashboard(None):
            init.assert_not_called()

    def test_network_and_limits(self):
        for settings in (dict(mode="public"), dict(mode="private", bind="0.0.0.0"),
                         dict(mode="hamnet"), dict(mode="hamnet", bind="44.130.1.10"),
                         dict(mode="hamnet", bind="44.130.1.10", allowed_network="0.0.0.0/0"),
                         dict(port=True), dict(port=65536), dict(history_limit=0),
                         dict(history_limit=1001), dict(show_destination="false")):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                DashboardConfig(**settings)
        cfg = DashboardConfig(mode="hamnet", bind="44.130.1.10", allowed_network="44.130.1.0/24")
        with patch.object(DashboardServer, "server_bind"), patch.object(DashboardServer, "server_activate"):
            with DashboardServer(CallLog(cfg, 2)) as server:
                self.assertEqual(server.server_address, (cfg.bind, cfg.port))
                self.assertTrue(server.verify_request(None, ("44.130.1.5", 321)))
                self.assertFalse(server.verify_request(None, ("44.130.2.5", 321)))

    def test_timing_and_retention(self):
        calls = CallLog(DashboardConfig(mode="private", history_limit=2), 2)
        with patch("hamnet_hoip_bridge.dashboard.time.monotonic") as clock:
            clock.return_value = 10
            first = calls.start("HOIP")
            second = calls.start("HAMNET")
            calls.update(first, "Calling", "12345678")
            clock.return_value = 15
            calls.update(first, "Connected")
            clock.return_value = 36
            calls.finish(first)
            clock.return_value = 60
            snap = calls.snapshot()
            self.assertNotIn("12345678", json.dumps(snap))
            row = snap["history"][0]
            self.assertEqual((row["elapsed"], row["talk"], row["status"]), (26, 21, "Completed"))
            self.assertEqual(snap["active"][0]["elapsed"], 50)
            calls.start("HOIP", busy=True)
            calls.finish(second)
            self.assertEqual([c["status"] for c in calls.snapshot()["history"]], ["Unanswered", "Busy"])

    def test_loopback_http(self):
        calls = CallLog(DashboardConfig(mode="private", show_destination=True), 2)
        calls.update(calls.start("HAMNET"), "Calling", "0316001")
        # Let the OS choose a free test port.
        calls.config = Mock(**{**vars(calls.config), "port": 0})
        with serve_dashboard(calls) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            client = HTTPConnection(*server.server_address, timeout=3)
            client.request("GET", "/api/calls", headers={"Host": "other.invalid"})
            self.assertEqual(client.getresponse().status, 403)
            client.close()
            for path in ("/", "/dashboard.js", "/dashboard.css", "/api/calls", "/config.toml"):
                client = HTTPConnection(*server.server_address, timeout=3)
                client.request("GET", path)
                response = client.getresponse()
                body = response.read()
                client.close()
                self.assertEqual(response.status, 404 if path == "/config.toml" else 200)
                if path == "/api/calls":
                    self.assertEqual(response.getheader("Cache-Control"), "no-store")
                    self.assertEqual(json.loads(body)["active"][0]["destination"], "0316001")
