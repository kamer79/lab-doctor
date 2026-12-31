"""Network map (1.9.0): a clear view of the setup, drawn by itself.

A few times a day Lab Doctor sends one ping to each address of its own home network, reads the machine's
address list (ARP) for devices that stay silent, and measures how fast each device answers. Devices that answer
about as fast as each other sit in the same part of the network; a clear jump in the answer time means a slower
link in between, such as a Wi-Fi bridge. Very uneven answers mean a device on Wi-Fi itself.

Names come from what Lab Doctor already knows (Proxmox nodes and guests, router, NAS, Pi-hole, printer,
Home Assistant, your links); other devices show the maker read from the first half of their network (MAC) address,
from a small built-in list: nothing is downloaded. It only reads: one ping per address, nothing is changed.
Cables and switch ports are not known from this; your own layout comes in a later version.
"""
import ipaddress
import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from .core import CFG, DATA_DIR, scrub

STATE_FILE = os.path.join(DATA_DIR, "network_map.json")
ARP_FILE = "/proc/net/arp"
ROUTE_FILE = "/proc/net/route"
NET = {"at": 0, "scanning": False, "error": "", "map": None, "link_live": None}
LOCK = threading.Lock()
MAX_HOSTS = 1024            # never scan more than a /22, whatever the network says
KEEP_DAYS = 7               # a device not seen for this long leaves the map
WIFI_MIN_MS = 5.0           # fastest answer above this: a device on Wi-Fi itself
HISTORY = 12                # each device's fastest answer in its last scans: a busy moment only ever adds delay,
                            # so the best of several scans shows where a device really sits

# First half of a MAC address -> maker. Short on purpose: common homelab and home devices only.
OUI = {
    "bc:24:11": "Proxmox guest", "52:54:00": "virtual machine", "00:50:56": "VMware", "08:00:27": "VirtualBox",
    "54:af:97": "TP-Link", "b0:be:76": "TP-Link", "50:c7:bf": "TP-Link", "28:87:ba": "TP-Link", "98:da:c4": "TP-Link",
    "60:32:b1": "TP-Link", "ac:84:c6": "TP-Link", "c0:06:c3": "TP-Link", "f4:f2:6d": "TP-Link", "5c:e9:31": "TP-Link",
    "1c:3b:f3": "TP-Link", "78:8c:b5": "TP-Link", "00:0a:e2": "Binatone", "00:10:75": "network drive (NAS)", "00:00:c0": "Western Digital",
    "00:90:a9": "Western Digital", "00:11:32": "Synology", "90:09:d0": "Synology", "24:5e:be": "QNAP", "00:08:9b": "QNAP",
    "b8:27:eb": "Raspberry Pi", "dc:a6:32": "Raspberry Pi", "e4:5f:01": "Raspberry Pi", "d8:3a:dd": "Raspberry Pi",
    "2c:cf:67": "Raspberry Pi", "24:0a:c4": "Espressif (ESP32)", "30:ae:a4": "Espressif (ESP32)", "a4:cf:12": "Espressif",
    "84:f3:eb": "Espressif", "ec:fa:bc": "Espressif", "bc:dd:c2": "Espressif", "c8:2b:96": "Espressif", "24:62:ab": "Espressif",
    "e8:db:84": "Espressif", "48:3f:da": "Espressif", "dc:4f:22": "Espressif", "34:94:54": "Espressif", "08:3a:8d": "Espressif",
    "f4:4d:30": "Intel", "6c:0b:84": "Universal Global Scientific", "6c:4b:90": "Lenovo", "ec:8e:b5": "HP", "00:1b:21": "Intel",
    "3c:97:0e": "Wistron", "f0:9f:c2": "Ubiquiti", "24:5a:4c": "Ubiquiti", "74:83:c2": "Ubiquiti", "fc:ec:da": "Ubiquiti",
    "00:05:5d": "D-Link", "1c:7e:e5": "D-Link", "b0:c5:54": "D-Link", "c4:a8:1d": "D-Link", "f0:7d:68": "D-Link",
    "e8:f4:94": "Samsung", "80:9d:65": "Samsung", "78:11:dc": "Xiaomi", "64:90:c1": "Xiaomi", "50:ec:50": "Xiaomi",
    "dc:a2:81": "Apple", "f0:18:98": "Apple", "38:87:d5": "Intel", "24:fd:5b": "SmartThings", "2c:aa:8e": "Wyze",
    "b4:7c:9c": "Amazon", "44:65:0d": "Amazon", "f0:27:2d": "Amazon", "d8:6c:63": "Google", "f4:f5:d8": "Google",
    "48:b0:2d": "Nvidia", "00:04:4b": "Nvidia", "00:e0:4c": "Realtek", "00:1a:11": "Google",
}


