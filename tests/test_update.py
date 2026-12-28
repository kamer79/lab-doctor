"""Self-update: install, refuse bad releases, never touch config or keys, undo a half-finished copy,
roll back, and the start-up guard. Also proves that the previous release's updater (0.9.9) can install
this modular version."""
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

from support import ROOT, ld, program_copy, reset

NEXT, LATER = "99.0.1", "99.0.2"      # test releases, always newer than the real version
PROGRAM = ["labdoctor.py", "lab_doctor", "UPDATE_FILES", "assets", "CHANGELOG.md", "set-secret.sh"]


def release(version, mutate=None, root=ROOT):
    """A release archive like GitHub's: one top folder holding the program, version set inside."""
    work = tempfile.mkdtemp(prefix="ld-rel-")
    top = os.path.join(work, "example-lab-doctor-abc1234")
    os.makedirs(top)
    for item in PROGRAM:
        src = os.path.join(root, item)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(top, item), ignore=shutil.ignore_patterns("__pycache__"))
        elif os.path.isfile(src):
            shutil.copy2(src, top)
    p = os.path.join(top, "labdoctor.py")
    with open(p) as f:
        text = re.sub(r'^VERSION = "[^"]+"', f'VERSION = "{version}"', f.read(), flags=re.M)
    with open(p, "w") as f:
        f.write(text)
    if mutate:
        mutate(top)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.add(top, arcname=os.path.basename(top))
    shutil.rmtree(work)
    return buf.getvalue()


class Update(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.u = self.m.updater
        self.folder = program_copy()
        self.saved = tempfile.mkdtemp(prefix="ld-saved-")
        for item in PROGRAM + ["config.json", "secrets.env"]:
            src = os.path.join(self.folder, item)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(self.saved, item))
            elif os.path.isfile(src):
                shutil.copy2(src, self.saved)
        self.restarts = []
        self._orig = (self.u.gh_download, self.u.restart_self, self.u.VERSION)
        self.u.restart_self = lambda delay=0: self.restarts.append(1)
        self.u.VERSION = self.current = ld().core.VERSION

    def tearDown(self):
        self.u.gh_download, self.u.restart_self, self.u.VERSION = self._orig
        for item in os.listdir(self.saved):
            dst = os.path.join(self.folder, item)
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            src = os.path.join(self.saved, item)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
        for extra in ("backups", "update_pending.json", "new_module"):
            p = os.path.join(self.folder, extra)
            shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else (os.path.exists(p) and os.remove(p))
        shutil.rmtree(self.saved)

    def version_on_disk(self):
        with open(os.path.join(self.folder, "labdoctor.py")) as f:
            return re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)

    def serve(self, data):
        self.u.gh_download = lambda path: data

    def test_new_install_downloads_from_the_project_repo(self):
        asked = []
        data = release(NEXT)
        self.u.gh_download = lambda path: asked.append(path) or data
        cfg = ld().core.CFG
        saved = cfg.pop("repo", None)
        try:
            self.u.install_update(NEXT, "test")
        finally:
            if saved is not None:
                cfg["repo"] = saved
        self.assertEqual(asked, [f"/repos/{ld().core.DEFAULT_REPO}/tarball/v{NEXT}"], "no repo setting: the project's own")
        self.assertEqual(self.u.UPDATE_STATE["error"], "")

    def test_install_keeps_config_and_keys(self):
        def text(name):
            with open(os.path.join(self.folder, name)) as fh:
                return fh.read()
        cfg, keys = text("config.json"), text("secrets.env")

        def extra(top):
            os.makedirs(os.path.join(top, "new_module"))
            for name, mode, text in (("new_module/x.py", "w", "X = 1\n"), ("secrets.env", "w", "EVIL=1\n"),
                                     ("config.json", "w", "{}"),
                                     ("UPDATE_FILES", "a", "new_module\nsecrets.env\nconfig.json\n../escape\n.hidden\n")):
                with open(os.path.join(top, name), mode) as fh:
                    fh.write(text)
        self.serve(release(NEXT, extra))
        self.u.install_update(NEXT, "test")
        self.assertEqual(self.u.UPDATE_STATE["error"], "")
        self.assertEqual(self.version_on_disk(), NEXT)
        self.assertTrue(os.path.isfile(os.path.join(self.folder, "new_module", "x.py")), "new folders listed by the release are installed")
        self.assertEqual(text("config.json"), cfg)
        self.assertEqual(text("secrets.env"), keys)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.folder), "escape")))
        self.assertEqual(len(self.u.list_backups()), 1)
        self.assertEqual(self.restarts, [1])

    def test_refuses_mismatched_version(self):
        def lie(top):
            p = os.path.join(top, "labdoctor.py")
            with open(p) as fh:
                text = fh.read().replace(f'VERSION = "{NEXT}"', f'VERSION = "{LATER}"')
            with open(p, "w") as fh:
                fh.write(text)
        self.serve(release(NEXT, lie))
        self.u.install_update(NEXT, "test")
        self.assertIn(f"contains Lab Doctor {LATER}", self.u.UPDATE_STATE["error"])
        self.assertEqual(self.version_on_disk(), self.current)
        self.assertEqual(self.restarts, [])

    def test_refuses_release_that_fails_its_start_test(self):
        def broken(top):
            with open(os.path.join(top, "lab_doctor", "web.py"), "a") as fh:
                fh.write("\nthis is not python(\n")
        self.serve(release(NEXT, broken))
        self.u.install_update(NEXT, "test")
        self.assertTrue(self.u.UPDATE_STATE["error"])
        self.assertEqual(self.version_on_disk(), self.current)
        self.assertEqual(self.u.list_backups(), [], "nothing is touched before the test passes")

    def test_refuses_older_version(self):
        self.serve(release("0.0.1"))
        self.u.install_update("0.0.1", "test")
        self.assertIn("not newer", self.u.UPDATE_STATE["error"])

    def test_failed_copy_is_undone(self):
        self.serve(release(NEXT))
        real, calls = self.u._copy_set, []

        def flaky(src, dst, items=None):
            calls.append(1)
            if len(calls) == 2:                                   # 1 = backup, 2 = install
                shutil.copy2(os.path.join(src, "labdoctor.py"), os.path.join(dst, "labdoctor.py"))
                raise OSError("disk full (simulated)")
            return real(src, dst, items)
        self.u._copy_set = flaky
        try:
            self.u.install_update(NEXT, "test")
        finally:
            self.u._copy_set = real
        self.assertIn("put back", self.u.UPDATE_STATE["error"])
        self.assertEqual(self.version_on_disk(), self.current)

    def test_roll_back(self):
        self.serve(release(NEXT))
        self.u.install_update(NEXT, "test")
        self.assertEqual(self.version_on_disk(), NEXT)
        self.u.rollback(self.u.list_backups()[0]["name"], "test")
        self.assertEqual(self.version_on_disk(), self.current)

    def test_keeps_the_newest_copies_by_date_not_by_name(self):
        # Real case: as text, 0.9.9 sorted above 0.9.10+, so every new copy was pruned at once.
        for name in ("0.9.7-20261218-000159", "0.9.8-20261218-002923", "0.9.9-20261219-004815",
                     "0.9.10-20261219-115701", "0.9.17-20261220-234428"):
            os.makedirs(os.path.join(self.u.BACKUP_DIR, name))
        made = self.u._backup_current()
        kept = [b["name"] for b in self.u.list_backups()]
        self.assertEqual(kept, [made, "0.9.17-20261220-234428", "0.9.10-20261219-115701"])

    def test_start_up_guard_rolls_back_after_three_failed_starts(self):
        self.serve(release(NEXT))
        self.u.install_update(NEXT, "test")
        with open(self.u.PENDING_FILE) as f:
            p = json.load(f)
        p["starts"] = 2
        with open(self.u.PENDING_FILE, "w") as fh:
            json.dump(p, fh)
        self.u.update_startup_guard()                             # third start
        self.assertEqual(self.version_on_disk(), self.current)


