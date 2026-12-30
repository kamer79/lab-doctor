"""The checks: Proxmox, resources, network, services, backups, version watch and node reports."""
import datetime
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from .core import BASE, CFG, DEFAULT_REPO, FORCE_REFRESH, SECRETS, SPEED_CACHE, VERSION, VERSION_CACHE, finding, page_url, save_secret, scrub, vtuple, DATA_DIR
from .apps import SVC_MS, qbit_get, qbit_login
from .backuplog import guest_history
from .collectors import ARR_APIS, DNS_RCODES, arr_get, discover_services, dns_a, dns_query, get_json, http_status, ping, PING_STATE, service_addresses, tcp_open, tls_valid, wants_https


def check_cluster(pve):
    out = []
    status = pve.get("/cluster/status")
    cluster = next((x for x in status if x.get("type") == "cluster"), {})
    nodes = [x for x in status if x.get("type") == "node"]
    if cluster and not cluster.get("quorate"):
        out.append(finding("cluster.quorum", "crit", "Cluster has lost quorum",
                           "Guests cannot be started or changed until enough nodes are back.",
                           "Too many nodes offline.", "Power the missing nodes back on."))
    offline = [n["name"] for n in nodes if not n.get("online")]
    for name in offline:
        out.append(finding(f"node.offline.{name}", "crit", f"Node {name} is offline",
                           f"{name} does not answer the cluster.", "Power cut, crash or network cable.",
                           f"Check {name}'s power and network; guests on it are down."))
    if not offline and cluster.get("quorate"):
        out.append(finding("cluster.ok", "ok", f"Cluster '{cluster.get('name', '?')}' quorate, all {len(nodes)} nodes online"))
    return out


def check_nodes_disk(pve):
    out = []
    for n in pve.get("/cluster/resources?type=node"):
        if n.get("status") != "online" or not n.get("maxdisk"):
            continue
        pct = 100 * n["disk"] / n["maxdisk"]
        name = n["node"]
        if pct >= 95:
            out.append(finding(f"disk.{name}", "crit", f"{name} root disk {pct:.0f}% full",
                               cause="Misplaced backups, logs or downloads on the local disk.",
                               fix="Find the largest folders before deleting anything; nothing is deleted automatically."))
        elif pct >= CFG.get("disk_warn_pct", 85):
            out.append(finding(f"disk.{name}", "warn", f"{name} root disk {pct:.0f}% full",
                               cause="Misplaced backups, logs or downloads on the local disk.",
                               fix="Find the largest folders before deleting anything."))
    if not out:
        out.append(finding("disk.ok", "ok", "All node root disks below the warning level"))
    return out


def check_guest_disks(pve):
    """1.8.0: containers whose own disk is nearly full. Proxmox reports this for running containers only (VMs show 0)."""
    out = []
    warn = CFG.get("disk_warn_pct", 85)
    for g in pve.get("/cluster/resources?type=vm"):
        if g.get("type") != "lxc" or g.get("status") != "running" or g.get("template") or not g.get("maxdisk"):
            continue
        pct = 100 * g.get("disk", 0) / g["maxdisk"]
        if pct < warn:
            continue
        vmid, name, node = g.get("vmid"), g.get("name", ""), g.get("node", "?")
        free = max(0, g["maxdisk"] - g.get("disk", 0)) / 2**20
        free_txt = f"{free / 1024:.1f} GB" if free >= 1024 else f"{free:.0f} MB"
        out.append(finding(f"guest.disk.{vmid}", "crit" if pct >= 95 else "warn",
                           f"CT {vmid} {name} disk {pct:.0f}% full ({free_txt} free)",
                           f"Container {vmid} on {node} is using {pct:.0f}% of its own disk.",
                           "Logs, caches or downloads grew inside the container. When it is full, the app inside stops working.",
                           f"Give it more space in Proxmox: select CT {vmid} → Resources → Root Disk → Volume Action → Resize "
                           "(take a backup first). Or clear old logs and caches inside it. Nothing is deleted automatically."))
    if not out:
        out.append(finding("guest.disk.ok", "ok", "Every running container has disk space left"))
    return out


def check_guests(pve):
    out = []
    online = {n["node"] for n in pve.get("/cluster/resources?type=node") if n.get("status") == "online"}
    stopped_ok = []
    for g in pve.get("/cluster/resources?type=vm"):
        if g.get("template") or g.get("status") == "running":
            continue
        node, kind, vmid = g.get("node"), g.get("type"), g.get("vmid")
        label = f"{kind.upper() if kind == 'lxc' else 'VM'} {vmid} {g.get('name', '')} on {node}"
        if node not in online:
            continue  # already reported as node offline
        try:
            onboot = int(pve.get(f"/nodes/{node}/{kind}/{vmid}/config").get("onboot", 0))
        except Exception:
            onboot = 0
        if onboot:
            f = finding(f"guest.stopped.{vmid}", "warn", f"{label} is stopped but set to start on boot",
                        cause="Crashed, or stopped by hand and not started again.",
                        fix=f"Start it from Proxmox ({node} → {vmid} → Start) and check its log if it stops again.")
            f["_action"] = {"recipe": "guest.start", "node": node, "kind": kind, "vmid": int(vmid), "name": g.get("name", "")}
            out.append(f)
        else:
            stopped_ok.append(f"{vmid} {g.get('name', '')}")
    if not out:
        out.append(finding("guests.ok", "ok", "Every guest set to start on boot is running"))
    if stopped_ok:
        out.append(finding("guests.stopped", "info", f"{len(stopped_ok)} guests stopped on purpose (not start-on-boot)",
                           ", ".join(stopped_ok)))
    return out


def check_node_pressure(pve):
    """Node RAM, swap, CPU load and IO wait from Proxmox's own node status (one quick read per node)."""
    out, quiet = [], []
    ram_warn = CFG.get("ram_warn_pct", 90)
    for n in pve.get("/cluster/resources?type=node"):
        if n.get("status") != "online":
            continue
        name = n["node"]
        st = pve.get(f"/nodes/{name}/status")
        mem, swap = st.get("memory") or {}, st.get("swap") or {}
        cpus = (st.get("cpuinfo") or {}).get("cpus") or n.get("maxcpu") or 1
        if mem.get("total"):
            pct = 100 * mem.get("used", 0) / mem["total"]
            free_gb = (mem["total"] - mem.get("used", 0)) / 2**30
            if pct >= max(ram_warn, 97):
                out.append(finding(f"node.{name}.ram", "crit", f"{name} memory {pct:.0f}% used ({free_gb:.1f} GB free)",
                                   cause="Too many guests for this node, or one guest using far more than usual.",
                                   fix="Proxmox → the node → Summary, then sort its guests by memory; stop or move one."))
            elif pct >= ram_warn:
                out.append(finding(f"node.{name}.ram", "warn", f"{name} memory {pct:.0f}% used ({free_gb:.1f} GB free)",
                                   cause="Little room left; a new guest or a busy one may push the node into swap.",
                                   fix="Check which guests use the most memory; consider moving one to another node."))
        if swap.get("total") and swap.get("used", 0) > 512 * 2**20 and swap["used"] / swap["total"] >= 0.5:
            out.append(finding(f"node.{name}.swap", "warn",
                               f"{name} is using {swap['used'] / 2**30:.1f} GB of swap ({100 * swap['used'] / swap['total']:.0f}%)",
                               cause="The node ran short of memory at some point; swapped guests become slow.",
                               fix="Free some memory on the node; swap empties over time or after a reboot."))
        try:
            load15 = float((st.get("loadavg") or [0, 0, 0])[2])
        except (ValueError, IndexError, TypeError):
            load15 = 0
        if load15 / cpus >= CFG.get("load_warn_per_cpu", 1.5):
            out.append(finding(f"node.{name}.load", "warn", f"{name} is overloaded (load {load15:.1f} on {cpus} CPUs, 15-min average)",
                               cause="More work than CPUs for a quarter of an hour: a busy guest, a backup, or a stuck process.",
                               fix="Proxmox → the node → Summary and its guests' CPU graphs; find the busy one."))
        wait = float(st.get("wait") or 0)
        if wait >= 0.3:
            out.append(finding(f"node.{name}.iowait", "warn", f"{name} waits on its disks {wait * 100:.0f}% of the time",
                               cause="A slow or failing disk, a backup or a big copy, or a stale network share.",
                               fix="Check running backups and copies; if it lasts, check the disk's health (SMART)."))
        quiet.append(name)
    if not out and quiet:
        out.append(finding("node.pressure.ok", "ok", f"Node memory, swap and load normal ({len(quiet)} nodes)"))
    return out


