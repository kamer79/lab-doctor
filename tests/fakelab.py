"""A small fake homelab for the automated tests: a fake Proxmox (HTTPS, port 8006 on 127.0.0.1),
a fake app that answers HTTP, and a fake Home Assistant webhook that records alerts.

Nothing here touches a real network or a real lab. Standard library only."""
import hashlib
import json
import os
import re
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
READ_TOKEN = "root@pam!labdoctor=11111111-2222-3333-4444-555555555555"
POWER_TOKEN = "root@pam!labdoctor-fix=66666666-7777-8888-9999-000000000000"
ADMIN_TOKEN = "root@pam!too-much=aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"   # can change things: the wizard must refuse it


def fake_rrd(parts, path):
    """70 points over the asked time frame, like Proxmox: a node, a guest (lxc/qemu) or a storage."""
    import math
    span = {"hour": 3600, "day": 86400, "week": 7 * 86400, "month": 30 * 86400, "year": 365 * 86400}
    frame = re.search(r"timeframe=(\w+)", path)
    sec = span.get(frame.group(1) if frame else "hour", 3600)
    now, step = int(time.time()), sec // 70
    out = []
    for i in range(70):
        t, w = now - sec + i * step, (1 + math.sin(i / 6)) / 2
        if parts[2] == "storage":
            out.append({"time": t, "used": int((40 + 10 * w) * 2**30), "total": 100 * 2**30})
        elif parts[2] in ("lxc", "qemu"):
            out.append({"time": t, "cpu": 0.05 + 0.3 * w, "maxcpu": 2, "mem": int((0.5 + w) * 2**30), "maxmem": 2 * 2**30,
                        "netin": 2000 + 50000 * w, "netout": 1000 + 20000 * w, "diskread": 100 * w, "diskwrite": 4000 * w})
        else:
            out.append({"time": t, "cpu": 0.1 + 0.2 * w, "memused": int((4 + 2 * w) * 2**30), "memtotal": 16 * 2**30,
                        "netin": 10000 + 90000 * w, "netout": 5000 + 40000 * w, "iowait": 0.01 * w})
    out[3] = {"time": out[3]["time"]}                 # Proxmox leaves gaps where it has no number
    return out


def default_scenario():
    now = int(time.time())
    return {
        "cluster": {"name": "TestLab", "quorate": 1},
        "nodes": [
            {"node": "n1", "status": "online", "maxdisk": 100 * 2**30, "disk": 40 * 2**30, "maxcpu": 4},
            {"node": "n2", "status": "offline"},
        ],
        "guests": [
            {"type": "lxc", "vmid": 101, "name": "webapp", "node": "n1", "status": "running", "onboot": 1},
            {"type": "lxc", "vmid": 102, "name": "stuckapp", "node": "n1", "status": "stopped", "onboot": 1},
            {"type": "qemu", "vmid": 201, "name": "spare-vm", "node": "n1", "status": "stopped", "onboot": 0},
        ],
        "storage": [
            {"storage": "local", "node": "n1", "status": "available", "disk": 90, "maxdisk": 100},
            {"storage": "nas", "node": "n1", "status": "available", "disk": 30, "maxdisk": 100},
        ],
        "storage_defs": [{"storage": "local"}, {"storage": "nas", "shared": 1}],
        "node_status": {"n1": {"memory": {"total": 8 * 2**30, "used": int(7.5 * 2**30)},
                               "swap": {"total": 2**30, "used": 0}, "cpuinfo": {"cpus": 4},
                               "loadavg": ["0.20", "0.30", "0.40"], "wait": 0.01}},
        "dns": {"n1": {"dns1": "1.1.1.1", "dns2": "9.9.9.9"}},
        "apt": {"n1": [{"Package": "pve-manager"}, {"Package": "curl"}]},
        "backups": {"n1": [{"starttime": now - 86400, "endtime": now - 86000, "status": "OK"}]},
        "app_ip": "127.0.0.1",
        "node_ips": {"n1": "127.0.0.1", "n2": "127.0.0.2"},
        "power_rights": {"/vms": {"VM.PowerMgmt": 1}},
        "down": False,          # True: every Proxmox call answers 500
        "malformed": False,     # True: answers that are not JSON
    }


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass   # clients that hang up early are part of the tests


