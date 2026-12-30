"""1.6.1: an app's name opens the app, not its check page (Plex /identity, Jellyfin /health)."""
import copy
import unittest

from support import lab, ld, reset


class OpenPath(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.open = self.m.apps.open_path

    def test_check_pages_are_never_opened(self):
        self.assertEqual(self.open({"name": "Plex", "path": "/identity"}), "/web")
        self.assertEqual(self.open({"name": "Jellyfin", "path": "/health"}), "/")
        self.assertEqual(self.open({"name": "Other", "path": "/healthz/"}), "/")

    def test_a_real_page_as_check_path_is_kept(self):
        self.assertEqual(self.open({"name": "Pi-Hole", "path": "/admin/"}), "/admin/")

    def test_own_setting_wins_and_old_settings_still_work(self):
        self.assertEqual(self.open({"name": "Plex", "path": "/identity", "open": "/web/index.html"}), "/web/index.html")
        self.assertEqual(self.open({"name": "Sonarr"}), "/")
        self.assertEqual(self.open({"name": "Plex"}), "/web")

    def test_cards_link_to_the_app(self):
        m = self.m
        m.core.CFG["services"] = [{"name": "Plex", "ip": "192.0.2.66", "port": 32400, "path": "/identity"},
                                  {"name": "Jellyfin", "ip": "192.0.2.67", "port": 8096, "path": "/health"},
                                  {"name": "Portainer", "ip": "192.0.2.21", "port": 9443, "scheme": "https"}]
        addrs = {"Plex": ("192.0.2.66", 32400), "Jellyfin": ("192.0.2.67", 8096), "Portainer": ("192.0.2.21", 9443)}
        cards = {c["name"]: c for c in m.apps.build_cards([], addrs)["cards"]}
        self.assertEqual(cards["Plex"]["link"], "http://192.0.2.66:32400/web")
        self.assertEqual(cards["Jellyfin"]["link"], "http://192.0.2.67:8096/")
        self.assertEqual(cards["Portainer"]["link"], "https://192.0.2.21:9443/")


class Settings(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_page_to_open_is_saved_and_checked(self):
        clean = self.m.settings._clean_services
        svc = clean([{"name": "Plex", "ip": "192.0.2.66", "port": 32400, "path": "/identity", "open": "/web"}])[0]
        self.assertEqual((svc["path"], svc["open"]), ("/identity", "/web"))
        self.assertNotIn("open", clean([{"name": "Plex", "ip": "192.0.2.66", "port": 32400, "open": ""}])[0])
        with self.assertRaises(ValueError):
            clean([{"name": "Plex", "ip": "192.0.2.66", "port": 32400, "open": "web"}])

    def test_the_wizard_adds_plex_with_its_web_page(self):
        guest = copy.deepcopy(next(g for g in lab().scenario["guests"] if g.get("type") == "lxc"))
        guest.update(vmid=152, name="plex")
        lab().scenario["guests"].append(guest)
        found = next(s for s in self.m.wizard.discover()["services"] if s["name"] == "Plex")
        self.assertEqual((found["path"], found["open"]), ("/identity", "/web"))
        self.m.wizard.add_services([found], "test")
        saved = next(s for s in self.m.core.CFG["services"] if s["name"] == "Plex")
        self.assertEqual(saved["open"], "/web")

    def test_the_page_has_the_box(self):
        page = ld().web.PAGE
        self.assertIn("class:'s-open'", page)
        self.assertIn("open:tr.querySelector('.s-open').value", page)
        self.assertIn("if(s.open)item.open=s.open", page)


if __name__ == "__main__":
    unittest.main()
