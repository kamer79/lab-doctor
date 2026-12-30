"""1.6.0: disk health from Proxmox, read-only: SMART status, SSD wear, warning counters and ZFS pools.

Everything comes from Proxmox's API with the read-only token (PVEAuditor): /nodes/{node}/disks/list,
/disks/smart and /disks/zfs. Nothing runs on the nodes and nothing is changed. Counters that only matter
when they grow (bad sectors, cable errors) are remembered in disk_state.json, keyed by the disk's
serial number, which never leaves this machine.
"""
import datetime
import hashlib
import json
import os
import re
import threading
import time

from .core import CFG, finding, scrub, DATA_DIR

STATE_FILE = os.path.join(DATA_DIR, "disk_state.json")
STATE_LOCK = threading.Lock()
CACHE = {"at": 0, "findings": [], "view": {}}

# 1.8.0: disks whose health can't be read but that you keep on purpose ("I know, it's needed"), in CFG["known_disks"]
# by a scrambled key made from the node and the disk's serial number. The serial itself is never saved or shown.
ACCEPTABLE = {}        # key -> {"node", "dev", "model"} of the cards that can be accepted right now


def disk_key(node, d):
    """Same disk, same key, whatever its sdX name today. Without a serial number, the device name has to do."""
    serial = str(d.get("serial") or "").strip()
    basis = f"{node}|{serial}" if serial else f"{node}|dev:{os.path.basename(str(d.get('devpath') or ''))}"
    return hashlib.sha256(basis.encode()).hexdigest()[:16]

WEAR_WARN, WEAR_CRIT = 20, 10        # % of life left (Proxmox's "wearout")
TEMP_WARN = {"hdd": 55, "ssd": 70, "nvme": 70}
SCRUB_MAX_DAYS = 40
POOL_FULL_PCT = 80
GREW_DAYS = 7                        # a counter that grew stays on the page this long
HEALTHY = ("PASSED", "OK")


def _int(v):
    """Leading whole number of a SMART raw value ("29 (Min/Max -2/41)" → 29, "1,234" → 1234)."""
    m = re.match(r"\s*(-?[\d,]+)", str(v if v is not None else ""))
    return int(m.group(1).replace(",", "")) if m else None


def parse_ata(attributes):
    """The counters that matter from an ATA (SATA HDD or SSD) SMART table."""
    by_id = {}
    for a in attributes or []:
        try:
            by_id[int(str(a.get("id", "")).strip())] = a
        except ValueError:
            continue
    get = lambda i: _int(by_id[i].get("raw")) if i in by_id else None   # noqa: E731
    temp = get(194) if 194 in by_id else get(190)
    return {"realloc": get(5), "pending": get(197), "uncorrectable": get(198), "crc": get(199),
            "temp": temp, "hours": get(9)}


def parse_nvme(text):
    """The lines that matter from an NVMe SMART report (Proxmox gives it as text)."""
    out = {}
    for line in (text or "").splitlines():
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        if k == "Critical Warning":
            try:
                out["critical"] = int(v, 16)
            except ValueError:
                pass
        elif k == "Available Spare":
            out["spare"] = _int(v)
        elif k == "Available Spare Threshold":
            out["spare_min"] = _int(v)
        elif k == "Percentage Used":
            out["used_pct"] = _int(v)
        elif k == "Media and Data Integrity Errors":
            out["media_errors"] = _int(v)
        elif k == "Temperature":
            out["temp"] = _int(v)
        elif k == "Power On Hours":
            out["hours"] = _int(v)
    return out


def scrub_age_days(scan, now=None):
    """Days since the last finished ZFS scrub, from zpool's "scan" line; None if never or unreadable."""
    m = re.search(r"on (\w{3} \w{3} +\d+ \d\d:\d\d:\d\d \d{4})", scan or "")
    if not m or "in progress" in (scan or ""):
        return None
    try:
        when = datetime.datetime.strptime(re.sub(r" +", " ", m.group(1)), "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return None
    return ((now or datetime.datetime.now()) - when).total_seconds() / 86400


def _load_state():
    try:
        with open(STATE_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state):
    tmp = STATE_FILE + ".new"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)


