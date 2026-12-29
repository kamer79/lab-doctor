"""1.5.1: the problems an outside review found in 1.5.0, each with the case that showed it."""
import copy
import glob
import os
import re
import threading
import unittest
from unittest import mock

from support import ROOT, lab, ld, reset, run

ROUTER = "127.0.0.9"      # the router address in the test config


class NodeUsesTheRouterForDns(unittest.TestCase):
    """Most homes use the router for DNS. That alone is not a problem."""

    def findings(self, servers, router_answer):
        m = reset()
        m.core.CFG["checks"]["router_dns"] = True
        lab().scenario["dns"] = {"n1": {f"dns{i}": s for i, s in enumerate(servers, 1)}}
        level = {"dns.router.bad": "warn", "dns.router.ok": "ok"}[router_answer]
        with mock.patch.object(m.runner, "check_router_dns", lambda: [m.core.finding(router_answer, level, "Router DNS")]):
            f = run(m)
        self.assertFalse([k for x in f.values() for k in x if k.startswith("_")], "no internal field may reach the page")
        return f

    def test_no_card_while_the_router_answers_correctly(self):
        self.assertNotIn("dns.node.n1", self.findings([ROUTER, "1.1.1.1"], "dns.router.ok"))

    def test_warns_when_the_router_gives_wrong_answers(self):
        f = self.findings([ROUTER, "1.1.1.1"], "dns.router.bad")
        self.assertEqual(f["dns.node.n1"]["level"], "warn")
        self.assertIn("dns.router.bad", f, "a node uses the router, so its wrong answers matter")

    def test_only_the_router_is_a_note_about_a_second_server(self):
        f = self.findings([ROUTER], "dns.router.ok")["dns.node.n1"]
        self.assertEqual(f["level"], "info")
        self.assertIn("only one DNS server", f["title"])


class ServiceAnswers(unittest.TestCase):
    def level(self, code):
        m = reset()
        with mock.patch.object(m.diagnostics, "http_status", lambda url, timeout=5: code):
            return run(m)["svc.Fixed"]

    def test_a_server_error_is_a_problem(self):
        for code in (500, 502, 503):
            f = self.level(code)
            self.assertEqual(f["level"], "warn", code)
            self.assertIn(str(code), f["title"])

    def test_a_login_page_or_not_found_is_an_answer(self):
        for code in (200, 401, 403, 404):
            self.assertEqual(self.level(code)["level"], "ok", code)


class HttpsApps(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_settings_keep_https_and_refuse_anything_else(self):
        clean = self.m.settings._clean_services
        self.assertEqual(clean([{"name": "P", "ip": "192.0.2.9", "port": 9443, "scheme": "https"}])[0]["scheme"], "https")
        self.assertNotIn("scheme", clean([{"name": "P", "ip": "192.0.2.9", "port": 80, "scheme": "http"}])[0])
        with self.assertRaises(ValueError):
            clean([{"name": "P", "ip": "192.0.2.9", "port": 80, "scheme": "file"}])

    def test_the_wizard_adds_portainer_on_https(self):
        guest = copy.deepcopy(next(g for g in lab().scenario["guests"] if g.get("type") == "lxc"))
        guest.update(vmid=150, name="portainer")
        lab().scenario["guests"].append(guest)
        found = next(s for s in self.m.wizard.discover()["services"] if s["name"] == "Portainer")
        self.assertEqual(found["scheme"], "https")
        self.m.wizard.add_services([found], "test")
        self.assertEqual(next(s for s in self.m.core.CFG["services"] if s["name"] == "Portainer")["scheme"], "https")

    def test_the_page_can_set_it(self):
        self.assertIn("s-https", self.m.web.PAGE)


class ApprovalLink(unittest.TestCase):
    def test_full_address_when_none_is_set(self):
        m = reset({"page_url": ""})
        run(m)
        self.assertRegex(m.remediation.new_approval("guest.stopped.102"), r"^https?://[^/]+/approve/[\w-]+$")


class SharedState(unittest.TestCase):
    def test_contents_change_without_an_empty_moment(self):
        sizes = []

        class Watched(dict):
            def clear(self):
                raise AssertionError("must never be emptied")

            def pop(self, *a):
                sizes.append(len(self))
                return super().pop(*a)
        d = Watched(old=1, both=1)
        ld().core.replace_dict(d, {"both": 2, "new": 3})
        self.assertEqual(d, {"both": 2, "new": 3})
        self.assertTrue(all(n > 1 for n in sizes))

    def test_a_check_run_never_empties_the_keys(self):
        for path in glob.glob(os.path.join(ROOT, "lab_doctor", "*.py")):
            with open(path, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), r"\b(SECRETS|CFG|FIX_REGISTRY)\.clear\(", path)

    def test_a_removed_key_is_forgotten_at_the_next_run(self):
        m = reset()
        m.core.SECRETS["GONE_KEY"] = "was-removed-from-the-file"
        run(m)
        self.assertNotIn("GONE_KEY", m.core.SECRETS)


class LoginLimit(unittest.TestCase):
    def setUp(self):
        self.s = reset().security
        self.s.LOGIN_FAILS.clear()

    def test_guesses_sent_at_once_still_stop_at_five(self):
        gate, allowed = threading.Barrier(30), []

        def guess():
            gate.wait()
            allowed.append(self.s.login_attempt("192.0.2.7", 1000.0))
        threads = [threading.Thread(target=guess) for _ in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(allowed.count(True), 5)

    def test_right_password_and_time_reset_it(self):
        for _ in range(5):
            self.assertTrue(self.s.login_attempt("192.0.2.7", 1000.0))
        self.assertFalse(self.s.login_attempt("192.0.2.7", 1001.0))
        self.assertTrue(self.s.login_attempt("192.0.2.8", 1001.0), "other devices are not locked")
        self.assertTrue(self.s.login_attempt("192.0.2.7", 1601.0), "free again after 10 minutes")
        self.s.login_ok("192.0.2.7", "tok", 1601.0, 9999.0)
        self.assertNotIn("192.0.2.7", self.s.LOGIN_FAILS)
        self.s.SESSIONS.pop("tok", None)


class Small(unittest.TestCase):
    def test_no_maintenance_hides_a_changed_certificate(self):
        covers = reset().incidents.maint_covers
        f = {"id": "cluster.cert.127.0.0.1", "title": "x", "level": "crit"}
        for window in ({"kind": "all", "target": ""}, {"kind": "group", "target": "cluster"}, {"kind": "node", "target": "n1"}):
            self.assertFalse(covers(window, f), window)
        self.assertTrue(covers({"kind": "all", "target": ""}, {"id": "svc.X", "title": "x"}))

    def test_no_dates_from_the_authors_lab_in_messages(self):
        for path in glob.glob(os.path.join(ROOT, "lab_doctor", "*.py")):
            with open(path, encoding="utf-8") as f:
                self.assertIsNone(re.search(r"\b\d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* 20\d\d", f.read()), path)

    def test_page_colours_are_all_defined(self):
        page = ld().web.PAGE
        used, defined = set(re.findall(r"var\((--[\w-]+)\)", page)), set(re.findall(r"(--[\w-]+)\s*:", page))
        self.assertEqual(used - defined, set())


if __name__ == "__main__":
    unittest.main()