class PreviousUpdaterInstallsThisRelease(unittest.TestCase):
    """The 0.9.9 updater (the first that reads the release file list) must be able to install this version."""

    def test_0_9_9_updater(self):
        try:
            old = subprocess.run(["git", "-C", ROOT, "show", "v0.9.9:labdoctor.py"], capture_output=True, text=True,
                                 check=True).stdout
        except Exception:
            try:
                old = subprocess.run(["git", "-C", ROOT, "show", "c7345a8:labdoctor.py"], capture_output=True,
                                     text=True, check=True).stdout
            except Exception:
                self.skipTest("0.9.9 is not in this checkout's history")
        site = tempfile.mkdtemp(prefix="ld-old-")
        try:
            with open(os.path.join(site, "labdoctor.py"), "w") as fh:
                fh.write(old)
            shutil.copy2(os.path.join(program_copy(), "config.json"), site)
            shutil.copy2(os.path.join(program_copy(), "secrets.env"), site)
            spec = importlib.util.spec_from_file_location("old_labdoctor", os.path.join(site, "labdoctor.py"))
            old_mod = importlib.util.module_from_spec(spec)
            argv, sys.argv = sys.argv, ["labdoctor.py"]
            try:
                spec.loader.exec_module(old_mod)
            finally:
                sys.argv = argv
            self.assertEqual(old_mod.VERSION, "0.9.9")
            new_version = ld().core.VERSION
            data = release(new_version)
            old_mod.gh_download = lambda path: data
            old_mod.restart_self = lambda delay=0: None
            old_mod.install_update(new_version, "test")
            self.assertEqual(old_mod.UPDATE_STATE["error"], "", "the 0.9.9 updater refused this release")
            self.assertTrue(os.path.isfile(os.path.join(site, "lab_doctor", "web.py")), "lab_doctor/ was not installed")
            r = subprocess.run([sys.executable, "-I", os.path.join(site, "labdoctor.py"), "--selftest"],
                               cwd=site, capture_output=True, text=True, timeout=120)
            self.assertIn(f"SELFTEST OK {new_version}", r.stdout, r.stderr)
        finally:
            shutil.rmtree(site, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class UpdateCardLeadsToTheUpdate(unittest.TestCase):
    """1.1.1: the "Lab Doctor x → y available" card has a button to the update screen, and its notes are plain text."""
    def test_release_notes_are_plain_text(self):
        notes = ld().diagnostics.changelog_since(
            "## 1.0.0 — old\n- old\n## 99.0.0 — new\n- **Bold thing:** uses `code` here\n", "1.0.0")
        self.assertEqual(notes, "99.0.0:\n  - Bold thing: uses code here")

    def test_card_has_a_button_to_the_update_screen(self):
        page = ld().web.PAGE
        self.assertIn("⬆ Update Lab Doctor", page)
        self.assertIn("function goUpdate()", page)
