"""1.3.0: the Apps tab (a card per app: UP or DOWN, response time, version, live numbers) and the 3D printer check
(Klipper through Moonraker). Both only read. Fake servers here; never a real printer or app."""
import json
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support import reset, run

KEY = "mr-key-0123456789abcdef"


def moonraker_state(**over):
    s = {"klippy_state": "ready", "state_message": "Printer is ready", "print": {"state": "standby", "message": "", "filename": ""},
         "warnings": [], "failed": [], "spool": 6, "left": 51.3, "temps": {"RockchipHost": 41.0, "STM32MCU": 30.0},
         "updates": {"klipper": ("v0.14.0-18", "v0.14.0-18"), "moonraker": ("v0.11.0-35", "v0.11.0-35")},
         "packages": 0, "refuse": False}
    s.update(over)
    return s


class Fake(ThreadingHTTPServer):
    daemon_threads = True


def start(handler):
    srv = Fake(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def moonraker(test):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, result, code=200):
            body = json.dumps({"result": result} if code == 200 else {"error": {"code": code}}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def route(self, method):
            s = test.printer
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            path = urllib.parse.urlparse(self.path).path
            test.calls.append((method, path, body))
            if s["refuse"]:
                return self.reply(None, 401)
            if path == "/server/info":
                return self.reply({"klippy_connected": True, "klippy_state": s["klippy_state"], "warnings": s["warnings"],
                                   "failed_components": s["failed"], "moonraker_version": "v0.11.0-35",
                                   "components": ["spoolman", "update_manager", "history"]})
            if path == "/printer/info":
                return self.reply({"state": s["klippy_state"], "state_message": s["state_message"],
                                   "software_version": "v0.14.0-18-gf80637c29-dirty"})
            if path == "/printer/objects/list":
                objs = ["print_stats", "extruder"] + [f"temperature_sensor {n}" for n in s["temps"]] + ["temperature_host RockchipHost"]
                return self.reply({"objects": objs})
            if path == "/printer/objects/query":
                st = {"print_stats": s["print"]}
                for n, t in s["temps"].items():
                    st[f"temperature_sensor {n}"] = {"temperature": t}
                return self.reply({"status": st})
            if path == "/server/spoolman/spool_id":
                return self.reply({"spool_id": s["spool"]})
            if path == "/server/spoolman/proxy":
                return self.reply({"response": {"remaining_weight": s["left"], "filament": {"weight": 1000, "name": "Black",
                                   "material": "PLA+", "vendor": {"name": "eSun"}}}, "error": None})
            if path == "/machine/update/status":
                vi = {n: {"version": a, "remote_version": b, "configured_type": "git_repo",
                          "anomalies": ["Repo has untracked source files: ['x.py']"]} for n, (a, b) in s["updates"].items()}
                vi["system"] = {"package_count": s["packages"], "configured_type": "system"}
                return self.reply({"busy": False, "version_info": vi})
            self.reply(None, 404)

        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")
    return H


def arr_and_qbit(test):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, obj, cookie=None):
            body = json.dumps(obj).encode() if not isinstance(obj, bytes) else obj
            self.send_response(200)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            test.calls.append(("GET", self.path, None))
            p = urllib.parse.urlparse(self.path).path
            if p == "/api/v3/queue":
                return self.send({"totalRecords": 2, "records": []})
            if p == "/api/v3/wanted/missing":
                return self.send({"totalRecords": 7, "records": []})
            if p == "/api/v1/indexerstatus":
                return self.send([{"indexerId": 3, "disabledTill": "2099-01-01T00:00:00Z"}])
            if p == "/api/v2/transfer/info":
                return self.send({"dl_info_speed": 3 * 2**20, "up_info_speed": 410 * 2**10})
            if p == "/api/v2/torrents/info":
                return self.send([{"name": "a"}, {"name": "b"}, {"name": "c"}])
            self.send({})

        def do_POST(self):
            test.calls.append(("POST", self.path, None))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send(b"Ok.", cookie="SID=abc; HttpOnly")
    return H