def _grew(mem, key, value, now):
    """Remember a counter; True while it has grown in the last GREW_DAYS days."""
    if value is None:
        return False
    old = mem.get(key)
    if old is not None and value > old:
        mem[key + "_grew"] = now
    mem[key] = value
    return now - mem.get(key + "_grew", 0) < GREW_DAYS * 86400


def _gb(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return ""
    return f"{n / 1e12:.1f} TB" if n >= 1e12 else f"{n / 1e9:.0f} GB"


def check_node_disks(pve, node, state, now):
    """Findings and a short view for one online node."""
    out, view = [], []
    for d in pve.get(f"/nodes/{node}/disks/list") or []:
        dev = os.path.basename(str(d.get("devpath") or ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]+", dev):
            continue
        kind = str(d.get("type") or "").lower()
        health = str(d.get("health") or "UNKNOWN").upper()
        model = str(d.get("model") or "disk").replace("_", " ")
        name = f"{dev} ({model}, {kind.upper() or 'disk'} {_gb(d.get('size'))})"
        fid = f"drive.{node}.{dev}"
        item = {"dev": dev, "model": model, "type": kind, "size": _gb(d.get("size")), "health": health,
                "used": d.get("used") or "", "key": disk_key(node, d)}
        known = (CFG.get("known_disks") or {}).get(item["key"])
        if known:
            item["known"] = known.get("reason", "")
        wear = d.get("wearout")
        if isinstance(wear, (int, float)) or str(wear).isdigit():
            item["life_left"] = int(wear)
        smart = {}
        if kind in ("hdd", "ssd", "nvme") and health != "UNKNOWN":
            try:
                s = pve.get(f"/nodes/{node}/disks/smart?disk=/dev/{dev}") or {}
                smart = parse_nvme(s.get("text")) if s.get("type") == "text" else parse_ata(s.get("attributes"))
            except Exception as e:
                item["smart_error"] = scrub(e)
        if smart.get("temp") is not None:
            item["temp"] = smart["temp"]
        if smart.get("hours") is not None:
            item["hours"] = smart["hours"]
        view.append(item)

        if health == "UNKNOWN":
            if kind == "usb" and not known:
                f = finding(f"{fid}.unknown", "info", f"{node}: the health of {name} can't be read",
                            "USB sticks and most USB disks don't report SMART health to Proxmox, so Lab Doctor can't warn before it wears out.",
                            "Cheap USB sticks wear out without warning.",
                            "If the node needs this stick to start (its boot files, for example), keep a copy of what is on it. "
                            "If you keep it on purpose, press \"I know, it's needed\" and say why: Lab Doctor then warns you if it ever goes missing.")
                f["accept"] = item["key"]
                ACCEPTABLE[item["key"]] = {"node": node, "dev": dev, "model": model}
                out.append(f)
            continue
        if health not in HEALTHY:
            out.append(finding(f"{fid}.smart", "crit", f"{node}: disk {dev} reports a failing health check",
                               f"{name}: SMART health is {health}.",
                               "The disk itself reports that it is failing or about to fail.",
                               "Copy important data off it now, check your backups, and replace the disk."))
        life = item.get("life_left")
        if life is not None and life < WEAR_WARN:
            out.append(finding(f"{fid}.wear", "crit" if life < WEAR_CRIT else "warn",
                               f"{node}: SSD {dev} has {life}% of its life left",
                               f"{name}: SSDs wear out with every write.",
                               "The disk has used most of the writes it is made for.",
                               "Plan a replacement soon and make sure its data is in your backups."))
        if kind == "nvme":
            bad = []
            if smart.get("critical"):
                bad.append("the disk raised a critical warning")
            if smart.get("spare") is not None and smart.get("spare_min") is not None and smart["spare"] < smart["spare_min"]:
                bad.append(f"its spare blocks are down to {smart['spare']}%")
            if smart.get("media_errors"):
                bad.append(f"{smart['media_errors']} data integrity errors")
            if bad:
                out.append(finding(f"{fid}.nvme", "warn", f"{node}: NVMe disk {dev} reports a problem",
                                   f"{name}: " + "; ".join(bad) + ".",
                                   "The disk's own checks found trouble.",
                                   "Check your backups of what is on it and plan a replacement."))
        serial = str(d.get("serial") or d.get("wwn") or dev)
        mem = state.setdefault(f"{node}|{serial}", {})
        if kind in ("hdd", "ssd"):
            sectors = {k: smart.get(k) for k in ("realloc", "pending", "uncorrectable")}
            grew = _grew(mem, "realloc", sectors["realloc"], now)
            for k in ("pending", "uncorrectable"):
                grew = _grew(mem, k, sectors[k], now) or grew
            count = sum(v for v in sectors.values() if v)
            if count:
                parts = [f"{v} {label}" for v, label in ((sectors["realloc"], "moved (reallocated)"),
                                                          (sectors["pending"], "waiting to be moved (pending)"),
                                                          (sectors["uncorrectable"], "unreadable (uncorrectable)")) if v]
                out.append(finding(f"{fid}.sectors", "crit" if grew else "warn",
                                   f"{node}: disk {dev} has bad sectors" + (" and the count is growing" if grew else ""),
                                   f"{name}: " + ", ".join(parts) + " sectors.",
                                   "Parts of the disk's surface can no longer hold data reliably.",
                                   "This disk is starting to fail: copy important data off it and plan a replacement."
                                   + (" The number is still growing, so do it soon." if grew else "")))
            if _grew(mem, "crc", smart.get("crc"), now):
                out.append(finding(f"{fid}.cable", "warn", f"{node}: new cable errors on disk {dev}",
                                   f"{name}: the count of data transfer errors (UDMA CRC) went up to {smart['crc']}.",
                                   "Usually a loose or worn SATA cable, not the disk itself.",
                                   "Reseat or replace the disk's SATA cable at the next shutdown. Old errors never go away; only new ones matter."))
        limit = TEMP_WARN.get(kind)
        if limit and smart.get("temp") is not None and smart["temp"] > limit:
            out.append(finding(f"{fid}.temp", "warn", f"{node}: disk {dev} is hot ({smart['temp']} °C)",
                               f"{name}: above {limit} °C.",
                               "Poor airflow, a stopped fan or a dusty case.",
                               "Check the node's fans and airflow; heat shortens a disk's life."))

    for z in pve.get(f"/nodes/{node}/disks/zfs") or []:
        pool = str(z.get("name") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.:-]+", pool):
            continue
        fid = f"zfs.{node}.{pool}"
        state_word = str(z.get("health") or "").upper()
        item = {"pool": pool, "health": state_word, "size": _gb(z.get("size"))}
        try:
            pct = 100 * float(z.get("alloc")) / float(z.get("size"))
            item["used_pct"] = round(pct)
        except (TypeError, ValueError, ZeroDivisionError):
            pct = None
        detail = {}
        try:
            detail = pve.get(f"/nodes/{node}/disks/zfs/{pool}") or {}
        except Exception as e:
            item["detail_error"] = scrub(e)
        errors = str(detail.get("errors") or "")
        scan = str(detail.get("scan") or "")
        age = scrub_age_days(scan)
        item.update(errors=errors, scan=scan)
        view.append(dict(item, type="zfs"))
        if state_word and state_word != "ONLINE":
            out.append(finding(f"{fid}.state", "crit", f"{node}: ZFS pool {pool} is {state_word}",
                               f"zpool reports {state_word} for {pool}.",
                               "A disk in the pool failed or went missing (DEGRADED), or the pool can't be used (FAULTED / UNAVAILABLE).",
                               "Don't write to it more than needed. Check which disk is affected (node shell: zpool status), check your backups, then replace the disk."))
        if errors and not errors.lower().startswith("no known data errors"):
            out.append(finding(f"{fid}.errors", "warn", f"{node}: ZFS pool {pool} found data errors",
                               errors[:200], "ZFS found data it could not read correctly.",
                               "See which files are affected (node shell: zpool status -v) and restore them from a backup."))
        m = re.search(r"with (\d+) errors", scan)
        if m and int(m.group(1)) > 0 and not (errors and not errors.lower().startswith("no known data errors")):
            out.append(finding(f"{fid}.errors", "warn", f"{node}: the last check of ZFS pool {pool} found {m.group(1)} errors",
                               scan[:200], "ZFS found data it could not read correctly during its last check (scrub).",
                               "See which files are affected (node shell: zpool status -v) and restore them from a backup."))
        if detail and "in progress" not in scan and (age is None or age > SCRUB_MAX_DAYS):
            out.append(finding(f"{fid}.scrub", "warn",
                               f"{node}: ZFS pool {pool} has " + ("never been checked" if age is None else f"not been checked for {age:.0f} days"),
                               "A scrub reads all the data in the pool and repairs what it can; Proxmox normally runs one every month.",
                               "The monthly scrub didn't run.",
                               f"Run one from the node's shell: zpool scrub {pool}. It runs in the background; the pool stays usable."))
        if pct is not None and pct > POOL_FULL_PCT:
            out.append(finding(f"{fid}.full", "warn", f"{node}: ZFS pool {pool} is {pct:.0f}% full",
                               f"ZFS slows down as it fills up; above {POOL_FULL_PCT}% it is worth acting.",
                               "Data, snapshots or backups growing on the pool.",
                               "Remove old snapshots or data you don't need, or add space. Nothing is deleted automatically."))
    return out, view


def check_disks(pve):
    now = time.time()
    out, view = [], {}
    ACCEPTABLE.clear()
    with STATE_LOCK:
        state = _load_state()
        checked = 0
        for n in pve.get("/cluster/resources?type=node") or []:
            node = n.get("node")
            if n.get("status") != "online" or not re.fullmatch(r"[A-Za-z0-9_-]+", str(node or "")):
                continue
            try:
                f, v = check_node_disks(pve, node, state, now)
            except Exception as e:
                out.append(finding(f"drive.{node}.read", "info", f"{node}: disk health not read", scrub(e)))
                continue
            out += f
            view[node] = v
            seen = {x.get("key") for x in v}
            for key, k in (CFG.get("known_disks") or {}).items():
                if k.get("node") == node and key not in seen:
                    out.append(finding(f"drive.{node}.missing.{key[:8]}", "warn", f"{node}: the {k.get('model', 'disk')} you marked as needed is missing",
                                       f"You noted: {k.get('reason', '')}",
                                       "It was unplugged, came loose or stopped working.",
                                       "Plug it back in, or check it in another computer. If you removed it on purpose, "
                                       "forget it under Settings → Checks → Disks you keep on purpose."))
            checked += sum(1 for x in v if x.get("type") != "zfs")
        try:
            _save_state(state)
        except OSError:
            pass
    if checked and not [f for f in out if f["level"] in ("warn", "crit")]:
        out.append(finding("drive.ok", "ok", f"Disk health: {checked} disk{'s' if checked != 1 else ''} checked, none failing"))
    return out, view


def cached_disks(pve, force=False):
    """Disks are read once per disk_interval_hours (SMART asks each disk), unless forced."""
    hours = CFG.get("disk_interval_hours", 1)
    if pve is not None and (force or time.time() - CACHE["at"] > hours * 3600 or not CACHE["at"]):
        CACHE["findings"], CACHE["view"] = check_disks(pve)
        CACHE["at"] = time.time()
    return [dict(f) for f in CACHE["findings"]]


def disk_view():
    return {"at": CACHE["at"], "nodes": CACHE["view"]}
