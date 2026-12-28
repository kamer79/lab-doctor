"""Root-cause correlation and incidents (0.9.16): one card and one alert for a cause and what it affects,
incidents from detected to resolved, and a fix that counts only when the service answers again."""
import unittest

from support import lab, reset, run

# A NAS serves a share; a node mount and a shared storage come from it; containers use them; services run in them.
MAP = {"links": [
    {"from": "guest:101", "to": "node:n1"}, {"from": "guest:102", "to": "node:n1"}, {"from": "guest:103", "to": "node:n2"},
    {"from": "guest:101", "to": "storage:media"}, {"from": "storage:media", "to": "nas:MyNAS"},
    {"from": "guest:102", "to": "folder:n1:/mnt/dl"}, {"from": "folder:n1:/mnt/dl", "to": "nas:MyNAS"},
    {"from": "svc:Jellyfin", "to": "guest:101"}, {"from": "svc:Sonarr", "to": "guest:102"},
    {"from": "svc:Immich", "to": "guest:103"}]}


def F(m, fid, level, title):
    return m.core.finding(fid, level, title)


class Correlation(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_nas_down_takes_its_storage_and_services_with_it(self):
        m = self.m
        res = [F(m, "nas.MyNAS", "crit", "MyNAS is not answering"),
               F(m, "storage.media", "crit", "Storage 'media' not available"),
               F(m, "svc.Jellyfin", "warn", "Jellyfin not answering"),
               F(m, "svc.Sonarr", "warn", "Sonarr not answering"),
               F(m, "svc.Immich", "warn", "Immich not answering")]
        tops = m.rootcause.correlate(res, MAP)
        by = {f["id"]: f for f in res}
        self.assertEqual({f["id"] for f in tops}, {"nas.MyNAS", "svc.Immich"}, "Immich has nothing to do with the NAS")
        for fid in ("storage.media", "svc.Jellyfin", "svc.Sonarr"):
            self.assertEqual(by[fid]["root"], "nas.MyNAS", fid)
        self.assertEqual({a["id"] for a in by["nas.MyNAS"]["affects"]}, {"storage.media", "svc.Jellyfin", "svc.Sonarr"})

    def test_nas_down_explains_backups_that_failed_on_its_storage(self):
        m = self.m
        res = [F(m, "nas.MyNAS", "crit", "MyNAS is not answering"),
               F(m, "backup.guests.failed.media", "warn", "The last backup of 2 guests to 'media' failed"),
               F(m, "backup.guests.failed.local", "warn", "The last backup of 1 guest to 'local' failed")]
        tops = m.rootcause.correlate(res, MAP)
        by = {f["id"]: f for f in res}
        self.assertEqual(by["backup.guests.failed.media"]["root"], "nas.MyNAS")
        self.assertIn("backup.guests.failed.local", {f["id"] for f in tops}, "a storage not on the NAS stays its own card")

    def test_a_stopped_container_explains_its_service(self):
        m = self.m
        res = [F(m, "guest.stopped.103", "warn", "LXC 103 immich is stopped"), F(m, "svc.Immich", "warn", "Immich not answering")]
        m.rootcause.correlate(res, MAP)
        self.assertEqual(res[1]["root"], "guest.stopped.103")

    def test_a_nas_outage_does_not_explain_a_stopped_container(self):
        m = self.m
        res = [F(m, "nas.MyNAS", "crit", "MyNAS is not answering"), F(m, "guest.stopped.102", "warn", "LXC 102 is stopped")]
        m.rootcause.correlate(res, MAP)
        self.assertNotIn("root", res[1])
        res = [F(m, "node.offline.n1", "crit", "Node n1 is offline"), F(m, "guest.stopped.102", "warn", "LXC 102 is stopped")]
        m.rootcause.correlate(res, MAP)
        self.assertEqual(res[1]["root"], "node.offline.n1", "but its node going down does")

    def test_dismissed_or_maintenance_problems_are_not_roots(self):
        m = self.m
        nas = F(m, "nas.MyNAS", "crit", "MyNAS is not answering")
        nas["dismissed"] = {"at": 1}
        svc = F(m, "svc.Sonarr", "warn", "Sonarr not answering")
        m.rootcause.correlate([nas, svc], MAP)
        self.assertNotIn("root", svc, "a hidden cause must not hide what it affects")


class ServiceFoundByName(unittest.TestCase):
    """1.1.0: a service found by its container's name (no fixed address) used to say only "address not found"
    when its node went down, so it wasn't tied to the node."""
    def test_node_down_explains_a_service_found_by_name(self):
        m = reset({"services": [{"name": "Media", "match": "media", "port": lab().app_port}]})
        lab().scenario["guests"].append({"type": "lxc", "vmid": 120, "name": "media", "node": "n2", "status": "unknown", "onboot": 1})
        f = run(m)
        svc = f["svc.Media"]
        self.assertEqual(svc["level"], "warn")
        self.assertIn("n2 is offline", svc["title"])
        self.assertEqual(svc.get("root"), "node.offline.n2", "the node going down is the cause")

    def test_a_stopped_container_on_a_running_node_is_unchanged(self):
        m = reset({"services": [{"name": "Media", "match": "media", "port": lab().app_port}]})
        lab().scenario["guests"].append({"type": "lxc", "vmid": 120, "name": "media", "node": "n1", "status": "stopped", "onboot": 0})
        self.assertEqual(run(m)["svc.Media"]["level"], "info", "a container someone stopped on purpose is not a new problem")


class OneAlert(unittest.TestCase):
    def test_one_alert_names_what_is_affected(self):
        m = reset({"alert_after_runs": 1})
        lab().alerts.clear()
        res = [F(m, "nas.MyNAS", "crit", "MyNAS is not answering"),
               F(m, "svc.Jellyfin", "warn", "Jellyfin not answering"), F(m, "svc.Sonarr", "warn", "Sonarr not answering")]
        m.rootcause.correlate(res, MAP)
        m.integrations.process_alerts(res)
        self.assertEqual(len(lab().alerts), 1)
        a = str(lab().alerts[0])
        self.assertIn("MyNAS is not answering (2 affected)", a)
        self.assertIn("Jellyfin not answering", a)


class Incidents(unittest.TestCase):
    def test_open_grow_resolve(self):
        m = reset({"alert_after_runs": 2})
        rc = m.rootcause
        nas = F(m, "nas.MyNAS", "crit", "MyNAS is not answering")
        nas["affects"] = [{"id": "svc.Sonarr", "title": "Sonarr not answering", "level": "warn"}]
        rc.update_incidents([nas], now=1000)
        nas["affects"].append({"id": "svc.Jellyfin", "title": "Jellyfin not answering", "level": "warn"})
        rc.update_incidents([nas], now=1300)
        inc = rc.load_incidents()[0]
        self.assertIsNone(inc["resolved"])
        self.assertEqual(inc["max_affected"], 2)
        self.assertTrue(any("Jellyfin" in t["text"] for t in inc["timeline"]), "growth is recorded")
        rc.update_incidents([], now=1600)
        self.assertIsNone(rc.load_incidents()[0]["resolved"], "one run without it is not enough (debounce)")
        rc.update_incidents([], now=1900)
        inc = rc.load_incidents()[0]
        self.assertEqual(inc["resolved"], 1900)
        self.assertIn("Resolved after 15 min", inc["timeline"][-1]["text"])
        rc.update_incidents([nas], now=2000)
        self.assertEqual(len(rc.load_incidents()), 2, "coming back is a new incident")

    def test_maintenance_does_not_resolve(self):
        m = reset({"alert_after_runs": 1})
        rc = m.rootcause
        f = F(m, "svc.Sonarr", "warn", "Sonarr not answering")
        rc.update_incidents([f], now=1000)
        f2 = dict(f, maint={"id": "x"})
        rc.update_incidents([f2], now=1100)
        rc.update_incidents([f2], now=1200)
        self.assertIsNone(rc.load_incidents()[0]["resolved"])


class FixCountsWhenServiceAnswers(unittest.TestCase):
    def test_verify(self):
        m = reset()
        rc = m.rootcause
        m.depmap.MAP.update(MAP)
        stopped = F(m, "guest.stopped.103", "warn", "stopped")
        down = F(m, "svc.Immich", "warn", "Immich not answering on 10.0.0.3:2283")
        up = F(m, "svc.Immich", "ok", "Immich answering")
        self.assertEqual(rc.verify_fix("guest.stopped.103", [stopped, down])[0], False)
        ok, text = rc.verify_fix("guest.stopped.103", [down])
        self.assertFalse(ok)
        self.assertIn("not answering yet: Immich", text)
        ok, text = rc.verify_fix("guest.stopped.103", [up])
        self.assertTrue(ok)
        self.assertIn("answering again: Immich", text)

    def test_real_fix_is_verified_and_audited(self):
        m = reset()
        run(m)
        self.assertIsNone(m.remediation.start_fix("guest.stopped.102", "test", "page"))
        import time
        for _ in range(120):
            if not m.remediation.FIX_STATE["busy"]:
                break
            time.sleep(0.25)
        st = m.remediation.FIX_STATE
        self.assertTrue(st["ok"], st)
        self.assertIn("Verified", st["result"])
        self.assertTrue(any(s["text"].startswith("✓ Verified") for s in st["steps"]))
        inc = [i for i in m.rootcause.load_incidents() if i["finding"] == "guest.stopped.102"][0]
        self.assertTrue(any("Fix verified" in t["text"] for t in inc["timeline"]), inc["timeline"])
