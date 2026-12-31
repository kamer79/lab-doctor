"""1.10.0: restart Lab Doctor's own machine from the page, after approval. Tests never restart anything:
support.py replaces the restart command with one that always refuses, and each test here records what was asked."""
import os
import tempfile
import time
import unittest

from support import lab, ld, reset


class Restart(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.rs, self.rem = self.m.restart, self.m.remediation
        self.calls, self.answers = [], {}
        self.rs.RUN = self.fake_run
        self.rem.RESTART_WAIT = 0
        self.tmp = tempfile.mkdtemp()
        self.rs.PROC = os.path.join(self.tmp, "proc")
        self.rs.SYS_NET = os.path.join(self.tmp, "net")
        os.makedirs(self.rs.PROC)
        self.boot(time.time() - 3600)
        self.card("eth0", "bc:24:11:00:00:65")

    def tearDown(self):
        self.rs.RUN = lambda cmd: (1, "tests never restart a machine")
        self.rs.PROC, self.rs.SYS_NET = "/proc", "/sys/class/net"
        self.rem.FIX_REGISTRY.clear()

    def fake_run(self, cmd):
        self.calls.append(cmd)
        return self.answers.get(cmd[0], (1, "refused"))

    def boot(self, at):
        with open(os.path.join(self.rs.PROC, "stat"), "w") as f:
            f.write(f"cpu 1 2 3\nbtime {int(at)}\n")

    def card(self, name, mac):
        os.makedirs(os.path.join(self.rs.SYS_NET, name), exist_ok=True)
        with open(os.path.join(self.rs.SYS_NET, name, "address"), "w") as f:
            f.write(mac + "\n")

    def qnetd(self):
        os.makedirs(os.path.join(self.rs.PROC, "4242"), exist_ok=True)
        with open(os.path.join(self.rs.PROC, "4242", "comm"), "w") as f:
            f.write("corosync-qnetd\n")

    def test_votes_without_the_tie_breaker(self):
        nodes = lambda on, n: [{"type": "cluster"}] + [{"type": "node", "online": int(i < on)} for i in range(n)]  # noqa: E731
        self.assertTrue(self.rs.votes_after(nodes(4, 4))[0])
        self.assertTrue(self.rs.votes_after(nodes(3, 4))[0])       # 3 of 5 votes: still enough
        safe, text = self.rs.votes_after(nodes(2, 4))
        self.assertFalse(safe)
        self.assertIn("2 of 5 votes", text)
        self.assertTrue(self.rs.votes_after(nodes(2, 2))[0])
        self.assertFalse(self.rs.votes_after(nodes(1, 2))[0])
        self.assertFalse(self.rs.votes_after([])[0])

    def test_which_way_to_restart(self):
        act, why = self.rs.action(None, [], "192.0.2.40", True)
        self.assertEqual((act, why), (None, "permission"))          # no permission: no button
        self.answers["busctl"] = (0, 's "yes"')
        act, why = self.rs.action(None, [], "192.0.2.40", False)
        self.assertEqual(act, {"recipe": "host.restart", "how": "system"})
        pve = self.m.collectors.PVE()
        lab().scenario["guests"][0]["cfg"] = {"net0": "virtio=BC:24:11:00:00:65,bridge=vmbr0"}
        guests = [{"vmid": 101, "name": "webapp", "type": "lxc", "node": "n1", "ips": ["192.0.2.40"]}]
        act, _ = self.rs.action(pve, guests, "192.0.2.40", True)
        self.assertEqual(act, {"recipe": "host.restart", "how": "guest", "node": "n1", "kind": "lxc", "vmid": 101, "name": "webapp"})
        self.assertEqual(self.rs.action(pve, guests, "192.0.2.40", False), (None, "power"))
        self.card("eth0", "bc:24:11:00:00:99")                      # same address, other card: not this guest
        self.assertEqual(self.rs.action(pve, guests, "192.0.2.40", True)[0]["how"], "system")

    def run_restart(self, how="system", **extra):
        fid = "ver.host.restart"
        self.rem.FIX_REGISTRY.clear()
        self.rem.FIX_REGISTRY[fid] = {"recipe": "host.restart", "how": how, **extra}
        self.rem.FIX_STATE["busy"] = True
        self.rem.run_fix(fid, "tester", "page")
        return self.rem.FIX_STATE

    def test_system_restart_asks_once_and_reports_when_nothing_happens(self):
        self.answers["systemctl"] = (0, "")
        st = self.run_restart()
        self.assertIn(["systemctl", "reboot"], self.calls)
        self.assertFalse(st["ok"])
        self.assertIn("still running", st["result"])
        self.assertFalse(os.path.exists(self.rs.MARK_FILE))
        self.assertTrue(self.rem.fix_ready("ver.host.restart"))     # no power token needed for this way

    def test_refused_restart_points_to_the_setup_script(self):
        st = self.run_restart()
        self.assertIn("allow-restart.sh", st["result"])
        self.assertFalse(os.path.exists(self.rs.MARK_FILE))

    def test_tie_breaker_refuses_when_the_cluster_would_lose_its_votes(self):
        self.qnetd()
        self.answers["systemctl"] = (0, "")
        st = self.run_restart()                         # fake lab: n1 online, n2 offline -> 1 of 3 votes
        self.assertIn("Not restarted", st["result"])
        self.assertNotIn(["systemctl", "reboot"], self.calls)
        plan = self.rem.fix_plan("ver.host.restart")
        self.assertIn("tie-breaker", plan["affects"])
        lab().scenario["nodes"][1]["status"] = "online"
        self.run_restart()
        self.assertIn(["systemctl", "reboot"], self.calls)

    def test_guest_restart_uses_the_power_token(self):
        st = self.run_restart("guest", node="n1", kind="lxc", vmid=101, name="webapp")
        posts = [c for c in lab().calls if c[0] == "POST"]
        self.assertEqual(posts[-1][1:], ("/nodes/n1/lxc/101/status/reboot", "power"))
        self.assertIn("still running", st["result"])
        self.assertEqual(self.rem.fix_plan("ver.host.restart")["label"], "Restart this machine (container 101 webapp)")

    def test_after_start_confirms_the_restart(self):
        self.rs.mark({"at": time.time() - 120, "by": "tester", "fid": "ver.host.restart", "label": "Restart this machine"})
        self.boot(time.time() - 60)
        self.assertTrue(self.rem.restart_followup())
        self.assertIn("restarted", self.rem.FIX_STATE["result"])
        self.assertFalse(os.path.exists(self.rs.MARK_FILE))
        self.assertIsNone(self.rem.restart_followup())              # only once
        self.rs.mark({"at": time.time() - 120, "fid": "ver.host.restart"})
        self.boot(time.time() - 7200)
        self.assertFalse(self.rem.restart_followup())
        kinds = [r.get("kind") for r in ld().core.read_audit()]
        self.assertIn("fix.verified", kinds)
        self.assertIn("fix.unverified", kinds)

    def test_setup_script_ships_with_lab_doctor(self):
        path = os.path.join(self.m.core.BASE, "allow-restart.sh")
        self.assertTrue(os.path.exists(path))
        with open(path) as f:
            text = f.read()
        self.assertIn("org.freedesktop.login1.reboot", text)
        self.assertNotIn("power-off", text)                      # restart only, never shut down
        with open(os.path.join(self.m.core.BASE, "UPDATE_FILES")) as f:
            self.assertIn("allow-restart.sh", f.read())

if __name__ == "__main__":
    unittest.main()
