import http.client
import json
import threading
import unittest
from unittest.mock import patch

from probe import Measurement, MihomoController, ProbeError
import receiver


class MihomoControllerTests(unittest.TestCase):
    def test_refuses_production_group(self):
        controller = MihomoController("http://mihomo:9090")
        with self.assertRaisesRegex(ProbeError, "must contain 测速"):
            controller.get_selector("📦 115")

    def test_requires_selector_group(self):
        controller = MihomoController("http://mihomo:9090")
        with patch.object(controller, "request", return_value={"type": "URLTest", "all": ["node"]}):
            with self.assertRaisesRegex(ProbeError, "not a selector"):
                controller.get_selector("测速-大陆")

    def test_selector_is_read_from_controller(self):
        controller = MihomoController("http://mihomo:9090")
        with patch.object(controller, "request", return_value={"type": "Selector", "now": "node-a", "all": ["node-a"]}) as request:
            group = controller.get_selector("测速-大陆")
        self.assertEqual(group["now"], "node-a")
        request.assert_called_once_with("GET", "/proxies/%E6%B5%8B%E9%80%9F-%E5%A4%A7%E9%99%86")

    def test_selection_uses_put_api(self):
        controller = MihomoController("http://mihomo:9090")
        with patch.object(controller, "request") as request:
            controller.select("测速-大陆", "node-a")
        request.assert_called_once_with("PUT", "/proxies/%E6%B5%8B%E9%80%9F-%E5%A4%A7%E9%99%86", {"name": "node-a"})


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.old_token = receiver.TOKEN
        self.old_max = receiver.MAX_BYTES
        receiver.TOKEN = "test-secret"
        receiver.MAX_BYTES = 1024
        self.server = receiver.ThreadingHTTPServer(("127.0.0.1", 0), receiver.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        receiver.TOKEN = self.old_token
        receiver.MAX_BYTES = self.old_max

    def request(self, token: str, body: bytes):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        connection.request("POST", "/v1/upload", body=body, headers={"Authorization": f"Bearer {token}"})
        response = connection.getresponse()
        result = (response.status, response.read())
        connection.close()
        return result

    def test_receiver_discards_authenticated_body_and_returns_count(self):
        status, body = self.request("test-secret", b"test-payload")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"received_bytes": 12})

    def test_receiver_rejects_wrong_token(self):
        status, _ = self.request("wrong", b"test")
        self.assertEqual(status, 401)


class MeasurementTests(unittest.TestCase):
    def test_mbps_uses_binary_mib_payload_and_decimal_megabits(self):
        measured = Measurement("node", 32, 8)
        self.assertAlmostEqual(measured.mbps, 33.554432)


if __name__ == "__main__":
    unittest.main()
