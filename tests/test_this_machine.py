"""1.1.0: the "This machine" check looks at the Debian system Lab Doctor runs on, read only and without root:
updates waiting (security ones first), when it last looked for updates, a restart still needed, and whether
automatic security updates are on. It never installs anything; each finding says how to do it."""
import os
import shutil
import tempfile
import time
import unittest

from support import ld

DAY = 86400
UU_ON = 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n'


class ThisMachine(unittest.TestCase):
    def setUp(self):
        self.d = ld().diagnostics
        self.root = tempfile.mkdtemp(prefix="ld-host-")
        self.p = {k: os.path.join(self.root, k) for k in ("lists", "boot")}
        for k in self.p:
            os.makedirs(self.p[k])
        self.p.update(debian=os.path.join(self.root, "debian_version"), reboot=os.path.join(self.root, "reboot-required"),
                      uu=os.path.join(self.root, "uu.list"))
        with open(self.p["debian"], "w") as f:
            f.write("13.8\n")
        self.now = time.time()
        self.lists(age_days=1)
        self.kernel("6.12.122-amd64", age_days=5)
        self.upgradable = []
        self.apt_config = UU_ON
        open(self.p["uu"], "w").close()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def lists(self, age_days):
        f = os.path.join(self.p["lists"], "deb.debian.org_debian_dists_trixie_InRelease")
        open(f, "w").close()
        os.utime(f, (self.now - age_days * DAY,) * 2)

    def kernel(self, version, age_days):
        f = os.path.join(self.p["boot"], "vmlinuz-" + version)
        open(f, "w").close()
        os.utime(f, (self.now - age_days * DAY,) * 2)

    def run_cmd(self, cmd):
        if cmd[:2] == ["apt", "list"]:
            return "Listing...\n" + "".join(u + "\n" for u in self.upgradable)
        if cmd[0] == "apt-config":
            return self.apt_config
        if cmd[0] == "uname":
            return "6.12.122-amd64\n"
        return ""

    def check(self):
        return {f["id"]: f for f in self.d.check_this_machine(self.p, self.run_cmd, self.now)}

    def test_all_good(self):
        f = self.check()
        self.assertEqual(list(f), ["ver.host.ok"])
        self.assertIn("Debian 13.8", f["ver.host.ok"]["title"])

    def test_security_updates_come_first(self):
        self.upgradable = ["passwd/stable-security 1:4.17.5 amd64 [upgradable from: 1:4.17.4]",
                           "curl/stable 8.14 amd64 [upgradable from: 8.13]"]
        f = self.check()
        self.assertEqual(f["ver.host.security"]["title"], "This machine: 1 security update waiting")
        self.assertIn("passwd", f["ver.host.security"]["detail"])
        self.assertIn("apt upgrade", f["ver.host.security"]["fix"])
        self.assertNotIn("ver.host.ok", f)

    def test_plain_updates(self):
        self.upgradable = ["curl/stable 8.14 amd64 [upgradable from: 8.13]"]
        self.assertEqual(self.check()["ver.host.updates"]["title"], "This machine: 1 update waiting")

    def test_hasnt_looked_for_updates_in_a_week(self):
        self.lists(age_days=13)
        f = self.check()
        self.assertEqual(f["ver.host.lists"]["title"], "This machine hasn't looked for updates in 13 days")

    def test_restart_needed_after_a_new_kernel(self):
        self.kernel("6.12.123-amd64", age_days=0)
        self.assertIn("ver.host.restart", self.check())

    def test_automatic_security_updates_off(self):
        os.remove(self.p["uu"])
        f = self.check()
        self.assertEqual(f["ver.host.auto"]["level"], "info")
        self.assertIn("unattended-upgrades", f["ver.host.auto"]["fix"])
        self.apt_config = 'APT::Periodic::Unattended-Upgrade "0";\n'
        open(self.p["uu"], "w").close()
        self.assertIn("ver.host.auto", self.check(), "installed but switched off counts as off")

    def test_not_debian_says_nothing(self):
        shutil.rmtree(self.p["lists"])
        self.assertEqual(self.check(), {})

    def test_never_needs_root_or_changes_anything(self):
        seen = []
        self.d.check_this_machine(self.p, lambda cmd: seen.append(cmd) or "", self.now)
        for cmd in seen:
            self.assertIn(cmd[0], ("apt", "apt-config", "uname"))
            self.assertNotIn("upgrade", cmd[1:] if cmd[0] == "apt" and cmd[1] != "list" else [])
            self.assertNotIn("sudo", cmd)


if __name__ == "__main__":
    unittest.main()
