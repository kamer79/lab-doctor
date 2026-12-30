"""Backup results per guest, read from Proxmox's backup task logs (0.9.18).

Listing backup files needs rights that also allow restoring them over a guest, so Lab Doctor doesn't ask for
them. The task log of every backup run is readable with the read-only token and says, per guest, whether the
backup worked, how big the archive is and how long it took. A finished task's log never changes, so each log is
read once and kept as a short summary in backup_logs.json (no file names, no paths).
"""
import json
import os
import re
import threading
import time
import urllib.parse

from .core import scrub, DATA_DIR

CACHE_FILE = os.path.join(DATA_DIR, "backup_logs.json")
CACHE_LOCK = threading.Lock()
KEEP_DAYS = 120
NEW_LOGS_PER_RUN = 25          # the first runs read the history a bit at a time, not all at once

START = re.compile(r"Starting Backup of VM (\d+)")
FINISHED = re.compile(r"Finished Backup of VM (\d+) \((\d+):(\d+):(\d+)\)")
FAILED = re.compile(r"ERROR: Backup of VM (\d+) failed - (.*)")
SIZE = re.compile(r"archive file size: ([\d.]+)\s*([KMGT]?)i?B", re.I)
STORAGE = re.compile(r"--storage[ =]'?([\w.-]+)")
UNIT = {"": 1, "K": 2**10, "M": 2**20, "G": 2**30, "T": 2**40}


def parse_log(lines):
    """[{vmid, ok, size, secs, error}] from the lines of one backup task, plus the target storage."""
    guests, cur, storage = [], None, None
    for line in lines:
        m = STORAGE.search(line) if storage is None and "starting new backup job" in line else None
        if m:
            storage = m.group(1)
        m = START.search(line)
        if m:
            cur = {"vmid": int(m.group(1)), "ok": None, "size": 0, "secs": 0, "error": ""}
            guests.append(cur)
            continue
        if cur is None:
            continue
        m = SIZE.search(line)
        if m:
            cur["size"] = int(float(m.group(1)) * UNIT[m.group(2).upper()])
            continue
        m = FAILED.search(line)
        if m and int(m.group(1)) == cur["vmid"]:
            cur.update(ok=False, error=scrub(m.group(2))[:160])
            continue
        m = FINISHED.search(line)
        if m and int(m.group(1)) == cur["vmid"]:
            h, mi, s = (int(x) for x in m.group(2, 3, 4))
            cur.update(ok=cur["ok"] is not False, secs=h * 3600 + mi * 60 + s)
    for g in guests:
        if g["ok"] is None:          # started but never finished nor failed: the run was cut off
            g.update(ok=False, error=g["error"] or "the backup did not finish (run interrupted)")
    return guests, storage


def load_cache():
    try:
        with open(CACHE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cache(c):
    tmp = CACHE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f)
    os.replace(tmp, CACHE_FILE)


def guest_history(pve, nodes, now=None):
    """{vmid: [ {time, ok, size, secs, error, node, storage}, ... oldest first ]} from the backup task logs.
    Returns (history, logs_read_ok). Never raises."""
    now = now or time.time()
    with CACHE_LOCK:
        cache = load_cache()
        fetched, ok_any = 0, False
        for node in nodes:
            try:
                tasks = pve.get(f"/nodes/{node}/tasks?typefilter=vzdump&limit=100") or []
            except Exception:
                continue
            for t in sorted(tasks, key=lambda t: t.get("starttime", 0), reverse=True):
                upid = t.get("upid")
                if not upid or not t.get("endtime") or now - t.get("starttime", 0) > KEEP_DAYS * 86400:
                    continue
                if upid in cache:
                    ok_any = True
                    continue
                if fetched >= NEW_LOGS_PER_RUN:
                    continue
                try:
                    log = pve.get(f"/nodes/{node}/tasks/{urllib.parse.quote(upid, safe='')}/log?limit=10000") or []
                except Exception:
                    continue
                fetched += 1
                guests, storage = parse_log([str(x.get("t", "")) for x in log])
                cache[upid] = {"node": node, "start": t.get("starttime", 0), "end": t["endtime"],
                               "status": scrub(t.get("status", ""))[:60], "storage": storage, "guests": guests}
                ok_any = True
        for upid in [u for u, v in cache.items() if now - v.get("start", 0) > KEEP_DAYS * 86400]:
            del cache[upid]
        if fetched:
            try:
                save_cache(cache)
            except OSError:
                pass
    hist = {}
    for v in cache.values():
        for g in v["guests"]:
            hist.setdefault(g["vmid"], []).append(dict(g, time=v["end"], node=v["node"], storage=v.get("storage")))
    for lst in hist.values():
        lst.sort(key=lambda r: r["time"])
    return hist, ok_any
