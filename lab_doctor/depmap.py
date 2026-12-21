"""Dependency map: service → guest → node → storage / NAS / network.

Built on every check run, mostly from Proxmox. Every link says where it comes from:
  discovered  read directly from Proxmox (a guest's node, its disks, its bridge)
  inferred    matched by Lab Doctor (a service found by name or address, a folder found inside a storage)
  configured  set by the owner on the Map tab (and kept in config.json; every change is in the audit log)
The owner can also hide a link that is wrong. Lab Doctor only reads Proxmox to build this map.
"""
import re
import threading
import time

from .core import CFG, scrub

MAP = {"at": 0, "nodes": [], "guests": [], "services": [], "storages": [], "folders": [], "nas": [], "links": [], "errors": []}
MAP_LOCK = threading.Lock()
RAW = {}          # the last map read from Proxmox, before the owner's changes

DISK_KEY = re.compile(r"^(rootfs|mp\d+|scsi\d+|virtio\d+|sata\d+|ide\d+|efidisk\d+|tpmstate\d+|unused\d+)$")
NET_KEY = re.compile(r"^net\d+$")


def nid(kind, key):
    return f"{kind}:{key}"


def _ip_of(value):
    m = re.search(r"(?:^|,)ip=(\d{1,3}(?:\.\d{1,3}){3})", value or "")
    return m.group(1) if m else None


def _storage_for_path(path, storages):
    """A host folder bind-mounted into a container → the storage whose folder contains it."""
    best, best_len = None, 0
    for s in storages.values():
        root = s.get("path") or (f"/mnt/pve/{s['name']}" if s.get("type") in ("cifs", "nfs", "cephfs", "glusterfs") else None) \
            or (f"/{s['pool']}" if s.get("type") == "zfspool" and s.get("pool") else None)
        if root and (path == root or path.startswith(root.rstrip("/") + "/")) and len(root) > best_len:
            best, best_len = s["name"], len(root)
    return best


def mount_root(path):
    """A bind-mounted path → the host mount it most likely sits on, so its subfolders count as one item:
    /mnt/pve/X/... → /mnt/pve/X, /mnt/X/... or /media/X/... → /mnt/X, anything else as it is."""
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 3 and parts[0] in ("mnt", "media") and parts[1] == "pve":
        return "/" + "/".join(parts[:3])
    if len(parts) >= 2 and parts[0] in ("mnt", "media", "srv"):
        return "/" + "/".join(parts[:2])
    return "/" + "/".join(parts)


