"""1.8.0: the Links tab (found tiles plus your own, with "Watch this") and the container disk check."""
import socket
import unittest

from support import lab, ld, reset, run


def closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Clean(unittest.TestCase):
    def setUp(self):
        self.clean = reset().links.clean_links

    def test_a_good_link_is_kept(self):
        out = self.clean([{"name": " TrueNAS ", "url": "https://192.0.2.36", "group": "Storage", "icon": "🗄️", "watch": True},
                          {"name": "Fluidd", "url": "http://192.0.2.50:80/", "icon": "nope"}])
        self.assertEqual(out[0], {"name": "TrueNAS", "url": "https://192.0.2.36", "group": "Storage", "icon": "🗄️", "watch": True})
        self.assertEqual(out[1], {"name": "Fluidd", "url": "http://192.0.2.50:80/", "icon": "🔗"})

    def test_bad_links_are_refused_in_plain_words(self):
        for bad in ({"name": "", "url": "http://192.0.2.1"},
                    {"name": "X", "url": "javascript:alert(1)"},
                    {"name": "X", "url": "ftp://192.0.2.1"},
                    {"name": "X", "url": "192.0.2.1:8080"},
                    {"name": "X", "url": "http://admin:secret@192.0.2.1"},
                    {"name": "X", "url": "http://192.0.2.1:99999"}):
            with self.assertRaises(ValueError, msg=bad):
                self.clean([bad])
        with self.assertRaises(ValueError):
            self.clean([{"name": "NAS", "url": "http://192.0.2.1"}, {"name": "nas", "url": "http://192.0.2.2"}])
        with self.assertRaises(ValueError):
            self.clean([{"name": f"L{i}", "url": "http://192.0.2.1"} for i in range(101)])

    def test_saved_through_settings_and_shown_there(self):
        m = ld()
        m.settings.apply_settings({"links": [{"name": "Penpot", "url": "http://192.0.2.21:9001", "group": "Design"}]}, "test")
        self.assertEqual(m.core.CFG["links"][0]["name"], "Penpot")
        view = m.settings.settings_view()
        self.assertEqual(view["links"][0]["url"], "http://192.0.2.21:9001")
        self.assertIn("🔗", view["link_icons"])


class Watch(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_watched_links_are_checked_and_alert_like_an_app(self):
        dead = closed_port()
        self.m.core.CFG["links"] = [
            {"name": "Fake app", "url": f"http://127.0.0.1:{lab().app_port}/", "watch": True, "icon": "📦"},
            {"name": "Old box", "url": f"http://127.0.0.1:{dead}/", "watch": True, "icon": "🔗"},
            {"name": "Just a link", "url": f"http://127.0.0.1:{dead}/", "icon": "🔗"}]
        found = run(self.m)
        self.assertEqual(found["link.fake-app"]["level"], "ok")
        self.assertEqual(found["link.old-box"]["level"], "warn")
        self.assertIn("Settings → Links", found["link.old-box"]["fix"])
        self.assertNotIn("link.just-a-link", found)
        self.assertEqual(self.m.core.category("link.old-box"), "services")
        tiles = {t["name"]: t for g in self.m.core.STATE["links"]["groups"] for t in g["tiles"]}
        self.assertEqual((tiles["Fake app"]["state"], tiles["Old box"]["state"], tiles["Just a link"]["state"]), ("up", "down", ""))

    def test_switching_the_check_off_skips_it(self):
        self.m.core.CFG["links"] = [{"name": "Old box", "url": f"http://127.0.0.1:{closed_port()}/", "watch": True}]
        self.m.core.CFG["checks"] = {"links": False}
        self.assertNotIn("link.old-box", run(self.m))


class Tiles(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_found_tiles_need_no_typing(self):
        run(self.m)
        groups = {g["name"]: g["tiles"] for g in self.m.core.STATE["links"]["groups"]}
        nodes = {t["name"]: t for t in groups["Proxmox"]}
        self.assertEqual(nodes["n1"]["url"], "https://127.0.0.1:8006")
        self.assertEqual(nodes["n1"]["state"], "up")
        app = next(t for t in groups["Apps"] if t["name"] == "WebApp")
        self.assertTrue(app["url"].startswith("http://127.0.0.1:"))
        self.assertEqual(app["state"], "up")
        # Home Assistant's address is the fake app's address too, so it isn't shown twice
        self.assertNotIn("Home & printer", groups)
        report = self.m.web.report()
        self.assertEqual(report["links"]["groups"], self.m.core.STATE["links"]["groups"])

    def test_your_own_link_wins_over_a_found_one(self):
        self.m.core.CFG["links"] = [{"name": "Main node", "url": "https://127.0.0.1:8006/#v1", "group": "Infrastructure", "icon": "🖥️"}]
        run(self.m)
        groups = {g["name"]: g["tiles"] for g in self.m.core.STATE["links"]["groups"]}
        self.assertEqual([t["name"] for t in groups["Infrastructure"]], ["Main node"])
        self.assertNotIn("n1", [t["name"] for t in groups.get("Proxmox", [])])

    def test_two_apps_on_one_address_keep_their_own_tiles(self):
        k = self.m.links._key
        self.assertEqual(k("https://192.0.2.10:8006/#v1"), k("https://192.0.2.10:8006"))
        self.assertEqual(k("http://192.0.2.10/admin/"), k("http://192.0.2.10:80/admin"))
        self.assertNotEqual(k("http://192.0.2.10/admin/"), k("http://192.0.2.10/grafana/"))

    def test_the_page_has_the_tab_and_the_form(self):
        page = ld().web.PAGE
        for part in ('id="tab-links"', "function linksTab", "function linkRow", "Save links", "noopener noreferrer", ".ltile"):
            self.assertIn(part, page)


class ContainerDisk(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        guests = lab().scenario["guests"]
        guests[0].update(disk=86 * 2**20, maxdisk=100 * 2**20)                   # webapp, running: 86% full
        guests.append({"type": "lxc", "vmid": 109, "name": "fullapp", "node": "n1", "status": "running",
                       "disk": 97 * 2**30, "maxdisk": 100 * 2**30})
        guests.append({"type": "lxc", "vmid": 110, "name": "idle", "node": "n1", "status": "stopped",
                       "disk": 99, "maxdisk": 100})
        guests.append({"type": "qemu", "vmid": 202, "name": "vm", "node": "n1", "status": "running", "disk": 0, "maxdisk": 100})

    def test_nearly_full_containers_are_found(self):
        found = run(self.m)
        self.assertEqual(found["guest.disk.101"]["level"], "warn")
        self.assertIn("14 MB free", found["guest.disk.101"]["title"])
        self.assertEqual(found["guest.disk.109"]["level"], "crit")
        self.assertIn("3.0 GB free", found["guest.disk.109"]["title"])
        self.assertIn("Volume Action → Resize", found["guest.disk.109"]["fix"])
        self.assertNotIn("guest.disk.110", found)
        self.assertNotIn("guest.disk.202", found)
        self.assertEqual(self.m.rootcause.subject(found["guest.disk.109"]), ("guest:109", False))

    def test_the_warning_level_follows_the_disk_setting(self):
        self.m.core.CFG["disk_warn_pct"] = 90
        found = run(self.m)
        self.assertNotIn("guest.disk.101", found)
        self.assertIn("guest.disk.109", found)

    def test_all_fine_says_so(self):
        for g in lab().scenario["guests"]:
            g.pop("disk", None)
        self.assertEqual(run(self.m)["guest.disk.ok"]["level"], "ok")


if __name__ == "__main__":
    unittest.main()
