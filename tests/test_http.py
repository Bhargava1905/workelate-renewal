"""Exercise the actual local HTTP handler with the fictional pilot."""

from http.client import HTTPConnection
from http.server import HTTPServer
import json
from threading import Thread
import unittest
from urllib.parse import urlencode

from renewal.__main__ import DEFAULT_INPUT
from renewal.replay import ReplayService
from renewal.storage import Snapshot
from renewal.web import make_handler


def moment(time):
    return f"2026-12-14T{time}+05:30"


class HTTPReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        snapshot = Snapshot.from_folder(DEFAULT_INPUT)
        cls.addClassCleanup(snapshot.close)
        service = ReplayService(snapshot, DEFAULT_INPUT)
        cls.server = HTTPServer(("127.0.0.1", 0), make_handler(service))
        cls.addClassCleanup(cls.server.server_close)
        thread = Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 3)
        cls.addClassCleanup(cls.server.shutdown)

    def get(self, route, params=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            query = f"?{urlencode(params)}" if params else ""
            connection.request("GET", route + query, headers=headers or {})
            response = connection.getresponse()
            body = response.read().decode("utf-8")
            return response.status, response.getheader("Cache-Control"), body
        finally:
            connection.close()

    def test_assets_and_live_custom_clock(self):
        code, cache, html = self.get("/")
        self.assertEqual((code, cache), (200, "no-store"))
        self.assertIn('id="custom-time"', html)
        self.assertNotIn('placeholder=', html)
        self.assertNotIn('id="checkpoints"', html)
        self.assertIn('id="briefing"', html)
        self.assertEqual(self.get("/app.js")[0], 200)
        self.assertEqual(self.get("/app.css")[0], 200)
        opening = json.loads(self.get("/api/replay")[2])
        self.assertEqual(opening["at"], moment("16:12"))
        self.assertEqual(len(opening["checkpoints"]), 6)
        self.assertEqual(opening["financials"]["fleet_bps"], 800)
        code, _, custom = self.get("/api/replay", {"at": moment("16:28")})
        self.assertEqual(code, 200)
        state = json.loads(custom)
        self.assertEqual(state["owner_name"], "Nisha Paul")
        self.assertEqual(state["financials"]["recurring_bps"], 1000)
        self.assertEqual(state["deadline"]["remaining_seconds"], 32 * 60)

    def test_replay_api_rejects_viewer_override_and_future_comparison(self):
        self.assertEqual(self.get("/api/replay", {"viewer": "another-person"})[0], 400)
        self.assertEqual(self.get("/api/replay", {"at": moment("16:12"), "compare_to": moment("16:28")})[0], 400)
        self.assertEqual(self.get("/api/replay", headers={"Host": "external.example"})[0], 403)
        self.assertEqual(self.get("/pilot.jsonl")[0], 404)

    def test_duplicate_replay_endpoint_requires_visible_event(self):
        self.assertEqual(self.get("/api/duplicate", {"at": moment("16:12")})[0], 400)
        code, _, body = self.get("/api/duplicate", {"at": moment("16:24")})
        self.assertEqual(code, 200)
        proof = json.loads(body)
        self.assertTrue(proof["ledger_unchanged"])
        self.assertEqual((proof["previous_visible_reminders"], proof["visible_reminders"]), (1, 1))