def build(pve):
    """Read Proxmox and return the map (no overrides applied yet)."""
    nodes, guests, storages, folders, links, errors = {}, {}, {}, {}, [], []

    def link(a, b, how, why):
        links.append({"from": a, "to": b, "how": how, "why": why})

    for n in pve.get("/cluster/resources?type=node"):
        nodes[n["node"]] = {"id": nid("node", n["node"]), "name": n["node"], "status": n.get("status", "unknown")}
    for d in pve.get("/storage"):
        storages[d["storage"]] = {"id": nid("storage", d["storage"]), "name": d["storage"], "type": d.get("type", ""),
                                  "shared": bool(d.get("shared")), "path": d.get("path", ""), "server": d.get("server", ""),
                                  "pool": d.get("pool", ""),
                                  "nodes": [], "content": d.get("content", "")}
    for s in pve.get("/cluster/resources?type=storage"):
        st = storages.setdefault(s["storage"], {"id": nid("storage", s["storage"]), "name": s["storage"], "type": "",
                                                "shared": False, "path": "", "server": "", "nodes": [], "content": ""})
        st["nodes"].append(s.get("node"))
        st.setdefault("status", {})[s.get("node")] = s.get("status", "unknown")

    for g in pve.get("/cluster/resources?type=vm"):
        if g.get("template"):
            continue
        vmid, node, kind = g["vmid"], g.get("node"), g.get("type")
        gid = nid("guest", vmid)
        guest = {"id": gid, "vmid": vmid, "name": g.get("name", ""), "type": kind, "node": node,
                 "status": g.get("status", "unknown"), "ips": [], "folders": []}
        guests[vmid] = guest
        link(gid, nid("node", node), "discovered", "runs on this node")
        try:
            cfg = pve.get(f"/nodes/{node}/{kind}/{vmid}/config") or {}
        except Exception as e:
            errors.append(scrub(f"config of {vmid}: {e}")[:160])
            cfg = {}
        for key, value in cfg.items():
            value = str(value)
            if DISK_KEY.match(key):
                vol = value.split(",")[0]
                if ":" in vol and not vol.startswith("/"):
                    sname = vol.split(":")[0]
                    if sname in storages:
                        link(gid, storages[sname]["id"], "discovered", f"{key} is on this storage")
                elif vol.startswith("/"):        # bind mount: a host folder passed into the container
                    guest["folders"].append({"key": key, "host": vol})
                    sname = _storage_for_path(vol, storages)
                    if sname:
                        link(gid, storages[sname]["id"], "inferred", f"{key} is a folder inside it ({vol})")
                    else:                         # a mount made on the node itself (fstab, systemd): its own map item
                        root = mount_root(vol)
                        fid = nid("folder", f"{node}:{root}")
                        folders.setdefault(fid, {"id": fid, "node": node, "path": root})
                        link(gid, fid, "discovered", f"{key} is {vol} on the node")
            elif NET_KEY.match(key):
                m = re.search(r"bridge=([\w.-]+)", value)
                if m:
                    link(gid, nid("bridge", f"{node}/{m.group(1)}"), "discovered", f"{key} is plugged into it")
                ip = _ip_of(value)
                if ip:
                    guest["ips"].append(ip)
        if kind == "lxc" and guest["status"] == "running" and not guest["ips"]:
            try:
                for iface in pve.get(f"/nodes/{node}/lxc/{vmid}/interfaces") or []:
                    ip = (iface.get("inet") or "").split("/")[0]
                    if iface.get("name") != "lo" and ip:
                        guest["ips"].append(ip)
            except Exception:
                pass

    for f in folders.values():
        link(f["id"], nid("node", f["node"]), "discovered", "mounted on this node")
    nas = []
    for n in CFG.get("nas", []):
        nas.append({"id": nid("nas", n["name"]), "name": n["name"], "ip": n["ip"]})
        for s in storages.values():
            if s.get("server") and s["server"] == n["ip"]:
                link(s["id"], nid("nas", n["name"]), "inferred", f"its server is {n['ip']}")
    for s in storages.values():
        if not s["shared"]:
            for node in s["nodes"]:
                link(s["id"], nid("node", node), "discovered", "local to this node")

    services = []
    owners = {}
    for g in guests.values():
        for ip in set(g["ips"]):
            owners.setdefault(ip, []).append(g)
    by_ip = {ip: gs[0] for ip, gs in owners.items() if len(gs) == 1}    # an address shared by several guests decides nothing
    for svc in CFG.get("services", []):
        entry = {"id": nid("svc", svc["name"]), "name": svc["name"], "port": svc.get("port")}
        g = None
        if svc.get("ip") and svc["ip"] in by_ip:
            g, why = by_ip[svc["ip"]], f"its address {svc['ip']} belongs to this guest"
        elif svc.get("match"):
            g = next((x for x in guests.values() if svc["match"] in x["name"].lower()), None)
            why = f"guest name contains \"{svc['match']}\""
        if g:
            link(entry["id"], g["id"], "inferred", why)
        services.append(entry)

    bridges = sorted({lk["to"] for lk in links if lk["to"].startswith("bridge:")})
    for b in bridges:
        node = b.split(":", 1)[1].split("/")[0]
        link(b, nid("node", node), "discovered", "a network bridge on this node")
    return {"at": time.time(), "nodes": list(nodes.values()), "guests": list(guests.values()), "services": services,
            "storages": list(storages.values()), "folders": sorted(folders.values(), key=lambda f: f["id"]), "nas": nas,
            "bridges": bridges, "links": links, "errors": errors}


