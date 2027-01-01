"""1.11.0: what Lab Doctor may do, chosen at install: look only, or look plus the actions you approve. No full admin."""
import unittest

from support import ld, reset, run


class Access(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_installs_from_before_keep_their_fixes(self):
        self.assertNotIn("access", self.m.core.CFG)
        self.assertTrue(self.m.remediation.actions_allowed())
        found = run(self.m)
        self.assertIn("guest.stopped.102", found)
        self.assertTrue(self.m.remediation.fix_ready("guest.stopped.102"))

    def test_look_only_offers_and_runs_nothing(self):
        run(self.m)
        self.m.settings.apply_settings({"access": "look"}, "tester")
        self.assertFalse(self.m.remediation.fix_ready("guest.stopped.102"))
        err = self.m.remediation.start_fix("guest.stopped.102", "tester", "page")
        self.assertIn("look only", err)
        page = self.m.web.report()
        f = next(x for x in page["findings"] if x["id"] == "guest.stopped.102")
        self.assertNotIn("fix_label", f, "no fix button in look-only mode")
        self.m.settings.apply_settings({"access": "act"}, "tester")
        f = next(x for x in self.m.web.report()["findings"] if x["id"] == "guest.stopped.102")
        self.assertTrue(f["fix_label"].startswith("Start"))

    def test_only_two_choices(self):
        for bad in ("admin", "root", "full", "", None, True):
            with self.assertRaises(ValueError):
                self.m.settings.apply_settings({"access": bad}, "tester")
        self.m.settings.apply_settings({"access": "look"}, "tester")
        last = [r for r in self.m.core.read_audit() if r.get("kind") == "settings.changed"]
        self.assertTrue(last, "the change is in the audit log")

    def test_settings_show_what_each_action_needs(self):
        run(self.m)
        a = self.m.settings.settings_view()["access"]
        self.assertEqual(a["mode"], "act")
        self.assertTrue(a["power_token"])
        self.assertEqual(a["restart"]["why"], "permission")           # tests: no permission to restart
        self.assertTrue(a["restart"]["cmd"].endswith("allow-restart.sh"))
        page = ld().web.PAGE
        for part in ("function mayDoPanel", "What Lab Doctor may do", "never gets full admin rights", "Look only: checks and alerts"):
            self.assertIn(part, page, part)


if __name__ == "__main__":
    unittest.main()
