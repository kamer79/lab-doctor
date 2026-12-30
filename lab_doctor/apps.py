"""App cards (1.3.0): each app as a card with UP or DOWN, response time, version and a few live numbers.

Read only, with the keys Lab Doctor already has. Problems still come from the normal checks (as findings with their
fix); a card only shows the state. Collected once per check run and kept in STATE["apps"].
"""
import json
import time
import urllib.parse
import urllib.request

from .core import CFG, SECRETS, VERSION_CACHE, scrub
from .collectors import ARR_APIS, LAN_CTX, arr_get

SVC_MS = {}            # service name -> response time in ms of the last check (set by check_services)


def _speed(bps):
    bps = float(bps or 0)
    for unit, size in (("MB/s", 2**20), ("KB/s", 2**10)):
        if bps >= size:
            return f"{bps / size:.1f} {unit}"
    return f"{bps:.0f} B/s"


def _size(b):
    b = float(b or 0)
    for unit, size in (("TB", 2**40), ("GB", 2**30), ("MB", 2**20)):
        if b >= size:
            return f"{b / size:.1f} {unit}"
    return f"{b:.0f} B"


def qbit_login(addr):
    """(base, cookie) for qBittorrent's Web API, or None without saved login. Raises if it refuses."""
    user, pw = SECRETS.get("QBIT_USER"), SECRETS.get("QBIT_PASS")
    if not user or not pw:
        return None
    ip, port = addr
    base = f"http://{ip}:{port}"
    body = urllib.parse.urlencode({"username": user, "password": pw}).encode()
    req = urllib.request.Request(f"{base}/api/v2/auth/login", data=body, headers={"Referer": base, "Origin": base})
    with urllib.request.urlopen(req, timeout=8) as r:
        cookie = r.headers.get("Set-Cookie", "").split(";")[0]
        text = r.read().decode().strip()
        # Older qBittorrent answers 200 "Ok."; newer answers 204 with no body. Both set the SID cookie.
        if not cookie or (r.status == 200 and text not in ("Ok.", "")):
            raise RuntimeError("qBittorrent login refused")
    return base, cookie


def qbit_get(session, path):
    base, cookie = session
    req = urllib.request.Request(base + path, headers={"Cookie": cookie, "Referer": base})
    with urllib.request.urlopen(req, timeout=8, context=LAN_CTX) as r:
        return r.read()


def app_stats(name, addr):
    """[[label, value, tone], ...] of live numbers for apps that have them; [] when not readable."""
    out = []
    try:
        if name in ("Sonarr", "Radarr") and SECRETS.get(ARR_APIS[name][0]):
            q = arr_get(name, addr, "/queue?page=1&pageSize=1") or {}
            m = arr_get(name, addr, "/wanted/missing?page=1&pageSize=1&monitored=true") or {}
            out.append(["Queue", str(q.get("totalRecords", 0)), ""])
            out.append(["Missing", str(m.get("totalRecords", 0)), ""])
        elif name == "Prowlarr" and SECRETS.get(ARR_APIS[name][0]):
            blocked = arr_get(name, addr, "/indexerstatus") or []
            out.append(["Indexers failing", str(len(blocked)), "warn" if blocked else ""])
        elif name == "qBittorrent":
            s = qbit_login(addr)
            if s:
                t = json.loads(qbit_get(s, "/api/v2/transfer/info"))
                active = json.loads(qbit_get(s, "/api/v2/torrents/info?filter=active"))
                out.append(["Down", _speed(t.get("dl_info_speed")), ""])
                out.append(["Up", _speed(t.get("up_info_speed")), ""])
                out.append(["Active", str(len(active)), ""])
    except Exception:
        return []
    return out


def storage_card(pve):
    """Used and free space of the shared storages (NAS shares and the like), from Proxmox."""
    if pve is None:
        return None
    rows, seen = [], set()
    try:
        shared = {d["storage"] for d in pve.get("/storage") or [] if d.get("shared")}
    except Exception:
        shared = set()
    for s in sorted(pve.get("/cluster/resources?type=storage") or [], key=lambda x: x.get("storage", "")):
        name = s.get("storage")
        if not (s.get("shared") or name in shared) or name in seen or s.get("status") != "available" or not s.get("maxdisk"):
            continue
        seen.add(name)
        pct = 100 * s.get("disk", 0) / s["maxdisk"]
        rows.append([name, f"{_size(s['maxdisk'] - s.get('disk', 0))} free · {pct:.0f}% used",
                     "warn" if pct >= CFG.get("storage_warn_pct", 85) else ""])
    if not rows:
        return None
    return {"name": "Shared storage", "kind": "storage", "up": True, "state": "", "stats": rows}


# 1.6.1: the page an app's name opens is not its check path. These check paths are test pages, never the app.
CHECK_ONLY_PATHS = {"/health", "/healthz", "/identity", "/ping", "/api/health", "/status"}
OPEN_DEFAULTS = {"plex": "/web"}


def open_path(svc):
    """Where the app's name links to: its own "open" setting, else its check path if that is a real page
    (Pi-hole's /admin/), else the app's usual start page."""
    if svc.get("open"):
        return svc["open"]
    path = svc.get("path") or ""
    if path and path.rstrip("/").lower() not in CHECK_ONLY_PATHS:
        return path
    return OPEN_DEFAULTS.get(str(svc.get("name", "")).lower(), "/")


def build_cards(results, addrs, pve=None, printer_card=None):
    by_id = {f["id"]: f for f in results}
    vers = {f.get("app"): f for f in VERSION_CACHE.get("findings") or [] if f.get("app")}
    cards = []
    for svc in CFG.get("services", []):
        name = svc["name"]
        f = by_id.get(f"svc.{name}")
        if f is None:
            state, up = "not checked", None
        elif f["level"] == "ok":
            state, up = "up", True
        elif f["level"] == "info":
            state, up = "not found", None
        else:
            state, up = "down", False
        v = vers.get(name) or {}
        card = {"name": name, "kind": "app", "up": up, "state": state, "ms": SVC_MS.get(name) if up else None,
                "version": v.get("installed", ""), "update": v.get("latest") if v.get("level") == "update" else "",
                "stats": app_stats(name, addrs[name]) if up and name in addrs else []}
        ip_port = addrs.get(name)
        if ip_port:
            card["link"] = f"{svc.get('scheme', 'http')}://{ip_port[0]}:{ip_port[1]}{open_path(svc)}"
        cards.append(card)
    if printer_card:
        cards.append(printer_card)
    try:
        sc = storage_card(pve)
        if sc:
            cards.append(sc)
    except Exception:
        pass
    for c in cards:          # no key or secret may reach the page
        c["stats"] = [[scrub(x) for x in row] for row in c.get("stats", [])]
        for k in ("name", "state", "version", "update", "link"):
            if c.get(k):
                c[k] = scrub(c[k])
    return {"at": time.time(), "cards": cards}
