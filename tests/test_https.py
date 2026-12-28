"""HTTPS for the page: own CA and certificate, encrypted page, the old address only forwards, Secure cookie,
alerts point at HTTPS, the CA can be downloaded and can't vouch for real websites, and a new certificate on request."""
import hashlib
import http.client
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import unittest

from golden import free_port
from support import ROOT, lab, write_site

PASSWORD = "correct-horse-battery"


class Https(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("openssl"):
            raise unittest.SkipTest("OpenSSL not installed")
        cls.work = tempfile.mkdtemp(prefix="ld-https-")
        for item in ("labdoctor.py", "lab_doctor", "assets", "UPDATE_FILES", "CHANGELOG.md"):
            src = os.path.join(ROOT, item)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, os.path.join(cls.work, item))
        cls.port, cls.hport = free_port(), free_port()
        write_site(cls.work, lab(), cls.port, {"https": True, "https_port": cls.hport,
                                                "page_url": f"http://127.0.0.1:{cls.port}"})
        salt = "22" * 16
        h = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), bytes.fromhex(salt), 200_000).hex()
        with open(os.path.join(cls.work, "secrets.env"), "a") as f:
            f.write(f"ADMIN_PASS_HASH=pbkdf2$200000${salt}${h}\n")
        cls.proc = subprocess.Popen([sys.executable, "labdoctor.py"], cwd=cls.work,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.wait_up()

    @classmethod
    def wait_up(cls):
        for _ in range(120):
            try:
                cls.https("GET", "/api/session")
                return
            except (OSError, ssl.SSLError):
                time.sleep(0.25)
        raise RuntimeError("HTTPS page did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        shutil.rmtree(cls.work, ignore_errors=True)

    @classmethod
    def https(cls, method, path, body=None, headers=None):
        # trust only the Lab Doctor CA (what a device has after installing it), normal hostname (IP) check on
        ctx = ssl.create_default_context(cafile=os.path.join(cls.work, "tls", "ca-cert.pem"))
        c = http.client.HTTPSConnection("127.0.0.1", cls.hport, context=ctx, timeout=20)
        c.request(method, path, body=None if body is None else json.dumps(body),
                  headers=dict({"Content-Type": "application/json", "X-Lab-Doctor": "1"}, **(headers or {})))
        r = c.getresponse()
        out = (r.status, dict(r.getheaders()), r.read())
        c.close()
        return out

    def plain(self, method, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=b"{}" if method == "POST" else None,
                  headers={"Content-Type": "application/json", "X-Lab-Doctor": "1"})
        r = c.getresponse()
        out = (r.status, dict(r.getheaders()), r.read())
        c.close()
        return out

    def test_certificate_is_valid_for_this_address(self):
        status, _, _ = self.https("GET", "/")
        self.assertEqual(status, 200, "the certificate must pass a normal check for 127.0.0.1")

    def test_keys_are_owner_only(self):
        for k in ("page-key.pem", "ca-key.pem"):
            self.assertEqual(os.stat(os.path.join(self.work, "tls", k)).st_mode & 0o777, 0o600, k)

    def test_ca_download_needs_no_login_and_is_the_ca(self):
        status, h, body = self.https("GET", "/ca.crt")
        self.assertEqual(status, 200)
        self.assertIn("lab-doctor-ca.crt", h["Content-Disposition"])
        self.assertEqual(h["Content-Type"], "application/octet-stream", "Android must save it, not hand it to the system")
        with open(os.path.join(self.work, "tls", "ca-cert.pem"), "rb") as f:
            self.assertEqual(body, f.read())
        self.assertNotIn(b"PRIVATE KEY", body)

    def test_ca_can_only_vouch_for_home_addresses(self):
        tls = os.path.join(self.work, "tls")
        out = subprocess.run(["openssl", "x509", "-in", os.path.join(tls, "ca-cert.pem"), "-noout", "-text"],
                             capture_output=True, text=True).stdout
        self.assertIn("CA:TRUE, pathlen:0", out)
        self.assertIn("Name Constraints: critical", out)
        with tempfile.TemporaryDirectory() as t:     # a fake google.com certificate signed with the CA key
            subprocess.run(["openssl", "req", "-x509", "-CA", os.path.join(tls, "ca-cert.pem"),
                            "-CAkey", os.path.join(tls, "ca-key.pem"), "-newkey", "rsa:2048", "-nodes",
                            "-keyout", os.path.join(t, "k"), "-out", os.path.join(t, "c"), "-days", "2",
                            "-subj", "/CN=google.com", "-addext", "subjectAltName=DNS:google.com"],
                           capture_output=True, check=True)
            r = subprocess.run(["openssl", "verify", "-CAfile", os.path.join(tls, "ca-cert.pem"), os.path.join(t, "c")],
                               capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("permitted subtree violation", r.stdout + r.stderr)

    def test_old_address_only_forwards(self):
        status, h, _ = self.plain("GET", "/approve/ABCDEFGHIJKLMNOPQRSTUV")
        self.assertEqual(status, 301)
        self.assertEqual(h["Location"], f"https://127.0.0.1:{self.hport}/approve/ABCDEFGHIJKLMNOPQRSTUV")
        for path in ("/api/login", "/run", "/api/settings"):
            self.assertEqual(self.plain("POST", path)[0], 403, path)
        self.assertEqual(self.plain("GET", "/api/report")[0], 301, "data is never served on the old address")

    def test_ca_also_downloads_on_the_old_address(self):
        """1.1.2: a phone can't download it from the HTTPS page before it trusts it (the download stays paused)."""
        status, h, body = self.plain("GET", "/ca.crt")
        self.assertEqual(status, 200)
        self.assertEqual(h["Content-Type"], "application/octet-stream")
        with open(os.path.join(self.work, "tls", "ca-cert.pem"), "rb") as f:
            self.assertEqual(body, f.read())
        self.assertNotIn(b"PRIVATE KEY", body)
        self.assertEqual(self.plain("GET", "/ca.crt.bak")[0], 301, "nothing else is served there")

    def test_login_cookie_is_secure(self):
        status, h, _ = self.https("POST", "/api/login", {"password": PASSWORD})
        self.assertEqual(status, 200)
        self.assertIn("Secure", h["Set-Cookie"])
        self.assertIn("HttpOnly", h["Set-Cookie"])

    def test_alerts_point_at_https(self):
        with open(os.path.join(self.work, "config.json")) as f:
            self.assertEqual(json.load(f)["page_url"], f"https://127.0.0.1:{self.hport}")

    def test_z_new_certificate_on_request(self):
        def fp(name="page-cert.pem"):
            with open(os.path.join(self.work, "tls", name)) as f:
                return hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest()
        before, ca_before = fp(), fp("ca-cert.pem")
        status, h, _ = self.https("POST", "/api/login", {"password": PASSWORD})
        cookie = h["Set-Cookie"].split(";")[0]
        status, _, body = self.https("POST", "/api/tls/renew", {}, {"Cookie": cookie})
        self.assertEqual(status, 200, body)
        self.assertNotEqual(fp(), before)
        self.assertEqual(fp("ca-cert.pem"), ca_before, "the CA stays, so devices keep trusting the page")
        time.sleep(3)
        self.wait_up()                                   # back, now serving the new certificate
        self.assertEqual(self.https("GET", "/")[0], 200)
        with open(os.path.join(self.work, "audit", sorted(os.listdir(os.path.join(self.work, "audit")))[-1])) as f:
            kinds = [json.loads(l)["kind"] for l in f]
        self.assertGreaterEqual(kinds.count("tls.certificate"), 2)
        self.assertEqual(kinds.count("tls.ca"), 1)


class OldSelfSignedCertificateIsReplaced(unittest.TestCase):
    """0.9.11 made a self-signed page certificate. 0.9.12 must replace it with one signed by the CA."""

    def test_upgrade(self):
        if not shutil.which("openssl"):
            self.skipTest("OpenSSL not installed")
        from support import ld
        sec = ld().security
        old = sec.TLS_DIR
        with tempfile.TemporaryDirectory() as t:
            try:
                sec.TLS_DIR, sec.TLS_CERT, sec.TLS_KEY = t, os.path.join(t, "page-cert.pem"), os.path.join(t, "page-key.pem")
                sec.CA_CERT, sec.CA_KEY = os.path.join(t, "ca-cert.pem"), os.path.join(t, "ca-key.pem")
                subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", sec.TLS_KEY,
                                "-out", sec.TLS_CERT, "-days", "800", "-subj", "/CN=Lab Doctor (old)",
                                "-addext", "subjectAltName=IP:127.0.0.1"], capture_output=True, check=True)
                self.assertTrue(sec.ensure_page_cert())
                r = subprocess.run(["openssl", "verify", "-CAfile", sec.CA_CERT, sec.TLS_CERT], capture_output=True)
                self.assertEqual(r.returncode, 0, "the page certificate must now be signed by the CA")
            finally:
                sec.TLS_DIR = old
                sec.TLS_CERT, sec.TLS_KEY = os.path.join(old, "page-cert.pem"), os.path.join(old, "page-key.pem")
                sec.CA_CERT, sec.CA_KEY = os.path.join(old, "ca-cert.pem"), os.path.join(old, "ca-key.pem")


class OpenThePageByName(unittest.TestCase):
    """1.2.1: a page name set in Settings (labdoctor.lan) goes into the page certificate, which then passes a
    normal name check; only home-network names are accepted."""

    def test_name_in_the_certificate(self):
        if not shutil.which("openssl"):
            self.skipTest("OpenSSL not installed")
        from support import ld
        m = ld()
        sec = m.security
        old, old_url = sec.TLS_DIR, m.core.CFG.get("page_url")
        with tempfile.TemporaryDirectory() as t:
            try:
                sec.TLS_DIR, sec.TLS_CERT, sec.TLS_KEY = t, os.path.join(t, "page-cert.pem"), os.path.join(t, "page-key.pem")
                sec.CA_CERT, sec.CA_KEY = os.path.join(t, "ca-cert.pem"), os.path.join(t, "ca-key.pem")
                m.core.CFG.pop("page_url", None)
                self.assertTrue(sec.ensure_page_cert())
                first = sec.cert_info()["fingerprint"]
                self.assertNotIn("labdoctor.lan", sec.cert_info()["names"])
                m.core.CFG["page_url"] = "https://labdoctor.lan:8443"
                self.assertTrue(sec.ensure_page_cert())
                info = sec.cert_info()
                self.assertNotEqual(info["fingerprint"], first, "a new page name makes a new certificate")
                self.assertIn("labdoctor.lan", info["names"])
                r = subprocess.run(["openssl", "verify", "-CAfile", sec.CA_CERT, "-verify_hostname", "labdoctor.lan",
                                    sec.TLS_CERT], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertTrue(sec.ensure_page_cert())
                self.assertEqual(sec.cert_info()["fingerprint"], info["fingerprint"], "no renewal when nothing changed")
            finally:
                sec.TLS_DIR = old
                sec.TLS_CERT, sec.TLS_KEY = os.path.join(old, "page-cert.pem"), os.path.join(old, "page-key.pem")
                sec.CA_CERT, sec.CA_KEY = os.path.join(old, "ca-cert.pem"), os.path.join(old, "ca-key.pem")
                if old_url is None:
                    m.core.CFG.pop("page_url", None)
                else:
                    m.core.CFG["page_url"] = old_url

    def test_only_home_names_are_accepted(self):
        from support import ld
        clean = ld().settings._clean_field
        for ok in ("https://labdoctor.lan:8443", "https://labdoctor.home.arpa:8443", "https://192.0.2.10:8443", ""):
            clean("page_url", ok)
        for bad in ("https://labdoctor.example.com:8443", "https://lab_doctor.lan"):
            with self.assertRaises(ValueError):
                clean("page_url", bad)


if __name__ == "__main__":
    unittest.main()
