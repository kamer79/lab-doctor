"""Deeper charts (1.5.0): a node, guest or storage over a day, week or month, read from Proxmox's own history
(the same numbers as the Summary graphs in Proxmox). Read only, with the read-only token: PVEAuditor can read it
(Sys.Audit for nodes, VM.Audit for guests, Datastore.Audit for storages).

Problems that started in that time are marked on the chart, from the incidents Lab Doctor already keeps.
"""
import re
import threading
import time
import urllib.parse

from .core import scrub
from .collectors import PVE
from .depmap import current as map_current
from .rootcause import load_incidents, subject

RANGES = {"day": 86400, "week": 7 * 86400, "month": 30 * 86400}
TTL = 300                     # Proxmox keeps a point every 30 min (day) or more, so 5 minutes of cache loses nothing
_CACHE = {}
_LOCK = threading.Lock()
ITEM_RE = re.compile(r"^(node|guest|storage):[\w.-]{1,100}$")


def _q(s):
    return urllib.parse.quote(str(s), safe="")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _r(v):
    v = _num(v)
    return round(v) if v is not None else None


def _pct(a, b):
    a, b = _num(a), _num(b)
    return round(a / b * 100, 1) if a is not None and b else None


def where(item, m=None):
    """The Proxmox path for an item's history and its name, or (None, reason). Only items on the map are allowed."""
    m = m or map_current()
    kind, key = item.split(":", 1)
    if kind == "node":
        n = next((x for x in m.get("nodes", []) if x["name"] == key), None)
        if not n:
            return None, "That node is not on the map."
        return {"path": f"/nodes/{_q(key)}/rrddata", "name": key, "kind": "node"}, None
    if kind == "guest":
        g = next((x for x in m.get("guests", []) if str(x["vmid"]) == key), None)
        if not g:
            return None, "That guest is not on the map."
        t = "lxc" if g.get("type") == "lxc" else "qemu"
        name = ("CT " if t == "lxc" else "VM ") + str(g["vmid"]) + (" " + g["name"] if g.get("name") else "")
        return {"path": f"/nodes/{_q(g['node'])}/{t}/{_q(g['vmid'])}/rrddata", "name": name, "kind": "guest"}, None
    s = next((x for x in m.get("storages", []) if x["name"] == key), None)
    if not s:
        return None, "That storage is not on the map."
    st = s.get("status") or {}
    nodes = [n for n in (s.get("nodes") or []) if st.get(n, "available") == "available"] or list(s.get("nodes") or [])
    if not nodes:
        return None, "No node has that storage."
    return {"path": f"/nodes/{_q(nodes[0])}/storage/{_q(key)}/rrddata", "name": key, "kind": "storage",
            "via": nodes[0]}, None


def shape(kind, raw):
    """Proxmox points → columns. CPU and memory in %, network and disk in bytes per second, storage used in %."""
    rows = []
    for p in sorted((x for x in raw or [] if _num(x.get("time")) is not None), key=lambda x: x["time"]):
        t = int(p["time"])
        if kind == "storage":
            rows.append([t, _pct(p.get("used"), p.get("total")), _r(p.get("used")), _r(p.get("total"))])
            continue
        cpu = _num(p.get("cpu"))
        cpu = round(cpu * 100, 1) if cpu is not None else None
        if kind == "node":
            mem = _pct(p.get("memused"), p.get("memtotal"))
            rows.append([t, cpu, mem, _r(p.get("netin")), _r(p.get("netout")),
                         round(_num(p.get("iowait")) * 100, 1) if _num(p.get("iowait")) is not None else None])
        else:
            mem = _pct(p.get("mem"), p.get("maxmem"))
            rows.append([t, cpu, mem, _r(p.get("netin")), _r(p.get("netout")), _r(p.get("diskread")), _r(p.get("diskwrite"))])
    cols = {"storage": ["time", "used_pct", "used", "total"],
            "node": ["time", "cpu", "mem", "netin", "netout", "iowait"],
            "guest": ["time", "cpu", "mem", "netin", "netout", "diskread", "diskwrite"]}[kind]
    return cols, rows


def _about(fid, item, m):
    """Does a problem id belong on this item's chart? Its own problems, and for a guest its services' too."""
    s, _ = subject({"id": fid})
    if not s:
        return False
    if s == item:
        return True
    if item.startswith("guest:") and s.startswith("svc:"):
        return any(lk["from"] == s and lk["to"] == item for lk in m.get("links", []))
    return False


def marks(item, x0, m=None, items=None):
    """Problems on this item that were open at some point after x0: when they started and ended."""
    m = m or map_current()
    out = []
    for inc in items if items is not None else load_incidents():
        end = inc.get("resolved")
        if end and end < x0:
            continue
        ids = [inc.get("finding", "")] + list(inc.get("affected_ids") or [])
        if not any(_about(i, item, m) for i in ids):
            continue
        out.append({"t": inc.get("opened"), "end": end, "level": inc.get("level", "warn"),
                    "title": scrub(inc.get("title", ""))[:160]})
    return sorted(out, key=lambda x: x["t"] or 0)[:20]


def read(item, rng, now=None, pve=None):
    """The answer for /api/history: (http code, data)."""
    if not ITEM_RE.match(item or "") or rng not in RANGES:
        return 400, {"error": "Choose a node, guest or storage, and day, week or month."}
    m = map_current()
    w, why = where(item, m)
    if not w:
        return 404, {"error": why}
    now = now or time.time()
    key = (w["path"], rng)
    with _LOCK:
        hit = _CACHE.get(key)
    if hit and now - hit[0] < TTL:
        cols, rows = hit[1]
    else:
        try:
            raw = (pve or PVE()).get(f"{w['path']}?timeframe={rng}&cf=AVERAGE")
        except Exception as e:
            text = str(e)
            if "refused the token" in text:
                text = "Proxmox didn't let the read-only token read this history. It needs the PVEAuditor role on / (see INSTALL.md)."
            return 502, {"error": scrub(text)[:200]}
        cols, rows = shape(w["kind"], raw)
        with _LOCK:
            if len(_CACHE) > 200:
                _CACHE.clear()
            _CACHE[key] = (now, (cols, rows))
    x0 = now - RANGES[rng]
    rows = [r for r in rows if r[0] >= x0 - 3600]
    return 200, {"item": item, "range": rng, "name": scrub(w["name"]), "kind": w["kind"], "via": w.get("via"),
                 "x0": int(x0), "x1": int(now), "cols": cols, "rows": rows, "marks": marks(item, x0, m)}


def chart_item(f, m=None):
    """The item whose history explains a problem card (node, guest or storage), or None."""
    m = m or map_current()
    s, _ = subject(f)
    if not s:
        return None
    if s.startswith("svc:"):
        lk = next((x for x in m.get("links", []) if x["from"] == s and x["to"].startswith("guest:")), None)
        return lk["to"] if lk else None
    if s.startswith(("node:", "guest:", "storage:")):
        return s
    return None