class Printer(unittest.TestCase):
    def setUp(self):
        self.printer, self.calls = moonraker_state(), []
        self.srv = start(moonraker(self))
        self.m = reset({"printer": {"ip": "127.0.0.1", "port": self.srv.server_address[1], "name": "Workshop printer"}})

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def check(self):
        fs, card = self.m.printer.check_printer()
        return {f["id"]: f for f in fs}, card

    def test_ready_printer_low_filament_and_its_card(self):
        got, card = self.check()
        self.assertEqual(got["printer.filament"]["level"], "warn")
        self.assertIn("51 g left", got["printer.filament"]["title"])
        self.assertIn("eSun Black PLA+", got["printer.filament"]["detail"])
        self.assertNotIn("ver.printer", got, "untracked-file anomalies and current versions are not updates")
        self.assertNotIn("printer.ok", got, "not 'all good' while filament is low")
        stats = {r[0]: r for r in card["stats"]}
        self.assertEqual(card["state"], "ready")
        self.assertEqual(stats["Filament"][1:], ["51 g left of 1000 g", "warn"])
        self.assertEqual(stats["RockchipHost"][1], "41 °C")
        self.assertEqual(stats["Updates"][1], "all current")
        self.assertEqual(card["version"], "v0.14.0-18")

    def test_only_reads(self):
        self.check()
        writes = [(m, p, b) for m, p, b in self.calls if m != "GET"]
        allowed = {"/printer/objects/query", "/server/spoolman/proxy"}
        self.assertTrue(all(p in allowed for _, p, _ in writes), writes)
        for _, p, b in writes:
            if p == "/server/spoolman/proxy":
                self.assertEqual(b["request_method"], "GET", "the Spoolman request passed through is a read")

    def test_all_good_hot_board_and_updates(self):
        self.printer.update(left=600, temps={"RockchipHost": 74.4}, packages=3,
                            updates={"klipper": ("v0.14.0-18", "v0.14.0-40"), "fluidd": ("v1.39.0", "v1.39.0")})
        got, card = self.check()
        self.assertIn("RockchipHost is at 74 °C", got["printer.temp.RockchipHost"]["title"])
        upd = got["ver.printer"]
        self.assertEqual(upd["level"], "update")
        self.assertIn("2 updates waiting", upd["title"])
        self.assertIn("klipper v0.14.0-18 → v0.14.0-40", upd["detail"])
        self.assertIn("system packages: 3 waiting", upd["detail"])
        self.m.core.CFG["printer"]["temp_max_c"] = 80
        got, _ = self.check()
        self.assertEqual(got["printer.ok"]["title"], "Workshop printer is ready")

    def test_klipper_shutdown_and_a_failed_print(self):
        self.printer.update(klippy_state="shutdown", state_message="MCU 'mcu' shutdown: Heater extruder not heating at expected rate",
                            left=600)
        got, card = self.check()
        f = got["printer.klipper"]
        self.assertEqual(f["level"], "warn")
        self.assertIn("not heating at expected rate", f["detail"])
        self.assertEqual(card["state"], "shutdown")
        self.printer.update(klippy_state="ready", print={"state": "error", "message": "Move out of range", "filename": "part.gcode"})
        got, _ = self.check()
        self.assertIn("part.gcode: Move out of range", got["printer.print"]["detail"])

    def test_a_switched_off_printer_is_not_a_problem(self):
        self.m.core.CFG["printer"]["port"] = 9
        got, card = self.check()
        self.assertEqual(got["printer.off"]["level"], "info")
        self.assertEqual(card["state"], "off")

    def test_refused_names_the_fix(self):
        self.printer["refuse"] = True
        got, card = self.check()
        self.assertEqual(got["printer.key"]["level"], "warn")
        self.assertIn("trusted_clients", got["printer.key"]["fix"])
        self.assertEqual(card["state"], "refused")

    def test_the_key_is_sent_but_never_shown(self):
        import os
        from support import program_copy
        with open(os.path.join(program_copy(), "secrets.env"), "a") as f:      # where a real install keeps it
            f.write(f"MOONRAKER_API_KEY={KEY}\n")
        self.printer["warnings"] = [f"Invalid api key {KEY} in [authorization]"]
        run(self.m)
        out = json.dumps(self.m.core.STATE["findings"]) + json.dumps(self.m.core.STATE["apps"])
        self.assertNotIn(KEY, out)
        self.assertIn("printer.moonraker", {f["id"] for f in self.m.core.STATE["findings"]})
        self.assertIn(("GET", "/server/info", None), self.calls)

    def test_no_printer_no_check(self):
        self.m.core.CFG.pop("printer")
        self.assertEqual(self.m.printer.check_printer(), ([], None))

    def test_settings_validation(self):
        clean = self.m.settings._clean_printer
        self.assertIsNone(clean({"ip": ""}), "an empty address removes the printer")
        self.assertEqual(clean({"ip": "192.0.2.50"})["port"], 7125)
        for bad in ({"ip": "printer.lan"}, {"ip": "192.0.2.50", "temp_max_c": 500}, {"ip": "192.0.2.50", "filament_min_g": "lots"}):
            with self.assertRaises(ValueError):
                clean(bad)


class Apps(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.srv = start(arr_and_qbit(self))
        self.port = self.srv.server_address[1]
        self.m = reset()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_live_numbers_with_the_keys_lab_doctor_has(self):
        s = self.m.core.SECRETS
        s.update(SONARR_API_KEY="k1", PROWLARR_API_KEY="k2", QBIT_USER="u", QBIT_PASS="p")
        stats = self.m.apps.app_stats
        addr = ("127.0.0.1", self.port)
        self.assertEqual(stats("Sonarr", addr), [["Queue", "2", ""], ["Missing", "7", ""]])
        self.assertEqual(stats("Prowlarr", addr), [["Indexers failing", "1", "warn"]])
        self.assertEqual(stats("qBittorrent", addr), [["Down", "3.0 MB/s", ""], ["Up", "410.0 KB/s", ""], ["Active", "3", ""]])
        self.assertEqual(stats("Radarr", addr), [], "no key saved: no numbers, no request")
        posts = [p for m, p, _ in self.calls if m == "POST"]
        self.assertEqual(posts, ["/api/v2/auth/login"], "the only POST is qBittorrent's login")

    def test_cards_after_a_run(self):
        run(self.m)
        cards = {c["name"]: c for c in self.m.core.STATE["apps"]["cards"]}
        self.assertEqual(cards["WebApp"]["state"], "up")
        self.assertIsInstance(cards["WebApp"]["ms"], int)
        self.assertTrue(cards["WebApp"]["link"].startswith("http://"))
        self.assertEqual(cards["Fixed"]["state"], "down")
        self.assertIsNone(cards["Fixed"]["ms"])
        self.assertTrue(any(c["kind"] == "storage" for c in cards.values()), "shared storage from Proxmox")

    def test_page_has_the_apps_tab(self):
        page = self.m.web.PAGE
        for part in ('id="tab-apps"', "function appsTab", "apps:['🧩'", "Save printer"):
            self.assertIn(part, page)
        run(self.m)
        self.assertIn("cards", self.m.web.report()["apps"])


if __name__ == "__main__":
    unittest.main()
