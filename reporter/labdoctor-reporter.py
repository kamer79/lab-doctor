#!/usr/bin/env python3
"""Lab Doctor node reporter - a Lab Next Door project.

Runs on a Proxmox node every 2 minutes (systemd timer, as root because the kernel log
and container checks need it). It only LOOKS: it lists network shares, tests that they
answer, reads recent CIFS/NFS kernel messages, and checks that containers still see their
shared folders. It then sends that report to Lab Doctor.

It never reads mount options, credentials files or passwords, and it changes nothing.
"""
import json
import os
import re
import socket
import subprocess
import time
import urllib.request

CONF_FILE = "/etc/labdoctor-reporter.conf"
NET_TYPES = ("cifs", "smb3", "nfs", "nfs4")
KERNEL_PATTERNS = re.compile(
    r"CIFS|cifs|SMB|smb2|smb3|nfs: server|NFS:|tcon|has not responded|reconnect", re.I)


def load_conf():
    conf = {}
    with open(CONF_FILE) as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                conf[k.strip()] = v.strip()
    return conf


def probe(path, seconds=6):
    """'ok' (has files), 'empty', 'timeout' or 'error: ...'. Never writes anything."""
    try:
        r = subprocess.run(["timeout", "-s", "KILL", str(seconds), "ls", "-A", path],
                           capture_output=True, text=True, timeout=seconds + 3)
    except subprocess.TimeoutExpired:
        return "timeout", 0
    if r.returncode in (124, 137, -9):
        return "timeout", 0
    if r.returncode != 0:
        reason = (r.stderr.strip().split(":")[-1].strip() or "unreadable")[:60]
        return "error: " + reason, 0
    count = len([x for x in r.stdout.splitlines() if x.strip()])
    return ("ok" if count else "empty"), count


def unescape(path):
    return path.replace("\\040", " ")


def net_mounts():
    """target -> {type, server, share, vers} from /proc/mounts (options are NOT kept, only vers)."""
    out = {}
    with open("/proc/mounts") as f:
        for line in f:
            parts = line.split()
            if len(parts) < 4 or parts[2] not in NET_TYPES:
                continue
            src, target, typ, opts = parts[0], unescape(parts[1]), parts[2], parts[3]
            vers = re.search(r"(?:^|,)vers=([\d.]+)", opts)
            if src.startswith("//"):
                server, _, share = src[2:].partition("/")
            else:
                server, _, share = src.partition(":")
            out[target] = {"type": typ, "server": server, "share": "/" + share.lstrip("/"),
                           "vers": vers.group(1) if vers else None}
    return out


def fstab_net_targets():
    """Network shares listed in /etc/fstab: only source, target and type are read."""
    targets = {}
    try:
        with open("/etc/fstab") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                if len(parts) >= 3 and parts[2] in NET_TYPES:
                    targets[unescape(parts[1])] = parts[2]
    except OSError:
        pass
    return targets


def kernel_messages(minutes=10):
    try:
        text = subprocess.run(["journalctl", "-k", "--since", f"-{minutes} min", "-o", "short-iso", "--no-pager"],
                              capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return []
    lines = [l for l in text.splitlines() if KERNEL_PATTERNS.search(l)]
    return lines[-20:]


def containers(share_targets):
    """Running containers whose bind mounts come from a network share: can they still see it?"""
    out = []
    try:
        listing = subprocess.run(["pct", "list"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return out
    for line in listing.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2 or parts[1] != "running":
            continue
        vmid = parts[0]
        name = parts[-1] if len(parts) >= 3 else vmid
        try:
            with open(f"/etc/pve/lxc/{vmid}.conf") as f:
                conf = f.read().split("\n[")[0]
        except OSError:
            continue
        for m in re.finditer(r"^(mp\d+):\s*([^,\n]+),(?:.*,)?mp=([^,\n]+)", conf, re.M):
            key, host_path, ct_path = (x.strip() for x in m.groups())
            share = next((t for t in share_targets if host_path == t or host_path.startswith(t.rstrip("/") + "/")), None)
            if not share:
                continue
            try:
                r = subprocess.run(["timeout", "-s", "KILL", "8", "pct", "exec", vmid, "--", "ls", "-A", ct_path],
                                   capture_output=True, text=True, timeout=12)
                if r.returncode in (124, 137, -9):
                    status, count = "timeout", 0
                elif r.returncode != 0:
                    status, count = "error: " + (r.stderr.strip().split(":")[-1].strip() or "unreadable")[:60], 0
                else:
                    count = len([x for x in r.stdout.splitlines() if x.strip()])
                    status = "ok" if count else "empty"
            except subprocess.TimeoutExpired:
                status, count = "timeout", 0
            out.append({"vmid": vmid, "name": name, "mp": key, "host_path": host_path, "ct_path": ct_path,
                        "share": share, "status": status, "entries": count})
    return out


def build_report():
    fstab = fstab_net_targets()
    before = net_mounts()
    shares = []
    for target in sorted(set(fstab) | set(before)):
        status, count = probe(target)  # also wakes up automount shares
        shares.append({"target": target, "in_fstab": target in fstab, "status": status, "entries": count})
    after = net_mounts()
    for s in shares:
        info = after.get(s["target"]) or before.get(s["target"])
        s["mounted"] = info is not None
        s.update(info or {"type": fstab.get(s["target"]), "server": None, "share": None, "vers": None})
    report = {
        "node": socket.gethostname(),
        "sent_at": time.time(),
        "reporter_version": "2",
        "shares": shares,
        "kernel": kernel_messages(),
        "containers": containers([s["target"] for s in shares if s["mounted"]]),
    }
    return report


def main():
    conf = load_conf()
    report = build_report()
    body = json.dumps(report).encode()
    req = urllib.request.Request(conf["URL"], data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-Report-Token": conf["TOKEN"]})
    with urllib.request.urlopen(req, timeout=15) as r:
        r.read()


if __name__ == "__main__":
    if os.environ.get("LABDOCTOR_DRY_RUN"):
        print(json.dumps(build_report(), indent=2))
    else:
        main()
