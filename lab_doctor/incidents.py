"""What to alert about: dismissed problems and maintenance windows."""
import datetime
import json
import os
import re
import threading
import time

from .core import LOCK, STATE, audit, category, load_alert_state, log_event, save_alert_state, DATA_DIR
from .depmap import current as map_current, dependents, names_for
from .remediation import revoke_approvals


# Dismissing hides a problem from the page and from alerts. It comes back by itself when it clears
# and later appears again, or straight away if it becomes critical while dismissed.
DISMISS_FILE = os.path.join(DATA_DIR, "dismissed.json")


DISMISS_LOCK = threading.Lock()


def load_dismissed():
    try:
        with open(DISMISS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_dismissed(d):
    with open(DISMISS_FILE + ".new", "w") as f:
        json.dump(d, f, indent=1)
    os.replace(DISMISS_FILE + ".new", DISMISS_FILE)


def apply_dismissals(results):
    """Mark dismissed findings; end dismissals that cleared (2 runs absent) or became critical."""
    with DISMISS_LOCK:
        d = load_dismissed()
        if not d:
            return
        present = {f["id"]: f for f in results if f["level"] in ("warn", "crit", "update")}
        changed = False
        for fid, info in list(d.items()):
            f = present.get(fid)
            if f is None:
                info["gone"] = info.get("gone", 0) + 1
                changed = True
                if info["gone"] >= 2:
                    del d[fid]
                    audit("dismiss.ended", title=f"Dismissed problem cleared: {info.get('title', fid)}",
                          finding=fid, reason="cleared - it will show again if it comes back")
                continue
            if info.get("gone"):
                info["gone"] = 0
                changed = True
            if f["level"] == "crit" and info.get("level") != "crit":
                del d[fid]
                changed = True
                audit("dismiss.ended", title=f"Dismissed problem became critical: {f['title']}", finding=fid,
                      reason="became critical")
                continue
            f["dismissed"] = {"at": info.get("at"), "by": info.get("by")}
        if changed:
            save_dismissed(d)


def dismiss(fid, who):
    with LOCK:
        f = next((x for x in STATE["findings"] if x["id"] == fid and x["level"] in ("warn", "crit", "update")), None)
    if not f:
        raise ValueError("This problem is not in the latest check")
    with DISMISS_LOCK:
        d = load_dismissed()
        d[fid] = {"title": f["title"], "level": f["level"], "at": time.time(), "by": who, "gone": 0}
        save_dismissed(d)
        f["dismissed"] = {"at": time.time(), "by": who}
    st = load_alert_state()          # forget its alert state, so no "Cleared" message is sent for it
    if st.pop(fid, None) is not None:
        save_alert_state(st)
    audit("dismiss", title=f"Dismissed: {f['title']}", finding=fid, level=f["level"], by=who)
    revoke_approvals(fid, who, reason="the problem was dismissed")


def undismiss(fid, who):
    with DISMISS_LOCK:
        d = load_dismissed()
        info = d.pop(fid, None)
        save_dismissed(d)
    with LOCK:
        for x in STATE["findings"]:
            if x["id"] == fid:
                x.pop("dismissed", None)
    if info:
        audit("dismiss.ended", title=f"Restored: {info.get('title', fid)}", finding=fid, reason="restored by hand", by=who)


# Silences a node, a check group or the whole lab for a set time while you work on it.
# Problems it covers send no alerts and wait in their own list; monitoring resumes by itself.
MAINT_FILE = os.path.join(DATA_DIR, "maintenance.json")


MAINT_LOCK = threading.Lock()


MAINT_GROUPS = {"cluster": "Cluster & nodes", "storage": "Storage & backups", "network": "Network",
                "services": "Services", "updates": "Updates"}


def load_maint():
    try:
        with open(MAINT_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_maint(items):
    with open(MAINT_FILE + ".new", "w") as f:
        json.dump(items, f, indent=1)
    os.replace(MAINT_FILE + ".new", MAINT_FILE)


def maint_label(m):
    if m["kind"] == "all":
        return "the whole lab"
    if m["kind"] == "node":
        return f"node {m['target']}"
    return f"{MAINT_GROUPS.get(m['target'], m['target'])} checks"


def active_maint():
    """Current windows; ends the expired ones (recorded in the audit log)."""
    with MAINT_LOCK:
        items, now = load_maint(), time.time()
        live = [m for m in items if m["until"] > now]
        for m in items:
            if m["until"] <= now:
                audit("maintenance.ended", title=f"Maintenance on {maint_label(m)} ended (time up)", window=m["id"],
                      reason="time up")
                log_event("MAINT", {"level": "info", "title": f"Maintenance on {maint_label(m)} ended"})
        if len(live) != len(items):
            save_maint(live)
        return live


def maint_covers(m, f):
    if f["id"].startswith("cluster.cert."):
        return False                     # a changed certificate is never "expected", whatever is under maintenance
    if m["kind"] == "all":
        return True
    if m["kind"] == "group":
        return category(f["id"]) == m["target"]
    node = m["target"]
    if f["id"].startswith("cluster."):   # quorum and nodes-offline messages are expected while a node is worked on
        return True
    parts = f["id"].split(".")
    if node in parts or re.search(rf"\b{re.escape(node)}\b", f.get("title", ""), re.I):
        return True
    # From the dependency map: guests on this node, the services in them, storages only this node has.
    words = map_words(node)
    if not words:
        return False
    if any(p.lower() in words for p in parts[1:]):
        return True
    title = f.get("title", "").lower()
    return any(len(w) >= 3 and not w.isdigit() and re.search(rf"\b{re.escape(w)}\b", title) for w in words)


def map_words(node):
    m = map_current()
    return names_for(dependents(f"node:{node}", m), m)


def apply_maintenance(results):
    live = active_maint()
    if not live:
        return
    for f in results:
        if f["level"] in ("warn", "crit", "update") and not f.get("dismissed"):
            m = next((m for m in live if maint_covers(m, f)), None)
            if m:
                f["maint"] = {"id": m["id"], "label": maint_label(m), "until": m["until"]}


def start_maint(kind, target, minutes, note, who):
    if kind not in ("all", "node", "group"):
        raise ValueError("Choose the whole lab, a node or a check group")
    if kind == "group" and target not in MAINT_GROUPS:
        raise ValueError("Unknown check group")
    if kind == "node" and not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", str(target)):
        raise ValueError("Unknown node")
    minutes = int(minutes)
    if not 5 <= minutes <= 24 * 60:
        raise ValueError("Maintenance can last 5 minutes to 24 hours")
    import secrets as _s
    m = {"id": _s.token_hex(4), "kind": kind, "target": target if kind != "all" else "", "until": time.time() + minutes * 60,
         "started": time.time(), "by": who, "note": str(note or "")[:120]}
    with MAINT_LOCK:
        items = load_maint()
        items.append(m)
        save_maint(items)
    audit("maintenance.started", title=f"Maintenance on {maint_label(m)} for {minutes} min", window=m["id"], by=who,
          note=m["note"], until=datetime.datetime.fromtimestamp(m["until"]).strftime("%Y-%m-%d %H:%M"))
    log_event("MAINT", {"level": "info", "title": f"Maintenance on {maint_label(m)} started for {minutes} min"})
    return m


def end_maint(mid, who):
    with MAINT_LOCK:
        items = load_maint()
        m = next((x for x in items if x["id"] == mid), None)
        if not m:
            raise ValueError("That maintenance window has already ended")
        save_maint([x for x in items if x["id"] != mid])
    audit("maintenance.ended", title=f"Maintenance on {maint_label(m)} ended by hand", window=mid, by=who, reason="ended by hand")
    log_event("MAINT", {"level": "info", "title": f"Maintenance on {maint_label(m)} ended"})