def vendor(mac):
    mac = str(mac or "").lower()
    if not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
        return ""
    if mac[:8] in OUI:
        return OUI[mac[:8]]
    if int(mac[1], 16) & 2:
        return "private address (phone or tablet)"
    return ""


def _ping_cmd(args):
    """Runs the system ping; tests replace PING with a fake lab."""
    try:
        r = subprocess.run(["ping", "-n", *args], capture_output=True, text=True, timeout=30)
        return r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError):
        return ""


PING = _ping_cmd


def ping_stats(ip, count=1, interval=0.2, ttl=None, wait=1):
    """(answered, {"min","avg","max","loss"}, hop) for one address."""
    args = ["-c", str(count), "-W", str(wait)]
    if count > 1:
        args += ["-i", str(interval)]
    if ttl:
        args += ["-t", str(ttl)]
    out = PING(args + [ip])
    stats = {}
    m = re.search(r"(\d+(?:\.\d+)?)% packet loss", out)
    if m:
        stats["loss"] = float(m.group(1))
    m = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/", out)
    if m:
        stats.update(min=float(m.group(1)), avg=float(m.group(2)), max=float(m.group(3)))
    hop = re.search(r"From ([\d.]+)", out)
    return "min" in stats, stats, hop.group(1) if hop else None


def own_address():
    """This machine's address on the home network (the one it uses to reach the router). No packet is sent."""
    target = CFG.get("router_ip") or "192.0.2.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((target, 9))
            return s.getsockname()[0]
    except OSError:
        return ""


def home_network(ip):
    """The network this address belongs to, from the routing table (Linux), or its /24."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if not addr.is_private or addr.is_loopback or addr.is_link_local:
        return None
    best = None
    try:
        with open(ROUTE_FILE) as f:
            next(f, None)
            for line in f:
                p = line.split()
                if len(p) < 8 or p[1] == "00000000":
                    continue
                dest = ipaddress.ip_address(int(p[1], 16).to_bytes(4, "little"))
                mask = ipaddress.ip_address(int(p[7], 16).to_bytes(4, "little"))
                net = ipaddress.ip_network(f"{dest}/{mask}", strict=False)
                if addr in net and (best is None or net.prefixlen > best.prefixlen):
                    best = net
    except (OSError, ValueError, StopIteration):
        best = None
    if best is None or best.num_addresses > MAX_HOSTS:
        best = ipaddress.ip_network(f"{ip}/24", strict=False)
    return best


def read_arp():
    """ip -> MAC of every device this machine has talked to (including ones that ignore ping)."""
    out = {}
    try:
        with open(ARP_FILE) as f:
            next(f, None)
            for line in f:
                p = line.split()
                if len(p) >= 4 and p[2] != "0x0" and p[3] != "00:00:00:00:00:00":
                    out[p[0]] = p[3].lower()
    except OSError:
        pass
    return out


def internet_path():
    """The first hops on the way out (router, provider's router...), private addresses only, then "internet"."""
    hops = []
    for ttl in range(1, 5):
        _ok, _s, hop = ping_stats("1.1.1.1", ttl=ttl, wait=2)
        if not hop:
            break
        try:
            private = ipaddress.ip_address(hop).is_private
        except ValueError:
            break
        if not private:
            break
        hops.append(hop)
    return hops


def split_areas(devs):
    """Group devices by how fast they answer. Returns (near, far, wifi) lists of IPs and the threshold in ms."""
    wifi = [d["ip"] for d in devs if d.get("min") is not None and d["min"] >= WIFI_MIN_MS]
    wired = sorted((d for d in devs if d.get("min") is not None and d["min"] < WIFI_MIN_MS), key=lambda d: d["min"])
    best = None
    for a, b in zip(wired, wired[1:]):
        lo, hi = max(a["min"], 0.05), b["min"]
        if hi - lo >= 0.4 and hi / lo >= 1.4 and (best is None or hi / lo > best[0]):
            best = (hi / lo, (lo + hi) / 2)
    if best is None or best[1] < 0.3:
        return [d["ip"] for d in wired], [], wifi, None
    cut = best[1]
    return [d["ip"] for d in wired if d["min"] < cut], [d["ip"] for d in wired if d["min"] >= cut], wifi, round(cut, 2)


def _known_names(pve):
    """ip -> (name, kind) from what Lab Doctor already knows. Guests are kept apart: they sit inside their node."""
    from .depmap import current as map_current
    names = {}
    host = lambda url: (urllib.parse.urlparse(url).hostname or "") if url else ""   # noqa: E731
    for link in CFG.get("links", []):
        names[host(link.get("url"))] = (link["name"], "device")
    for svc in CFG.get("services", []):
        if svc.get("ip"):
            names.setdefault(svc["ip"], (svc["name"], "app"))
    if CFG.get("ha_url"):
        names[host(CFG["ha_url"])] = ("Home Assistant", "app")
    printer = CFG.get("printer") or {}
    if printer.get("ip"):
        names[printer["ip"]] = (printer.get("name") or "3D printer", "printer")
    if (CFG.get("pihole") or {}).get("ip"):
        names[CFG["pihole"]["ip"]] = ("Pi-hole", "app")
    for n in CFG.get("nas", []):
        names[n["ip"]] = (n["name"], "nas")
    for ip in CFG.get("pve_hosts", []):
        names[ip] = (ip, "node")
    if pve is not None:
        try:
            for e in pve.get("/cluster/status") or []:
                if e.get("type") == "node" and e.get("ip"):
                    names[e["ip"]] = (e.get("name") or e["ip"], "node")
        except Exception:
            pass
    if CFG.get("router_ip"):
        names[CFG["router_ip"]] = ("Router", "router")
    guests = {}
    m = map_current()
    for g in m.get("guests", []):
        for ip in g.get("ips", []):
            guests[ip] = g
    return {k: v for k, v in names.items() if k}, guests, m


def _apps_of(guest, m):
    svc = {s["id"]: s["name"] for s in m.get("services", [])}
    return sorted({svc[lk["from"]] for lk in m.get("links", []) if lk["to"] == guest["id"] and lk["from"] in svc})


def _load():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(state):
    tmp = STATE_FILE + ".new"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)


