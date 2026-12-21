"""Heartbeat: pinged on its own timer, not by check runs, and held back when the checks stall."""
import http.server
import threading
import time
import unittest

from support import reset, run


class _Counter(http.server.BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        type(self).hits += 1
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, *a):
        pass


class Heartbeat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), _Counter)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.m = reset()
        self.m.core.SECRETS["HEARTBEAT_URL"] = f"http://127.0.0.1:{self.server.server_port}/ping"
        self.i = self.m.integrations
        _Counter.hits = 0

    def tearDown(self):
        self.m.core.STATE.pop("heartbeat", None)

    def test_check_run_does_not_ping(self):
        run(self.m)
        self.assertEqual(_Counter.hits, 0, "the ping belongs to the timer, not to a check run")

    def test_timer_pings_while_checks_keep_their_rhythm(self):
        self.m.core.CFG["interval_seconds"] = 3600
        now = time.time()
        self.m.core.STATE["ran_at"] = now - 50 * 60          # hourly checks, last one 50 min ago: fine
        self.i.heartbeat_tick(now)
        self.assertEqual(_Counter.hits, 1)
        self.assertTrue(self.m.core.STATE["heartbeat"]["ok"])

    def test_timer_holds_back_when_checks_stall(self):
        self.m.core.CFG["interval_seconds"] = 3600
        now = time.time()
        self.m.core.STATE["ran_at"] = now - 2 * 3600 - 60    # two hourly runs missed
        self.i.heartbeat_tick(now)
        self.assertEqual(_Counter.hits, 0, "a stalled check loop must let Healthchecks.io raise the alarm")
        self.assertFalse(self.m.core.STATE["heartbeat"]["ok"])

    def test_short_interval_allows_at_least_15_minutes(self):
        self.m.core.CFG["interval_seconds"] = 300
        now = time.time()
        self.m.core.STATE["ran_at"] = now - 14 * 60
        self.assertTrue(self.i.checks_alive(now))
        self.m.core.STATE["ran_at"] = now - 16 * 60
        self.assertFalse(self.i.checks_alive(now))

    def test_first_run_still_due_after_start(self):
        now = time.time()
        self.m.core.STATE["ran_at"] = None
        self.m.core.RUNTIME["started_at"] = now - 60
        self.assertTrue(self.i.checks_alive(now))


if __name__ == "__main__":
    unittest.main()