def check_storage_usage(pve):
    """How full each Proxmox storage is (shared storages counted once)."""
    out = []
    online = {n["node"] for n in pve.get("/cluster/resources?type=node") if n.get("status") == "online"}
    shared = {s["storage"] for s in pve.get("/storage") if s.get("shared")}
    ignored = set(CFG.get("ignore_storage", []))
    warn, seen = CFG.get("storage_warn_pct", 85), set()
    for s in pve.get("/cluster/resources?type=storage"):
        name, node = s.get("storage"), s.get("node")
        if node not in online or name in ignored or s.get("status") != "available" or not s.get("maxdisk"):
            continue
        key = name if name in shared else f"{name}.{node}"
        if key in seen:
            continue
        seen.add(key)
        pct = 100 * s.get("disk", 0) / s["maxdisk"]
        where = name if name in shared else f"{name} on {node}"
        free_gb = (s["maxdisk"] - s.get("disk", 0)) / 2**30
        if pct >= max(warn, 95):
            level = "crit"
        elif pct >= warn:
            level = "warn"
        else:
            continue
        out.append(finding(f"storage.full.{key}", level, f"Storage {where} {pct:.0f}% full ({free_gb:.0f} GB free)",
                           cause="Backups, disk images or downloads filling it up.",
                           fix="Proxmox → the storage → its content; remove old backups or images. Nothing is deleted automatically."))
    if not out and seen:
        out.append(finding("storage.full.ok", "ok", f"All {len(seen)} storages below {warn}% full"))
    return out


def check_storage(pve):
    out = []
    online = {n["node"] for n in pve.get("/cluster/resources?type=node") if n.get("status") == "online"}
    definitions = {s["storage"]: s for s in pve.get("/storage")}
    resources = [s for s in pve.get("/cluster/resources?type=storage") if s.get("node") in online]
    ignored = set(CFG.get("ignore_storage", []))
    by_name = {}
    for s in resources:
        by_name.setdefault(s["storage"], []).append(s)
    for name, entries in by_name.items():
        if name in ignored:
            continue
        down = sorted(s["node"] for s in entries if s.get("status") != "available")
        up = sorted(s["node"] for s in entries if s.get("status") == "available")
        if not down:
            continue
        content = set(definitions.get(name, {}).get("content", "").split(","))
        important = bool(content & {"images", "rootdir", "backup"})
        level = "crit" if important and not up else "warn" if important else "info"
        if up:
            detail = (f"Available on {', '.join(up)}; not available on {', '.join(down)}. "
                      f"Holds: {', '.join(sorted(content))}.")
            cause = "The folder or share is only mounted on some nodes, or the mount went stale on the others."
            fix = (f"If only {', '.join(up)} should use it: Datacenter → Storage → {name} → Edit → Nodes: {', '.join(up)}. "
                   "Otherwise mount it on the other nodes.")
        else:
            detail = f"Not available on {', '.join(down)}. Holds: {', '.join(sorted(content))}."
            cause = "The NAS or share behind it is down, or the mount is stale."
            fix = "Check the NAS is on; then check the mount on the nodes."
        out.append(finding(f"storage.{name}", level, f"Storage '{name}' not available on {', '.join(down)}",
                           detail, cause, fix))
    # how full each storage is: check_storage_usage (Resources group)
    if not out:
        out.append(finding("storage.ok", "ok", "All Proxmox storages available"))
    return out


def check_backups(pve):
    newest, failed = 0, []
    online = [n["node"] for n in pve.get("/cluster/resources?type=node") if n.get("status") == "online"]
    for node in online:
        tasks = pve.get(f"/nodes/{node}/tasks?typefilter=vzdump&limit=10")
        if not tasks:
            continue
        last = max(tasks, key=lambda t: t.get("starttime", 0))
        newest = max(newest, last.get("starttime", 0))
        if last.get("status") not in (None, "OK") and last.get("endtime"):
            failed.append(f"{node}: {last.get('status')}")
    out = []
    max_age = CFG.get("backup_max_age_days", 8)
    if not newest:
        out.append(finding("backup.none", "warn", "No Proxmox backup task found on any node",
                           cause="No backup job, or its history was cleared.", fix="Check Datacenter → Backup."))
    else:
        age = (time.time() - newest) / 86400
        when = datetime.datetime.fromtimestamp(newest).strftime("%d %b %H:%M")
        if age > max_age:
            out.append(finding("backup.old", "warn", f"Newest backup is {age:.0f} days old ({when})",
                               cause="Backup job not running, or its target is unreachable.",
                               fix="Check Datacenter → Backup and the job's task log."))
        else:
            out.append(finding("backup.recent", "ok", f"Newest backup ran {when}"))
    for f in failed:
        out.append(finding(f"backup.failed.{f.split(':')[0]}", "warn", f"Last backup task failed on {f}",
                           cause="Backup storage (NAS or disk) unreachable or full.", fix="Open the task log in Proxmox."))
    return out


def _gb(b):
    return f"{b / 2**30:.1f} GB" if b >= 2**30 else f"{b / 2**20:.0f} MB"


def _dur(sec):
    m = int(sec // 60)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min"


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2) if n else 0


def schedule_interval(sched):
    """Rough interval of a Proxmox backup schedule, in seconds: monthly, weekly or daily (0 if unclear).
    Examples: '*-*-01 01:00' monthly, 'sun 01:00' or 'mon,thu 02:00' weekly, '02:00' or 'daily' daily."""
    s = sched.strip().lower()
    if not s:
        return 0
    if re.search(r"\*-\*-\d", s) or "monthly" in s:
        return 30 * 86400
    days = re.findall(r"\b(mon|tue|wed|thu|fri|sat|sun)\b", s)
    if "weekly" in s or len(set(days)) == 1:
        return 7 * 86400
    if days:
        return 7 * 86400 // len(set(days))
    if "daily" in s or re.fullmatch(r"\d{1,2}:\d{2}", s):
        return 86400
    return 0


UNREACHABLE = re.compile(r"host is down|no route to host|is not online|not reachable|timed out|connection refused|"
                         r"unable to activate storage|mount error|not mounted|could not (?:activate|mount)", re.I)


def _nas_of_storage(storage):
    """The NAS a storage is on, from the dependency map, or None."""
    from .depmap import current as map_current
    sid = "storage:" + storage
    for lk in map_current().get("links", []):
        if lk.get("from") == sid and str(lk.get("to", "")).startswith("nas:"):
            return lk["to"][4:]
    return None