def scan(pve=None):
    """One full look at the network. Returns the map (also kept in NET)."""
    if shutil.which("ping") is None and PING is _ping_cmd:
        raise RuntimeError("the ping command is missing on this machine (Debian: apt install iputils-ping)")
    me = own_address()
    net = home_network(me)
    if net is None:
        raise RuntimeError("this machine has no home-network address to start from")
    hosts = [str(h) for h in net.hosts() if str(h) != me]
    with ThreadPoolExecutor(max_workers=32) as pool:
        answered = {ip for ip, (ok, _s, _h) in zip(hosts, pool.map(lambda ip: ping_stats(ip), hosts)) if ok}
    arp = {ip: mac for ip, mac in read_arp().items() if ip != me and ipaddress.ip_address(ip) in net}
    with ThreadPoolExecutor(max_workers=2) as pool:
        measured = dict(zip(sorted(answered), pool.map(lambda ip: ping_stats(ip, count=5)[1], sorted(answered))))
    now = time.time()
    state = _load()
    devices = state.get("devices", {})
    for ip in answered | set(arp):
        s, old = measured.get(ip, {}), devices.get(ip, {})
        mins = (old.get("mins", []) + ([s["min"]] if s.get("min") is not None else []))[-HISTORY:]
        devices[ip] = {"ip": ip, "mac": arp.get(ip, "") or old.get("mac", ""), "min": s.get("min"), "avg": s.get("avg"),
                       "max": s.get("max"), "loss": s.get("loss"), "answers_ping": ip in answered, "mins": mins,
                       "best": min(mins) if mins else None, "area": old.get("area", "unknown"),
                       "last_seen": now, "first_seen": old.get("first_seen", now)}
    near, far, wifi, cut = split_areas([{"ip": ip, "min": d.get("best")} for ip, d in devices.items()])
    area_of = {**{ip: "near" for ip in near}, **{ip: "far" for ip in far}, **{ip: "wifi" for ip in wifi}}
    for ip, d in devices.items():
        d["area"] = area_of.get(ip, "quiet" if d.get("best") is None else d.get("area", "unknown"))
    for ip in [ip for ip, d in devices.items() if now - d.get("last_seen", 0) > KEEP_DAYS * 86400 or ipaddress.ip_address(ip) not in net]:
        devices.pop(ip)
    route = internet_path()
    state = {"at": now, "network": str(net), "me": me, "cut_ms": cut, "devices": devices, "route": route}
    try:
        _save(state)
    except OSError:
        pass
    result = build_view(state, pve)
    with LOCK:
        NET.update(at=now, map=result, error="")
    return result