class FakeLab:
    def __init__(self, cert="fake-pve"):
        self.scenario = default_scenario()
        self.calls = []          # (method, path, token-name)
        self.alerts = []         # bodies posted to the fake Home Assistant webhook
        self.cert = cert
        self._servers = []

    # -------------------------------------------------------------- Proxmox
    def _pve_handler(lab):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, data):
                body = (b"not json" if lab.scenario["malformed"] else json.dumps({"data": data}).encode())
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _token(self):
                auth = self.headers.get("Authorization", "")
                if auth == f"PVEAPIToken={READ_TOKEN}":
                    return "read"
                if auth == f"PVEAPIToken={POWER_TOKEN}":
                    return "power"
                if auth == f"PVEAPIToken={ADMIN_TOKEN}":
                    return "admin"
                return None

            def do_GET(self):
                tok = self._token()
                path = urllib.parse.unquote(self.path.replace("/api2/json", "", 1))
                lab.calls.append(("GET", path, tok))
                if tok is None:
                    return self._send(401, None)
                if lab.scenario["down"]:
                    return self._send(500, None)
                s = lab.scenario
                guests = {g["vmid"]: g for g in s["guests"]}
                if path == "/version":
                    return self._send(200, {"version": "9.3.1"})
                if path == "/cluster/status":
                    return self._send(200, [dict(type="cluster", **s["cluster"])] +
                                      [{"type": "node", "name": n["node"], "online": int(n["status"] == "online"),
                                        "ip": s["node_ips"].get(n["node"], "")}
                                       for n in s["nodes"]])
                if path == "/cluster/resources?type=node":
                    return self._send(200, s["nodes"])
                if path == "/cluster/resources?type=vm":
                    return self._send(200, [{k: v for k, v in g.items() if k not in ("onboot", "cfg")} for g in s["guests"]])
                if path == "/cluster/resources?type=storage":
                    return self._send(200, s["storage"])
                if path == "/storage":
                    return self._send(200, s["storage_defs"])
                if path == "/cluster/backup":
                    return self._send(200, s.get("backup_jobs", []))
                if path == "/cluster/backup-info/not-backed-up":
                    return self._send(200, s.get("not_backed_up", []))
                if path == "/access/permissions":
                    rights = (s["power_rights"] if tok == "power" else
                              {"/": {"Sys.Audit": 1, "VM.Audit": 1, "Sys.Modify": 1}} if tok == "admin" else
                              {"/": {"Sys.Audit": 1, "VM.Audit": 1}})
                    return self._send(200, rights)
                parts = path.strip("/").split("/")
                if parts[0] == "nodes" and len(parts) >= 3:
                    node = parts[1]
                    if parts[-1].startswith("rrddata"):         # Proxmox's own history (1.5.0)
                        if s.get("rrd_refused"):
                            return self._send(403, None)
                        return self._send(200, fake_rrd(parts, path))
                    if parts[2] == "status":
                        return self._send(200, s["node_status"].get(node, {}))
                    if parts[2].startswith("disks") and len(parts) >= 4:        # disk health (1.6.0)
                        if s.get("disks_refused"):
                            return self._send(403, None)
                        sub = parts[3].split("?")[0]
                        if sub == "list":
                            return self._send(200, s.get("disks", {}).get(node, []))
                        if sub == "smart":
                            dev = path.split("disk=", 1)[-1]
                            return self._send(200, s.get("smart", {}).get(f"{node}:{dev}",
                                                                          {"health": "PASSED", "type": "ata", "attributes": []}))
                        if sub == "zfs" and len(parts) == 4:
                            return self._send(200, s.get("zfs", {}).get(node, []))
                        if sub == "zfs":
                            return self._send(200, s.get("zfs_detail", {}).get(parts[4], {}))
                    if parts[2] == "certificates" and len(parts) >= 4 and parts[3] == "info":
                        return self._send(200, [{"filename": "pve-ssl.pem", "fingerprint": lab.fingerprint(colons=True)},
                                                {"filename": "pve-root-ca.pem", "fingerprint": "00:11"}])
                    if parts[2] == "dns":
                        return self._send(200, s["dns"].get(node, {}))
                    if parts[2] == "storage" and len(parts) >= 5 and parts[4].startswith("content"):
                        if parts[3] in s.get("content_refused", []):
                            return self._send(403, None)
                        return self._send(200, s.get("backup_content", {}).get(parts[3], []))
                    if parts[2] == "apt":
                        return self._send(200, s["apt"].get(node, []))
                    if parts[2].startswith("tasks?"):
                        return self._send(200, s["backups"].get(node, []))
                    if parts[2] == "tasks" and len(parts) >= 5 and parts[4].startswith("log"):
                        return self._send(200, [{"n": i + 1, "t": t} for i, t in enumerate(s.get("task_logs", {}).get(parts[3], []))])
                    if parts[2] == "tasks" and len(parts) >= 5:
                        return self._send(200, {"status": "stopped", "exitstatus": "OK"})
                    if parts[2] in ("lxc", "qemu") and len(parts) >= 5:
                        g = guests.get(int(parts[3]))
                        if g is None:
                            return self._send(404, None)
                        if parts[4] == "config":
                            return self._send(200, dict({"onboot": g["onboot"]}, **g.get("cfg", {})))
                        if parts[4] == "status":
                            return self._send(200, {"status": g["status"]})
                        if parts[4] == "interfaces":
                            return self._send(200, [{"name": "lo", "inet": "127.0.0.1/8"},
                                                    {"name": "eth0", "inet": f"{s['app_ip']}/24"}])
                return self._send(404, None)

            def do_POST(self):
                tok = self._token()
                path = self.path.replace("/api2/json", "", 1)
                lab.calls.append(("POST", path, tok))
                if tok != "power":
                    return self._send(403, None)
                parts = path.strip("/").split("/")
                if len(parts) == 6 and parts[4:] == ["status", "start"]:
                    for g in lab.scenario["guests"]:
                        if g["vmid"] == int(parts[3]):
                            g["status"] = "running"
                    return self._send(200, f"UPID:{parts[1]}:00001:start:{parts[3]}:root@pam!labdoctor-fix:")
                if len(parts) == 6 and parts[4:] == ["status", "reboot"]:          # 1.10.0: restart Lab Doctor's own guest
                    return self._send(200, f"UPID:{parts[1]}:00002:reboot:{parts[3]}:root@pam!labdoctor-fix:")
                return self._send(404, None)
        return H

    def fingerprint(self, colons=False):
        """SHA-256 of the fake Proxmox certificate, plain or the way Proxmox shows it (AB:CD:…)."""
        with open(os.path.join(FIXTURES, self.cert + ".pem")) as f:
            fp = hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest()
        return ":".join(fp[i:i + 2] for i in range(0, 64, 2)).upper() if colons else fp

    # -------------------------------------------------------------- app + Home Assistant
    def _app_handler(lab):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path.startswith("/api/webhook/"):
                    lab.alerts.append(json.loads(body))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
        return H

    def start(self):
        pve = QuietServer(("127.0.0.1", 8006), self._pve_handler())
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(os.path.join(FIXTURES, self.cert + ".pem"), os.path.join(FIXTURES, self.cert + ".key"))
        pve.socket = ctx.wrap_socket(pve.socket, server_side=True)
        app = QuietServer(("127.0.0.1", 0), self._app_handler())
        for srv in (pve, app):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self._servers.append(srv)
        self.app_port = app.server_address[1]
        return self

    def stop(self):
        for srv in self._servers:
            srv.shutdown()
            srv.server_close()
        self._servers = []


