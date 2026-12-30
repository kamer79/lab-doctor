"""1.7.0: the page lives in its own files, and the data can live in a folder of its own."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from support import ROOT, ld

STATIC = os.path.join(ROOT, "lab_doctor", "static")


class PageFiles(unittest.TestCase):
    def test_page_is_built_from_the_three_files(self):
        page = ld().web.PAGE
        with open(os.path.join(STATIC, "page.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertEqual(html.count("/*@app.css*/"), 1)
        self.assertEqual(html.count("/*@app.js*/"), 1)
        self.assertNotIn("/*@app.", page)
        for name in ("app.css", "app.js"):
            with open(os.path.join(STATIC, name), encoding="utf-8") as f:
                self.assertIn(f.read(), page)
        self.assertTrue(page.startswith("<!doctype html>") and page.endswith("</script></body></html>"))

    def test_static_files_ship_with_updates(self):
        u = ld().updater
        self.assertIn("lab_doctor", u.UPDATE_FILES)
        files = u._tree_files(ROOT, ["lab_doctor"])
        for name in ("page.html", "app.css", "app.js"):
            self.assertIn("lab_doctor/static/" + name, files)


SHOW_PATHS = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from lab_doctor import core, security, settings, incidents, metrics, intelligence, backuplog, diagnostics, rootcause, disks, updater, web
print(json.dumps({"base": core.BASE, "data": core.DATA_DIR, "cfg": core.CFG, "secret": sorted(core.SECRETS),
    "files": [core.AUDIT_DIR, core.ALERT_STATE_FILE, security.PINS_FILE, security.CA_FILE, security.TLS_DIR,
              incidents.DISMISS_FILE, incidents.MAINT_FILE, metrics.FILE, intelligence.AI_FILE, backuplog.CACHE_FILE,
              diagnostics.NODE_DIR, rootcause.INC_FILE, disks.STATE_FILE, updater.BACKUP_DIR, updater.INSTALLED_LIST,
              updater.PENDING_FILE],
    "program": [diagnostics.REPORTER_FILE, web.STATIC_DIR]}))
"""


class DataFolder(unittest.TestCase):
    def setUp(self):
        self.prog = tempfile.mkdtemp(prefix="ld-prog-")
        self.data = os.path.join(tempfile.mkdtemp(prefix="ld-data-"), "lab doctor data")
        for item in ("labdoctor.py", "lab_doctor", "assets", "reporter", "UPDATE_FILES"):
            src = os.path.join(ROOT, item)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(self.prog, item), ignore=shutil.ignore_patterns("__pycache__"))
            elif os.path.isfile(src):
                shutil.copy2(src, self.prog)
        self.before = self._listing(self.prog)

    def tearDown(self):
        shutil.rmtree(self.prog, ignore_errors=True)
        shutil.rmtree(os.path.dirname(self.data), ignore_errors=True)

    @staticmethod
    def _listing(folder):
        out = set()
        for d, dirs, files in os.walk(folder):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            out |= {os.path.relpath(os.path.join(d, f), folder) for f in files}
        return out

    def _run(self, args, data=True):
        env = {k: v for k, v in os.environ.items() if k != "LABDOCTOR_DATA_DIR"}
        if data:
            env["LABDOCTOR_DATA_DIR"] = self.data
        return subprocess.run([sys.executable, "-I", *args], env=env, capture_output=True, text=True, timeout=60)

    def test_data_files_go_to_the_data_folder(self):
        os.makedirs(self.data)
        with open(os.path.join(self.data, "config.json"), "w") as f:
            json.dump({"lab_name": "data folder test"}, f)
        with open(os.path.join(self.data, "secrets.env"), "w") as f:
            f.write("TEST_KEY=x\n")
        r = self._run(["-c", SHOW_PATHS, self.prog])
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["data"], self.data)
        self.assertEqual(got["cfg"].get("lab_name"), "data folder test")
        self.assertEqual(got["secret"], ["TEST_KEY"])
        for path in got["files"]:
            self.assertTrue(path.startswith(self.data + os.sep), path)
        for path in got["program"]:
            self.assertTrue(path.startswith(self.prog + os.sep), path)

    def test_missing_data_folder_is_made_private(self):
        r = self._run(["-c", SHOW_PATHS, self.prog])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.stat(self.data).st_mode & 0o777, 0o700)

    def test_without_the_setting_data_stays_next_to_the_program(self):
        r = self._run(["-c", SHOW_PATHS, self.prog], data=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["data"], got["base"])
        self.assertEqual(os.path.realpath(got["base"]), os.path.realpath(self.prog))

    def test_selftest_writes_nothing_into_the_program_folder(self):
        r = self._run([os.path.join(self.prog, "labdoctor.py"), "--selftest"])
        self.assertIn("SELFTEST OK", r.stdout, r.stderr)
        self.assertEqual(self._listing(self.prog), self.before)


if __name__ == "__main__":
    unittest.main()
