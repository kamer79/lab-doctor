"""1.6.0: disk health from Proxmox (read-only): SMART status, SSD wear, bad sectors, cable errors,
temperature and ZFS pools. Values below are shaped like real Proxmox 9 answers."""
import datetime
import json
import os
import unittest

from support import lab, ld, program_copy, reset, run


def ata(**raw):
    ids = {"realloc": 5, "hours": 9, "temp": 194, "pending": 197, "uncorrectable": 198, "crc": 199}
    return {"health": "PASSED", "type": "ata",
            "attributes": [{"id": f"{ids[k]:>3}", "name": k, "raw": str(v), "value": 100, "threshold": 0, "fail": "-"}
                           for k, v in raw.items()]}


NVME_TEXT = """SMART/Health Information (NVMe Log 0x02)
Critical Warning:                   0x00
Temperature:                        37 Celsius
Available Spare:                    100%
Available Spare Threshold:          5%
Percentage Used:                    4%
Power On Hours:                     20,170
Media and Data Integrity Errors:    0
"""


def disk(dev, kind, health="PASSED", wear="N/A", serial=None, model="TEST DISK"):
    return {"devpath": f"/dev/{dev}", "type": kind, "health": health, "wearout": wear, "model": model,
            "size": 500107862016, "serial": serial or f"SER-{dev}", "used": "LVM", "rpm": 0, "gpt": 1}


def scrub_line(days_ago):
    when = datetime.datetime.now() - datetime.timedelta(days=days_ago)
    return f"scrub repaired 0B in 00:22:37 with 0 errors on {when:%a %b %d %H:%M:%S %Y}"


class Parsing(unittest.TestCase):
    def test_ata_counters(self):
        d = ld().disks
        got = d.parse_ata(ata(realloc=0, temp="29 (Min/Max -2/41)", crc=19, hours="7798")["attributes"])
        self.assertEqual((got["realloc"], got["temp"], got["crc"], got["hours"], got["pending"]), (0, 29, 19, 7798, None))

    def test_nvme_text(self):
        got = ld().disks.parse_nvme(NVME_TEXT)
        self.assertEqual(got, {"critical": 0, "temp": 37, "spare": 100, "spare_min": 5, "used_pct": 4,
                               "hours": 20170, "media_errors": 0})

    def test_scrub_age(self):
        d = ld().disks
        self.assertAlmostEqual(d.scrub_age_days(scrub_line(10)), 10, delta=0.01)
        self.assertIsNone(d.scrub_age_days("none requested"))
        self.assertIsNone(d.scrub_age_days("scrub in progress since Sun Dec 13 00:24:01 2026"))


