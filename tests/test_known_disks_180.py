"""1.8.0: "I know, it's needed" for a USB stick whose health can't be read, and the Created by part of the page."""
import json
import os
import unittest

from support import lab, ld, program_copy, reset, run
from test_disks import disk


class KnownDisk(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.s = lab().scenario
        self.s["disks"] = {"n1": [disk("sda", "hdd"), disk("sdb", "usb", health="UNKNOWN", serial="USB-SECRET-77", model="Boot Stick")]}

    def check(self):
        self.m.disks.CACHE["at"] = 0
        return run(self.m)

    def test_keep_it_hides_the_note_and_shows_the_reason(self):
        f = self.check()["drive.n1.sdb.unknown"]
        self.assertEqual(f["level"], "info")
        self.assertIn("I know, it's needed", f["fix"])
        key = f["accept"]
        self.m.settings.accept_disk(key, "  boot   stick, must stay plugged in ", "test")
        self.assertNotIn("drive.n1.sdb.unknown", {x["id"] for x in self.m.core.STATE["findings"]})
        saved = self.m.core.CFG["known_disks"][key]
        self.assertEqual((saved["node"], saved["model"], saved["reason"]), ("n1", "Boot Stick", "boot stick, must stay plugged in"))
        found = self.check()
        self.assertNotIn("drive.n1.sdb.unknown", found)
        stick = next(x for x in self.m.disks.disk_view()["nodes"]["n1"] if x["dev"] == "sdb")
        self.assertEqual(stick["known"], "boot stick, must stay plugged in")
        audit = ""
        for name in os.listdir(os.path.join(program_copy(), "audit")):
            with open(os.path.join(program_copy(), "audit", name)) as fh:
                audit += fh.read()
        self.assertIn("disk.accepted", audit)

    def test_the_serial_number_is_never_saved_or_shown(self):
        key = self.check()["drive.n1.sdb.unknown"]["accept"]
        self.m.settings.accept_disk(key, "boot stick", "test")
        self.check()
        with open(os.path.join(program_copy(), "config.json")) as f:
            config = f.read()
        page = json.dumps(self.m.web.report()) + json.dumps(self.m.settings.settings_view())
        for text in (config, page):
            self.assertNotIn("USB-SECRET-77", text)

    def test_same_stick_under_a_new_name_is_still_known(self):
        key = self.check()["drive.n1.sdb.unknown"]["accept"]
        self.m.settings.accept_disk(key, "boot stick", "test")
        self.s["disks"]["n1"][1]["devpath"] = "/dev/sdc"
        found = self.check()
        self.assertFalse([k for k in found if k.startswith("drive.n1.sdc") or ".missing." in k])

    def test_missing_stick_warns_and_forgetting_stops_it(self):
        key = self.check()["drive.n1.sdb.unknown"]["accept"]
        self.m.settings.accept_disk(key, "boot stick", "test")
        self.s["disks"]["n1"].pop()
        found = self.check()
        miss = found[f"drive.n1.missing.{key[:8]}"]
        self.assertEqual(miss["level"], "warn")
        self.assertIn("Boot Stick", miss["title"])
        self.assertIn("boot stick", miss["detail"])
        self.assertEqual(self.m.core.category(miss["id"]), "storage")
        self.m.settings.forget_disk(key, "test")
        self.assertNotIn(f"drive.n1.missing.{key[:8]}", self.check())
        self.assertEqual(self.m.core.CFG.get("known_disks"), {})

    def test_only_a_card_on_screen_can_be_kept_and_a_reason_is_needed(self):
        key = self.check()["drive.n1.sdb.unknown"]["accept"]
        with self.assertRaises(ValueError):
            self.m.settings.accept_disk("0123456789abcdef", "boot stick", "test")
        with self.assertRaises(ValueError):
            self.m.settings.accept_disk(key, "   ", "test")
        with self.assertRaises(ValueError):
            self.m.settings.forget_disk("0123456789abcdef", "test")

    def test_the_page_has_the_button_and_the_list(self):
        page = ld().web.PAGE
        for part in ("function acceptDisk", "/api/disks/accept", "/api/disks/forget", "Disks you keep on purpose", "kept on purpose: "):
            self.assertIn(part, page)


class CreatedBy(unittest.TestCase):
    def test_footer_names_the_maker_and_links_out_safely(self):
        page = ld().web.PAGE
        foot = page[page.index("<footer>"):page.index("</footer>")]
        self.assertIn("Created by Karim Amer", foot)
        for url in ("https://kamer79.github.io/labnextdoor/", "https://www.youtube.com/@Lab.Nextdoor", "https://github.com/kamer79",
                    "https://www.facebook.com/profile.php?id=61589834021673", "https://paypal.me/KarimAmer914"):
            self.assertIn(f'href="{url}" target="_blank" rel="noopener noreferrer"', foot)
        self.assertEqual(foot.count('target="_blank"'), foot.count('rel="noopener noreferrer"'))


if __name__ == "__main__":
    unittest.main()