def build_view(state, pve=None):
    """What the page draws: the internet path, the areas with their machines, the link between them."""
    names, guests, m = _known_names(pve)
    by_node = {}
    for g in m.get("guests", []):
        by_node.setdefault(g.get("node"), []).append(g)
    areas = {"near": [], "far": [], "wifi": [], "quiet": [], "unknown": []}
    nodes_placed = set()
    me = state.get("me", "")
    for ip, d in sorted(state.get("devices", {}).items(), key=lambda x: ipaddress.ip_address(x[0])):
        if ip in guests:
            continue                                      # a Proxmox guest: drawn inside its node
        name, kind = names.get(ip, ("", "device"))
        item = {"ip": ip, "name": name, "kind": kind, "vendor": vendor(d.get("mac")), "mac": d.get("mac", ""),
                "max": d.get("max"),
                "up": d.get("last_seen", 0) >= state.get("at", 0),           # found by the last scan (same time stamp)
                "min": d.get("min"), "best": d.get("best"), "avg": d.get("avg"), "loss": d.get("loss"),
                "answers_ping": d.get("answers_ping"), "scans": len(d.get("mins", []))}
        if kind == "node":
            node = name
            nodes_placed.add(node)
            item["guests"] = [{"vmid": g["vmid"], "name": g["name"], "type": g["type"], "status": g["status"],
                               "ips": g.get("ips", []), "apps": _apps_of(g, m)}
                              for g in sorted(by_node.get(node, []), key=lambda g: g["vmid"])]
        if ip == me:
            item.update(name="Lab Doctor (this machine)", kind="labdoctor")
        item["key"] = device_key(item)
        areas[d.get("area") if d.get("area") in areas else "unknown"].append(item)
    for n in m.get("nodes", []):                          # a node Proxmox knows but the scan didn't find
        if n["name"] not in nodes_placed:
            areas["unknown"].append({"ip": "", "name": n["name"], "kind": "node", "vendor": "", "up": n.get("status") == "online", "key": "node:" + n["name"],
                                     "guests": [{"vmid": g["vmid"], "name": g["name"], "type": g["type"], "status": g["status"],
                                                 "ips": g.get("ips", []), "apps": _apps_of(g, m)} for g in by_node.get(n["name"], [])]})
    if me and not any(i["ip"] == me for a in areas.values() for i in a):
        areas["near"].insert(0, {"ip": me, "name": "Lab Doctor (this machine)", "kind": "labdoctor", "vendor": "", "up": True, "min": 0, "key": "me"})
    far = [state["devices"][i["ip"]] for i in areas["far"] if i["ip"] in state.get("devices", {})]
    far = [d for d in far if d.get("min") is not None and d.get("avg") is not None]
    link = None
    if far:
        link = {"min": round(min(d["min"] for d in far), 1), "avg": round(statistics.median(d["avg"] for d in far), 1),
                "max": round(max(d.get("max") or d["min"] for d in far), 1),
                "loss": round(statistics.mean(d.get("loss") or 0 for d in far), 1)}
    router = CFG.get("router_ip")
    route = [{"ip": h, "name": "Router" if h == router else ("Your internet provider's router" if i == 1 else "Provider network")}
             for i, h in enumerate(state.get("route", []))]
    view = {"at": state.get("at"), "network": state.get("network"), "areas": areas, "link": link, "route": route,
            "router_area": next((a for a, items in areas.items() if any(i["ip"] == router for i in items)), None)}
    return json.loads(scrub(json.dumps(view, ensure_ascii=False)))


def device_key(item):
    """1.10.0: what your own layout remembers a device by. Its network card's address stays the same when its IP
    changes; Proxmox nodes by name; Lab Doctor itself as "me"."""
    if item.get("kind") == "labdoctor":
        return "me"
    if item.get("kind") == "node" and item.get("name"):
        return "node:" + item["name"]
    mac = (item.get("mac") or "").lower()
    if MAC_RE.fullmatch(mac) and mac != "00:00:00:00:00:00":
        return "mac:" + mac
    return "ip:" + item.get("ip", "")


# 1.10.0: your own layout (rooms or areas, where each device is, the cables you know). Saved in config.json.
MAC_RE = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
KEY_RE = re.compile(r"me|node:[A-Za-z0-9][A-Za-z0-9._-]{0,62}|mac:[0-9a-f]{2}(:[0-9a-f]{2}){5}|ip:\d{1,3}(\.\d{1,3}){3}|x:[a-z0-9]{1,12}")
ID_RE = re.compile(r"[a-z0-9]{1,12}")
EXTRA_KINDS = ("switch", "router", "ap", "device")
LIMITS = {"areas": 30, "extra": 60, "cables": 300, "place": 1500, "names": 1500}


def _name(v, what):
    v = " ".join(str(v or "").split())
    if not v:
        raise ValueError(f"{what} needs a name")
    if len(v) > 40:
        raise ValueError(f"{what} name is too long (40 letters at most)")
    return v


