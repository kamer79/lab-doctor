"""Root-cause correlation and incidents (0.9.16).

Correlation: when a node, a NAS, a storage, a node mount or a container is down, the problems that depend on it
(found through the dependency map) are tied to it: one card and one alert ("MyNAS is not answering;
5 affected") instead of many. A problem that was caused by something else carries `root` (the id of the problem
that caused it); the root carries `affects` (what it causes).

Incidents: every top-level problem opens an incident that is tracked until it is resolved, with a timeline
(detected, more affected, fix started, fix verified, resolved). Kept in incidents.json, newest first.
"""
import json
import os
import re
import threading
import time

from .core import CFG, audit, DATA_DIR
from .depmap import current as map_current, dependents, mount_root

INC_FILE = os.path.join(DATA_DIR, "incidents.json")
INC_LOCK = threading.Lock()
KEEP = 200
PROBLEM = ("warn", "crit")


def subject(f):
    """The map item a finding is about, or None. Root kinds: node, nas, storage (not available), mount, guest."""
    fid = f["id"]
    p = fid.split(".")
    if fid.startswith("node.offline."):
        return "node:" + fid[len("node.offline."):], True
    if p[0] == "nas" and len(p) >= 2:
        return "nas:" + fid[len("nas."):], True
    if p[0] == "storage" and len(p) == 2:
        return "storage:" + p[1], True
    if fid.startswith("guest.stopped.") and p[-1].isdigit():
        return "guest:" + p[-1], True
    if p[0] == "mount" and len(p) >= 3 and p[-1] != "ok":
        node = p[1]
        target = fid[len(f"mount.{node}."):]
        return f"folder:{node}:{mount_root(target)}", True
    if fid.startswith("backup.guests.failed.") and len(p) >= 4:   # backups that failed on one storage: its storage or NAS down explains them
        return "storage:" + fid[len("backup.guests.failed."):], False
    if fid.startswith("backup.storage.") and len(p) >= 3:   # a backup folder that can't be listed: its storage down explains it
        return "storage:" + fid[len("backup.storage."):], False
    if p[0] == "svc" and len(p) >= 2:
        return "svc:" + fid[len("svc."):], False
    if p[0] == "arr" and len(p) >= 3:
        return "svc:" + p[1], False
    if p[0] in ("drive", "zfs") and len(p) >= 3:   # 1.6.0 disk health: shown on its node
        return "node:" + p[1], False
    if fid.startswith("guest.disk.") and p[-1].isdigit():   # 1.8.0: a container's own disk nearly full
        return "guest:" + p[-1], False
    if p[0] == "node" and len(p) >= 3:            # node pressure: RAM, load, swap, IO wait
        return "node:" + p[1], False
    return None, False


def map_health(results):
    """1.4.0: the worst open problem for each map item, for the drawing on the Map tab.
    {item id: {"level": crit|warn|maint, "problems": [titles]}}. Dismissed problems are left out; a problem
    under maintenance shows as "maint" unless something there is also a real problem."""
    rank = {"crit": 3, "warn": 2, "maint": 1}
    out = {}
    for f in results:
        if f.get("level") not in PROBLEM or f.get("dismissed"):
            continue
        s, _ = subject(f)
        if not s:
            continue
        level = "maint" if f.get("maint") else f["level"]
        h = out.setdefault(s, {"level": level, "problems": []})
        if rank[level] > rank[h["level"]]:
            h["level"] = level
        if len(h["problems"]) < 5:
            h["problems"].append(f.get("title", ""))
    return out


def correlate(results, m=None):
    """Mark each problem caused by another one. Changes `results` in place; returns the top-level problems."""
    m = m or map_current()
    for f in results:
        f.pop("root", None)
        f.pop("root_title", None)
        f.pop("affects", None)
    probs = [f for f in results if f["level"] in PROBLEM and not f.get("dismissed") and not f.get("maint")]
    roots = []
    for f in probs:
        s, is_root = subject(f)
        if s and is_root:
            roots.append((f, s, dependents(s, m)))
    # a root that itself depends on another root (a storage on a NAS that is down) is caused by it
    parent = {}
    for f, s, deps in roots:
        above = [(g, d) for g, t, d in roots if g is not f and s in d and not (t in deps and len(d) <= len(deps))
                 and (not s.startswith("guest:") or t.startswith("node:"))]   # only a node going down explains a stopped guest
        if above:
            parent[f["id"]] = max(above, key=lambda x: len(x[1]))[0]

    def top_of(f):
        seen = set()
        while f["id"] in parent and f["id"] not in seen:
            seen.add(f["id"])
            f = parent[f["id"]]
        return f

    tops = [(f, s, deps) for f, s, deps in roots if f["id"] not in parent]
    for f in probs:
        if f["id"] in parent:
            cause = top_of(f)
        else:
            s, _ = subject(f)
            cands = [(g, d) for g, t, d in tops if g is not f and s and s in d
                     and (not s.startswith("guest:") or t.startswith("node:"))]
            if not cands:
                continue
            cause = max(cands, key=lambda x: len(x[1]))[0]
        f["root"], f["root_title"] = cause["id"], cause["title"]
        cause.setdefault("affects", []).append({"id": f["id"], "title": f["title"], "level": f["level"]})
    return [f for f in probs if "root" not in f]