def check_backup_details(pve):
    """Deeper backup checks (0.9.17), read-only. Never raises: a part that can't be read becomes a note."""
    out = []

    def safe(path):
        try:
            return pve.get(path), None
        except Exception as e:
            return None, scrub(e)

    max_age = CFG.get("backup_max_age_days", 8) * 86400
    now = time.time()
    nodes, _ = safe("/cluster/resources?type=node")
    online = [n["node"] for n in (nodes or []) if n.get("status") == "online"]
    vms, _ = safe("/cluster/resources?type=vm")
    guests = {g["vmid"]: g for g in (vms or []) if not g.get("template")}
    label = lambda vmid: (f"{'CT' if guests[vmid].get('type') == 'lxc' else 'VM'} {vmid} {guests[vmid].get('name', '')}".strip()
                          if vmid in guests else f"guest {vmid}")
    defs, _ = safe("/storage")
    defs = {d["storage"]: d for d in (defs or [])}
    stores = {n: d for n, d in defs.items() if "backup" in str(d.get("content", "")).split(",")}
    res, _ = safe("/cluster/resources?type=storage")

    # 1. every storage that holds backups can be listed
    backups, read_ok, unreadable, seen_shared = [], set(), {}, set()
    for r in res or []:
        name, node = r.get("storage"), r.get("node")
        if name not in stores or node not in online or r.get("status") != "available":
            continue                                   # an unavailable storage is reported by the storage check
        if stores[name].get("shared") and name in seen_shared:
            continue
        content, e = safe(f"/nodes/{node}/storage/{urllib.parse.quote(name)}/content?content=backup")
        if content is None:
            unreadable[name] = (node, e)
            continue
        seen_shared.add(name)
        read_ok.add(name)
        for b in content:
            if b.get("vmid") is not None and b.get("ctime"):
                backups.append({"vmid": int(b["vmid"]), "ctime": b["ctime"], "size": b.get("size") or 0, "storage": name,
                                "verify": (b.get("verification") or {}).get("state")})
    for name, (node, e) in unreadable.items():
        refused = "refused" in (e or "")
        out.append(finding(f"backup.storage.{name}", "info" if refused else "warn",
                           f"Backups on {name} can't be listed" + (" (no permission)" if refused else f" from {node}"), e,
                           "The read-only token lacks Datastore.Audit on this storage." if refused else
                           "The storage answers Proxmox's status check but its backup folder can't be read (share stuck, PBS down, permissions).",
                           "Proxmox → Datacenter → Permissions: give the Lab Doctor token PVEAuditor on /storage." if refused else
                           f"Proxmox → {node} → {name} → Backups: open it. If it fails there too, check the share or PBS."))

    # 2. backup jobs write to storages that exist and can be read
    jobs, _ = safe("/cluster/backup")
    for j in jobs or []:
        if str(j.get("enabled", 1)) in ("0", "False", "false"):
            continue
        target = j.get("storage")
        if target and target not in defs:
            out.append(finding(f"backup.job.{j.get('id', target)}", "warn", f"A backup job writes to '{target}', which no longer exists",
                               cause="The storage was removed or renamed after the job was made.",
                               fix="Proxmox → Datacenter → Backup → edit the job → choose an existing storage."))

    # 3. guests that are in no backup job: one card each, so a guest left out on purpose (dismissed) stays quiet
    #    while a new guest without backups still shows. With no backup job at all, one card says so.
    nb, _ = safe("/cluster/backup-info/not-backed-up")
    uncovered = {int(x["vmid"]) for x in nb or [] if x.get("vmid") is not None and int(x["vmid"]) in guests}
    any_job = jobs is None or any(str(j.get("enabled", 1)) not in ("0", "False", "false") for j in jobs)   # unreadable: assume there are jobs
    if uncovered and not any_job:
        names = ", ".join(label(v) for v in sorted(uncovered))
        out.append(finding("backup.notcovered", "warn", f"{len(uncovered)} guest{'s are' if len(uncovered) > 1 else ' is'} in no backup job",
                           names, "There is no backup job that is switched on.",
                           "Proxmox → Datacenter → Backup → Add: make a job for these guests."))
    for vmid in sorted(uncovered) if any_job else ():
        out.append(finding(f"backup.notcovered.{vmid}", "warn", f"{label(vmid)} is in no backup job",
                           cause="Not added to a backup job, or excluded from it.",
                           fix="Proxmox → Datacenter → Backup → edit a job and add it. If it is left out on purpose "
                               "(it backs itself up another way), dismiss this card: other guests still warn."))

    def job_rhythm(vmid):
        """Shortest interval, in seconds, among the enabled jobs that include this guest (0 if unknown)."""
        best = 0
        for j in jobs or []:
            if str(j.get("enabled", 1)) in ("0", "False", "false"):
                continue
            ids = {int(x) for x in str(j.get("vmid", "")).split(",") if x.strip().isdigit()}
            excl = {int(x) for x in str(j.get("exclude", "")).split(",") if x.strip().isdigit()}
            if not ((j.get("all") and vmid not in excl) or vmid in ids):
                continue
            if j.get("node") and vmid in guests and guests[vmid].get("node") != j["node"]:
                continue                       # a job limited to one node only covers that node's guests
            iv = schedule_interval(str(j.get("schedule", "")))
            if iv and (not best or iv < best):
                best = iv
        return best

    # 4-5. per guest, from the backup task logs (readable with the read-only token; listing the files is not)
    hist, logs_ok = guest_history(pve, online, now)
    from_files = not hist
    if from_files:                     # no logs yet: fall back to the backup files Lab Doctor can see, if any
        for bk in sorted(backups, key=lambda x: x["ctime"]):
            hist.setdefault(bk["vmid"], []).append({"time": bk["ctime"], "ok": True, "size": bk["size"], "error": ""})
    failed, stale = {}, []
    for vmid in sorted(guests):
        lst = hist.get(vmid) or []
        if vmid in uncovered or not lst:
            continue
        oks = [r for r in lst if r["ok"]]
        if not lst[-1]["ok"]:
            failed.setdefault(lst[-1].get("storage") or "", []).append((vmid, lst[-1]["error"] or "failed"))
        # "too old" follows the guest's rhythm: a guest backed up monthly isn't late after a week. The schedules of
        # the jobs that include it now come first (old jobs may have run more often); its history otherwise.
        gaps = [b2["time"] - b1["time"] for b1, b2 in zip(oks, oks[1:])]
        rhythm = job_rhythm(vmid) or (_median(gaps) if gaps else 0)
        limit = max(max_age, 1.5 * rhythm) if rhythm else max_age
        if not oks:
            stale.append(f"{label(vmid)} (no successful backup in the logs)")
        elif now - oks[-1]["time"] > limit:
            stale.append(f"{label(vmid)} ({(now - oks[-1]['time']) / 86400:.0f} days)")
    # one card per backup storage, tied to it (and so to its NAS) in the root-cause grouping; when Proxmox's
    # messages say the storage couldn't be reached, the card says so and names the NAS
    for target, items in sorted(failed.items()):
        n = len(items)
        detail = "; ".join(f"{label(v)}: {e}" for v, e in items)
        nas = _nas_of_storage(target) if target else None
        where = f" to '{target}'" if target else ""
        if target and all(UNREACHABLE.search(e) for _, e in items):
            on = f", on {nas}," if nas else ""
            cause = (f"The backup storage '{target}'{on} could not be reached when the backup ran "
                     "(the NAS was off, asleep or not answering).")
            fix = (f"Check that {nas or 'the NAS'} is on and that '{target}' shows as active in Proxmox "
                   "(Datacenter → Storage), then run Backup now for these guests.")
        else:
            cause = "Proxmox's message is next to each guest (from the backup task log)."
            fix = "Proxmox → the node → Tasks → the last Backup task → its log; fix the cause, then Backup now for these guests."
        out.append(finding(f"backup.guests.failed.{target}" if target else "backup.guests.failed", "warn",
                           f"The last backup of {n} guest{'s' if n > 1 else ''}{where} failed", detail, cause, fix))
    if stale:
        out.append(finding("backup.stale", "warn",
                           f"{len(stale)} guest{'s are' if len(stale) > 1 else ' is'} overdue for a backup",
                           ", ".join(stale),
                           "No successful backup for longer than this guest's usual rhythm (or the backup age in Settings).",
                           "Proxmox → Datacenter → Backup: check the job still includes it; open the last backup task log for errors."))
    sizes = {v: [r for r in lst if r["ok"] and r.get("size")] for v, lst in hist.items()}
    for vmid, lst in sorted(sizes.items()):
        if len(lst) < 4 or vmid not in guests:
            continue
        last, usual = lst[-1]["size"], _median([r["size"] for r in lst[-6:-1]])
        if not usual or not last:
            continue
        r = last / usual
        if r < CFG.get("backup_shrink_ratio", 0.5):
            out.append(finding(f"backup.size.{vmid}", "warn", f"Newest backup of {label(vmid)} is {r:.0%} of its usual size",
                               f"{_gb(last)} now, usually about {_gb(usual)}.",
                               "Data was deleted or moved, a disk or mount was missing during the backup, or the job's exclusions changed.",
                               "Check the guest's data, then the last backup task log; don't delete older backups until you know."))
        elif r > CFG.get("backup_grow_ratio", 2.5):
            out.append(finding(f"backup.size.{vmid}", "info", f"Newest backup of {label(vmid)} is {r:.1f}× its usual size",
                               f"{_gb(last)} now, usually about {_gb(usual)}.",
                               "New data, or a cache, logs or downloads folder now being backed up.",
                               "If it's not wanted: exclude the folder in the guest, or move it to a mount that isn't backed up."))
    if not hist and jobs:
        out.append(finding("backup.unseen", "info", "Lab Doctor can't see any backup results yet",
                           "No backup task logs were readable and no backup files are listed for the read-only token.",
                           "Lab Doctor doesn't ask for the rights to list backup files: in Proxmox those also allow restoring a backup over a guest.",
                           "Nothing to do if backups ran recently; they show here after the next backup run."))

    # 6. backups that failed verification (Proxmox Backup Server)
    bad = sorted({b["vmid"] for b in backups if b["verify"] == "failed"})
    if bad:
        out.append(finding("backup.verify", "warn", f"Backups of {len(bad)} guest{'s' if len(bad) > 1 else ''} failed verification",
                           ", ".join(label(v) for v in bad),
                           "The backup data on the Backup Server is damaged or incomplete.",
                           "Proxmox Backup Server → Datastore → Verify Jobs: run a verify; take a new backup of these guests."))

    # 7. duration anomalies: a backup run that took far longer than usual
    for node in online:
        tasks, _ = safe(f"/nodes/{node}/tasks?typefilter=vzdump&limit=30")
        runs = sorted((t for t in tasks or [] if t.get("endtime") and t.get("starttime")), key=lambda t: t["starttime"])
        if len(runs) < 4:
            continue
        last = runs[-1]["endtime"] - runs[-1]["starttime"]
        usual = _median([t["endtime"] - t["starttime"] for t in runs[-8:-1]])
        if usual and last > 3 * usual and last - usual > 600:
            out.append(finding(f"backup.slow.{node}", "info", f"Last backup run on {node} took {_dur(last)}, usually {_dur(usual)}",
                               cause="Slow or busy backup target, much more data, or a network problem during the backup.",
                               fix="Open the task log of that run; check the backup target's speed and free space."))

    if hist and not [f for f in out if f["level"] in ("warn", "crit")]:
        out.append(finding("backup.details.ok", "ok",
                           f"Backups of {len(hist)} guests checked: last ones worked, recent, usual sizes"
                           + (" (from the backup logs)" if not from_files else "") + (", verified" if any(b["verify"] for b in backups) else "")))
    return out


