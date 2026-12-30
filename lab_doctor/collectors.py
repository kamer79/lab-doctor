"""Talking to the lab: the Proxmox API, network probes (ping, DNS, TLS, HTTP) and the apps' own APIs."""
import json
import random
import re
import socket
import ssl
import struct
import subprocess
import urllib.error
import urllib.parse
import urllib.request

from .core import CFG, LAN_CTX, SECRETS
from .security import PVE_OPENER


class PVE:
    def __init__(self):
        self.cache = {}

    def get(self, path):
        if path in self.cache:
            return self.cache[path]
        token_id = SECRETS.get("PVE_TOKEN_ID")
        token_secret = SECRETS.get("PVE_TOKEN_SECRET")
        if not token_id or not token_secret:
            raise RuntimeError("Proxmox read-only token not set yet")
        last_error = None
        for host in CFG.get("pve_hosts", []):
            url = f"https://{host}:8006/api2/json{path}"
            req = urllib.request.Request(url, headers={"Authorization": f"PVEAPIToken={token_id}={token_secret}"})
            try:
                with PVE_OPENER.open(req, timeout=8) as resp:
                    data = json.load(resp)["data"]
                    self.cache[path] = data
                    return data
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise RuntimeError(f"Proxmox refused the token (HTTP {e.code}) for {path}")
                last_error = f"HTTP {e.code}"
            except Exception as e:  # node down, timeout
                last_error = e
        raise RuntimeError(f"No Proxmox node answered ({last_error})")


def tcp_open(host, port, timeout=3):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


PING_STATE = {"tcp": False}   # True once ping turned out not to be allowed here (e.g. an unprivileged container)


def ping(host, count=5):
    """Returns (loss_percent, avg_ms) or (100, None). Where ping isn't allowed for this user, it times
    TCP connections to the same host instead, so "not allowed" is never mistaken for "no answer"."""
    if not PING_STATE["tcp"]:
        try:
            r = subprocess.run(["ping", "-c", str(count), "-q", "-W", "2", host],
                               capture_output=True, text=True, timeout=count * 3 + 5)
        except FileNotFoundError:
            PING_STATE["tcp"] = True
        except Exception:
            return 100, None
        else:
            if "not permitted" in r.stderr or "cap_net_raw" in r.stderr:
                PING_STATE["tcp"] = True
            else:
                return _ping_result(r.stdout)
    return tcp_ping(host, count)


def tcp_ping(host, count=5, ports=(443, 53, 80, 22), timeout=2):
    """Like ping, with TCP: a connection made or refused both mean the host answered."""
    import time
    times, lost, port = [], 0, None
    count = min(count, 3)                       # keeps a dead host from holding up the check run
    for _ in range(count):
        for p in ([port] if port else ports if not lost else ports[:1]):
            start = time.monotonic()
            try:
                with socket.create_connection((host, p), timeout=timeout):
                    pass
            except ConnectionRefusedError:
                pass
            except OSError:
                continue
            times.append((time.monotonic() - start) * 1000)
            port = p
            break
        else:
            lost += 1
    return 100.0 * lost / count, (sum(times) / len(times) if times else None)


def _ping_result(out):
    loss = re.search(r"(\d+(?:\.\d+)?)% packet loss", out)
    avg = re.search(r"= [\d.]+/([\d.]+)/", out)
    return (float(loss.group(1)) if loss else 100.0), (float(avg.group(1)) if avg else None)


def _skip_name(data, i):
    while True:
        b = data[i]
        if b == 0:
            return i + 1
        if b & 0xC0 == 0xC0:
            return i + 2
        i += b + 1


DNS_RCODES = {0: "OK", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED"}


def dns_a(server, name, timeout=3):
    """Minimal DNS A-record lookup against a chosen server."""
    return dns_query(server, name, timeout)[1]


def dns_query(server, name, timeout=3):
    """DNS A-record lookup that also returns the server's result code (0 OK, 2 SERVFAIL, 3 NXDOMAIN)."""
    tid = random.randint(0, 65535)
    query = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    query += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    query += struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(query, (server, 53))
        data, _ = s.recvfrom(4096)
    finally:
        s.close()
    rcode = struct.unpack(">H", data[2:4])[0] & 0x0F
    answers = struct.unpack(">H", data[6:8])[0]
    i = _skip_name(data, 12) + 4
    ips = []
    for _ in range(answers):
        i = _skip_name(data, i)
        rtype, _cls, _ttl, length = struct.unpack(">HHIH", data[i:i + 10])
        i += 10
        if rtype == 1 and length == 4:
            ips.append(socket.inet_ntoa(data[i:i + 4]))
        i += length
    return rcode, ips


def tls_valid(ip, hostname, timeout=4):
    """True if the server at ip proves it really is hostname."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((ip, 443), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=hostname):
                return True
    except Exception:
        return False


def http_status(url, timeout=5):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout, context=LAN_CTX) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


# What an https-only server answers (HTTP 400) to a plain-http request: Go apps (Portainer), nginx, Apache.
HTTPS_ONLY_REPLIES = ("client sent an http request to an https server", "plain http request was sent to https port",
                      "speaking plain http to an ssl-enabled server")


def wants_https(url, timeout=5):
    """True when a plain-http request got the reply of a server that only speaks https."""
    try:
        urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout, context=LAN_CTX).close()
        return False
    except urllib.error.HTTPError as e:
        try:
            body = e.read(2048).decode("utf-8", "replace").lower()
        finally:
            e.close()
        return e.code == 400 and any(t in body for t in HTTPS_ONLY_REPLIES)
    except Exception:
        return False


def discover_services(pve):
    """Find IPs of running containers by name, using the Proxmox API."""
    found = {}
    for g in pve.get("/cluster/resources?type=vm"):
        if g.get("type") != "lxc" or g.get("status") != "running":
            continue
        try:
            ifaces = pve.get(f"/nodes/{g['node']}/lxc/{g['vmid']}/interfaces")
        except Exception:
            continue
        for iface in ifaces or []:
            if iface.get("name") == "lo":
                continue
            ip = (iface.get("inet") or "").split("/")[0]
            if ip:
                found[g.get("name", "").lower()] = {"ip": ip, "vmid": g["vmid"], "node": g["node"]}
                break
    return found


ARR_APIS = {"Sonarr": ("SONARR_API_KEY", "v3"), "Radarr": ("RADARR_API_KEY", "v3"), "Prowlarr": ("PROWLARR_API_KEY", "v1")}


def service_addresses(pve):
    """name -> (ip, port) for configured services, using discovery when needed."""
    found = {}
    discovered = {}
    if pve is not None:
        try:
            discovered = discover_services(pve)
        except Exception:
            pass
    for svc in CFG.get("services", []):
        ip = svc.get("ip") or next((v["ip"] for k, v in discovered.items() if svc.get("match", "\0") in k), None)
        if ip:
            found[svc["name"]] = (ip, svc["port"])
    return found


def get_json(url, headers=None, timeout=8, data=None):
    req = urllib.request.Request(url, headers={"Accept": "application/json", **(headers or {})}, data=data)
    with urllib.request.urlopen(req, timeout=timeout, context=LAN_CTX) as r:
        return json.load(r)


def arr_get(name, addr, path):
    key_name, ver = ARR_APIS[name]
    key = SECRETS.get(key_name)
    if not key:
        return None
    ip, port = addr
    return get_json(f"http://{ip}:{port}/api/{ver}{path}", {"X-Api-Key": key})
