"""Node reporters are experimental and off unless switched on: a new install gets no notes or setup items about them."""
import unittest

from support import reset


class ReportersOffByDefault(unittest.TestCase):
    def test_new_install_is_not_asked_to_install_them(self):
        m = reset()
        m.core.CFG.pop("node_reporters_enabled", None)
        self.assertEqual(m.diagnostics.check_node_reports(None), [])
        self.assertNotIn("Node reporters", [s["name"] for s in m.web.setup_status()])
        self.assertFalse(m.web.report()["reporters_enabled"])

    def test_switched_on_they_are_checked(self):
        m = reset({"node_reporters_enabled": True})
        self.assertIn("Node reporters", [s["name"] for s in m.web.setup_status()])
        self.assertTrue(m.web.report()["reporters_enabled"])


if __name__ == "__main__":
    unittest.main()
