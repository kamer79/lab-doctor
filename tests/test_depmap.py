"""Dependency map (0.9.14): built from Proxmox, each link marked discovered / inferred / configured,
owner changes saved and audited, and maintenance on a node covers what depends on it."""
import json
import os
import unittest

from support import reset, run


def lab_with_layout(m):
    """webapp (CT 101) has its disk on 'local', a folder from the NAS share and a bridge; the NAS is known."""
    import support
    s = support.lab().scenario
    s["guests"][0]["cfg"] = {"rootfs": "local:subvol-101-disk-0,size=8G", "mp0": "/mnt/pve/nas/media,mp=/media",
                             "net0": "name=eth0,bridge=vmbr0,ip=10.9.9.5/24"}
    s["guests"][1]["cfg"] = {"rootfs": "local:subvol-102-disk-0,size=8G",            # two folders from one node mount
                             "mp0": "/mnt/wd_downloads/tv,mp=/tv", "mp1": "/mnt/wd_downloads/movies,mp=/movies",
                             "mp2": "/tank/photos,mp=/photos"}
    s["storage_defs"] = [{"storage": "local", "type": "dir", "path": "/var/lib/vz", "content": "rootdir,images"},
                         {"storage": "nas", "type": "cifs", "server": "10.9.9.9", "shared": 1, "content": "backup"},
                         {"storage": "tank", "type": "zfspool", "pool": "tank", "content": "rootdir"}]
    m.core.CFG["nas"] = [{"name": "MyNAS", "ip": "10.9.9.9"}]


def links(m):
    return {(lk["from"], lk["to"]): lk["how"] for lk in m.depmap.current()["links"]}


class MapIsBuiltFromProxmox(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        lab_with_layout(self.m)
        run(self.m)

    def test_links_and_where_they_come_from(self):
        got = links(self.m)
        expect = {("guest:101", "node:n1"): "discovered", ("guest:101", "storage:local"): "discovered",
                  ("guest:101", "storage:nas"): "inferred",            # a folder inside the share
                  ("guest:101", "bridge:n1/vmbr0"): "discovered",
                  ("storage:nas", "nas:MyNAS"): "inferred",             # the share's server is the NAS
                  ("storage:local", "node:n1"): "discovered",           # local storage lives on its node
                  ("svc:WebApp", "guest:101"): "inferred"}              # found by name
        for pair, how in expect.items():
            self.assertEqual(got.get(pair), how, pair)
        self.assertNotIn(("storage:nas", "node:n1"), got, "a shared storage doesn't depend on one node")
        g = next(x for x in self.m.depmap.current()["guests"] if x["vmid"] == 101)
        self.assertIn("10.9.9.5", g["ips"])

    def test_what_depends_on_a_node_or_the_nas(self):
        on_node = self.m.depmap.dependents("node:n1")
        self.assertTrue({"guest:101", "guest:102", "svc:WebApp", "storage:local"} <= on_node)
        self.assertNotIn("storage:nas", on_node)
        self.assertEqual(self.m.depmap.dependents("nas:MyNAS"), {"storage:nas", "guest:101", "svc:WebApp"})

    def test_owner_changes_are_configured_saved_and_audited(self):
        m = self.m
        m.settings.apply_settings({"depmap": {"add": [["svc:WebApp", "guest:102"]], "hide": [["guest:101", "storage:nas"]]}}, "test")
        got = links(m)
        self.assertEqual(got.get(("svc:WebApp", "guest:102")), "configured")
        self.assertNotIn(("svc:WebApp", "guest:101"), got, "a configured guest replaces the matched one")
        self.assertNotIn(("guest:101", "storage:nas"), got, "hidden")
        run(m)                                          # still true after the next check reads Proxmox again
        self.assertEqual(links(m).get(("svc:WebApp", "guest:102")), "configured")
        with open(os.path.join(m.core.BASE, "config.json")) as f:
            self.assertIn("depmap", json.load(f))
        kinds = []
        for name in os.listdir(os.path.join(m.core.BASE, "audit")):
            with open(os.path.join(m.core.BASE, "audit", name)) as fh:
                kinds += [json.loads(line) for line in fh]
        self.assertTrue(any("depmap" in r.get("title", "") for r in kinds))

    def test_bad_changes_are_refused(self):
        for bad in ({"add": [["svc:WebApp", "svc:WebApp"]]}, {"add": [["nonsense", "guest:1"]]}, {"add": "x"},
                    {"hide": [["guest:1"]]}, {"add": [["guest:1", "node:n1"]] * 1 + [[f"guest:{i}", "node:n1"] for i in range(201)]}):
            with self.assertRaises(ValueError, msg=str(bad)[:60]):
                self.m.settings.apply_settings({"depmap": bad}, "test")


class FoldersMountedOnTheNode(unittest.TestCase):
    """Mounts made on a node (not Proxmox storages): one map item per mount, linked by the owner to its NAS."""

    def setUp(self):
        self.m = reset()
        lab_with_layout(self.m)
        run(self.m)

    def test_one_item_per_mount_linked_to_guest_and_node(self):
        got = links(self.m)
        f = "folder:n1:/mnt/wd_downloads"
        self.assertEqual(got.get(("guest:102", f)), "discovered")
        self.assertEqual(got.get((f, "node:n1")), "discovered")
        self.assertEqual([x["id"] for x in self.m.depmap.current()["folders"]], [f], "tv and movies are one mount")
        self.assertEqual(got.get(("guest:102", "storage:tank")), "inferred", "a ZFS pool's folder belongs to its storage")

    def test_owner_says_where_it_comes_from(self):
        m = self.m
        self.assertNotIn("guest:102", m.depmap.dependents("nas:MyNAS"))
        m.settings.apply_settings({"depmap": {"add": [["folder:n1:/mnt/wd_downloads", "nas:MyNAS"]]}}, "test")
        self.assertIn("guest:102", m.depmap.dependents("nas:MyNAS"))
        run(m)
        self.assertIn("guest:102", m.depmap.dependents("nas:MyNAS"), "kept after the next check")
        m.settings.apply_settings({"depmap": {"add": [["folder:n1:/mnt/pve/Old Share (old)", "nas:MyNAS"]]}}, "test")

    def test_mount_root(self):
        r = self.m.depmap.mount_root
        self.assertEqual(r("/mnt/pve/OldShare/films"), "/mnt/pve/OldShare")
        self.assertEqual(r("/mnt/wd_plex/Movies/A"), "/mnt/wd_plex")
        self.assertEqual(r("/media/usb1/x"), "/media/usb1")
        self.assertEqual(r("/local-services/immich"), "/local-services/immich")


class MaintenanceCoversDependents(unittest.TestCase):
    def test_node_window_covers_its_guests_and_services_not_shared_storage(self):
        m = reset()
        lab_with_layout(m)
        run(m)
        m.incidents.start_maint("node", "n1", 30, "test", "test")
        covers = lambda f: m.incidents.maint_covers(m.incidents.active_maint()[0], f)
        F = m.core.finding
        self.assertTrue(covers(F("svc.WebApp", "warn", "WebApp not answering")))
        self.assertTrue(covers(F("guest.stopped.102", "warn", "LXC 102 stuckapp is stopped")))
        self.assertTrue(covers(F("ver.webapp", "update", "WebApp 2.0 is out")))
        self.assertFalse(covers(F("storage.nas", "crit", "Storage 'nas' not available")))
        self.assertFalse(covers(F("svc.Other", "warn", "Other not answering")))