def check_node_dns(pve):
    out = []
    router = CFG.get("router_ip", "")
    for n in pve.get("/cluster/resources?type=node"):
        if n.get("status") != "online":
            continue
        dns = pve.get(f"/nodes/{n['node']}/dns")
        servers = [dns.get(k) for k in ("dns1", "dns2", "dns3") if dns.get(k)]
        if router in servers:
            f = finding(f"dns.node.{n['node']}", "warn", f"{n['node']} uses the router for DNS",
                        cause="The router is giving wrong addresses (see the router DNS problem), so this node can be sent to the wrong place.",
                        fix=f"Proxmox → {n['node']} → System → DNS: use 1.1.1.1 and 9.9.9.9.")
            f["_dns_servers"] = servers      # settle_node_dns decides once the router's own answers are known
            out.append(f)
        elif len(servers) < 2:
            out.append(finding(f"dns.node.{n['node']}", "info", f"{n['node']} has only one DNS server ({', '.join(servers)})",
                               fix=f"Proxmox → {n['node']} → System → DNS: add 1.1.1.1 as a second server."))
    return out


def settle_node_dns(results):
    """Using the router for DNS is normal. It is a problem only when the router gives wrong answers."""
    bad = any(f["id"] == "dns.router.bad" for f in results)
    out = []
    for f in results:
        servers = f.pop("_dns_servers", None)
        if servers is not None and not bad:
            if len(servers) > 1:
                continue
            node = f["id"].split(".", 2)[2]
            f = finding(f["id"], "info", f"{node} has only one DNS server ({servers[0]}, the router)",
                        fix=f"Proxmox → {node} → System → DNS: add 1.1.1.1 as a second server.")
        out.append(f)
    return out


def check_internet():
    out = []
    results = {h: ping(h) for h in CFG.get("internet_ping", ["1.1.1.1", "8.8.8.8"])}
    if all(loss >= 100 for loss, _ in results.values()):
        return [finding("internet.down", "crit", "Internet unreachable",
                        "No answer from " + ", ".join(results), "All WAN lines down, or the router.",
                        "Check the router's WAN status page" + (f" ({CFG['router_ip']})." if CFG.get("router_ip") else "."))]
    worst = max(loss for loss, _ in results.values())
    detail = "; ".join(f"{h}: {loss:.0f}% loss, {avg:.0f} ms" if avg else f"{h}: no answer" for h, (loss, avg) in results.items())
    if PING_STATE["tcp"]:
        detail += " (timed with TCP connections: ping isn't allowed for this user here)"
    if worst >= 20:
        out.append(finding("internet.loss", "warn", f"Internet packet loss up to {worst:.0f}%", detail,
                           "A WAN line is dead or unstable but still gets part of the traffic.",
                           "Check the WAN status page on the router; on a multi-WAN router, disable the dead line or turn on its line detection."))
    url = CFG.get("speed_url")
    if url:
        # A small test download, at most once per speed_interval_minutes (default hourly) or on "Run checks now".
        due = time.time() - SPEED_CACHE["at"] > CFG.get("speed_interval_minutes", 60) * 60
        if due or FORCE_REFRESH.pop("speed", False):
            try:
                start = time.time()
                with urllib.request.urlopen(url, timeout=30) as r:
                    size = len(r.read())
                SPEED_CACHE.update(kbps=size / 1024 / max(time.time() - start, 0.001), error=None)
            except Exception as e:
                SPEED_CACHE.update(kbps=None, error=str(e))
            SPEED_CACHE["at"] = time.time()
        age = int((time.time() - SPEED_CACHE["at"]) / 60)
        when = "just now" if age < 1 else f"{age} min ago"
        if SPEED_CACHE["error"]:
            out.append(finding("internet.http", "warn", "Test download failed", f"{detail}; {when}: {SPEED_CACHE['error']}",
                               "DNS or a WAN problem.", "See the DNS and internet findings."))
        elif SPEED_CACHE["kbps"] is not None:
            kbps = SPEED_CACHE["kbps"]
            detail += f"; test download {kbps:.0f} KB/s ({when})"
            if kbps < CFG.get("speed_warn_kbps", 50):
                out.append(finding("internet.slow", "warn", f"Downloads very slow ({kbps:.0f} KB/s)", detail,
                                   "The internet line is busy or slow, or (with several lines) a dead one still gets part of the traffic.",
                                   "Check the WAN status page on the router; on a multi-WAN router, disable the dead line or turn on its line detection."))
    if not out:
        out.append(finding("internet.ok", "ok", "Internet working", detail))
    return out


