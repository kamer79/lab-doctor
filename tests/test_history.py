"""Deeper charts (1.5.0): a node, guest or storage over a day, week or month from Proxmox's own history,
read only, with problems marked where they started."""
import re
import time
import unittest

from support import lab, reset, run


class ProxmoxHistory(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        run(self.m)                      # builds the map the history is checked against
        lab().calls.clear()

    def rrd_calls(self):
        return [c for c in lab().calls if "rrddata" in c[1]]

    def test_guest_node_and_storage(self):
        h = self.m.history
        code, d = h.read("guest:101", "week")
        self.assertEqual(code, 200, d)
        self.assertEqual(d["cols"], ["time", "cpu", "mem", "netin", "netout", "diskread", "diskwrite"])
        self.assertEqual(d["name"], "CT 101 webapp")
        self.assertGreater(len(d["rows"]), 50)
        self.assertTrue(all(0 <= r[1] <= 100 for r in d["rows"] if r[1] is not None), "CPU in %")
        self.assertTrue(any(r[1] is None for r in d["rows"]), "a gap in Proxmox's history stays a gap")
        self.assertEqual(round(d["x1"] - d["x0"]), 7 * 86400)
        code, d = h.read("node:n1", "day")
        self.assertEqual((code, d["cols"][:3]), (200, ["time", "cpu", "mem"]))
        code, d = h.read("storage:nas", "month")
        self.assertEqual((code, d["cols"][1], d["via"]), (200, "used_pct", "n1"))
        paths = [c[1] for c in self.rrd_calls()]
        self.assertEqual(paths, ["/nodes/n1/lxc/101/rrddata?timeframe=week&cf=AVERAGE",
                                 "/nodes/n1/rrddata?timeframe=day&cf=AVERAGE",
                                 "/nodes/n1/storage/nas/rrddata?timeframe=month&cf=AVERAGE"])

    def test_only_reads_with_the_read_only_token(self):
        self.m.history.read("guest:201", "day")
        calls = self.rrd_calls()
        self.assertTrue(calls)
        self.assertTrue(all(c[0] == "GET" for c in calls))
        self.assertNotIn("power", {c[2] for c in calls})

    def test_kept_for_five_minutes(self):
        h = self.m.history
        h.read("guest:101", "day")
        h.read("guest:101", "day")
        self.assertEqual(len(self.rrd_calls()), 1)
        h.read("guest:101", "day", now=time.time() + 400)
        self.assertEqual(len(self.rrd_calls()), 2)

    def test_only_items_on_the_map(self):
        h = self.m.history
        for item, rng in (("guest:999", "day"), ("node:nope", "day"), ("storage:nope", "day")):
            self.assertEqual(h.read(item, rng)[0], 404, item)
        for item, rng in (("guest:101", "year"), ("node:../../access", "day"), ("vm:101", "day"), ("", "day"),
                          ("node:n1/rrddata?x=1", "day")):
            self.assertEqual(h.read(item, rng)[0], 400, item)
        self.assertEqual(self.rrd_calls(), [], "nothing asked from Proxmox for a refused request")

    def test_refused_history_says_what_to_do(self):
        lab().scenario["rrd_refused"] = True
        code, d = self.m.history.read("guest:101", "day")
        self.assertEqual(code, 502)
        self.assertIn("PVEAuditor", d["error"])

    def test_problems_marked_where_they_started(self):
        h, now = self.m.history, time.time()
        incs = [{"finding": "svc.WebApp", "title": "WebApp not answering", "level": "warn", "opened": now - 7200,
                 "resolved": now - 3600, "affected_ids": []},
                {"finding": "nas.MyNAS", "title": "MyNAS not answering", "level": "crit", "opened": now - 5000,
                 "resolved": None, "affected_ids": ["svc.WebApp"]},
                {"finding": "svc.WebApp", "title": "Old one", "level": "warn", "opened": now - 9 * 86400,
                 "resolved": now - 8 * 86400, "affected_ids": []},
                {"finding": "node.offline.n2", "title": "n2 offline", "level": "crit", "opened": now - 100,
                 "resolved": None, "affected_ids": []}]
        m = self.m.depmap.current()
        got = h.marks("guest:101", now - 86400, m, incs)
        self.assertEqual([x["title"] for x in got], ["WebApp not answering", "MyNAS not answering"],
                         "its service's problems, also when caused by something else; not older ones, not other items")
        self.assertIsNone(got[1]["end"], "still open")
        self.assertEqual([x["title"] for x in h.marks("node:n2", now - 86400, m, incs)], ["n2 offline"])

    def test_problem_cards_point_at_their_chart(self):
        h, f = self.m.history, self.m.core.finding
        self.assertEqual(h.chart_item(f("svc.WebApp", "warn", "x")), "guest:101")
        self.assertEqual(h.chart_item(f("node.offline.n2", "crit", "x")), "node:n2")
        self.assertEqual(h.chart_item(f("node.n1.ram", "warn", "x")), "node:n1")
        self.assertEqual(h.chart_item(f("guest.stopped.102", "warn", "x")), "guest:102")
        self.assertIsNone(h.chart_item(f("internet.loss", "warn", "x")))
        rep = self.m.web.report()
        for x in rep["findings"]:
            if x["id"] == "guest.stopped.102":
                self.assertEqual(x["chart"], "guest:102")
            if x["level"] not in ("warn", "crit"):
                self.assertNotIn("chart", x)


class ThePage(unittest.TestCase):
    def setUp(self):
        self.page = reset().web.PAGE

    def test_look_closer_and_its_links(self):
        for part in ("function closerDraw", "'🔎 Look closer'", "/api/history?item=", "'📈 Charts'", "f.chart?'closer:'+f.chart",
                     "'Problems in this time'", "'Show the numbers'"):
            self.assertIn(part, self.page, part)

    def test_never_shows_the_word_null(self):
        """replaceChildren() writes a null argument as the text "null": every optional part must be filtered out."""
        bad = []
        for m in re.finditer(r"replaceChildren\(", self.page):
            i = j = m.end()
            depth = 1
            while depth:
                depth += {"(": 1, ")": -1}.get(self.page[j], 0)
                j += 1
            depth, args, cur = 0, [], ""
            for c in self.page[i:j - 1]:
                depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(c, 0)
                if c == "," and depth == 0:
                    args.append(cur)
                    cur = ""
                else:
                    cur += c
            args.append(cur)
            bad += [a.strip()[-50:] for a in args if re.search(r":\s*null\s*$", a.strip()) or a.strip() == "null"]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