def overrides():
    o = CFG.get("depmap") or {}
    return {"add": [tuple(x) for x in o.get("add", [])], "hide": [tuple(x) for x in o.get("hide", [])]}


def apply_overrides(m):
    """Owner's changes: hidden links go, added links come in as 'configured' (and replace an inferred one)."""
    o = overrides()
    hidden = set(o["hide"])
    known = {x["id"] for k in ("nodes", "guests", "services", "storages", "folders", "nas") for x in m.get(k, [])} \
        | set(m.get("bridges", []))
    out = []
    for lk in m["links"]:
        if (lk["from"], lk["to"]) in hidden:
            continue
        out.append(lk)
    for a, b in o["add"]:
        out = [lk for lk in out if not (lk["from"] == a and lk["to"] == b)]
        if a.startswith("svc:"):        # a service lives in one guest: a configured guest replaces the inferred one
            out = [lk for lk in out if not (lk["from"] == a and lk["to"].startswith("guest:") and b.startswith("guest:"))]
        out.append({"from": a, "to": b, "how": "configured", "why": "set on the Map tab",
                    "missing": a not in known or b not in known})
    m = dict(m, links=out, hidden=[{"from": a, "to": b} for a, b in o["hide"]])
    return m


def refresh(pve):
    try:
        raw = build(pve)
    except Exception as e:
        with MAP_LOCK:
            MAP["errors"] = [scrub(f"map not built: {e}")[:200]]
        return
    with MAP_LOCK:
        RAW.clear()
        RAW.update(raw)
    reapply()


def reapply():
    """After the owner changes the map: apply the changes to the last Proxmox read, no new read needed."""
    with MAP_LOCK:
        if not RAW:
            return
        m = apply_overrides(dict(RAW))
        MAP.clear()
        MAP.update(m)


def current():
    with MAP_LOCK:
        return dict(MAP)


def dependents(start, m=None):
    """Everything that depends, directly or not, on `start` (a node, storage, NAS, guest…)."""
    m = m or current()
    up = {}
    for lk in m.get("links", []):
        up.setdefault(lk["to"], set()).add(lk["from"])
    seen, todo = set(), [start]
    while todo:
        x = todo.pop()
        for y in up.get(x, ()):
            if y not in seen:
                seen.add(y)
                todo.append(y)
    return seen


def names_for(ids, m=None):
    """Words that findings use for these map items: guest IDs and names, service names, storage names."""
    m = m or current()
    words = set()
    for g in m.get("guests", []):
        if g["id"] in ids:
            words.add(str(g["vmid"]))
            if g["name"]:
                words.add(g["name"].lower())
    for s in m.get("services", []):
        if s["id"] in ids:
            words.add(s["name"].lower())
    for s in m.get("storages", []):
        if s["id"] in ids:
            words.add(s["name"].lower())
    return words


ID_RE = re.compile(r"^(node|guest|svc|storage|nas|bridge|folder):[\w .:/@()+&,'-]{1,200}$")


def clean_overrides(value):
    """Validate the owner's map changes before saving them."""
    if not isinstance(value, dict):
        raise ValueError("Map changes: wrong format")
    out = {}
    for k in ("add", "hide"):
        items = value.get(k, [])
        if not isinstance(items, list) or len(items) > 200:
            raise ValueError("Map changes: at most 200 added and 200 hidden links")
        seen = []
        for pair in items:
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and all(isinstance(p, str) and ID_RE.match(p) for p in pair)):
                raise ValueError("Map changes: each link needs two valid map items")
            if pair[0] == pair[1]:
                raise ValueError("Map changes: an item can't depend on itself")
            if list(pair) not in seen:
                seen.append(list(pair))
        out[k] = seen
    return out
