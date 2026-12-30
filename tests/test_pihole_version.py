"""1.6.0: Pi-hole is in the version watch (Pi-hole 6 reports its parts and their newest versions)."""
import unittest
from unittest import mock

from support import reset


def answer(core=("v6.6", "v6.7"), web=("v6.6.1", "v6.6.2"), ftl=("v6.9", "v6.9.1")):
    part = lambda lr: {"local": {"version": lr[0]}, "remote": {"version": lr[1]}}   # noqa: E731
    return {"version": {"core": part(core), "web": part(web), "ftl": part(ftl)}}


class PiholeVersion(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.d = self.m.diagnostics

    def versions(self, data, name="PiHole"):
        asked = []
        with mock.patch.object(self.d, "get_json", lambda url, *a, **k: asked.append(url) or data):
            return self.d.installed_and_latest(name, ("192.0.2.53", 80)), asked

    def test_core_update(self):
        (cur, latest, link), asked = self.versions(answer())
        self.assertEqual((cur, latest), ("6.6", "6.7"))
        self.assertEqual(asked, ["http://192.0.2.53:80/api/info/version"])
        self.assertIn("pi-hole/pi-hole", link)

    def test_only_the_web_part_is_newer(self):
        (cur, latest, _), _ = self.versions(answer(core=("v6.7", "v6.7"), ftl=("v6.9.1", "v6.9.1")))
        self.assertEqual((cur, latest), ("6.7", "newer"))

    def test_all_current(self):
        (cur, latest, _), _ = self.versions(answer(core=("v6.7", "v6.7"), web=("v6.6.2", "v6.6.2"), ftl=("v6.9.1", "v6.9.1")))
        self.assertEqual((cur, latest), ("6.7", None))

    def test_any_spelling_of_the_name(self):
        for name in ("Pi-hole", "PiHole", "pihole", "Pi hole"):
            self.assertTrue(self.d.is_pihole(name), name)
        self.assertFalse(self.d.is_pihole("Pi"))

    def test_watched_from_the_pihole_setting_alone(self):
        self.m.core.CFG["services"] = []
        self.m.core.CFG["pihole"] = {"ip": "192.0.2.53"}
        seen = []
        with mock.patch.object(self.d, "check_self_version", lambda: []), \
                mock.patch.object(self.d, "check_this_machine", lambda: []), \
                mock.patch.object(self.d, "installed_and_latest", lambda n, a: seen.append((n, a)) or ("6.6", "6.7", "x")):
            f = {x["id"]: x for x in self.d.check_versions(None)}
        self.assertEqual(seen, [("Pi-hole", ("192.0.2.53", 80))])
        self.assertEqual(f["ver.Pi-hole"]["level"], "update")

    def test_not_watched_twice_when_it_is_also_a_service(self):
        self.m.core.CFG["services"] = [{"name": "PiHole", "ip": "192.0.2.53", "port": 80}]
        self.m.core.CFG["pihole"] = {"ip": "192.0.2.53"}
        seen = []
        with mock.patch.object(self.d, "check_self_version", lambda: []), \
                mock.patch.object(self.d, "check_this_machine", lambda: []), \
                mock.patch.object(self.d, "installed_and_latest", lambda n, a: seen.append(n) or None):
            self.d.check_versions(None)
        self.assertEqual(seen, ["PiHole"])


if __name__ == "__main__":
    unittest.main()