def check_router_dns():
    name = CFG.get("dns_test_name", "security.debian.org")
    router = CFG.get("router_ip", "")
    if not router:
        return [finding("dns.router.unset", "info", "Router DNS not checked",
                        "Set the router's address in Settings \u2192 Addresses to check its DNS answers.")]
    try:
        public = set(dns_a("1.1.1.1", name))
    except Exception as e:
        return [finding("dns.public", "warn", "Cloudflare DNS (1.1.1.1) did not answer", str(e))]
    try:
        local = set(dns_a(router, name))
    except Exception as e:
        return [finding("dns.router", "info", "Router DNS did not answer", str(e))]
    if local & public or not local:
        return [finding("dns.router.ok", "ok", "Router DNS answers match Cloudflare")]
    if any(tls_valid(ip, name) for ip in local):
        return [finding("dns.router.ok", "ok", "Router DNS gives a different but genuine address")]
    return [finding("dns.router.bad", "warn", f"Router DNS returns a wrong address for {name}",
                    f"Router: {', '.join(sorted(local))}; Cloudflare: {', '.join(sorted(public))}; "
                    "the router's address failed the certificate check.",
                    "Bad answers from the router or the active internet provider.",
                    "Keep devices on 1.1.1.1 / 9.9.9.9; flag anything still using the router for DNS.")]


def check_pihole():
    """Does the lab's own DNS server (Pi-hole) answer, answer truthfully, and block ads?"""
    cfg = CFG.get("pihole") or {}
    ip = cfg.get("ip")
    if not ip:
        return []
    test_name = CFG.get("dns_test_name", "security.debian.org")
    failed, answers = [], {}
    for name in cfg.get("test_names", [test_name, "github.com"]):
        result = "no reply"
        for _attempt in range(2):  # a cold cache over encrypted DNS can take a few seconds
            try:
                rcode, ips = dns_query(ip, name, timeout=5)
            except Exception:
                result = "no reply"
                continue
            if rcode == 0 and ips:
                answers[name] = set(ips)
                break
            result = DNS_RCODES.get(rcode, f"code {rcode}") if rcode else "no address"
        if name not in answers:
            failed.append(f"{name}: {result}")
    if failed:
        return [finding("dns.pihole.fail", "warn", f"Pi-hole ({ip}) is not resolving names", "; ".join(failed),
                        "Pi-hole, or the resolver behind it (Unbound), gets no answers. Devices fall back to "
                        "their second DNS server, without ad blocking, and some may stall.",
                        "Pi-hole page \u2192 Settings \u2192 DNS: check the upstream servers. If Unbound is used "
                        "(127.0.0.1#5335), test it in the Pi-hole console with: dig @127.0.0.1 -p 5335 google.com")]
    out = []
    if test_name in answers:
        try:
            public = set(dns_a("1.1.1.1", test_name))
        except Exception:
            public = set()
        if public and not (answers[test_name] & public) and not any(tls_valid(x, test_name) for x in answers[test_name]):
            out.append(finding("dns.pihole.wrong", "warn", f"Pi-hole returns a wrong address for {test_name}",
                               f"Pi-hole: {', '.join(sorted(answers[test_name]))}; Cloudflare: {', '.join(sorted(public))}; "
                               "Pi-hole's address failed the certificate check.",
                               "Pi-hole's upstream is giving bad answers (for example the router or the provider).",
                               "Pi-hole page \u2192 Settings \u2192 DNS: use trusted upstream servers, not the router" + (f" ({CFG['router_ip']})." if CFG.get("router_ip") else ".")))
    if not out:
        out.append(finding("dns.pihole.ok", "ok", f"Pi-hole ({ip}) resolves names correctly"))
    block = cfg.get("block_test", "doubleclick.net")
    if block:
        try:
            _rcode, ips = dns_query(ip, block, timeout=5)
            if any(x != "0.0.0.0" for x in ips):
                out.append(finding("dns.pihole.noblock", "info", f"Pi-hole is not blocking {block}",
                                   f"Pi-hole answered {', '.join(ips)}",
                                   fix="Pi-hole page: check that blocking is enabled and the block lists are loaded."))
        except Exception:
            pass
    return out


def router_dns_unused(results, pve_ok):
    """True when the node DNS check ran and neither a node nor DHCP points at the router."""
    router = CFG.get("router_ip", "")
    if not router:
        return True
    if not pve_ok or router in CFG.get("dhcp_dns", [router]):
        return False
    return not any(f["id"].startswith("dns.node.") and f["level"] == "warn" for f in results)


NAS_PORTS = {445: "SMB", 2049: "NFS", 8007: "Proxmox Backup Server"}


def check_nas():
    out = []
    for nas in CFG.get("nas", []):
        port = next((p for p in NAS_PORTS if tcp_open(nas["ip"], p)), None)
        if port:
            out.append(finding(f"nas.{nas['name']}", "ok", f"{nas['name']} answers file sharing ({NAS_PORTS[port]})"))
        else:
            reachable = ping(nas["ip"], 2)[0] < 100
            out.append(finding(f"nas.{nas['name']}", "crit",
                               f"{nas['name']} ({nas['ip']}) {'up but file sharing not answering' if reachable else 'not reachable'}",
                               cause="NAS off, asleep or its sharing service stuck." if not reachable else "The file sharing service (SMB, NFS or backup server) is stuck on the NAS.",
                               fix=nas.get("fix", "Check the NAS; afterwards remount the shares on the nodes and restart the download chain.")))
    return out


def _on_offline_node(pve, match):
    """The guest a service is found by (name contains `match`) when its node is offline, else None.
    Its address can't be looked up then, but the service is clearly down, and the node explains it."""
    if pve is None:
        return None
    try:
        nodes = {n.get("node"): n.get("status") for n in pve.get("/cluster/resources?type=node")}
        guests = pve.get("/cluster/resources?type=vm")
    except Exception:
        return None
    g = next((g for g in guests if match in g.get("name", "").lower()), None)
    if g and nodes.get(g.get("node")) not in (None, "online"):
        return g
    return None


def check_services(pve):
    out = []
    discovered = {}
    if pve is not None:
        try:
            discovered = discover_services(pve)
        except Exception:
            discovered = {}
    for svc in CFG.get("services", []):
        ip = svc.get("ip")
        where = ""
        if not ip:
            match = next((v for k, v in discovered.items() if svc["match"] in k), None)
            down = None if match else _on_offline_node(pve, svc["match"])
            if down:
                kind = "VM" if down["type"] == "qemu" else "CT"
                out.append(finding(f"svc.{svc['name']}", "warn", f"{svc['name']} not answering (its node {down['node']} is offline)",
                                   f"Its container ({kind} {down['vmid']}) is on {down['node']}, which is offline.",
                                   f"{down['node']} is down.",
                                   f"Bring {down['node']} back; {svc['name']} returns when its container starts."))
                continue
            if not match:
                why = ("Needs the Proxmox token to find its address." if pve is None
                       else "Its container is stopped or has a different name.")
                out.append(finding(f"svc.{svc['name']}", "info", f"{svc['name']}: address not found", why))
                continue
            ip, where = match["ip"], f" (CT {match['vmid']} on {match['node']})"
        url = f"{svc.get('scheme', 'http')}://{ip}:{svc['port']}{svc.get('path', '/')}"
        t0 = time.monotonic()
        code = http_status(url)
        SVC_MS[svc["name"]] = round((time.monotonic() - t0) * 1000) if code is not None else None
        if code is None:
            out.append(finding(f"svc.{svc['name']}", "warn", f"{svc['name']} not answering{where}",
                               f"No response from {ip}:{svc['port']}.",
                               "Service stuck or its container lost its folders.",
                               "Restart the container; if it fails again, check that its shared folders are mounted."))
        elif code == 400 and svc.get("scheme", "http") == "http" and wants_https(url):
            out.append(finding(f"svc.{svc['name']}", "warn", f"{svc['name']} only answers on https{where}",
                               f"{ip}:{svc['port']} replied that it needs https, so Lab Doctor can't check it over plain http.",
                               "The app uses https on this port.",
                               "Settings → Services: tick https next to its port, then Save services."))
        elif code >= 500:
            out.append(finding(f"svc.{svc['name']}", "warn", f"{svc['name']} answers with an error (HTTP {code}){where}",
                               f"{ip}:{svc['port']} is reachable, but the app reports a problem of its own.",
                               "The app is still starting, or something it needs (its database, a shared folder, another app) isn't working.",
                               "Wait a few minutes if it was just started. Otherwise check the app's own log, then restart it."))
        else:
            out.append(finding(f"svc.{svc['name']}", "ok", f"{svc['name']} answering{where}"))
    return out


