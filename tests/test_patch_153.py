"""1.5.3: Portainer's version is watched; Generate prompt asks you to log in instead of showing an error."""
import unittest
from unittest import mock

from support import ld, reset


class PortainerVersion(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.m.core.CFG["services"] = [{"name": "Portainer", "ip": "192.0.2.9", "port": 9443, "scheme": "https"}]
        self.asked = []

    def versions(self, installed, latest):
        d = self.m.diagnostics

        def fake_json(url, *a, **k):
            self.asked.append(url)
            return {"Version": installed, "InstanceID": "x"}
        with mock.patch.object(d, "get_json", fake_json), \
                mock.patch.object(d, "gh_latest", lambda repo: (latest, f"https://github.com/{repo}/releases/tag/{latest}")):
            return d.installed_and_latest("Portainer", ("192.0.2.9", 9443))

    def test_reads_the_version_without_a_login_over_https(self):
        cur, latest, link = self.versions("2.45.3", "2.45.6")
        self.assertEqual((cur, latest), ("2.45.3", "2.45.6"))
        self.assertEqual(self.asked, ["https://192.0.2.9:9443/api/system/status"], "uses https when it is ticked")
        self.assertIn("portainer/portainer", link)

    def test_an_app_without_https_is_asked_over_http(self):
        self.m.core.CFG["services"][0].pop("scheme")
        self.versions("2.45.6", "2.45.6")
        self.assertTrue(self.asked[0].startswith("http://"))

    def test_an_older_portainer_shows_an_update_card(self):
        d = self.m.diagnostics
        with mock.patch.object(d, "check_self_version", lambda: []), \
                mock.patch.object(d, "check_this_machine", lambda: []), \
                mock.patch.object(d, "service_addresses", lambda pve: {"Portainer": ("192.0.2.9", 9443)}), \
                mock.patch.object(d, "installed_and_latest", lambda n, a: ("2.45.3", "2.45.6", "https://example.invalid")):
            f = {x["id"]: x for x in d.check_versions(None)}
        self.assertEqual(f["ver.Portainer"]["level"], "update")
        self.assertIn("2.45.3 → 2.45.6", f["ver.Portainer"]["title"])


class GeneratePrompt(unittest.TestCase):
    def test_logged_out_asks_to_log_in(self):
        page = ld().web.PAGE
        start = page.index("async function genPrompt(){")
        body = page[start:page.index("function copyPrompt()", start)]
        self.assertIn("r.status===401", body)
        self.assertIn("Log in first", body)
        self.assertLess(body.index("r.status===401"), body.index("Prompt ready"), "the login case is handled before success")


if __name__ == "__main__":
    unittest.main()
