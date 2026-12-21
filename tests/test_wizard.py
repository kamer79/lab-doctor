"""The setup wizard: the first node's certificate is compared before any token is sent, tokens that can change
things are refused, the other nodes are trusted from the API, and suggestions come only from reading Proxmox."""
import json
import os
import unittest

from fakelab import ADMIN_TOKEN
from support import READ_TOKEN, SECRET_VALUES, all_text_written, lab, program_copy, reset

RID, RSEC = READ_TOKEN.split("=")


def audit_records(m):
    return [r for month in m.core.audit_months() for r in m.core.read_audit(month)]


class Wizard(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.w = self.m.wizard
        # a new install: no Proxmox yet, no certificate trusted, no cluster CA file
        self.m.core.CFG.pop("pve_hosts", None)
        for k in ("PVE_TOKEN_ID", "PVE_TOKEN_SECRET"):
            self.m.security.remove_secret(k)
        os.remove(os.path.join(program_copy(), "pve-root-ca.pem"))

    def test_shows_the_same_fingerprint_as_proxmox(self):
        fp = self.w.peek_fingerprint("127.0.0.1")
        self.assertEqual(fp, lab().fingerprint())
        self.assertEqual(self.w.colon_hex(fp), lab().fingerprint(colons=True), "shown the way the Proxmox UI shows it")
        self.assertEqual([c for c in lab().calls], [], "looking at the certificate sends no request and no token")

    def test_connects_and_trusts_the_other_nodes_from_proxmox(self):
        self.assertTrue(self.w.needed())
        out = self.w.connect_proxmox("127.0.0.1", RID, RSEC, lab().fingerprint(colons=True), "test")
        self.assertEqual(out["hosts"], ["127.0.0.1", "127.0.0.2"])
        self.assertEqual({n["name"]: n["trust"] for n in out["nodes"]},
                         {"n1": "compared by you", "n2": "read from Proxmox"})
        pins = self.m.security.load_pins()
        self.assertEqual(pins, {"127.0.0.1": lab().fingerprint(), "127.0.0.2": lab().fingerprint()})
        self.assertEqual(self.m.core.CFG["pve_hosts"], ["127.0.0.1", "127.0.0.2"])
        self.assertEqual(self.m.core.SECRETS["PVE_TOKEN_SECRET"], RSEC)
        self.assertFalse(self.w.needed(), "connected: the wizard no longer opens by itself")
        kinds = [r["kind"] for r in audit_records(self.m)]
        for k in ("pin.trusted", "secret.set", "settings.changed", "wizard.proxmox"):
            self.assertIn(k, kinds)
        self.assertEqual(kinds.count("pin.trusted"), 2)
        text = all_text_written()
        for secret in SECRET_VALUES:
            self.assertNotIn(secret, text)

    def test_wrong_fingerprint_sends_no_token(self):
        with self.assertRaises(ValueError):
            self.w.connect_proxmox("127.0.0.1", RID, RSEC, "AB:CD:" + "00:" * 29 + "00", "test")
        self.assertEqual([c for c in lab().calls if c[2]], [], "no token reached the node")
        self.assertEqual(lab().calls, [])
        self.assertNotIn("PVE_TOKEN_SECRET", self.m.core.SECRETS)
        self.assertEqual(self.m.security.load_pins(), {})

    def test_refuses_a_token_that_can_change_things(self):
        aid, asec = ADMIN_TOKEN.split("=")
        with self.assertRaises(ValueError) as e:
            self.w.connect_proxmox("127.0.0.1", aid, asec, lab().fingerprint(), "test")
        self.assertIn("Sys.Modify", str(e.exception))
        self.assertNotIn("PVE_TOKEN_SECRET", self.m.core.SECRETS)
        self.assertNotIn("pve_hosts", self.m.core.CFG)
        self.assertNotIn(asec, str(e.exception))

    def test_secret_pasted_twice_still_works(self):
        self.w.connect_proxmox("127.0.0.1", RID, RSEC + RSEC, lab().fingerprint(), "test")
        self.assertEqual(self.m.core.SECRETS["PVE_TOKEN_SECRET"], RSEC)

    def test_wrong_secret_is_explained(self):
        with self.assertRaises(ValueError) as e:
            self.w.connect_proxmox("127.0.0.1", RID, "11111111-0000-0000-0000-000000000000", lab().fingerprint(), "test")
        self.assertIn("refused the token", str(e.exception))
        self.assertNotIn("PVE_TOKEN_SECRET", self.m.core.SECRETS)

    def test_bad_input_is_refused_before_connecting(self):
        for host, tid in (("my-node", RID), ("127.0.0.1", "labdoctor")):
            with self.assertRaises(ValueError):
                self.w.connect_proxmox(host, tid, RSEC, lab().fingerprint(), "test")
        self.assertEqual(lab().calls, [])

    def test_cluster_ca_needs_no_fingerprint(self):
        import shutil
        from support import HERE
        shutil.copy(os.path.join(HERE, "fixtures", "test-ca.pem"), os.path.join(program_copy(), "pve-root-ca.pem"))
        out = self.w.connect_proxmox("127.0.0.1", RID, RSEC, "", "test")
        self.assertTrue(all(n["trust"] == "cluster CA" for n in out["nodes"]))
        self.assertEqual(self.m.security.load_pins(), {})

    def test_suggests_services_nas_and_router_from_proxmox(self):
        self.w.connect_proxmox("127.0.0.1", RID, RSEC, lab().fingerprint(), "test")
        s = lab().scenario
        s["guests"] += [{"type": "lxc", "vmid": 110, "name": "sonarr", "node": "n1", "status": "running", "onboot": 1},
                        {"type": "qemu", "vmid": 120, "name": "jellyfin-vm", "node": "n1", "status": "running", "onboot": 1},
                        {"type": "lxc", "vmid": 130, "name": "pihole", "node": "n1", "status": "running", "onboot": 1}]
        s["storage_defs"] += [{"storage": "nas-media", "type": "cifs", "server": "192.0.2.50"},
                              {"storage": "nas-backup", "type": "nfs", "server": "192.0.2.50"}]
        lab().calls.clear()
        d = self.w.discover()
        svc = {x["name"]: x for x in d["services"]}
        self.assertEqual(set(svc), {"Sonarr", "Jellyfin"})
        self.assertEqual((svc["Sonarr"]["match"], svc["Sonarr"]["port"], svc["Sonarr"]["tick"]), ("sonarr", 8989, True))
        self.assertEqual((svc["Jellyfin"]["ip"], svc["Jellyfin"]["tick"], svc["Jellyfin"]["path"]), ("", False, "/health"),
                         "a VM's address can't be read without its agent: left for the user")
        self.assertEqual(d["pihole"], "127.0.0.1")
        self.assertEqual([(n["ip"], len(n["storages"]), n["answers"]) for n in d["nas"]], [("192.0.2.50", 2, False)],
                         "a storage whose server doesn't answer is shown but not pre-filled")
        self.assertEqual(d["router"], "127.0.0.9")
        self.assertEqual(len(d["guests"]), 6)
        self.assertTrue(all(c[0] == "GET" for c in lab().calls), "the wizard only reads Proxmox")

    def test_adds_ticked_services_without_removing_any(self):
        before = [x["name"] for x in self.m.core.CFG["services"]]
        added = self.w.add_services([{"name": "Sonarr", "match": "sonarr", "port": 8989, "guest": "110 sonarr"},
                                     {"name": "webapp", "match": "x", "port": 1}], "test")
        self.assertEqual(added, ["Sonarr"], "a name already there is not added twice")
        self.assertEqual([x["name"] for x in self.m.core.CFG["services"]], before + ["Sonarr"])
        self.assertEqual(self.m.core.CFG["services"][-1], {"name": "Sonarr", "match": "sonarr", "port": 8989})
        with self.assertRaises(ValueError):
            self.w.add_services([{"name": "Bad", "port": 99999, "match": "bad"}], "test")

    def test_network_switches_off_checks_for_parts_you_dont_have(self):
        self.w.save_network({"router_ip": "192.0.2.1", "pihole_ip": "", "nas": [{"name": "NAS", "ip": "192.0.2.50"}]}, "test")
        cfg = self.m.core.CFG
        self.assertEqual(cfg["router_ip"], "192.0.2.1")
        self.assertEqual(cfg["nas"], [{"name": "NAS", "ip": "192.0.2.50"}])
        self.assertEqual((cfg["checks"]["router_dns"], cfg["checks"]["pihole"], cfg["checks"]["nas"]), (True, False, True))
        with self.assertRaises(ValueError):
            self.w.save_network({"router_ip": "router"}, "test")

    def test_finish_or_skip_is_recorded_and_stops_it_opening(self):
        self.assertTrue(self.w.needed())
        self.w.finish("test", skipped=True)
        self.assertFalse(self.w.needed())
        self.assertTrue(self.m.core.CFG["wizard_done"])
        self.assertIn("wizard.skipped", [r["kind"] for r in audit_records(self.m)])
        with open(os.path.join(program_copy(), "config.json")) as f:
            self.assertTrue(json.load(f)["wizard_done"])

    def test_gateway_is_read_from_the_routing_table(self):
        gw = self.w.default_gateway()
        self.assertTrue(gw == "" or gw.count(".") == 3)


if __name__ == "__main__":
    unittest.main()
