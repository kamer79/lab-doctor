"""Where ping isn't allowed (an unprivileged container: "Operation not permitted"), Lab Doctor times TCP
connections instead, so a working internet is never reported as unreachable. NAS boxes count as up on
SMB, NFS or Proxmox Backup Server."""
import subprocess
import unittest

from support import reset


def refused(*a, **k):
    return subprocess.CompletedProcess(a, 2, "", "ping: socket: Operation not permitted\n"
                                                 "ping: => missing cap_net_raw+p capability or setuid?\n")


class PingNotAllowed(unittest.TestCase):
    def setUp(self):
        self.m = reset({"internet_ping": ["127.0.0.1"]})
        self.c = self.m.collectors
        self.orig = self.c.subprocess.run
        self.c.subprocess.run = refused
        self.c.PING_STATE["tcp"] = False

    def tearDown(self):
        self.c.subprocess.run = self.orig
        self.c.PING_STATE["tcp"] = False

    def test_not_allowed_is_not_no_answer(self):
        loss, avg = self.c.ping("127.0.0.1")
        self.assertEqual(loss, 0, "a refused TCP connection still proves the host answered")
        self.assertIsNotNone(avg)
        self.assertTrue(self.c.PING_STATE["tcp"], "remembered: ping isn't tried again on every check")

    def test_internet_check_says_how_it_measured(self):
        fs = {f["id"]: f for f in self.m.diagnostics.check_internet()}
        self.assertIn("internet.ok", fs)
        self.assertNotIn("internet.down", fs)
        self.assertIn("TCP", fs["internet.ok"]["detail"])

    def test_a_dead_host_is_still_reported(self):
        loss, avg = self.c.tcp_ping("192.0.2.1", 2, ports=(443,), timeout=0.3)
        self.assertEqual((loss, avg), (100.0, None))

    def test_normal_ping_output_still_read(self):
        out = ("5 packets transmitted, 4 received, 20% packet loss, time 4005ms\n"
               "rtt min/avg/max/mdev = 9.1/12.5/20.0/3.2 ms\n")
        self.c.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, out, "")
        self.assertEqual(self.c.ping("192.0.2.1"), (20.0, 12.5))
        self.assertFalse(self.c.PING_STATE["tcp"])


class NasPorts(unittest.TestCase):
    def test_nfs_or_backup_server_counts_as_up(self):
        m = reset({"nas": [{"name": "Box", "ip": "127.0.0.1"}]})
        orig = m.diagnostics.tcp_open
        m.diagnostics.tcp_open = lambda host, port, timeout=3: port == 2049
        try:
            f = m.diagnostics.check_nas()[0]
        finally:
            m.diagnostics.tcp_open = orig
        self.assertEqual((f["level"], f["title"]), ("ok", "Box answers file sharing (NFS)"))


if __name__ == "__main__":
    unittest.main()