def write_site(folder, lab, port, extra=None):
    """Config and keys for a Lab Doctor copy that watches the fake lab."""
    cfg = {
        "port": port, "https": False, "repo": "example/lab-doctor", "page_url": f"http://127.0.0.1:{port}",
        "ha_url": f"http://127.0.0.1:{lab.app_port}", "alerts_enabled": True, "alert_after_runs": 2,
        "realert_cooldown_minutes": 60, "critical_reminder_hours": 6, "node_reporters_enabled": False,
        "ai": {"enabled": False, "idle_unload_seconds": 300}, "interval_seconds": 3600,
        "pve_hosts": ["127.0.0.1"], "router_ip": "127.0.0.9",
        "checks": {"internet": False, "router_dns": False, "pihole": False, "nas": False, "versions": False,
                   "arr_health": False},
        "nas": [], "services": [{"name": "WebApp", "match": "webapp", "port": lab.app_port},
                                {"name": "Fixed", "ip": "127.0.0.1", "port": 9, "path": "/"}],
    }
    cfg.update(extra or {})
    with open(os.path.join(folder, "config.json"), "w") as f:
        json.dump(cfg, f, indent=2)
    rid, rsec = READ_TOKEN.split("=")
    pid, psec = POWER_TOKEN.split("=")
    with open(os.path.join(folder, "secrets.env"), "w") as f:
        f.write(f"PVE_TOKEN_ID={rid}\nPVE_TOKEN_SECRET={rsec}\nPVE_POWER_TOKEN_ID={pid}\nPVE_POWER_TOKEN_SECRET={psec}\n"
                f"HA_WEBHOOK_ID=test-hook-0123456789\nSONARR_API_KEY=0123456789abcdef0123456789abcdef\n")
    os.chmod(os.path.join(folder, "secrets.env"), 0o600)
    import shutil
    shutil.copy(os.path.join(FIXTURES, "test-ca.pem"), os.path.join(folder, "pve-root-ca.pem"))