# ---- incidents ----

def load_incidents():
    try:
        with open(INC_FILE) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return []


def save_incidents(items):
    tmp = INC_FILE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(items[:KEEP], fh)
    os.replace(tmp, INC_FILE)


def _event(inc, text, now=None):
    inc["timeline"].append({"at": now or time.time(), "text": text})
    inc["updated"] = now or time.time()


def update_incidents(results, now=None):
    """Open, grow and resolve incidents from this run's top-level problems."""
    now = now or time.time()
    need = max(1, CFG.get("alert_after_runs", 2))
    tops = {f["id"]: f for f in results if f["level"] in PROBLEM and "root" not in f
            and not f.get("dismissed") and not f.get("maint")}
    paused = {f["id"] for f in results if f.get("maint") or f.get("dismissed")}
    with INC_LOCK:
        items = load_incidents()
        open_by = {i["finding"]: i for i in items if not i.get("resolved")}
        for fid, f in tops.items():
            inc = open_by.get(fid)
            affected = sorted(a["title"] for a in f.get("affects", []))
            ids = sorted(a["id"] for a in f.get("affects", []))
            if not inc:
                inc = {"id": f"inc-{int(now)}-{len(items)}", "finding": fid, "title": f["title"], "level": f["level"],
                       "opened": now, "updated": now, "resolved": None, "gone": 0, "affected": affected,
                       "max_affected": len(affected), "affected_ids": ids, "timeline": []}
                _event(inc, "Detected" + (f", affecting {len(affected)}: " + ", ".join(affected[:8]) if affected else ""), now)
                items.insert(0, inc)
                open_by[fid] = inc
                continue
            inc["gone"] = 0
            if f["level"] == "crit" and inc["level"] != "crit":
                inc["level"] = "crit"
                _event(inc, "Became critical", now)
            new = sorted(set(affected) - set(inc["affected"]))
            if new:
                _event(inc, f"Now also affects: {', '.join(new[:8])}", now)
            inc["affected"] = affected
            inc["affected_ids"] = sorted(set(inc.get("affected_ids", [])) | set(ids))
            inc["max_affected"] = max(inc.get("max_affected", 0), len(affected))
        for fid, inc in open_by.items():
            if fid in tops:
                continue
            if fid in paused:
                continue                  # under maintenance or dismissed: neither resolved nor counted
            inc["gone"] = inc.get("gone", 0) + 1
            if inc["gone"] >= need:
                inc["resolved"] = now
                mins = max(1, int((now - inc["opened"]) // 60))
                _event(inc, f"Resolved after {mins} min" if mins < 120 else f"Resolved after {mins // 60} h {mins % 60} min", now)
        save_incidents(items)


def note_fix(fid, text, now=None):
    """Add a fix step to the open incident this problem belongs to (as the problem itself or as one affected)."""
    with INC_LOCK:
        items = load_incidents()
        for inc in items:
            if inc.get("resolved"):
                continue
            if inc["finding"] == fid or fid in inc.get("affected_ids", []):
                _event(inc, text, now)
                save_incidents(items)
                return inc["id"]
    return None


def recent_incidents(n=30):
    items = load_incidents()
    return [i for i in items if not i.get("resolved")] + [i for i in items if i.get("resolved")][:n]


# ---- a fix counts as done only when the service answers again ----

def services_of(fid, m=None):
    """Service problem ids that depend on what this fix acts on (a started container's services)."""
    m = m or map_current()
    p = fid.split(".")
    if fid.startswith("guest.stopped.") and p[-1].isdigit():
        return sorted("svc." + x[4:] for x in dependents("guest:" + p[-1], m) if x.startswith("svc:"))
    return []


def verify_fix(fid, findings):
    """(done, text) after a fix: the problem is gone and every service that depends on it answers."""
    by = {f["id"]: f for f in findings}
    if fid in by and by[fid]["level"] in PROBLEM:
        return False, "the problem is still there"
    waiting = [s for s in services_of(fid) if s in by and by[s]["level"] in PROBLEM]
    if waiting:
        return False, "not answering yet: " + ", ".join(by[s]["title"].split(" not answering")[0] for s in waiting)
    names = [re.sub(r"^svc\.", "", s) for s in services_of(fid) if s in by]
    return True, ("answering again: " + ", ".join(names)) if names else "the problem is gone"


def record_verification(fid, label, ok, text, who):
    audit("fix.verified" if ok else "fix.unverified",
          title=(f"Fix verified: {label} — {text}" if ok else f"Fix not confirmed: {label} — {text}"), finding=fid, by=who)
    note_fix(fid, ("✓ Fix verified: " if ok else "✗ Fix not confirmed: ") + text)
