"""The web page as a real server: login required, other websites refused, wrong-password lock,
phone approval page, and the golden master (nothing a user can see changed unexpectedly)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from golden import Client, capture, free_port
from support import HERE, ROOT, lab, write_site

PASSWORD = "correct-horse-battery"


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="ld-web-")
        for item in ("labdoctor.py", "lab_doctor", "assets", "UPDATE_FILES", "CHANGELOG.md"):
            src = os.path.join(ROOT, item)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, os.path.join(cls.work, item))
        cls.port = free_port()
        write_site(cls.work, lab(), cls.port)
        salt = "11" * 16
        h = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), bytes.fromhex(salt), 200_000).hex()
        with open(os.path.join(cls.work, "secrets.env"), "a") as f:
            f.write(f"ADMIN_PASS_HASH=pbkdf2$200000${salt}${h}\n")
        cls.proc = subprocess.Popen([sys.executable, "labdoctor.py"], cwd=cls.work,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(80):
            try:
                Client(cls.base).call("/api/session")
                return
            except OSError:
                time.sleep(0.25)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_nothing_readable_without_login(self):
        c = Client(self.base)
        for path in ("/api/report", "/prompt", "/api/audit", "/api/settings", "/api/update", "/reporter/install.sh",
                     "/api/fix/progress", "/api/depmap", "/api/wizard", "/api/wizard/discover"):
            self.assertEqual(c.call(path)[0], 401, path)
        for path in ("/run", "/test-alert", "/test-telegram", "/api/dismiss", "/api/maintenance/start",
                     "/api/update/install", "/api/fix/approve/guest.stopped.102", "/api/integration/proxmox/remove",
                     "/api/wizard/fingerprint", "/api/wizard/proxmox", "/api/wizard/network", "/api/wizard/done",
                     "/api/netmap/layout", "/api/netmap/scan"):
            self.assertEqual(c.call(path, {})[0], 401, path)
        self.assertEqual(c.call("/")[0], 200, "the page shell itself loads (it shows the login)")

    def test_phone_can_install_the_page_as_an_app(self):
        """1.1.0: a manifest with a name, start page and 192 px and 512 px icons, readable without login."""
        c = Client(self.base)
        code, m = c.call("/manifest.webmanifest")
        self.assertEqual(code, 200)
        self.assertEqual((m["name"], m["start_url"], m["display"]), ("Lab Doctor", "/", "standalone"))
        self.assertEqual({i["sizes"] for i in m["icons"]}, {"192x192", "512x512"})
        for icon in m["icons"]:
            self.assertEqual(c.call(icon["src"])[0], 200, icon["src"])
        self.assertIn('rel="manifest"', c.call("/")[1])
        self.assertEqual(c.call("/?proof=2026-12.5.0123456789abcdef")[0], 200, "a proof's Check now link opens the page")

    def test_browser_protections_on_every_answer(self):
        """1.5.1: also on the approval page, whose address holds a one-time code."""
        for path in ("/", "/approve/AAAAAAAAAAAAAAAAAAAAAA", "/api/session", "/api/report"):
            try:
                r = urllib.request.urlopen(self.base + path, timeout=10)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff", path)
                self.assertEqual(r.headers["X-Frame-Options"], "DENY", path)
                self.assertEqual(r.headers["Referrer-Policy"], "no-referrer", path)

    def test_map_after_login(self):
        c = Client(self.base)
        c.call("/api/login", {"password": PASSWORD})
        code, body = c.call("/api/depmap")[:2]
        self.assertEqual(code, 200)
        d = json.loads(body) if isinstance(body, (str, bytes)) else body
        for k in ("nodes", "guests", "services", "links", "changes", "health"):
            self.assertIn(k, d)

    def test_layout_saved_after_login(self):
        """1.10.0: your own network layout is saved only after login, checked, and comes back with the map."""
        c = Client(self.base)
        c.call("/api/login", {"password": PASSWORD})
        lay = {"areas": [{"id": "rack", "name": "Office rack"}], "extra": [{"id": "sw1", "name": "8-port switch", "kind": "switch"}],
               "place": {"x:sw1": "rack", "me": "rack"}, "names": {}, "cables": [{"a": "me", "b": "x:sw1", "label": "port 2"}]}
        code, body = c.call("/api/netmap/layout", {"layout": lay})[:2]
        self.assertEqual(code, 200, body)
        d = json.loads(body) if isinstance(body, (str, bytes)) else body
        self.assertEqual(d["layout"]["cables"][0]["kind"], "cable")
        got = c.call("/api/netmap")[1]
        got = json.loads(got) if isinstance(got, (str, bytes)) else got
        self.assertEqual(got["layout"]["areas"], [{"id": "rack", "name": "Office rack"}])
        lay["cables"].append({"a": "me", "b": "x:nothere"})
        self.assertEqual(c.call("/api/netmap/layout", {"layout": lay})[0], 400)

    def test_other_websites_are_refused(self):
        c = Client(self.base)
        self.assertEqual(c.call("/api/login", {"password": PASSWORD}, header=False)[0], 403)
        self.assertEqual(c.call("/api/login", {"password": PASSWORD})[0], 200)
        self.assertEqual(c.call("/run", {}, header=False)[0], 403, "a logged-in browser is still protected")
        self.assertEqual(c.call("/api/settings", {"interval_seconds": 600}, header=False)[0], 403)

    def test_bad_settings_are_refused(self):
        c = Client(self.base)
        c.call("/api/login", {"password": PASSWORD})
        for body in ({"interval_seconds": 5}, {"port": 22}, {"router_ip": "not-an-ip"},
                     {"services": [{"name": "x", "port": 99999, "ip": "1.2.3.4"}]}, {"bind_address": "x; rm -rf"}):
            self.assertEqual(c.call("/api/settings", body)[0], 400, body)

    def test_phone_approval_page_needs_no_login_but_a_valid_code(self):
        c = Client(self.base)
        self.assertEqual(c.call("/approve/AAAAAAAAAAAAAAAAAAAAAA")[0], 200)
        self.assertEqual(c.call("/api/approve/AAAAAAAAAAAAAAAAAAAAAA")[0], 404)
        self.assertEqual(c.call("/api/approve/AAAAAAAAAAAAAAAAAAAAAA", {})[0], 404)

    def test_wrong_passwords_lock_the_device(self):
        c = Client(self.base)
        codes = [c.call("/api/login", {"password": f"wrong{i}"})[0] for i in range(6)]
        self.assertEqual(codes[:5], [401] * 5)
        self.assertEqual(codes[5], 429)
        self.assertEqual(c.call("/api/login", {"password": PASSWORD})[0], 429, "locked even with the right password")


class GoldenMaster(unittest.TestCase):
    """Everything recorded in tests/golden_expected.json must still happen the same way.
    After an intended change: python3 tests/golden.py . tests/golden_expected.json, then review the diff."""

    def test_matches_recording(self):
        expected_file = os.path.join(HERE, "golden_expected.json")
        if not os.path.exists(expected_file):
            self.skipTest("no recording yet")
        lab().stop()                       # the capture starts its own fake lab on the same ports
        try:
            got = capture(ROOT, os.path.join(tempfile.mkdtemp(), "got.json"))
        finally:
            lab().start()
        got = json.loads(json.dumps(got))      # same form as the recording (tuples become lists)
        with open(expected_file) as f:
            expected = json.load(f)
        diff = [k for k in sorted(set(got) | set(expected)) if got.get(k) != expected.get(k)]
        self.assertEqual(diff, [], "behaviour changed: " + ", ".join(diff))


if __name__ == "__main__":
    unittest.main()
