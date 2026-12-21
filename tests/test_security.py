"""Security: scrubbing, Proxmox certificate checks, token rights, approval links, unauthorised fixes,
and keys never written anywhere."""
import os
import time
import unittest

from fakelab import FakeLab
from support import SECRET_VALUES, all_text_written, lab, program_copy, reset, run


class Scrubbing(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_stored_secrets_are_replaced_by_aliases(self):
        text = "token " + SECRET_VALUES[0] + " hook " + SECRET_VALUES[2]
        out = self.m.core.scrub(text)
        for v in SECRET_VALUES[:3]:
            self.assertNotIn(v, out)
        self.assertIn("[!secret", out)

    def test_password_like_text_is_removed(self):
        out = self.m.core.scrub("login failed: password=hunter2hunter2 apikey=abcdef0123456789abcdef0123456789")
        self.assertNotIn("hunter2hunter2", out)
        self.assertNotIn("abcdef0123456789abcdef0123456789", out)


class Certificates(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.ca = os.path.join(program_copy(), "pve-root-ca.pem")

    def test_cluster_ca_accepts_the_real_node(self):
        self.assertEqual(self.m.collectors.PVE().get("/version")["version"], "9.3.1")

    def test_cluster_ca_refuses_an_impostor_before_sending_keys(self):
        lab().stop()
        impostor = FakeLab(cert="other").start()
        try:
            with self.assertRaises(Exception):
                self.m.collectors.PVE().get("/version")
            self.assertEqual(impostor.calls, [], "no request (and so no token) may reach an untrusted server")
        finally:
            impostor.stop()
            lab().start()

    def test_remembered_fingerprint_mode(self):
        os.rename(self.ca, self.ca + ".off")
        try:
            self.m.collectors.PVE().get("/version")                       # first contact: remembered
            self.assertIn("127.0.0.1", self.m.security.load_pins())
            lab().stop()
            impostor = FakeLab(cert="other").start()
            try:
                with self.assertRaises(Exception):
                    self.m.collectors.PVE().get("/version")
                self.assertEqual(impostor.calls, [])
                self.assertIn("127.0.0.1", self.m.security.PIN_CHANGED)
                f = run(self.m)
                self.assertEqual(f["cluster.cert.127.0.0.1"]["level"], "crit")
                self.m.security.trust_pin("127.0.0.1", "test")            # the owner approves the change
                self.assertEqual(self.m.collectors.PVE().get("/version")["version"], "9.3.1")
            finally:
                impostor.stop()
                lab().start()
        finally:
            os.rename(self.ca + ".off", self.ca)

    def test_changed_certificate_is_not_silenced_by_maintenance(self):
        f = {"id": "cluster.cert.127.0.0.1", "title": "x", "level": "crit"}
        self.assertFalse(self.m.incidents.maint_covers({"kind": "node", "target": "n1"}, f))


class TokenRights(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_power_token_with_only_power_rights_passes(self):
        ok, msg = self.m.settings.test_integration("proxmoxpower")
        self.assertTrue(ok, msg)

    def test_power_token_with_extra_rights_fails(self):
        lab().scenario["power_rights"] = {"/vms": {"VM.PowerMgmt": 1, "VM.Allocate": 1}}
        ok, msg = self.m.settings.test_integration("proxmoxpower")
        self.assertFalse(ok)
        self.assertIn("VM.Allocate", msg)

    def test_read_token_is_never_used_to_change_anything(self):
        run(self.m)
        self.m.remediation.start_fix("guest.stopped.102", "test", "page")
        for _ in range(60):
            if not self.m.remediation.FIX_STATE["busy"]:
                break
            time.sleep(0.2)
        posts = [c for c in lab().calls if c[0] == "POST"]
        self.assertEqual(posts, [("POST", "/nodes/n1/lxc/102/status/start", "power")])


class Approvals(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        run(self.m)
        self.fixes = self.m.remediation

    def wait(self):
        for _ in range(60):
            if not self.fixes.FIX_STATE["busy"]:
                return
            time.sleep(0.2)

    def test_unknown_problem_cannot_be_fixed(self):
        self.assertIn("no longer", self.fixes.start_fix("guest.stopped.999", "test", "page"))
        self.assertIn("no longer", self.fixes.start_fix("../../etc", "test", "page"))
        self.assertEqual([c for c in lab().calls if c[0] == "POST"], [])

    def test_link_works_once(self):
        url = self.fixes.new_approval("guest.stopped.102")
        code = url.rsplit("/", 1)[1]
        self.assertIsNotNone(self.fixes.approval(code))
        self.fixes.APPROVALS[code]["used"] = True               # what the approve endpoint does first
        self.assertIsNone(self.fixes.approval(code), "a used link must not work again")

    def test_link_expires(self):
        code = self.fixes.new_approval("guest.stopped.102").rsplit("/", 1)[1]
        self.fixes.APPROVALS[code]["expires"] = time.time() - 1
        self.assertIsNone(self.fixes.approval(code))

    def test_revoke_all(self):
        code = self.fixes.new_approval("guest.stopped.102").rsplit("/", 1)[1]
        self.assertEqual(self.fixes.revoke_approvals("all", "test"), 1)
        self.assertIsNone(self.fixes.approval(code))
        self.assertEqual(self.fixes.list_approvals(), [])

    def test_dismissing_closes_links(self):
        code = self.fixes.new_approval("guest.stopped.102").rsplit("/", 1)[1]
        self.m.incidents.dismiss("guest.stopped.102", "test")
        self.assertIsNone(self.fixes.approval(code))

    def test_same_fix_not_repeated_within_cooldown(self):
        self.assertIsNone(self.fixes.start_fix("guest.stopped.102", "test", "page"))
        self.wait()
        run(self.m)
        lab().scenario["guests"][1]["status"] = "stopped"
        run(self.m)
        self.assertIn("wait", self.fixes.start_fix("guest.stopped.102", "test", "page"))


class NoKeysWritten(unittest.TestCase):
    def test_full_cycle_writes_no_key_anywhere(self):
        m = reset()
        for _ in range(2):
            run(m)
        m.remediation.start_fix("guest.stopped.102", "test", "page")
        time.sleep(2)
        m.incidents.dismiss("node.n1.ram", "test")
        m.intelligence.build_prompt()
        written = all_text_written() + m.intelligence.build_prompt() + str(lab().alerts) + str(m.core.STATE)
        for v in SECRET_VALUES:
            self.assertNotIn(v, written)


if __name__ == "__main__":
    unittest.main()
