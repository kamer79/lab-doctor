"""The map drawing (1.4.0): the lab Lab Doctor knows from Proxmox, drawn with live colours, details on a tap,
and saved as a picture. The page draws it; Lab Doctor only adds the worst open problem of each map item."""
import re
import unittest

from support import reset


def F(m, fid, level, title):
    return m.core.finding(fid, level, title)


class HealthOfEachMapItem(unittest.TestCase):
    def setUp(self):
        self.m = reset()

    def test_worst_open_problem_per_item(self):
        m = self.m
        res = [F(m, "node.offline.n1", "crit", "Node n1 is offline"),
               F(m, "nas.MyNAS", "warn", "MyNAS is slow"),
               F(m, "svc.Jellyfin", "warn", "Jellyfin not answering"),
               F(m, "arr.Sonarr.health", "warn", "Sonarr says a folder is missing"),
               F(m, "arr.Sonarr.queue", "crit", "Sonarr can't reach qBittorrent"),
               F(m, "guest.stopped.105", "warn", "CT 105 is stopped"),
               F(m, "storage.media", "ok", "media available"),
               F(m, "svc.Immich", "info", "Immich note")]
        h = m.rootcause.map_health(res)
        self.assertEqual(h["node:n1"]["level"], "crit")
        self.assertEqual(h["nas:MyNAS"]["level"], "warn")
        self.assertEqual(h["svc:Jellyfin"]["problems"], ["Jellyfin not answering"])
        self.assertEqual(h["svc:Sonarr"]["level"], "crit", "the worst of the two Sonarr problems")
        self.assertEqual(len(h["svc:Sonarr"]["problems"]), 2)
        self.assertEqual(h["guest:105"]["level"], "warn")
        self.assertNotIn("storage:media", h, "OK findings colour nothing")
        self.assertNotIn("svc:Immich", h, "notes colour nothing")

    def test_dismissed_left_out_and_maintenance_shown_as_such(self):
        m = self.m
        a = F(m, "svc.Jellyfin", "warn", "Jellyfin not answering")
        a["dismissed"] = {"at": 1, "by": "owner"}
        b = F(m, "node.offline.n2", "crit", "Node n2 is offline")
        b["maint"] = {"id": "x", "label": "n2", "until": 2}
        c = F(m, "nas.MyNAS", "warn", "MyNAS is slow")
        c["maint"] = {"id": "y", "label": "MyNAS", "until": 2}
        d = F(m, "nas.MyNAS.share", "crit", "Share not answering")
        h = m.rootcause.map_health([a, b, c, d])
        self.assertNotIn("svc:Jellyfin", h)
        self.assertEqual(h["node:n2"]["level"], "maint")
        self.assertEqual(h["nas:MyNAS.share"]["level"], "crit")
        self.assertEqual(h["nas:MyNAS"]["level"], "maint")

    def test_a_few_titles_at_most(self):
        m = self.m
        res = [F(m, f"arr.Sonarr.p{i}", "warn", f"Problem {i}") for i in range(9)]
        self.assertEqual(len(m.rootcause.map_health(res)["svc:Sonarr"]["problems"]), 5)


class TheDrawingOnThePage(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.page = self.m.web.PAGE
        start = self.page.index("// ---- Map drawing (1.4.0)")
        self.js = self.page[start:self.page.index("async function mapTab()", start)]

    def test_page_has_the_drawing_and_both_ways_to_save(self):
        for part in ("function drawMap", "id:'map-draw'", "Save as picture (PNG)'", "'Save as SVG'", "'🖼️ Drawing'",
                     "'📋 List and changes'", "not the real cabling", "'aria-live':'polite'"):
            self.assertIn(part, self.page, part)

    def test_names_are_text_never_html(self):
        self.assertNotIn("innerHTML", self.js)
        self.assertNotIn("insertAdjacentHTML", self.js)

    def test_status_never_by_colour_alone(self):
        marks = re.search(r"const MMARK=\{([^}]*)\}", self.js).group(1)
        words = re.search(r"MWORD=\{([^}]*)\}", self.js).group(1)
        for level in ("ok", "warn", "crit", "maint", "off"):
            self.assertIn(level + ":", marks)
            self.assertIn(level + ":", words)

    def test_blocks_can_be_used_with_a_keyboard(self):
        self.assertIn("tabindex:0,role:'button'", self.js)
        self.assertIn("e.key==='Enter'", self.js)


if __name__ == "__main__":
    unittest.main()
