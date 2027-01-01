"""1.10.0: restart the machine Lab Doctor runs on, from the page, after approval.

Two ways, picked by itself:
  - Lab Doctor runs in a Proxmox guest: the power-only Proxmox token restarts that guest.
  - Lab Doctor runs on its own machine: the system restarts itself (systemctl reboot). A normal user may do
    that only after allow-restart.sh gave the permission once, as root.
If this machine is the cluster's tie-breaker (QDevice), it refuses while the restart would cost the cluster its votes.
"""
import glob
import json
import os
import re
import subprocess
import time

from .core import DATA_DIR, audit, scrub

MARK_FILE = os.path.join(DATA_DIR, "restart_pending.json")
PROC = "/proc"
SYS_NET = "/sys/class/net"
MAC = re.compile(r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})")


def _run_cmd(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


RUN = _run_cmd               # tests replace this
STATUS = {}                  # 1.11.0: the latest answer of action(), for Settings → Access
IS_ROOT = lambda: os.geteuid() == 0     # noqa: E731 - tests replace this too


def system_can_restart():
    """True when this user may restart the machine without a password (asks the system, changes nothing)."""
    code, out = RUN(["busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                     "org.freedesktop.login1.Manager", "CanReboot"])
    return code == 0 and '"yes"' in out


def qdevice_here():
    """True when this machine is a Proxmox cluster's tie-breaker (runs corosync-qnetd)."""
    for f in glob.glob(os.path.join(PROC, "[0-9]*", "comm")):
        try:
            with open(f) as fh:
                if fh.read().strip() == "corosync-qnetd":
                    return True
        except OSError:
            continue
    return False


def votes_after(status):
    """(safe, text): would the cluster keep its votes without the tie-breaker? status = Proxmox /cluster/status."""
    nodes = [x for x in status if x.get("type") == "node"]
    n = len(nodes)
    if not n:
        return False, "Proxmox didn't list the cluster's nodes"
    online = sum(1 for x in nodes if x.get("online"))
    tie = 1 if n % 2 == 0 else max(1, n - 1)          # the vote(s) a Proxmox QDevice gives
    need = (n + tie) // 2 + 1
    text = f"{online} of {n} nodes are on; without this tie-breaker the cluster has {online} of {n + tie} votes and needs {need}"
    return online >= need, text


def own_macs():
    out = set()
    for f in glob.glob(os.path.join(SYS_NET, "*", "address")):
        if os.path.basename(os.path.dirname(f)) == "lo":
            continue
        try:
            with open(f) as fh:
                mac = fh.read().strip().lower()
        except OSError:
            continue
        if mac and mac != "00:00:00:00:00:00":
            out.add(mac)
    return out


def own_guest(pve, guests, me):
    """The Proxmox guest Lab Doctor runs in: its address is listed for the guest and a network card matches."""
    if not (pve and me):
        return None
    macs = own_macs()
    for g in guests:
        if me not in (g.get("ips") or []) or g.get("type") not in ("lxc", "qemu"):
            continue
        conf = pve.get(f"/nodes/{g['node']}/{g['type']}/{int(g['vmid'])}/config")
        cards = {m.lower() for k, v in conf.items() if re.fullmatch(r"net\d+", k) for m in MAC.findall(str(v))}
        if cards & macs:
            return {"node": g["node"], "kind": g["type"], "vmid": int(g["vmid"]), "name": g.get("name", "")}
    return None


def action(pve, guests, me, power_token):
    """The restart recipe for the 'needs a restart' notice, or None with the reason no button can be offered."""
    try:
        g = own_guest(pve, guests, me)
    except Exception:
        g = None
    if g:
        if not power_token:
            return None, "power"
        return {"recipe": "host.restart", "how": "guest", **g}, ""
    if IS_ROOT() or system_can_restart():
        return {"recipe": "host.restart", "how": "system"}, ""
    return None, "permission"


def boot_time():
    try:
        with open(os.path.join(PROC, "stat")) as f:
            for line in f:
                if line.startswith("btime "):
                    return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return 0


def mark(info):
    tmp = MARK_FILE + ".new"
    with open(tmp, "w") as f:
        json.dump(info, f)
    os.replace(tmp, MARK_FILE)


def pending():
    try:
        with open(MARK_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def clear():
    try:
        os.remove(MARK_FILE)
    except OSError:
        pass


def after_start(now=None):
    """Once at start-up: if Lab Doctor asked for a restart, say whether the machine really restarted.
    Returns (ok, text, info) or None when no restart was asked."""
    info = pending()
    if not info:
        return None
    now = now or time.time()
    clear()
    at = float(info.get("at", 0))
    if boot_time() >= at - 5:
        took = max(0, int(now - at))
        text = f"The machine restarted and Lab Doctor is back after about {max(1, round(took / 60))} min"
        ok = True
    else:
        text = "Lab Doctor started again, but the machine itself did not restart"
        ok = False
    audit("fix.verified" if ok else "fix.unverified", title=("Restart done: " if ok else "Restart not confirmed: ") + text,
          finding=info.get("fid", "ver.host.restart"), by=info.get("by", ""))
    return ok, scrub(text), info
