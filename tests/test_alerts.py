"""Alerts: debounce, all-clear, dismiss and maintenance silence, approve button on fixable problems."""
import time
import unittest

from support import lab, reset, run


def titles():
    time.sleep(0.2)
    return [a["title"] for a in lab().alerts]


class Alerts(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_one_bad_check_does_not_alert_two_do(self):
        run(self.m)
        self.assertEqual(titles(), [], "a single bad check must not alert")
        run(self.m)
        self.assertEqual(len(titles()), 1)
        self.assertIn("homelab problems", titles()[0])
        run(self.m)
        self.assertEqual(len(titles()), 1, "no repeat within the cooldown")

    def test_alert_offers_the_fix_button(self):
        run(self.m)
        run(self.m)
        self.assertIn("approve_url", lab().alerts[0])
        self.assertIn("/approve/", lab().alerts[0]["approve_url"])

    def test_all_clear_after_two_good_checks(self):
        self.m = reset({"services": [{"name": "Fixed", "ip": "127.0.0.1", "port": 9, "path": "/"}]})
        sc = lab().scenario
        sc["nodes"] = sc["nodes"][:1]
        sc["guests"] = [g for g in sc["guests"] if g["vmid"] != 102]
        sc["node_status"]["n1"]["memory"]["used"] = 0
        sc["storage"][0]["disk"] = 10
        run(self.m)
        run(self.m)
        self.assertEqual(len(titles()), 1)
        self.m.core.CFG["services"] = []
        run(self.m)
        self.assertEqual(len(titles()), 1, "one good check is not yet an all-clear")
        run(self.m)
        self.assertTrue(titles()[-1].startswith("🟢"), titles())

    def test_dismissed_problem_sends_nothing(self):
        run(self.m)
        for fid in [f["id"] for f in self.m.core.STATE["findings"] if f["level"] in ("warn", "crit")]:
            self.m.incidents.dismiss(fid, "test")
        run(self.m)
        run(self.m)
        self.assertEqual(titles(), [])

    def test_maintenance_silences_and_resumes(self):
        w = self.m.incidents.start_maint("all", "", 30, "test", "test")
        run(self.m)
        run(self.m)
        self.assertEqual(titles(), [], "nothing is sent during maintenance")
        self.m.incidents.end_maint(w["id"], "test")
        run(self.m)
        run(self.m)
        self.assertEqual(len(titles()), 1, "problems still there after maintenance alert as usual")

    def test_maintenance_window_ends_by_itself(self):
        w = self.m.incidents.start_maint("node", "n1", 30, "", "test")
        items = self.m.incidents.load_maint()
        items[0]["until"] = time.time() - 1
        self.m.incidents.save_maint(items)
        self.assertEqual(self.m.incidents.active_maint(), [])
        self.assertTrue(w["id"])

    def test_maintenance_rejects_bad_input(self):
        for args in (("group", "nope", 30), ("all", "", 2), ("all", "", 2000), ("node", "../x", 30), ("x", "", 30)):
            with self.assertRaises(ValueError):
                self.m.incidents.start_maint(*args, "", "test")


if __name__ == "__main__":
    unittest.main()
