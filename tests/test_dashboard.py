"""1.2.0: the Overview dashboard. Lab Doctor keeps a small sample every 10 minutes (problems, the test download,
node CPU and memory) for 90 days, and reads backups and problems over time from files it already keeps."""
import datetime
import json
import os
import tempfile
import time
import unittest

from support import ld

DAY = 86400


class FakePVE:
    def __init__(self, nodes):
        self.nodes = nodes

    def get(self, path):
        assert path == "/cluster/resources?type=node"
        return self.nodes


class Dashboard(unittest.TestCase):
    def setUp(self):
        self.m = ld().metrics
        self.dir = tempfile.mkdtemp(prefix="ld-dash-")
        self.saved = (self.m.FILE, self.m.DATA_DIR, dict(self.m._LAST), dict(self.m.SPEED_CACHE), self.m.RUNTIME.get("one_shot"))
        self.m.FILE = os.path.join(self.dir, "metrics.jsonl")
        self.m.DATA_DIR = self.dir
        self.m._LAST.update(t=0, speed_at=0, pruned=time.time())
        self.m.RUNTIME["one_shot"] = False
        self.interval = self.m.CFG.get("interval_seconds")
        self.m.CFG["interval_seconds"] = 300          # a check every 5 minutes, the default
        self.now = time.time()

    def tearDown(self):
        self.m.FILE, self.m.DATA_DIR = self.saved[0], self.saved[1]
        self.m._LAST.clear(), self.m._LAST.update(self.saved[2])
        self.m.SPEED_CACHE.clear(), self.m.SPEED_CACHE.update(self.saved[3])
        self.m.RUNTIME["one_shot"] = self.saved[4]
        if self.interval is None:
            self.m.CFG.pop("interval_seconds", None)
        else:
            self.m.CFG["interval_seconds"] = self.interval

    def test_a_sample_counts_problems_like_the_page(self):
        results = [{"level": "crit"}, {"level": "warn"}, {"level": "warn", "root": "node.offline.n1"},
                   {"level": "warn", "dismissed": {"at": 1}}, {"level": "ok"}, {"level": "update"}]
        nodes = [{"node": "n1", "status": "online", "cpu": 0.123, "mem": 4, "maxmem": 16},
                 {"node": "n2", "status": "offline"}]
        self.assertTrue(self.m.record(results, FakePVE(nodes), now=self.now))
        s = self.m.read()[0]
        self.assertEqual((s["crit"], s["warn"]), (1, 1), "caused-by and dismissed problems are not counted")
        self.assertEqual(s["nodes"], {"n1": [12, 25], "n2": None})

    def test_samples_at_most_every_10_minutes(self):
        self.assertTrue(self.m.record([], None, now=self.now))
        self.assertFalse(self.m.record([], None, now=self.now + 300))
        self.assertTrue(self.m.record([], None, now=self.now + 600))
        self.assertEqual(len(self.m.read()), 2)

    def test_a_test_download_is_kept_once(self):
        self.m.SPEED_CACHE.update(at=self.now, kbps=2048.4, error=None)
        self.m.record([], None, now=self.now)
        self.m.record([], None, now=self.now + 600)
        self.assertEqual([s.get("kbps") for s in self.m.read()], [2048, None])

    def test_one_time_runs_keep_nothing(self):
        self.m.RUNTIME["one_shot"] = True
        self.assertFalse(self.m.record([], None, now=self.now))
        self.assertEqual(self.m.read(), [])

    def test_old_samples_go_after_90_days_and_a_broken_line_is_skipped(self):
        with open(self.m.FILE, "w") as f:
            f.write(json.dumps({"t": self.now - 100 * DAY}) + "\n" + '{"t": 12' + "\n")
        self.m._LAST["pruned"] = 0
        self.m.record([], None, now=self.now)
        self.assertEqual([s["t"] for s in self.m.read()], [int(self.now)])

    def test_uptime_shows_the_days_lab_doctor_was_off(self):
        midnight = datetime.datetime.fromtimestamp(self.now).replace(hour=0, minute=0, second=0, microsecond=0)
        two_days_ago = (midnight - datetime.timedelta(days=2)).timestamp()
        samples = [{"t": two_days_ago + i * 600} for i in range(144)]            # all day
        samples += [{"t": two_days_ago + DAY + i * 600} for i in range(72)]      # half of yesterday
        up = self.m.uptime(samples, two_days_ago + 2 * DAY + 1)                   # just after midnight today
        days = {d["d"]: d["pct"] for d in up["days"]}
        self.assertEqual(days[(midnight - datetime.timedelta(days=2)).strftime("%Y-%m-%d")], 100)
        self.assertAlmostEqual(days[(midnight - datetime.timedelta(days=1)).strftime("%Y-%m-%d")], 50, delta=1)
        self.assertIsNone(days[(midnight - datetime.timedelta(days=5)).strftime("%Y-%m-%d")], "before it was installed")
        self.assertEqual(len(up["days"]), 30)

    def test_uptime_is_full_when_samples_come_a_bit_late(self):
        midnight = datetime.datetime.fromtimestamp(self.now).replace(hour=0, minute=0, second=0, microsecond=0)
        start = (midnight - datetime.timedelta(days=1)).timestamp()
        samples = [{"t": start + i * 635} for i in range(140)]          # a check run every 5 min, each taking a while
        up = self.m.uptime(samples, start + DAY - 1)
        self.assertEqual(up["days"][-1]["pct"], 100)

    def test_a_failed_backup_is_never_cut_off(self):
        lc = ld().backuplog
        saved = lc.CACHE_FILE
        lc.CACHE_FILE = os.path.join(self.dir, "backup_logs.json")
        try:
            guests = [{"vmid": 100 + i, "ok": True, "size": (i + 1) * 1000, "secs": 5} for i in range(20)]
            guests.append({"vmid": 199, "ok": False, "size": 0, "secs": 0})
            with open(lc.CACHE_FILE, "w") as f:
                json.dump({"UPID:x": {"node": "n1", "start": 1, "end": 2, "guests": guests}}, f)
            rows, more = self.m.latest_backups()
        finally:
            lc.CACHE_FILE = saved
        self.assertEqual(rows[0]["vmid"], 199)
        self.assertEqual((len(rows), more), (12, 9))

    def test_problems_per_day_come_from_the_event_log(self):
        today = datetime.date.fromtimestamp(self.now).isoformat()
        with open(os.path.join(self.dir, "events.log"), "w") as f:
            f.write(f"{today} 10:00:00 PROBLEM [warn] Disk full\n{today} 11:00:00 PROBLEM [crit] Node down\n"
                    f"{today} 11:30:00 CLEARED [crit] Node down\n2001-01-01 00:00:00 PROBLEM [warn] long ago\n")
        days = self.m.problems_per_day(self.now)
        self.assertEqual(len(days), 14)
        self.assertEqual(days[-1], {"d": today, "warn": 1, "crit": 1})

    def test_the_dashboard_answer_has_every_chart(self):
        self.m.record([], FakePVE([{"node": "n1", "status": "online", "cpu": 0.5, "mem": 1, "maxmem": 2}]), now=self.now - 60)
        d = self.m.dashboard(now=self.now)
        for key in ("uptime", "speed", "speed_warn", "nodes", "problems", "backups", "backups_more", "since"):
            self.assertIn(key, d)
        self.assertEqual(d["nodes"]["n1"][0][1:], [50, 50])


class DashboardPage(unittest.TestCase):
    def test_page_has_the_dashboard_ticker_and_its_switch(self):
        page = ld().web.PAGE
        for part in ("/api/dashboard", 'id="ticker"', "prefers-reduced-motion", "Show the numbers", "Show the moving strip"):
            self.assertIn(part, page)
        self.assertNotIn("innerHTML", page.split("// ---- Overview dashboard")[1].split("function render(")[0],
                         "chart and ticker text is set as text, never as HTML")
        self.assertIn("ticker", ld().settings.SETTINGS_FIELDS)


if __name__ == "__main__":
    unittest.main()
