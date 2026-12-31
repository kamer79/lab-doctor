"""1.9.0: Map → Network, the setup found on the network by itself and grouped by how fast devices answer."""
import json
import os
import tempfile
import unittest

from support import ld, program_copy, reset

NET = "192.168.50"
# ip -> (fastest answer in ms, MAC) ; None = on the network but silent to ping (seen only in the ARP list)
LAB = {
    f"{NET}.1": (1.8, "54:af:97:00:00:01"),     # router, across a Wi-Fi bridge
    f"{NET}.10": (2.1, "f4:4d:30:00:00:10"),    # Proxmox node across the bridge
    f"{NET}.20": (0.4, "00:00:c0:00:00:20"),    # NAS next to Lab Doctor
    f"{NET}.13": (0.3, "6c:0b:84:00:00:13"),    # Proxmox node next to Lab Doctor
    f"{NET}.77": (14.0, "da:00:00:00:00:77"),   # a phone on Wi-Fi
    f"{NET}.99": (None, "b4:7c:9c:00:00:99"),   # silent
}
ME = f"{NET}.40"


def fake_lab(slow=0.0):
    def ping(args):
        ip = args[-1]
        if "-t" in args:
            ttl = int(args[args.index("-t") + 1])
            return {1: f"From {NET}.1 icmp_seq=1 Time to live exceeded", 2: "From 198.51.100.1 icmp_seq=1 Time to live exceeded",
                    3: "From 8.8.4.4 icmp_seq=1 Time to live exceeded"}.get(ttl, "")
        fast, _mac = LAB.get(ip, (None, None))
        if fast is None:
            return "1 packets transmitted, 0 received, 100% packet loss, time 0ms"
        f = fast + slow
        return f"5 packets transmitted, 5 received, 0% packet loss, time 800ms\nrtt min/avg/max/mdev = {f:.3f}/{f * 1.5:.3f}/{f * 3:.3f}/0.2 ms"
    return ping


class Grouping(unittest.TestCase):
    def test_the_real_numbers_from_the_first_test_split_cleanly(self):
        split = ld().netmap.split_areas
        near = {"a": 0.30, "b": 0.30, "c": 0.31, "d": 0.34, "e": 0.35, "f": 0.55, "g": 0.59, "h": 0.61, "i": 0.65, "j": 0.85}
        far = {"k": 1.58, "l": 1.60, "m": 1.68, "n": 1.75, "o": 1.77, "p": 2.11, "q": 2.58, "r": 3.55, "s": 3.68}
        wifi = {"t": 5.75, "u": 9.57, "v": 15.1, "w": 198.5}
        devs = [{"ip": k, "min": v} for k, v in {**near, **far, **wifi}.items()]
        got_near, got_far, got_wifi, cut = split(devs)
        self.assertEqual((set(got_near), set(got_far), set(got_wifi)), (set(near), set(far), set(wifi)))
        self.assertTrue(0.85 < cut < 1.58)

    def test_one_even_network_stays_one_area(self):
        devs = [{"ip": str(i), "min": 0.3 + i * 0.05} for i in range(10)]
        near, far, wifi, cut = ld().netmap.split_areas(devs)
        self.assertEqual((len(near), far, wifi, cut), (10, [], [], None))

    def test_makers_and_private_addresses(self):
        v = ld().netmap.vendor
        self.assertEqual(v("BC:24:11:00:00:01"), "Proxmox guest")
        self.assertEqual(v("00:00:c0:00:00:02"), "Western Digital")
        self.assertIn("private address", v("02:00:00:00:00:03"))
        self.assertEqual(v("00:12:34:56:78:9a"), "")
        self.assertEqual(v("nonsense"), "")

    def test_never_scans_outside_a_home_network(self):
        h = ld().netmap.home_network
        for ip in ("127.0.0.1", "8.8.8.8", "169.254.3.4", "", "x"):
            self.assertIsNone(h(ip), ip)


