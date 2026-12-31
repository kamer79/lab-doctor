"""Privacy: the published files must not describe anyone's own lab. Example addresses use 192.0.2.x, the range
reserved for documentation; no home-network addresses and no email addresses are allowed.

Your own lab's names (nodes, machines, devices) go in tests/private_words.txt, one per line. That file is in
.gitignore, so it is never published, and this test then also refuses any file that names them."""
import os
import re
import subprocess
import unittest

from support import ROOT

PRIVATE_WORDS_FILE = os.path.join(ROOT, "tests", "private_words.txt")


def private_words():
    try:
        with open(PRIVATE_WORDS_FILE, encoding="utf-8") as f:
            return {l.strip().lower() for l in f if l.strip() and not l.startswith("#")}
    except OSError:
        return set()


HOME_IP = re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b")
ALLOWED_IPS = {"192.168.0.0"}                       # a network range (the HTTPS CA's limits), not an address
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ALLOWED_EMAILS = {"noreply@anthropic.com"}
# 1.10.0: a full network-card address (MAC) copied from a real network is as private as an IP. Examples must look
# made up: "00:00" in the device half, the last three pairs (BC:24:11:00:00:01), or be one of the few listed here.
MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
ALLOWED_MACS = {"00:12:34:56:78:9a"}


def real_looking_mac(m):
    m = m.lower().replace("-", ":")
    return "00:00" not in m[9:] and m not in ALLOWED_MACS


WORD = re.compile(r"[a-z0-9][a-z0-9.-]*[a-z0-9]|[a-z0-9]")


def published_files():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        files = [f for f in out.splitlines() if f]
    except (OSError, subprocess.CalledProcessError):
        files = []
        for top, dirs, names in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            files += [os.path.relpath(os.path.join(top, n), ROOT) for n in names]
    # the local private list is never published, even where this runs on a download without git
    return [f for f in files if os.path.isfile(os.path.join(ROOT, f)) and f != os.path.join("tests", "private_words.txt")]


def names_private(line, private):
    words = set(WORD.findall(line.lower()))
    words |= {p for w in words for p in re.split(r"[.-]", w) if p}
    return bool(words & private)


class Privacy(unittest.TestCase):
    def test_no_private_lab_details_in_published_files(self):
        found, private = [], private_words()
        for f in published_files():
            try:
                with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
                    text = fh.read()
            except (UnicodeDecodeError, OSError):
                continue                                         # images and other binary files
            for n, line in enumerate(text.splitlines(), 1):
                if names_private(line, private):
                    found.append(f"{f}:{n}: a private name")
                for ip in HOME_IP.findall(line):
                    if ip not in ALLOWED_IPS:
                        found.append(f"{f}:{n}: home-network address {ip} (use 192.0.2.x in examples)")
                for m in MAC.findall(line):
                    if real_looking_mac(m):
                        found.append(f"{f}:{n}: network-card address {m} (use a made-up one such as BC:24:11:00:00:01)")
                for m in EMAIL.finditer(line):
                    if m.group(0).lower() not in ALLOWED_EMAILS:
                        found.append(f"{f}:{n}: email address")
        self.assertEqual(found, [], "private details in published files:\n" + "\n".join(found))

    def test_the_check_catches_what_it_should(self):
        self.assertNotIn("proxmox", private_words(), "ordinary words stay allowed")
        with open(os.path.join(ROOT, ".gitignore")) as f:
            self.assertIn("tests/private_words.txt", f.read().split())
        self.assertTrue(names_private("Node ZZnode on zznode-backup.lan", {"zznode"}))
        self.assertFalse(names_private("Proxmox node pve1", {"zznode"}))
        self.assertTrue(HOME_IP.search("open http://" + "192.168." + "1.20:8443"))
        self.assertTrue(real_looking_mac("00:00:C0:" + "09:06:7f"))          # copied from a real network: caught
        self.assertFalse(real_looking_mac("00:00:c0:00:00:02"))
        self.assertFalse(real_looking_mac("bc:24:11:00:00:65"))
        self.assertTrue(EMAIL.search("write to someone" + "@" + "example.org"))


if __name__ == "__main__":
    unittest.main()
