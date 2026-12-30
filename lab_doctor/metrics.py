"""Numbers kept over time for the Overview dashboard (1.2.0).

One small sample at most every 10 minutes: open problems, the last test download and each node's CPU and memory.
Kept 90 days in metrics.jsonl (about 2 MB). Backups and problems over time come from files Lab Doctor already keeps
(backup_logs.json and events.log), so those charts show history from the first day."""
import datetime
import json
import os
import re
import threading
import time

from .core import CFG, RUNTIME, SPEED_CACHE, DATA_DIR

FILE = os.path.join(DATA_DIR, "metrics.jsonl")
EVERY = 600                 # seconds between samples
KEEP_DAYS = 90
_LOCK = threading.Lock()
_LAST = {"t": 0, "speed_at": 0, "pruned": 0}
EVENT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) \d{2}:\d{2}:\d{2} PROBLEM \[(warn|crit)\]")


def is_problem(f):
    """The same problems the page counts: warnings and critical ones, not dismissed, not caused by another one."""
    return f.get("level") in ("warn", "crit") and not f.get("root") and not f.get("dismissed")


def take_sample(results, nodes, now):
    s = {"t": int(now),
         "crit": sum(1 for f in results if is_problem(f) and f["level"] == "crit"),
         "warn": sum(1 for f in results if is_problem(f) and f["level"] == "warn")}
    if SPEED_CACHE.get("kbps") is not None and SPEED_CACHE.get("at", 0) > _LAST["speed_at"]:
        s["kbps"] = round(SPEED_CACHE["kbps"])
        _LAST["speed_at"] = SPEED_CACHE["at"]
    if nodes:
        s["nodes"] = {}
        for n in nodes:
            name = n.get("node")
            if not name:
                continue
            if n.get("status") != "online":
                s["nodes"][name] = None            # offline: a gap in its chart
                continue
            mem = round(100 * n["mem"] / n["maxmem"]) if n.get("maxmem") else None
            s["nodes"][name] = [round(100 * n.get("cpu", 0)), mem]
    return s


def record(results, pve=None, now=None):
    """Called after every check run; writes a sample when 10 minutes have passed since the last one."""
    if RUNTIME.get("one_shot"):
        return False
    now = now or time.time()
    if now - _LAST["t"] < EVERY - 30:
        return False
    nodes = None
    if pve is not None:
        try:
            nodes = pve.get("/cluster/resources?type=node")
        except Exception:
            nodes = None
    sample = take_sample(results, nodes, now)
    with _LOCK:
        with open(FILE, "a") as f:
            f.write(json.dumps(sample, separators=(",", ":")) + "\n")
        _LAST["t"] = now
        if now - _LAST["pruned"] > 86400:
            _prune(now)
            _LAST["pruned"] = now
    return True


def _prune(now):
    cutoff = now - KEEP_DAYS * 86400
    keep = [json.dumps(s, separators=(",", ":")) + "\n" for s in read() if s["t"] >= cutoff]
    with open(FILE + ".new", "w") as f:
        f.writelines(keep)
    os.replace(FILE + ".new", FILE)


def read():
    out = []
    try:
        with open(FILE) as f:
            for line in f:
                try:
                    s = json.loads(line)
                except ValueError:
                    continue                       # a line cut off by a power loss
                if isinstance(s, dict) and isinstance(s.get("t"), (int, float)):
                    out.append(s)
    except OSError:
        pass
    return out


def _day(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def uptime(samples, now, days=30):
    """Per day: the share of the day Lab Doctor was running its checks (None before it was installed).
    Each sample counts until the next one, or for at most 10 minutes plus one check interval if no next one came."""
    ts = sorted(s["t"] for s in samples)
    if not ts:
        return {"days": [], "pct": None}
    cover = EVERY + max(CFG.get("interval_seconds", 300), 60)
    spans = [(t, min(t + cover, ts[i + 1] if i + 1 < len(ts) else now, now)) for i, t in enumerate(ts)]
    first = ts[0]
    today = datetime.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    out, got, want = [], 0.0, 0.0
    for i in range(days - 1, -1, -1):
        midnight = today - datetime.timedelta(days=i)
        start = max(midnight.timestamp(), first)
        end = min((midnight + datetime.timedelta(days=1)).timestamp(), now)
        if end <= start:
            out.append({"d": midnight.strftime("%Y-%m-%d"), "pct": None})
            continue
        ran = sum(max(0, min(b, end) - max(a, start)) for a, b in spans if b > start and a < end)
        out.append({"d": midnight.strftime("%Y-%m-%d"), "pct": round(min(100, 100 * ran / (end - start)), 1)})
        got, want = got + ran, want + (end - start)
    return {"days": out, "pct": round(min(100, 100 * got / want), 1) if want else None}


def problems_per_day(now, days=14):
    """New problems per day, from events.log."""
    counts = {}
    try:
        with open(os.path.join(DATA_DIR, "events.log")) as f:
            for line in f:
                m = EVENT_RE.match(line)
                if m:
                    c = counts.setdefault(m.group(1), {"warn": 0, "crit": 0})
                    c[m.group(2)] += 1
    except OSError:
        pass
    today = datetime.date.fromtimestamp(now)
    out = []
    for i in range(days - 1, -1, -1):
        d = (today - datetime.timedelta(days=i)).isoformat()
        out.append({"d": d, **counts.get(d, {"warn": 0, "crit": 0})})
    return out


def latest_backups(names=None, limit=12):
    """The newest backup of each guest, from the backup task logs Lab Doctor already read."""
    from .backuplog import load_cache
    names = names or {}
    newest = {}
    for task in load_cache().values():
        for g in task.get("guests", []):
            vmid = g.get("vmid")
            if vmid is None:
                continue
            if vmid not in newest or task.get("end", 0) > newest[vmid]["time"]:
                newest[vmid] = {"vmid": vmid, "name": names.get(vmid, ""), "ok": bool(g.get("ok")),
                                "size": g.get("size", 0), "secs": g.get("secs", 0), "time": task.get("end", 0)}
    rows = sorted(newest.values(), key=lambda r: (r["ok"], -r["size"]))      # failed ones first, never cut off
    return rows[:limit], max(0, len(rows) - limit)


def _guest_names():
    try:
        from .depmap import current
        return {g["vmid"]: g.get("name", "") for g in current().get("guests", []) if "vmid" in g}
    except Exception:
        return {}


def dashboard(now=None):
    """Everything the Overview dashboard draws, in one answer."""
    now = now or time.time()
    samples = read()
    week = now - 7 * 86400
    day = now - 86400
    speed = [[s["t"], s["kbps"]] for s in samples if s["t"] >= week and "kbps" in s]
    nodes = {}
    for s in samples:
        if s["t"] < day or "nodes" not in s:
            continue
        for name, v in s["nodes"].items():
            nodes.setdefault(name, []).append([s["t"], v[0], v[1]] if v else [s["t"], None, None])
    backups, more = latest_backups(_guest_names())
    return {"now": now, "uptime": uptime(samples, now), "speed": speed, "speed_warn": CFG.get("speed_warn_kbps", 50),
            "nodes": nodes, "problems": problems_per_day(now), "backups": backups, "backups_more": more,
            "since": samples[0]["t"] if samples else None}
