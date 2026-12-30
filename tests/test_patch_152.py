"""1.5.2: apps that only speak https are recognised, and the setup wizard asks Proxmox with a few threads at most."""
import copy
import http.server
import threading
import time
import unittest
from unittest import mock

from support import lab, ld, reset, run


def serve(code, body):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/"


class WantsHttps(unittest.TestCase):
    def answer(self, code, body):
        srv, url = serve(code, body)
        try:
            return ld().collectors.wants_https(url)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_replies_of_https_only_servers(self):
        self.assertTrue(self.answer(400, "Client sent an HTTP request to an HTTPS server.\n"))           # Go: Portainer
        self.assertTrue(self.answer(400, "<h1>400 Bad Request</h1>The plain HTTP request was sent to HTTPS port"))  # nginx

    def test_other_answers_are_not_mistaken_for_it(self):
        self.assertFalse(self.answer(400, "Bad request: missing parameter"))
        self.assertFalse(self.answer(200, "Client sent an HTTP request to an HTTPS server."))
        self.assertFalse(ld().collectors.wants_https("http://127.0.0.1:1/"))


class ServiceCheck(unittest.TestCase):
    def finding(self, wants, scheme=None):
        m = reset()
        if scheme:
            for s in m.core.CFG["services"]:
                s["scheme"] = scheme
        asked = []
        with mock.patch.object(m.diagnostics, "http_status", lambda url, timeout=5: 400), \
                mock.patch.object(m.diagnostics, "wants_https", lambda url, timeout=5: asked.append(url) or wants):
            return run(m)["svc.Fixed"], asked

    def test_an_https_only_app_gets_a_plain_fix(self):
        f, _ = self.finding(True)
        self.assertEqual(f["level"], "warn")
        self.assertIn("only answers on https", f["title"])
        self.assertIn("tick https", f["fix"])

    def test_any_other_400_is_still_an_answer(self):
        self.assertEqual(self.finding(False)[0]["level"], "ok")

    def test_not_asked_when_https_is_already_ticked(self):
        f, asked = self.finding(True, scheme="https")
        self.assertEqual(asked, [])
        self.assertEqual(f["level"], "ok")


class WizardHttpsPorts(unittest.TestCase):
    def test_an_app_on_an_https_port_gets_https(self):
        m = reset()
        guest = copy.deepcopy(next(g for g in lab().scenario["guests"] if g.get("type") == "lxc"))
        guest.update(vmid=151, name="secureapp")
        lab().scenario["guests"].append(guest)
        with mock.patch.object(m.wizard, "CATALOG", m.wizard.CATALOG + [("Secure App", ("secureapp",), 8443, "")]):
            found = next(s for s in m.wizard.discover()["services"] if s["name"] == "Secure App")
        self.assertEqual(found["scheme"], "https")

    def test_the_page_ticks_https_for_those_ports(self):
        page = ld().web.PAGE
        self.assertIn("const HTTPS_PORTS=[443,8443,9443];", page)
        self.assertIn("HTTPS_PORTS.includes(+e.target.value)", page)
        self.assertIn("HTTPS_PORTS.includes(item.port)", page)


class WizardThreads(unittest.TestCase):
    def test_a_big_lab_is_asked_a_few_containers_at_a_time(self):
        m = reset()
        busy, most, lock = [0], [0], threading.Lock()

        class Pve:
            def get(self, path):
                with lock:
                    busy[0] += 1
                    most[0] = max(most[0], busy[0])
                time.sleep(0.02)
                with lock:
                    busy[0] -= 1
                vmid = path.split("/")[4]
                return [{"name": "lo", "inet": "127.0.0.1/8"}, {"name": "eth0", "inet": f"192.0.2.{vmid}/24"}]
        guests = [{"vmid": i, "node": "n1", "type": "lxc", "status": "running"} for i in range(1, 41)]
        guests.append({"vmid": 99, "node": "n1", "type": "qemu", "status": "running"})
        ips = m.wizard._guest_ips(Pve(), guests)
        self.assertEqual(len(ips), 40, "every running container is still found")
        self.assertEqual(ips[7], "192.0.2.7")
        self.assertLessEqual(most[0], 6)


if __name__ == "__main__":
    unittest.main()