class Scan(unittest.TestCase):
    def setUp(self):
        self.m = m = reset()
        n = m.netmap
        self.saved = (n.PING, n.own_address, n.ARP_FILE, n.ROUTE_FILE)
        self.dir = tempfile.mkdtemp(prefix="ld-net-")
        n.ARP_FILE = os.path.join(self.dir, "arp")
        with open(n.ARP_FILE, "w") as f:
            f.write("IP address       HW type     Flags       HW address            Mask     Device\n")
            for ip, (_fast, mac) in LAB.items():
                f.write(f"{ip}    0x1         0x2         {mac}     *        eth0\n")
            f.write(f"{NET}.98    0x1         0x0         00:00:00:00:00:00     *        eth0\n")
        n.ROUTE_FILE = os.path.join(self.dir, "route")
        with open(n.ROUTE_FILE, "w") as f:
            f.write("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n")
            f.write("eth0\t00000000\t0132A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n")
            f.write("eth0\t0032A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
        n.own_address = lambda: ME
        n.PING = fake_lab()
        m.core.CFG.update(router_ip=f"{NET}.1", nas=[{"name": "MyNAS", "ip": f"{NET}.20"}], pve_hosts=[f"{NET}.10", f"{NET}.13"])

    def tearDown(self):
        n = self.m.netmap
        n.PING, n.own_address, n.ARP_FILE, n.ROUTE_FILE = self.saved

    def area(self, view, ip):
        return next(a for a, items in view["areas"].items() if any(i["ip"] == ip for i in items))

    def test_a_scan_draws_the_setup(self):
        v = self.m.netmap.scan()
        self.assertEqual(v["network"], f"{NET}.0/24")
        for ip, want in ((ME, "near"), (f"{NET}.20", "near"), (f"{NET}.13", "near"), (f"{NET}.1", "far"), (f"{NET}.10", "far"),
                         (f"{NET}.77", "wifi"), (f"{NET}.99", "quiet")):
            self.assertEqual(self.area(v, ip), want, ip)
        items = {i["ip"]: i for a in v["areas"].values() for i in a}
        self.assertEqual((items[f"{NET}.1"]["name"], items[f"{NET}.1"]["kind"]), ("Router", "router"))
        self.assertEqual((items[f"{NET}.20"]["name"], items[f"{NET}.20"]["kind"]), ("MyNAS", "nas"))
        self.assertEqual(items[f"{NET}.10"]["kind"], "node")
        self.assertEqual(items[ME]["kind"], "labdoctor")
        self.assertTrue(items[f"{NET}.77"]["vendor"].startswith("private"))
        self.assertNotIn(f"{NET}.98", items)
        self.assertEqual([h["ip"] for h in v["route"]], [f"{NET}.1", "198.51.100.1"])
        self.assertEqual(v["route"][1]["name"], "Your internet provider's router")
        self.assertEqual(v["link"]["min"], 1.8)
        self.assertTrue(os.path.exists(os.path.join(program_copy(), "network_map.json")))
        self.assertEqual(self.m.netmap.view()["map"]["network"], f"{NET}.0/24")

    def test_a_busy_moment_doesnt_move_devices(self):
        self.m.netmap.scan()
        self.m.netmap.PING = fake_lab(slow=12.0)          # everything 12 ms slower, like a busy network
        v = self.m.netmap.scan()
        self.assertEqual(self.area(v, f"{NET}.13"), "near")
        self.assertEqual(self.area(v, f"{NET}.10"), "far")
        node = next(i for i in v["areas"]["near"] if i["ip"] == f"{NET}.13")
        self.assertEqual((node["best"], node["scans"]), (0.3, 2))

    def test_a_device_that_left_shows_as_not_answering(self):
        self.m.netmap.scan()
        gone = dict(LAB)
        gone.pop(f"{NET}.20")
        self.m.netmap.PING = (lambda inner: lambda args: "" if args[-1] == f"{NET}.20" else inner(args))(fake_lab())
        with open(self.m.netmap.ARP_FILE) as f:
            lines = [ln for ln in f if not ln.startswith(f"{NET}.20 ")]
        with open(self.m.netmap.ARP_FILE, "w") as f:
            f.writelines(lines)
        v = self.m.netmap.scan()
        nas = next(i for a in v["areas"].values() for i in a if i["ip"] == f"{NET}.20")
        self.assertFalse(nas["up"])

    def test_the_link_is_measured_live_on_each_check(self):
        self.m.netmap.scan()
        live = self.m.netmap.probe_link()
        self.assertEqual((live["to"], live["ok"], live["loss"]), ("Router", True, 0.0))

    def test_no_secret_or_full_scan_file_reaches_the_page_without_need(self):
        v = json.dumps(self.m.netmap.scan())
        self.assertNotIn("mins", v)


class Page(unittest.TestCase):
    def test_the_map_has_the_network_view_first(self):
        page = ld().web.PAGE
        for part in ("'🌐 Network'", "function netDraw", "/api/netmap/scan", "ld_map_view2", "Look for devices on the network every"):
            self.assertIn(part, page)
        self.assertLess(page.index("'🌐 Network'"), page.index("'🖼️ Drawing'"))

    def test_setting_and_switch(self):
        m = reset()
        m.settings.apply_settings({"netmap_interval_hours": 24}, "test")
        self.assertEqual(m.core.CFG["netmap_interval_hours"], 24)
        self.assertIn("netmap", [c["id"] for c in m.settings.settings_view()["checks"]])


if __name__ == "__main__":
    unittest.main()
