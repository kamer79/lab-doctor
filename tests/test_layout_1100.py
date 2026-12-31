"""1.10.0: Map → Network → Your layout: your own areas, where each device is, and the cables you know."""
import unittest

from support import ld, reset


def good():
    return {"areas": [{"id": "rack", "name": "  Office   rack "}, {"id": "lr", "name": "Living room"}],
            "extra": [{"id": "sw1", "name": "8-port switch", "kind": "switch"}, {"id": "m1", "name": "Modem", "kind": "toaster"}],
            "place": {"x:sw1": "rack", "me": "rack", "mac:54:af:97:00:00:01": "lr", "node:pve1": "nowhere"},
            "names": {"ip:192.0.2.77": "Living room TV", "me": "  "},
            "cables": [{"a": "me", "b": "x:sw1", "label": " port   2 "}, {"a": "x:sw1", "b": "me"},
                       {"a": "x:sw1", "b": "mac:54:af:97:00:00:01", "kind": "wifi"}]}


class Layout(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.clean = self.m.netmap.clean_layout

    def test_a_good_layout_is_tidied(self):
        got = self.clean(good())
        self.assertEqual(got["areas"][0]["name"], "Office rack")
        self.assertEqual(got["extra"][1]["kind"], "device")                    # unknown kinds become "device"
        self.assertNotIn("node:pve1", got["place"])                             # an area that doesn't exist: dropped
        self.assertEqual(got["names"], {"ip:192.0.2.77": "Living room TV"})     # empty names: dropped
        self.assertEqual(len(got["cables"]), 2)                                 # the same cable twice: kept once
        self.assertEqual(got["cables"][0]["label"], "port 2")
        self.assertEqual([c["kind"] for c in got["cables"]], ["cable", "wifi"])

    def test_bad_layouts_are_refused_in_plain_words(self):
        for change, words in ((lambda L: L["cables"].append({"a": "me", "b": "me"}), "two different ends"),
                              (lambda L: L["cables"].append({"a": "me", "b": "x:gone"}), "doesn't exist"),
                              (lambda L: L["place"].update({"<script>": "rack"}), "doesn't exist"),
                              (lambda L: L["areas"].append({"id": "rack", "name": "Again"}), "repeated"),
                              (lambda L: L["areas"].append({"id": "x2", "name": "A" * 41}), "too long"),
                              (lambda L: L["areas"].append({"id": "x3", "name": " "}), "needs a name"),
                              (lambda L: L.update(areas=[{"id": f"a{i}", "name": "A"} for i in range(31)]), "Too many areas"),
                              (lambda L: L.update(cables="nope"), "must be a list")):
            L = good()
            change(L)
            with self.assertRaises(ValueError) as e:
                self.clean(L)
            self.assertIn(words, str(e.exception))
        with self.assertRaises(ValueError):
            self.clean("nope")

    def test_saved_in_config_and_audited(self):
        saved = self.m.settings.save_layout(good(), "tester")
        self.assertEqual(self.m.core.CFG["net_layout"]["areas"][1]["name"], "Living room")
        self.assertIn("at", saved)
        self.assertEqual(self.m.netmap.view()["layout"]["cables"][0]["b"], "x:sw1")
        last = [r for r in self.m.core.read_audit() if r.get("kind") == "netmap.layout"][-1]
        self.assertEqual((last["areas"], last["cables"], last["by"]), (2, 2, "tester"))

    def test_device_keys_stay_put_when_the_address_changes(self):
        key = self.m.netmap.device_key
        self.assertEqual(key({"ip": "192.0.2.5", "mac": "54:AF:97:00:00:01", "kind": "device"}), "mac:54:af:97:00:00:01")
        self.assertEqual(key({"ip": "192.0.2.5", "mac": "", "kind": "device"}), "ip:192.0.2.5")
        self.assertEqual(key({"ip": "192.0.2.6", "name": "pve1", "kind": "node", "mac": "54:af:97:00:00:02"}), "node:pve1")
        self.assertEqual(key({"ip": "192.0.2.40", "kind": "labdoctor"}), "me")
        for k in ("mac:54:af:97:00:00:01", "ip:192.0.2.5", "node:pve1", "me"):
            self.assertRegex(k, self.m.netmap.KEY_RE)

    def test_the_page_has_the_layout_editor(self):
        page = ld().web.PAGE
        for part in ("🏠 Your layout", "function layDraw", "/api/netmap/layout", "🔌 Connect two", "＋ Device by hand",
                     "function lWires", "ld_net_mode", "Edit layout"):
            self.assertIn(part, page, part)


if __name__ == "__main__":
    unittest.main()
