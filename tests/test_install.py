"""The one-line installer (install.sh): installs the exact release it names, keeps only the program files,
refuses a release that isn't what it says, and never overwrites an existing install. Runs the real script with
a fake GitHub on this machine; the service step is skipped (no systemd needed)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support import ROOT
from test_update import release


def installer_version():
    with open(os.path.join(ROOT, "install.sh")) as f:
        return re.search(r'^LD_VERSION="\$\{LD_VERSION:-([0-9.]+)\}"', f.read(), re.M).group(1)


def program_version():
    with open(os.path.join(ROOT, "labdoctor.py")) as f:
        return re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)


def with_extras(top):
    """Like a real release: every listed program file, plus files the installer must leave out."""
    with open(os.path.join(ROOT, "UPDATE_FILES")) as f:
        for item in (l.strip() for l in f if l.strip() and not l.startswith("#")):
            src, dst = os.path.join(ROOT, item), os.path.join(top, item)
            if not os.path.exists(dst):
                (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
    os.makedirs(os.path.join(top, "tests"))
    for name, text in (("tests/test_x.py", "X = 1\n"), ("config.example.json", "{}\n"), ("NOTES.txt", "not listed\n")):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)


class FakeGitHub:
    def __init__(self):
        self.archives, self.asked = {}, []
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                gh.asked.append(self.path)
                body = gh.archives.get(self.path)
                self.send_response(200 if body else 404)
                self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                self.wfile.write(body or b"")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


class Installer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gh = FakeGitHub()
        cls.v = program_version()
        cls.gh.archives[f"/repos/example/lab-doctor/tarball/v{cls.v}"] = release(cls.v, with_extras)
        cls.gh.archives["/repos/example/lab-doctor/tarball/v98.0.0"] = release("97.0.0")   # mislabelled

    @classmethod
    def tearDownClass(cls):
        cls.gh.stop()

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ld-home-")
        self.addCleanup(shutil.rmtree, self.home, True)

    def install(self, version=None, access=None):
        env = dict(os.environ, HOME=self.home, LD_API=self.gh.url, LD_REPO="example/lab-doctor", LD_SKIP_SERVICE="1",
                   LD_VERSION=version or self.v)
        env.pop("LD_GITHUB_TOKEN", None)
        env.pop("LD_ACCESS", None)
        if access is not None:
            env["LD_ACCESS"] = access
        return subprocess.run(["sh", os.path.join(ROOT, "install.sh")], env=env, capture_output=True, text=True,
                              timeout=120, start_new_session=True, stdin=subprocess.DEVNULL)

    def test_installer_names_this_release(self):
        self.assertEqual(installer_version(), program_version(), "install.sh must install the version it ships with")

    def test_installs_only_the_program(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = os.path.join(self.home, "labdoctor")
        got = set(os.listdir(d)) - {"__pycache__"}
        with open(os.path.join(ROOT, "UPDATE_FILES")) as f:
            listed = {l.strip() for l in f if l.strip() and not l.startswith("#")}
        self.assertEqual(got, (listed & set(os.listdir(ROOT))) | {"UPDATE_FILES", "config.example.json", "config.json", "audit"})
        with open(os.path.join(d, "config.json")) as f:
            self.assertEqual(json.load(f), {"access": "look"}, "1.11.0: no keyboard to ask: look only")
        self.assertNotIn("tests", got)
        self.assertEqual(os.stat(d).st_mode & 0o777, 0o700, "the folder is private to its user")
        self.assertTrue(os.access(os.path.join(d, "set-secret.sh"), os.X_OK))
        self.assertFalse(os.path.exists(os.path.join(d, "secrets.env")), "no password set without a keyboard")
        again = self.install()
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already installed", again.stderr)

    def test_refuses_a_release_that_is_not_what_it_says(self):
        r = self.install("98.0.0")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("contains Lab Doctor 97.0.0", r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "labdoctor")), "nothing left behind")

    def test_missing_release_leaves_nothing(self):
        r = self.install("96.0.0")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.home, "labdoctor")))

    def test_access_chosen_at_install(self):
        """1.11.0: look only or look plus actions you approve; never anything else."""
        r = self.install(access="act")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.home, "labdoctor", "config.json")) as f:
            self.assertEqual(json.load(f)["access"], "act")
        self.assertIn("actions you approve", r.stdout)
        shutil.rmtree(os.path.join(self.home, "labdoctor"))
        bad = self.install(access="admin")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("LD_ACCESS must be look or act", bad.stderr)
        with open(os.path.join(ROOT, "install.sh")) as f:
            text = f.read()
        self.assertIn("never gets full admin rights", text)

    def test_odd_input_refused(self):
        r = self.install("1.0; rm -rf /")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("must look like", r.stderr)


if __name__ == "__main__":
    unittest.main()