def check_arr_health(addrs):
    out = []
    for name in ARR_APIS:
        if name not in addrs or not SECRETS.get(ARR_APIS[name][0]):
            continue
        try:
            items = arr_get(name, addrs[name], "/health")
        except urllib.error.HTTPError as e:
            out.append(finding(f"arr.{name}.key", "warn", f"{name} refused Lab Doctor's API key (HTTP {e.code})",
                               fix=f"Save the key again: Settings → Integrations → {name}"))
            continue
        except Exception:
            continue  # not answering is already reported by the service check
        for item in items:
            level = "warn" if item.get("type") == "error" else "info"
            msg = item.get("message", "")
            hint = ""
            if "root folder" in msg.lower() or "remote path" in msg.lower() or "download client" in msg.lower():
                hint = "Usually a NAS share mounted on the node is stale, or not passed into the container."
            out.append(finding(f"arr.{name}.{item.get('source')}", level, f"{name}: {msg}",
                               f"Reported on {name}'s Health page ({item.get('source')}).", hint,
                               "See the share and container-folder findings; fix those first."))
        if not items:
            out.append(finding(f"arr.{name}.ok", "ok", f"{name} Health page is clean"))
    return out


def gh_latest(repo):
    data = get_json(f"https://api.github.com/repos/{repo}/releases/latest", timeout=10)
    return data["tag_name"].lstrip("v"), data.get("html_url", f"https://github.com/{repo}/releases")


def qbit_version(addr):
    session = qbit_login(addr)
    if session is None:
        return None
    return qbit_get(session, "/api/v2/app/version").decode().strip().lstrip("v")


def qbit_latest():
    tags = get_json("https://api.github.com/repos/qbittorrent/qBittorrent/tags?per_page=50", timeout=10)
    versions = [t["name"].replace("release-", "") for t in tags
                if t["name"].startswith("release-") and re.fullmatch(r"release-[\d.]+", t["name"])]
    best = max(versions, key=vtuple)
    return best, "https://www.qbittorrent.org/news"


def is_pihole(name):
    return name.lower().replace("-", "").replace(" ", "") == "pihole"


def pihole_versions(base):
    """Pi-hole 6 reports its own parts (core, web, FTL) and the newest of each, without a password."""
    v = get_json(f"{base}/api/info/version")["version"]
    parts = {}
    for key in ("core", "web", "ftl"):
        local = str(((v.get(key) or {}).get("local") or {}).get("version") or "").lstrip("v")
        remote = str(((v.get(key) or {}).get("remote") or {}).get("version") or "").lstrip("v")
        if local:
            parts[key] = (local, remote)
    if "core" not in parts:
        raise ValueError("Pi-hole did not report its version")
    cur, newest = parts["core"]
    if newest and vtuple(newest) > vtuple(cur):
        latest = newest
    elif any(r and vtuple(r) > vtuple(l) for l, r in parts.values()):
        latest = "newer"                      # only the web interface or FTL has an update
    else:
        latest = None
    return cur, latest, "https://github.com/pi-hole/pi-hole/releases"


def installed_and_latest(name, addr):
    """Returns (installed, latest, link) or raises. latest None = app says it is current."""
    ip, port = addr
    scheme = next((s.get("scheme") or "http" for s in CFG.get("services", []) if s.get("name") == name), "http")
    base = f"{scheme}://{ip}:{port}"
    if name == "Jellyfin":
        cur = get_json(f"{base}/System/Info/Public")["Version"]
        return (cur, *gh_latest("jellyfin/jellyfin"))
    if name == "Plex":
        cur = get_json(f"{base}/identity")["MediaContainer"]["version"]
        latest = get_json("https://plex.tv/api/downloads/5.json", timeout=10)["computer"]["Linux"]["version"]
        return cur, latest, "https://forums.plex.tv/t/plex-media-server/30447"
    if name == "Seerr":
        st = get_json(f"{base}/api/v1/status")
        return st["version"], (None if not st.get("updateAvailable") else "newer"), "https://github.com/seerr-team/seerr/releases"
    if name == "Immich":
        v = get_json(f"{base}/api/server/version")
        return (f"{v['major']}.{v['minor']}.{v['patch']}", *gh_latest("immich-app/immich"))
    if name == "Open WebUI":
        cur = get_json(f"{base}/api/version")["version"]
        return (cur, *gh_latest("open-webui/open-webui"))
    if is_pihole(name):
        return pihole_versions(base)
    if name == "Portainer":
        cur = get_json(f"{base}/api/system/status")["Version"]     # answers without a login
        return (cur, *gh_latest("portainer/portainer"))
    if name in ARR_APIS:
        if not SECRETS.get(ARR_APIS[name][0]):
            return None
        status = arr_get(name, addr, "/system/status")
        updates = arr_get(name, addr, "/update") or []
        newer = [u for u in updates if not u.get("installed") and vtuple(u.get("version")) > vtuple(status["version"])]
        latest = max((u["version"] for u in newer), key=vtuple) if newer else None
        return status["version"], latest, f"https://github.com/{name}/{name}/releases"
    if name == "qBittorrent":
        cur = qbit_version(addr)
        return None if cur is None else (cur, *qbit_latest())
    return None


def github_api(path, raw=False):
    token = SECRETS.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"https://api.github.com{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as r:
        body = r.read().decode()
    return body if raw else json.loads(body)


def changelog_since(text, current):
    """Sections of CHANGELOG.md newer than the running version, as short lines."""
    lines, keep = [], False
    for line in text.splitlines():
        m = re.match(r"##\s+([\d.]+)", line)
        if m:
            keep = vtuple(m.group(1)) > vtuple(current)
            if keep:
                lines.append(f"{m.group(1)}:")
            continue
        if keep and line.strip().startswith("- "):
            lines.append("  " + line.strip().replace("**", "").replace("`", ""))   # plain text: the page shows no Markdown
    return "\n".join(lines)


def check_self_version():
    repo = CFG.get("repo", DEFAULT_REPO)
    if not repo:
        return []
    try:
        tags = github_api(f"/repos/{repo}/tags?per_page=100")   # a public repo needs no token
    except urllib.error.HTTPError as e:
        if not SECRETS.get("GITHUB_TOKEN") and e.code in (401, 403, 404):
            return [finding("ver.self", "info", f"Lab Doctor {VERSION}: own update check off",
                            f"GitHub did not show {repo} without a token (private repo, or too many checks for now).",
                            fix="For a private copy: Settings → Integrations → GitHub")]
        hint = "Token expired or wrong" if e.code in (401, 403) else "Repo not found or token has no access to it"
        return [finding("ver.self", "warn", f"Lab Doctor update check refused by GitHub (HTTP {e.code})",
                        hint + ".", fix="Make a new fine-grained token and run: set-secret.sh github")]
    versions = [t["name"].lstrip("v") for t in tags if re.fullmatch(r"v?\d+\.\d+\.\d+", t["name"])]
    if not versions:
        return [finding("ver.self", "info", f"Lab Doctor {VERSION}: no release tags in the repo yet")]
    latest = max(versions, key=vtuple)
    if vtuple(latest) <= vtuple(VERSION):
        return [finding("ver.self", "ok", f"Lab Doctor {VERSION} is the latest")]
    try:
        notes = changelog_since(github_api(f"/repos/{repo}/contents/CHANGELOG.md?ref=v{latest}", raw=True), VERSION)
    except Exception:
        notes = ""
    f = finding("ver.self", "update", f"Lab Doctor {VERSION} → {latest} available",
                notes or "See CHANGELOG.md in the repo.",
                fix="Tap ⬆ Update Lab Doctor below (needs the Settings password). You see what changed first, and can roll back.")
    f["link"] = f"https://github.com/{repo}/blob/v{latest}/CHANGELOG.md"
    return [f]