class DiskChecks(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.s = lab().scenario

    def findings(self, force=True):
        if force:
            self.m.disks.CACHE["at"] = 0
        return run(self.m)

    def test_a_healthy_lab_says_so_once(self):
        self.s["disks"] = {"n1": [disk("nvme0n1", "nvme", wear=96), disk("sda", "hdd")]}
        self.s["smart"] = {"n1:/dev/nvme0n1": {"health": "PASSED", "type": "text", "text": NVME_TEXT},
                           "n1:/dev/sda": ata(realloc=0, pending=0, uncorrectable=0, crc=0, temp=30)}
        f = self.findings()
        drive = {k: v for k, v in f.items() if k.startswith(("drive.", "zfs."))}
        self.assertEqual(list(drive), ["drive.ok"])
        self.assertEqual(drive["drive.ok"]["level"], "ok")
        self.assertIn("2 disks checked", drive["drive.ok"]["title"])

    def test_each_problem_has_its_own_card(self):
        self.s["disks"] = {"n1": [disk("sda", "hdd", health="FAILED"), disk("sdb", "ssd", wear=15),
                                  disk("sdc", "ssd", wear=8), disk("sdd", "hdd"), disk("sde", "usb", health="UNKNOWN"),
                                  disk("sdf", "hdd"), disk("nvme0n1", "nvme", wear=90)]}
        self.s["smart"] = {"n1:/dev/sdd": ata(realloc=3, pending=1, uncorrectable=0),
                           "n1:/dev/sdf": ata(temp=61),
                           "n1:/dev/nvme0n1": {"health": "PASSED", "type": "text",
                                               "text": NVME_TEXT.replace("0x00", "0x04").replace("Errors:    0", "Errors:    2")}}
        f = self.findings()
        self.assertEqual(f["drive.n1.sda.smart"]["level"], "crit")
        self.assertEqual(f["drive.n1.sdb.wear"]["level"], "warn")
        self.assertEqual(f["drive.n1.sdc.wear"]["level"], "crit")
        self.assertEqual(f["drive.n1.sdd.sectors"]["level"], "warn", "first time seen: no growth yet")
        self.assertIn("3 moved", f["drive.n1.sdd.sectors"]["detail"])
        self.assertEqual(f["drive.n1.sde.unknown"]["level"], "info")
        self.assertEqual(f["drive.n1.sdf.temp"]["level"], "warn")
        self.assertEqual(f["drive.n1.nvme0n1.nvme"]["level"], "warn")
        self.assertIn("2 data integrity errors", f["drive.n1.nvme0n1.nvme"]["detail"])
        self.assertNotIn("drive.ok", f)
        self.assertNotIn("drive.n1.sda.wear", f)
        self.assertEqual(self.m.core.category("drive.n1.sda.smart"), "storage")

    def test_growing_counters(self):
        self.s["disks"] = {"n1": [disk("sda", "hdd")]}
        self.s["smart"] = {"n1:/dev/sda": ata(realloc=2, crc=19)}
        f = self.findings()
        self.assertEqual(f["drive.n1.sda.sectors"]["level"], "warn")
        self.assertNotIn("drive.n1.sda.cable", f, "old cable errors alone are not a problem")
        self.s["smart"] = {"n1:/dev/sda": ata(realloc=5, crc=21)}
        f = self.findings()
        self.assertEqual(f["drive.n1.sda.sectors"]["level"], "crit")
        self.assertIn("growing", f["drive.n1.sda.sectors"]["title"])
        self.assertEqual(f["drive.n1.sda.cable"]["level"], "warn")
        f = self.findings()                                # same numbers again: still shown for a week
        self.assertEqual(f["drive.n1.sda.sectors"]["level"], "crit")
        self.assertIn("drive.n1.sda.cable", f)

    def test_counters_are_kept_by_serial_and_never_shown(self):
        self.s["disks"] = {"n1": [disk("sda", "hdd", serial="WD-SECRET-SERIAL")]}
        self.s["smart"] = {"n1:/dev/sda": ata(realloc=1)}
        f = self.findings()
        with open(os.path.join(program_copy(), "disk_state.json")) as fh:
            self.assertIn("n1|WD-SECRET-SERIAL", json.load(fh))
        self.assertNotIn("WD-SECRET-SERIAL", json.dumps(f))
        self.assertNotIn("WD-SECRET-SERIAL", json.dumps(self.m.disks.disk_view()))

    def test_zfs_pools(self):
        self.s["zfs"] = {"n1": [{"name": "tank", "health": "DEGRADED", "size": 1000, "alloc": 850},
                                {"name": "fast", "health": "ONLINE", "size": 1000, "alloc": 100},
                                {"name": "new", "health": "ONLINE", "size": 1000, "alloc": 100}]}
        self.s["zfs_detail"] = {"tank": {"state": "DEGRADED", "errors": "2 data errors, use '-v' for a list",
                                         "scan": scrub_line(3)},
                                "fast": {"state": "ONLINE", "errors": "No known data errors", "scan": scrub_line(55)},
                                "new": {"state": "ONLINE", "errors": "No known data errors", "scan": "none requested"}}
        f = self.findings()
        self.assertEqual(f["zfs.n1.tank.state"]["level"], "crit")
        self.assertEqual(f["zfs.n1.tank.errors"]["level"], "warn")
        self.assertEqual(f["zfs.n1.tank.full"]["level"], "warn")
        self.assertNotIn("zfs.n1.tank.scrub", f)
        self.assertIn("55 days", f["zfs.n1.fast.scrub"]["title"])
        self.assertIn("never been checked", f["zfs.n1.new.scrub"]["title"])
        self.assertNotIn("zfs.n1.fast.state", f)

    def test_shown_on_its_node_in_the_map(self):
        self.s["disks"] = {"n1": [disk("sda", "hdd", health="FAILED")]}
        self.findings()
        health = self.m.rootcause.map_health(self.m.core.STATE["findings"])
        self.assertEqual(health["node:n1"]["level"], "crit")
        view = self.m.disks.disk_view()["nodes"]["n1"]
        self.assertEqual(view[0]["dev"], "sda")
        self.assertEqual(view[0]["health"], "FAILED")

    def test_read_once_an_hour_unless_asked(self):
        self.s["disks"] = {"n1": [disk("sda", "hdd")]}
        self.findings()
        lab().calls.clear()
        self.findings(force=False)
        self.assertFalse([c for c in lab().calls if "/disks/" in c[1]], "the next check within the hour uses the last answer")
        self.m.core.FORCE_REFRESH["disks"] = True
        self.findings(force=False)
        self.assertTrue([c for c in lab().calls if "/disks/" in c[1]], "Run checks now reads the disks again")

    def test_can_be_switched_off(self):
        self.s["disks"] = {"n1": [disk("sda", "hdd", health="FAILED")]}
        self.m.core.CFG.setdefault("checks", {})["disks"] = False
        f = self.findings()
        self.assertFalse([k for k in f if k.startswith(("drive.", "zfs."))])
        self.assertFalse([c for c in lab().calls if "/disks/" in c[1]])

    def test_refused_is_a_note_not_an_alarm(self):
        self.s["disks"] = {"n1": [disk("sda", "hdd")]}
        self.s["disks_refused"] = True
        f = self.findings()
        self.assertEqual(f["drive.n1.read"]["level"], "info")

    def test_settings_and_page(self):
        m = self.m
        self.assertIn("disks", [c["id"] for c in m.settings.settings_view()["checks"]])
        self.assertEqual(m.settings.settings_view()["defaults"]["disk_interval_hours"], 1)
        self.assertIn("disk_state.json", m.updater.KEEP_LOCAL)
        page = m.web.PAGE
        self.assertIn("function diskLine(x)", page)
        self.assertIn("disk_interval_hours:+val('set-dsk')", page)


if __name__ == "__main__":
    unittest.main()
