"""Checks against the fake lab: normal state, node down, Proxmox API down or broken, resources, storage,
services, backups. Every check must keep the run alive and say something useful."""
import time
import unittest

from support import lab, reset, run


class Checks(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_normal_run_finds_known_problems(self):
        f = run(self.m)
        self.assertEqual(f["node.offline.n2"]["level"], "crit")
        self.assertEqual(f["guest.stopped.102"]["level"], "warn")
        self.assertNotIn("guest.stopped.201", f, "a guest not set to start on boot is not a problem")
        self.assertEqual(f["svc.WebApp"]["level"], "ok")
        self.assertEqual(f["svc.Fixed"]["level"], "warn")
        self.assertIn("backup.recent", f)

    def test_node_down_hides_its_guests_and_resources(self):
        lab().scenario["nodes"][0]["status"] = "offline"
        f = run(self.m)
        self.assertEqual(f["node.offline.n1"]["level"], "crit")
        self.assertNotIn("guest.stopped.102", f, "guests on an offline node are covered by the node problem")
        self.assertNotIn("node.n1.ram", f)

    def test_proxmox_api_down_keeps_running(self):
        lab().scenario["down"] = True
        f = run(self.m)
        self.assertTrue(any(k.startswith("err.") for k in f), "an API failure must be reported, not crash the run")
        self.assertFalse(self.m.core.STATE["running"])
        self.assertIsNotNone(self.m.core.STATE["ran_at"])

    def test_proxmox_api_malformed_keeps_running(self):
        lab().scenario["malformed"] = True
        f = run(self.m)
        self.assertTrue(any(k.startswith("err.") for k in f))
        self.assertFalse(self.m.core.STATE["running"])

    def test_quorum_lost_is_critical(self):
        lab().scenario["cluster"]["quorate"] = 0
        f = run(self.m)
        self.assertTrue(any(v["level"] == "crit" and k.startswith("cluster.") for k, v in f.items()))

    def test_memory_levels(self):
        st = lab().scenario["node_status"]["n1"]["memory"]
        st["used"] = int(st["total"] * 0.5)
        self.assertNotIn("node.n1.ram", run(self.m))
        st["used"] = int(st["total"] * 0.92)
        self.assertEqual(run(self.m)["node.n1.ram"]["level"], "warn")
        st["used"] = int(st["total"] * 0.98)
        self.assertEqual(run(self.m)["node.n1.ram"]["level"], "crit")

    def test_swap_load_and_disk_wait(self):
        ns = lab().scenario["node_status"]["n1"]
        ns["swap"] = {"total": 2 * 2**30, "used": int(1.5 * 2**30)}
        ns["loadavg"] = ["9", "9", "9"]
        ns["wait"] = 0.5
        f = run(self.m)
        for fid in ("node.n1.swap", "node.n1.load", "node.n1.iowait"):
            self.assertEqual(f[fid]["level"], "warn", fid)

    def test_storage_fullness(self):
        s = lab().scenario["storage"][0]
        s["disk"] = 50
        self.assertNotIn("storage.full.local.n1", run(self.m))
        s["disk"] = 96
        self.assertEqual(run(self.m)["storage.full.local.n1"]["level"], "crit")

    def test_shared_storage_counted_once(self):
        lab().scenario["storage"].append({"storage": "nas", "node": "n2", "status": "available", "disk": 99, "maxdisk": 100})
        lab().scenario["nodes"][1]["status"] = "online"
        lab().scenario["storage"][1]["disk"] = 99
        f = run(self.m)
        self.assertEqual(len([k for k in f if k.startswith("storage.full.nas")]), 1)

    def test_backups_old_and_missing(self):
        lab().scenario["backups"]["n1"] = [{"starttime": int(time.time()) - 20 * 86400, "status": "OK"}]
        self.assertIn("backup.old", run(self.m))
        lab().scenario["backups"]["n1"] = []
        self.assertIn("backup.none", run(self.m))

    def test_check_groups_can_be_switched_off(self):
        self.m = reset({"checks": {"resources": False, "internet": False, "router_dns": False, "pihole": False,
                                   "nas": False, "versions": False, "arr_health": False}})
        f = run(self.m)
        self.assertFalse(any(k.startswith(("node.n1.", "storage.full")) for k in f))



class NewCheckTimeAppliesRightAway(unittest.TestCase):
    def test_shorter_interval_ends_the_current_wait(self):
        import threading
        m = reset({"interval_seconds": 3600})
        calls = []
        real = m.runner.run_checks

        def fake():
            calls.append(time.time())
            if len(calls) >= 2:
                raise SystemExit                       # ends the scheduler thread for good
            with m.core.LOCK:
                m.core.STATE["ran_at"] = time.time()
        m.runner.run_checks = fake
        t = threading.Thread(target=m.runner.scheduler, daemon=True)
        try:
            t.start()
            time.sleep(1)
            self.assertEqual(len(calls), 1)            # first run, then a one-hour wait
            m.core.CFG["interval_seconds"] = 1         # as if saved in Settings
            deadline = time.time() + 15
            while len(calls) < 2 and time.time() < deadline:
                time.sleep(0.2)
            self.assertGreaterEqual(len(calls), 2, "the new time must apply without waiting the old hour")
            t.join(5)
            self.assertFalse(t.is_alive())
        finally:
            m.runner.run_checks = real

if __name__ == "__main__":
    unittest.main()


class UpdateNotesAndTiming(unittest.TestCase):
    def test_note_is_saved_cleaned_and_shown(self):
        m = reset()
        m.settings.apply_settings({"update_notes": {" Immich ": {"steps": "Back up first.\r\n", "commands": "cd /opt/immich  \r\ndocker compose pull\n"}}}, "test")
        self.assertEqual(m.core.CFG["update_notes"], {"Immich": {"steps": "Back up first.", "commands": "cd /opt/immich\ndocker compose pull"}})
        self.assertIn("Immich", m.web.report()["update_notes"])      # the Updates tab gets it

    def test_empty_note_is_removed_and_limits_hold(self):
        m = reset()
        m.settings.apply_settings({"update_notes": {"Immich": {"steps": "x", "commands": ""}}}, "test")
        m.settings.apply_settings({"update_notes": {"Immich": {"steps": " ", "commands": ""}}}, "test")
        self.assertEqual(m.core.CFG["update_notes"], {})
        for bad in ({"Immich": {"steps": "x" * 3001}}, {"": {"steps": "x"}}, ["not", "a", "dict"]):
            with self.assertRaises(ValueError):
                m.settings.apply_settings({"update_notes": bad}, "test")

    def test_update_check_interval(self):
        m = reset()
        m.settings.apply_settings({"version_interval_seconds": 3600}, "test")
        self.assertEqual(m.core.CFG["version_interval_seconds"], 3600)
        for bad in (60, 10 ** 7):
            with self.assertRaises(ValueError):
                m.settings.apply_settings({"version_interval_seconds": bad}, "test")