def check_versions(pve):
    out = []
    try:
        out += check_self_version()
    except Exception as e:
        out.append(finding("ver.self", "info", "Lab Doctor update check failed", scrub(e)))
    try:
        out += check_this_machine()
    except Exception as e:
        out.append(finding("ver.host", "info", "This machine's updates not checked", scrub(e)))
    addrs = service_addresses(pve)
    pihole_ip = (CFG.get("pihole") or {}).get("ip")
    if pihole_ip and not any(is_pihole(n) for n in addrs):
        addrs["Pi-hole"] = (pihole_ip, 80)           # set in Settings → Pi-hole without being a service
    for name, addr in addrs.items():
        try:
            res = installed_and_latest(name, addr)
        except Exception as e:
            out.append(finding(f"ver.{name}", "info", f"{name}: version not checked", scrub(e)))
            continue
        if res is None:
            continue
        cur, latest, link = res
        if latest and (latest == "newer" or vtuple(latest) > vtuple(cur)):
            shown = "a newer version" if latest == "newer" else latest
            f = finding(f"ver.{name}", "update", f"{name} {cur} → {shown} available",
                        "Read the release notes for breaking changes before updating.",
                        fix="Update it yourself when convenient; Lab Doctor never updates anything.")
            f.update(link=link, app=name, installed=str(cur), latest=str(shown))
            out.append(f)
        else:
            f = finding(f"ver.{name}", "ok", f"{name} {cur} is the latest")
            f.update(link=link, app=name, installed=str(cur), latest=str(cur))
            out.append(f)
    return out


HOST_PATHS = {"lists": "/var/lib/apt/lists", "boot": "/boot", "debian": "/etc/debian_version",
              "reboot": "/run/reboot-required", "uu": "/var/lib/dpkg/info/unattended-upgrades.list"}
LISTS_OLD_DAYS = 7


def _host_run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def check_this_machine(paths=None, run=None, now=None):
    """1.1.0: the Debian system Lab Doctor itself runs on. Read only, no root: updates waiting (and which are
    security fixes), when it last looked for updates, a restart still needed, automatic security updates on or off.
    Lab Doctor never installs anything here; each finding says how to do it."""
    p = dict(HOST_PATHS, **(paths or {}))
    run = run or _host_run
    now = now or time.time()
    if not os.path.isdir(p["lists"]):
        return []                                   # not Debian/apt: nothing to say
    try:
        with open(p["debian"]) as fh:
            name = "Debian " + fh.read().strip()
    except OSError:
        name = "This machine"
    root_steps = "Log in to this machine as root (su -), then run: apt update, then: apt upgrade."
    out = []
    stamps = [os.path.getmtime(os.path.join(p["lists"], f)) for f in os.listdir(p["lists"])
              if f not in ("lock", "partial", "auxfiles") and os.path.isfile(os.path.join(p["lists"], f))]
    days = int((now - max(stamps)) // 86400) if stamps else None
    pending = [ln for ln in run(["apt", "list", "--upgradable"]).splitlines() if "/" in ln and "[upgradable" in ln]
    security = [ln for ln in pending if "-security" in ln.split(" ")[0]]
    if days is None or days >= LISTS_OLD_DAYS:
        out.append(finding("ver.host.lists", "update",
                           f"This machine hasn't looked for updates in {days} days" if days is not None
                           else "This machine has never looked for updates",
                           f"{name}. Lab Doctor's own computer can't know which fixes are waiting until it looks.",
                           fix=root_steps))
    if security:
        out.append(finding("ver.host.security", "update", f"This machine: {len(security)} security update{'s' if len(security) != 1 else ''} waiting",
                           f"{name}. " + ", ".join(ln.split("/")[0] for ln in security[:6]) + ("…" if len(security) > 6 else ""),
                           fix=root_steps))
    elif pending:
        out.append(finding("ver.host.updates", "update", f"This machine: {len(pending)} update{'s' if len(pending) != 1 else ''} waiting",
                           f"{name}. " + ", ".join(ln.split("/")[0] for ln in pending[:6]) + ("…" if len(pending) > 6 else ""),
                           fix=root_steps))
    running = os.uname().release if run is _host_run else run(["uname", "-r"]).strip()
    kernels = [f for f in os.listdir(p["boot"]) if f.startswith("vmlinuz-")] if os.path.isdir(p["boot"]) else []
    newest = max(kernels, key=lambda f: os.path.getmtime(os.path.join(p["boot"], f)), default=None)
    if os.path.exists(p["reboot"]) or (newest and running and newest != f"vmlinuz-{running}"):
        out.append(finding("ver.host.restart", "update", "This machine needs a restart to finish an update",
                           f"{name}. A newer system core (kernel) is installed but not running yet.",
                           fix="Restart this machine when convenient: Lab Doctor is off for about 2 minutes, then starts by itself."))
    auto = os.path.exists(p["uu"]) and re.search(r'APT::Periodic::Unattended-Upgrade\s+"1"', run(["apt-config", "dump"]))
    if not auto:
        out.append(finding("ver.host.auto", "info", "This machine: automatic security updates are off",
                           f"{name}. Debian can install security fixes by itself every day (never a new Debian version).",
                           fix="As root: apt install unattended-upgrades, then: dpkg-reconfigure -plow unattended-upgrades, and answer Yes."))
    if not out:
        out.append(finding("ver.host.ok", "ok", f"This machine ({name}) is up to date, with automatic security updates on"))
    return out


def check_node_updates(pve):
    """Every run: Proxmox's own list of waiting package updates (no internet; it is a local read)."""
    out = []
    if pve is None:
        return out
    for n in pve.get("/cluster/resources?type=node"):
        if n.get("status") != "online":
            continue
        try:
            pkgs = pve.get(f"/nodes/{n['node']}/apt/update")
        except Exception:
            continue
        if pkgs:
            pve_pkgs = [p["Package"] for p in pkgs if p.get("Package", "").startswith(("pve-", "proxmox-"))]
            detail = f"{len(pve_pkgs)} of them Proxmox packages." if pve_pkgs else ""
            out.append(finding(f"ver.node.{n['node']}", "update", f"{n['node']}: {len(pkgs)} package updates waiting",
                               detail, fix=f"Proxmox → {n['node']} → Updates → Refresh, then Upgrade."))
    return out


def cached_versions(pve, force=False):
    if force or time.time() - VERSION_CACHE["at"] > CFG.get("version_interval_seconds", 21600) or not VERSION_CACHE["findings"]:
        VERSION_CACHE["findings"] = check_versions(pve)
        VERSION_CACHE["at"] = time.time()
    return VERSION_CACHE["findings"]


NODE_DIR = os.path.join(DATA_DIR, "nodes")


REPORTER_VERSION = "2"


REPORTER_FILE = os.path.join(BASE, "reporter", "labdoctor-reporter.py")


OLD_SMB = ("1.0", "2.0", "2.1")


STUCK_SIGNS = re.compile(r"tcon failed|rc ?= ?-13|has not responded|reconnect|Send error|timed out", re.I)


def ensure_report_token():
    if not SECRETS.get("NODE_REPORT_TOKEN"):
        import secrets as _s
        save_secret("NODE_REPORT_TOKEN", "nr-" + _s.token_hex(16))
    return SECRETS["NODE_REPORT_TOKEN"]


def save_node_report(data):
    node = re.sub(r"[^A-Za-z0-9_.-]", "", str(data.get("node", "")))[:40]
    if not node:
        raise ValueError("report has no node name")
    data["received_at"] = time.time()
    os.makedirs(NODE_DIR, exist_ok=True)
    tmp = os.path.join(NODE_DIR, node + ".json.new")
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, os.path.join(NODE_DIR, node + ".json"))
    return node


def load_node_reports():
    reports = {}
    if os.path.isdir(NODE_DIR):
        for name in os.listdir(NODE_DIR):
            if name.endswith(".json"):
                try:
                    with open(os.path.join(NODE_DIR, name)) as f:
                        reports[name[:-5]] = json.load(f)
                except Exception:
                    pass
    return reports