def clean_layout(value):
    """Check a layout sent by the page. Raises ValueError with a plain reason."""
    if not isinstance(value, dict):
        raise ValueError("Layout must be an object")
    for k in ("areas", "extra", "cables"):
        if not isinstance(value.get(k, []), list):
            raise ValueError(f"{k} must be a list")
    for k in ("place", "names"):
        if not isinstance(value.get(k, {}), dict):
            raise ValueError(f"{k} must be an object")
    for k, n in LIMITS.items():
        if len(value.get(k) or []) > n:
            raise ValueError(f"Too many {k} (at most {n})")
    areas, ids = [], set()
    for a in value.get("areas", []):
        aid = str((a or {}).get("id", ""))
        if not ID_RE.fullmatch(aid) or aid in ids:
            raise ValueError("An area has a bad or repeated id")
        ids.add(aid)
        areas.append({"id": aid, "name": _name(a.get("name"), "An area")})
    extra, xids = [], set()
    for x in value.get("extra", []):
        xid = str((x or {}).get("id", ""))
        if not ID_RE.fullmatch(xid) or xid in xids:
            raise ValueError("A device you added has a bad or repeated id")
        xids.add(xid)
        kind = x.get("kind") if x.get("kind") in EXTRA_KINDS else "device"
        extra.append({"id": xid, "name": _name(x.get("name"), "A device you added"), "kind": kind})

    def key_ok(k):
        k = str(k or "")
        if not KEY_RE.fullmatch(k) or (k.startswith("x:") and k[2:] not in xids):
            raise ValueError("The layout names a device that doesn't exist")
        return k
    place = {}
    for k, aid in (value.get("place") or {}).items():
        if aid in ids:
            place[key_ok(k)] = aid
    names = {key_ok(k): _name(v, "A device") for k, v in (value.get("names") or {}).items() if str(v or "").strip()}
    cables, seen = [], set()
    for c in value.get("cables", []):
        c = c or {}
        a, b = key_ok(c.get("a")), key_ok(c.get("b"))
        if a == b:
            raise ValueError("A cable needs two different ends")
        pair = tuple(sorted((a, b)))
        if pair in seen:
            continue
        seen.add(pair)
        label = " ".join(str(c.get("label") or "").split())[:30]
        cables.append({"a": a, "b": b, "label": label, "kind": "wifi" if c.get("kind") == "wifi" else "cable"})
    return {"areas": areas, "extra": extra, "place": place, "names": names, "cables": cables}


def probe_link():
    """On each check: 3 quick pings across the slower link, so the map shows it live."""
    with LOCK:
        view = NET.get("map")
    if not view or not view.get("link"):
        return None
    far = [i for i in view["areas"]["far"] if i.get("answers_ping") and i.get("min") is not None]
    if not far:
        return None
    target = next((i for i in far if i["kind"] in ("router", "node", "nas")), None) or min(far, key=lambda i: i["min"])
    ok, s, _h = ping_stats(target["ip"], count=3)
    live = {"to": target["name"] or target["ip"], "at": time.time(), "loss": s.get("loss", 100.0),
            "avg": s.get("avg"), "max": s.get("max"), "ok": ok}
    with LOCK:
        NET["link_live"] = live
    return live


def _run(pve):
    try:
        scan(pve)
    except Exception as e:
        with LOCK:
            NET["error"] = scrub(e)
    finally:
        with LOCK:
            NET["scanning"] = False
            NET["at"] = time.time()


def maybe_scan(pve=None, force=False):
    """Start a scan in the background when it is due (every netmap_interval_hours), or now when forced."""
    hours = CFG.get("netmap_interval_hours", 6)
    with LOCK:
        if NET["scanning"]:
            return False
        if not force and NET["at"] and time.time() - NET["at"] < hours * 3600:
            return False
        NET["scanning"] = True
    threading.Thread(target=_run, args=(pve,), daemon=True, name="netmap").start()
    return True


def load_saved(pve=None):
    """After a restart: show the last scan until the next one."""
    state = _load()
    if state.get("devices") and NET["map"] is None:
        try:
            view = build_view(state, pve)
            with LOCK:
                NET.update(map=view, at=state.get("at", 0))
        except Exception:
            pass


def view():
    with LOCK:
        return {"at": NET["at"], "scanning": NET["scanning"], "error": NET["error"], "map": NET["map"], "layout": CFG.get("net_layout") or {},
                "link_live": NET["link_live"], "interval_hours": CFG.get("netmap_interval_hours", 6)}