def installer_script():
    with open(REPORTER_FILE) as f:
        code = f.read()
    url = page_url() + "/api/node-report"
    return f"""#!/bin/sh
# Lab Doctor node reporter installer - a Lab Next Door project.
# Installs a read-only reporter that sends this node's share status to Lab Doctor every 2 minutes.
# Remove later with:  systemctl disable --now labdoctor-reporter.timer; rm -rf /usr/local/lib/labdoctor /etc/labdoctor-reporter.conf /etc/systemd/system/labdoctor-reporter.*
set -e
[ "$(id -u)" = 0 ] || {{ echo "Please run this as root (Proxmox web shell)."; exit 1; }}
mkdir -p /usr/local/lib/labdoctor
cat > /usr/local/lib/labdoctor/labdoctor-reporter.py <<'LABDOCTOR_EOF'
{code}LABDOCTOR_EOF
chmod 755 /usr/local/lib/labdoctor/labdoctor-reporter.py
umask 077
printf 'URL={url}\\nTOKEN={ensure_report_token()}\\n' > /etc/labdoctor-reporter.conf
chmod 600 /etc/labdoctor-reporter.conf
cat > /etc/systemd/system/labdoctor-reporter.service <<'LABDOCTOR_EOF'
[Unit]
Description=Lab Doctor node reporter (read-only)
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /usr/local/lib/labdoctor/labdoctor-reporter.py
TimeoutStartSec=120
Nice=10
LABDOCTOR_EOF
cat > /etc/systemd/system/labdoctor-reporter.timer <<'LABDOCTOR_EOF'
[Unit]
Description=Run the Lab Doctor node reporter every 2 minutes
[Timer]
OnBootSec=90
OnUnitActiveSec=120
AccuracySec=15
[Install]
WantedBy=timers.target
LABDOCTOR_EOF
systemctl daemon-reload
systemctl enable --now labdoctor-reporter.timer >/dev/null
systemctl start labdoctor-reporter.service && echo "Lab Doctor reporter installed on $(hostname) - first report sent." || echo "Installed, but the first report failed: check that Lab Doctor ({url}) is reachable."
"""


def check_node_reports(pve):
    if not CFG.get("node_reporters_enabled", False):
        return []           # experimental and off unless switched on in Settings: no notes, no install reminders
    out = []
    reports = load_node_reports()
    online = []
    if pve is not None:
        online = [n["node"] for n in pve.get("/cluster/resources?type=node") if n.get("status") == "online"]
    stale_after = CFG.get("reporter_stale_minutes", 10) * 60
    install = f"curl -fsS {page_url()}/reporter/install.sh | sh"
    missing = [n for n in online if n not in reports]
    if missing:
        out.append(finding("reporter.missing", "info", f"Node reporter not installed on {', '.join(missing)}",
                           "Without it, Lab Doctor cannot see stuck shares or containers that lost their folders.",
                           fix=f"In each node's Proxmox shell (as root), run:\n{install}"))
    for node, rep in sorted(reports.items()):
        age = time.time() - rep.get("received_at", 0)
        if node in online and age > stale_after:
            out.append(finding(f"reporter.silent.{node}", "warn", f"{node}: node reporter silent for {age / 60:.0f} min",
                               cause="The reporter timer stopped, or the node cannot reach Lab Doctor.",
                               fix=f"In {node}'s shell: systemctl status labdoctor-reporter.timer"))
            continue
        if online and node not in online:
            continue  # node offline is reported by the cluster check
        kernel = rep.get("kernel", [])
        kernel_bad = [l for l in kernel if STUCK_SIGNS.search(l)]
        users = {}
        for c in rep.get("containers", []):
            users.setdefault(c["share"], []).append(c)
        node_ok = True
        for s in rep.get("shares", []):
            target, status = s["target"], s["status"]
            where = f"{s.get('server') or '?'}{s.get('share') or ''}"
            cts = users.get(target, [])
            ct_names = ", ".join(f"{c['vmid']} {c['name']}" for c in cts) or "none found"
            if status == "timeout" or status.startswith("error"):
                node_ok = False
                stop = ", ".join(c["name"] for c in cts) or "the containers that use it"
                out.append(finding(
                    f"mount.{node}.{target}", "crit", f"{node}: share {target} is stuck",
                    f"{where} → {status}. Containers using it: {ct_names}."
                    + (f"\nKernel: {kernel_bad[-1][-160:]}" if kernel_bad else ""),
                    "Stale SMB connection after the NAS dropped" if kernel_bad
                    else "The NAS is unreachable or the mount is stale.",
                    f"1. Proxmox: stop {stop}.\n2. In {node}'s shell: umount -l {target} && mount {target}\n"
                    f"3. Start the containers again. Lab Doctor confirms within 2 minutes."))
            elif not s.get("mounted") and s.get("in_fstab"):
                node_ok = False
                out.append(finding(f"mount.{node}.{target}", "warn", f"{node}: share {target} is not mounted",
                                   f"Listed in /etc/fstab but not mounted (folder {status}).",
                                   "The NAS was down at boot, or the mount failed.",
                                   f"In {node}'s shell: mount {target}"))
            elif s.get("type") in ("cifs", "smb3") and s.get("vers") in OLD_SMB:
                if s["vers"] == "1.0":
                    out.append(finding(f"smbver.{node}.{target}", "info", f"{node}: {target} uses SMB 1.0 ({s.get('server')})",
                                       "Very old NAS devices often speak only SMB 1.0.",
                                       "SMB 1.0 is slow, insecure and reconnects badly, but may be the only version the NAS offers.",
                                       f"Test first: in {node}'s shell, mount the share once by hand with vers=2.0. "
                                       "If the NAS refuses, keep 1.0 and plan to retire or replace that NAS."))
                else:
                    out.append(finding(f"smbver.{node}.{target}", "warn", f"{node}: {target} uses old SMB {s['vers']}",
                                       "SMB 2.1 can fail to reconnect after the NAS drops for a moment.",
                                       "Old protocol fails to reconnect.",
                                       f"In {node}'s /etc/fstab, change vers={s['vers']} to vers=3.0, then remount."))
        if rep.get("reporter_version") != REPORTER_VERSION:
            out.append(finding(f"reporter.old.{node}", "info", f"{node}: node reporter needs an update",
                               f"Installed version {rep.get('reporter_version')}, current {REPORTER_VERSION}.",
                               fix=f"In {node}'s Proxmox shell, run the install line again:\n{install}"))
        for c in rep.get("containers", []):
            host = next((s for s in rep.get("shares", []) if s["target"] == c["share"]), {})
            if host.get("status") != "ok" or c["status"] == "ok":
                continue
            node_ok = False
            download = "qbittorrent" in c["name"].lower() or "download" in c["ct_path"].lower()
            out.append(finding(
                f"ct.{node}.{c['vmid']}.{c['mp']}", "crit" if download else "warn",
                f"CT {c['vmid']} {c['name']} can't see {c['ct_path']}",
                f"The share is fine on {node} ({c['host_path']}), but inside the container it is {c['status']}.",
                "The container started before the share came back." + (
                    " Downloads would fill the node's small local disk." if download else ""),
                f"Restart CT {c['vmid']} ({c['name']}) in Proxmox." + (
                    " Until then, pause downloads in qBittorrent." if download else "")))
        if kernel_bad and node_ok:
            out.append(finding(f"kernel.{node}", "info", f"{node}: recent share errors in the kernel log",
                               kernel_bad[-1][-200:], "A short NAS or network hiccup that recovered by itself."))
        if node_ok and rep.get("shares"):
            out.append(finding(f"mount.{node}.ok", "ok",
                               f"{node}: {len(rep['shares'])} share(s) answering"
                               + (f", {len(rep.get('containers', []))} container folder(s) visible" if rep.get("containers") else "")))
    return out


def node_report_status():
    reports = load_node_reports()
    return [{"node": n, "age": time.time() - r.get("received_at", 0), "shares": len(r.get("shares", [])),
             "containers": len(r.get("containers", []))} for n, r in sorted(reports.items())]
