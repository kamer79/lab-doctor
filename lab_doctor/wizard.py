"""The first-run setup wizard: connect Proxmox safely, then suggest services, network checks and alerts.

The wizard only READS Proxmox. It changes Lab Doctor's own config.json and secrets.env, through the same
validation as Settings, and every step is written to the audit log (never a secret value).

Trust: before any token is sent, the wizard shows the certificate fingerprint of the first node so you can
compare it with the one in the Proxmox web UI. The other nodes' certificates are then read from the API
(over that trusted connection) instead of being trusted blindly on first contact."""
import hashlib
import ipaddress
import json
import os
import socket
import ssl
import struct
import threading
import urllib.error
import urllib.request

from .core import CFG, LAN_CTX, SECRETS, audit, save_secret, scrub
from .security import CA_FILE, PIN_CHANGED, PIN_LOCK, PVE_OPENER, load_pins, save_pins


# Apps the wizard recognises by guest name: (name, words in the guest name, port, health path)
CATALOG = [
    ("Sonarr", ("sonarr",), 8989, ""),
    ("Radarr", ("radarr",), 7878, ""),
    ("Prowlarr", ("prowlarr",), 9696, ""),
    ("Lidarr", ("lidarr",), 8686, ""),
    ("Bazarr", ("bazarr",), 6767, ""),
    ("qBittorrent", ("qbittorrent", "qbit"), 8090, ""),
    ("Jellyfin", ("jellyfin",), 8096, "/health"),
    ("Plex", ("plex",), 32400, "/identity"),
    ("Emby", ("emby",), 8096, ""),
    ("Jellyseerr", ("jellyseerr", "seerr", "overseerr"), 5055, ""),
    ("Immich", ("immich",), 2283, ""),
    ("Nextcloud", ("nextcloud",), 80, ""),
    ("Home Assistant", ("homeassistant", "home-assistant", "haos"), 8123, ""),
    ("Open WebUI", ("openwebui", "open-webui"), 8080, ""),
    ("Ollama", ("ollama",), 11434, ""),
    ("Uptime Kuma", ("uptime-kuma", "uptimekuma", "kuma"), 3001, ""),
    ("Portainer", ("portainer",), 9443, ""),
    ("Paperless", ("paperless",), 8000, ""),
    ("Vaultwarden", ("vaultwarden",), 80, ""),
    ("Spoolman", ("spoolman",), 7912, ""),
    ("FlareSolverr", ("flaresolverr",), 8191, ""),
    ("Pi-hole", ("pihole", "pi-hole"), 80, "/admin/"),
    ("AdGuard Home", ("adguard",), 3000, ""),
]


HTTPS_APPS = {"Portainer"}      # their usual port speaks HTTPS only
HTTPS_PORTS = {443, 8443, 9443}  # ports that almost always mean https


PVE_PORT = 8006


def default_gateway():
    """The router this machine uses (from the kernel's routing table), or ''."""
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if len(p) > 2 and p[1] == "00000000" and int(p[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(p[2], 16)))
    except (OSError, ValueError):
        pass
    return ""


def colon_hex(fp):
    """'ab12…' -> 'AB:12:…', the way the Proxmox web UI shows fingerprints."""
    fp = fp.replace(":", "").upper()
    return ":".join(fp[i:i + 2] for i in range(0, len(fp), 2))


def plain_hex(fp):
    return str(fp).replace(":", "").strip().lower()


def connect_check_host(host):
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        raise ValueError("Give the IP address of one Proxmox node, e.g. 192.0.2.11")


def peek_fingerprint(host, port=PVE_PORT, timeout=6):
    """SHA-256 of the certificate a node presents. Connects with TLS only: no token, no request."""
    with socket.create_connection((host, port), timeout=timeout) as raw:
        with LAN_CTX.wrap_socket(raw, server_hostname=host) as s:
            return hashlib.sha256(s.getpeercert(binary_form=True)).hexdigest()


def _get(host, path, token_id, secret):
    req = urllib.request.Request(f"https://{host}:{PVE_PORT}/api2/json{path}",
                                 headers={"Authorization": f"PVEAPIToken={token_id}={secret}"})
    try:
        with PVE_OPENER.open(req, timeout=8) as r:
            return json.load(r)["data"]
    except urllib.error.HTTPError as e:
        e.close()                   # its connection would otherwise stay open
        raise


def _pin(host, fp, who, how):
    with PIN_LOCK:
        pins = load_pins()
        old = pins.get(host, "")
        pins[host] = fp
        save_pins(pins)
        PIN_CHANGED.pop(host, None)
    if old != fp:
        audit("pin.trusted", title=f"Proxmox certificate of {host} trusted ({how})", host=host,
              fingerprint=fp[:16], previous=old[:16], by=who)


def _node_fingerprint(certs):
    """The certificate a node serves: its own uploaded one if there is one, else the cluster-made one."""
    by_name = {c.get("filename"): c for c in certs or []}
    c = by_name.get("pveproxy-ssl.pem") or by_name.get("pve-ssl.pem")
    return plain_hex(c["fingerprint"]) if c and c.get("fingerprint") else ""


def connect_proxmox(host, token_id, secret, fingerprint, who):
    """Check the first node, the token and its rights, find the other nodes and save it all.
    Returns {"nodes": [...], "version": ...}. Raises ValueError with a readable message."""
    host, token_id, secret = str(host).strip(), str(token_id).strip(), str(secret).strip()
    connect_check_host(host)
    half = len(secret) // 2
    if len(secret) % 2 == 0 and len(secret) >= 16 and secret[:half] == secret[half:]:
        secret = secret[:half]                 # pasted twice (a real case: 72 characters instead of 36)
    if "!" not in token_id or "@" not in token_id or any(c in token_id + secret for c in " \n\r="):
        raise ValueError("The Token ID looks like root@pam!labdoctor, and the secret is the long code shown once")
    ca = os.path.exists(CA_FILE)
    if not ca:
        try:
            live = peek_fingerprint(host)
        except OSError as e:
            raise ValueError(f"Can't reach {host}:{PVE_PORT} ({e.__class__.__name__}). Is the address right?")
        if plain_hex(fingerprint) != live:
            raise ValueError("The certificate of that node is not the one you compared. Get the fingerprint again "
                             "and check it in the Proxmox web UI before connecting.")
        _pin(host, live, who, "compared in the setup wizard")
    try:
        version = _get(host, "/version", token_id, secret).get("version", "?")
        perms = _get(host, "/access/permissions", token_id, secret)
    except urllib.error.HTTPError as e:
        raise ValueError(f"Proxmox refused the token (HTTP {e.code}). Check the Token ID, the secret, and that "
                         "the token has the PVEAuditor role on path /")
    except (OSError, ssl.SSLError, ValueError) as e:
        raise ValueError(f"Could not talk to Proxmox: {scrub(e)}")
    privs = sorted({p for path in (perms or {}).values() for p in (path or {})})
    if not privs:
        raise ValueError("The token works but can see nothing. Give it the PVEAuditor role on path / "
                         "(Datacenter → Permissions → Add → API Token Permission).")
    extra = [p for p in privs if not p.endswith(".Audit")]
    if extra:
        raise ValueError("This token can change things (" + ", ".join(extra[:4]) + ("…" if len(extra) > 4 else "") +
                         "). Lab Doctor only needs to read: make a token with just the PVEAuditor role. "
                         "Nothing was saved.")
    try:
        status = _get(host, "/cluster/status", token_id, secret)
    except Exception:
        status = []
    nodes = [{"name": n.get("name", "?"), "ip": n.get("ip") or "", "online": bool(n.get("online"))}
             for n in status or [] if n.get("type") == "node"]
    hosts = [host]
    for n in nodes:
        ip = n["ip"]
        if not ip or ip in hosts:
            if ip == host:
                n["trust"] = "compared by you" if not ca else "cluster CA"
            continue
        hosts.append(ip)
        if ca:
            n["trust"] = "cluster CA"
            continue
        try:
            fp = _node_fingerprint(_get(host, f"/nodes/{n['name']}/certificates/info", token_id, secret))
        except Exception:
            fp = ""
        if fp:
            _pin(ip, fp, who, "read from Proxmox in the setup wizard")
            n["trust"] = "read from Proxmox"
        else:
            n["trust"] = "remembered on first contact"
    from .settings import apply_settings
    save_secret("PVE_TOKEN_ID", token_id)
    save_secret("PVE_TOKEN_SECRET", secret)
    SECRETS.update(PVE_TOKEN_ID=token_id, PVE_TOKEN_SECRET=secret)
    audit("secret.set", title="Proxmox (read-only token): PVE_TOKEN_ID, PVE_TOKEN_SECRET saved in the setup wizard",
          integration="proxmox", keys=["PVE_TOKEN_ID", "PVE_TOKEN_SECRET"], by=who)
    apply_settings({"pve_hosts": hosts}, who)
    audit("wizard.proxmox", title=f"Setup wizard: Proxmox {version} connected, {len(nodes) or 1} node(s)",
          nodes=[n["name"] for n in nodes], by=who)
    return {"version": version, "nodes": nodes or [{"name": host, "ip": host, "online": True, "trust": "compared by you"}],
            "hosts": hosts}


def _guest_ips(pve, guests):
    """IP of each running container (from Proxmox). VMs need the guest agent, so they are left for you to fill."""
    out = {}
    lock = threading.Lock()

    def one(g):
        try:
            for iface in pve.get(f"/nodes/{g['node']}/lxc/{g['vmid']}/interfaces") or []:
                ip = (iface.get("inet") or "").split("/")[0]
                if iface.get("name") != "lo" and ip:
                    with lock:
                        out[g["vmid"]] = ip
                    return
        except Exception:
            pass
    from concurrent.futures import ThreadPoolExecutor, wait
    running = [g for g in guests if g.get("type") == "lxc" and g.get("status") == "running"]
    pool = ThreadPoolExecutor(max_workers=6)     # a big lab must not start one thread per container
    try:
        wait([pool.submit(one, g) for g in running], timeout=30)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    with lock:
        return dict(out)


def _known(name):
    low = name.lower().replace("_", "-").replace(" ", "-")
    for app, words, port, path in CATALOG:
        if any(w in low for w in words):
            return app, port, path
    return None


def discover():
    """What Proxmox shows: nodes, guests, storages, plus suggestions for services, NAS, router and Pi-hole."""
    from .collectors import PVE
    pve = PVE()
    nodes = [{"name": n.get("node"), "online": n.get("status") == "online"} for n in pve.get("/cluster/resources?type=node")]
    guests = sorted(pve.get("/cluster/resources?type=vm"), key=lambda g: g.get("vmid", 0))
    ips = _guest_ips(pve, guests)
    try:
        storage_defs = pve.get("/storage")
    except Exception:
        storage_defs = []
    have = {s.get("name", "").lower() for s in CFG.get("services", [])}
    services, pihole = [], ""
    for g in guests:
        k = _known(g.get("name", ""))
        if not k:
            continue
        app, port, path = k
        ip = ips.get(g["vmid"], "")
        if app == "Pi-hole":
            pihole = pihole or ip
            continue
        if app.lower() in have or any(s["name"] == app for s in services):
            continue
        svc = {"name": app, "port": port, "guest": f"{g['vmid']} {g.get('name', '')}", "node": g.get("node", ""),
               "running": g.get("status") == "running", "tick": g.get("status") == "running"}
        if g.get("type") == "lxc":
            svc["match"] = g.get("name", "").lower()[:40]
        else:
            svc["ip"] = ""          # a VM: type its address
            svc["tick"] = False
        if path:
            svc["path"] = path
        if app == "Plex":
            svc["open"] = "/web"            # its check path (/identity) is a test page
        if app in HTTPS_APPS or port in HTTPS_PORTS:
            svc["scheme"] = "https"
        services.append(svc)
    nas = {}
    for s in storage_defs:
        server = s.get("server")
        if s.get("type") in ("cifs", "nfs", "pbs") and server:
            try:
                socket.inet_aton(server)
            except OSError:
                continue               # a name, not an address: add it by hand
            n = nas.setdefault(server, {"ip": server, "name": s["storage"][:40], "storages": []})
            n["storages"].append(f"{s['storage']} ({s['type']})")
    from .collectors import tcp_open
    from .diagnostics import NAS_PORTS
    for n in nas.values():         # a storage left over from a retired server is not suggested
        n["answers"] = any(tcp_open(n["ip"], p, timeout=2) for p in NAS_PORTS)
    return {
        "nodes": nodes,
        "guests": [{"vmid": g.get("vmid"), "name": g.get("name", ""), "type": "CT" if g.get("type") == "lxc" else "VM",
                    "node": g.get("node", ""), "running": g.get("status") == "running", "ip": ips.get(g.get("vmid"), "")}
                   for g in guests],
        "storages": [{"name": s.get("storage"), "type": s.get("type"), "shared": bool(s.get("shared"))} for s in storage_defs],
        "services": services,
        "have_services": [s.get("name") for s in CFG.get("services", [])],
        "nas": list(nas.values()),
        "router": CFG.get("router_ip") or default_gateway(),
        "pihole": (CFG.get("pihole") or {}).get("ip") or pihole,
    }


def add_services(items, who):
    """Add the ticked services to the ones already set (never removes any)."""
    from .settings import apply_settings
    current = list(CFG.get("services", []))
    names = {s["name"].lower() for s in current}
    new = []
    for s in items or []:
        name = str(s.get("name", "")).strip()
        if name and name.lower() not in names:
            names.add(name.lower())
            new.append({k: s[k] for k in ("name", "ip", "match", "port", "path", "open", "scheme") if s.get(k) not in (None, "")})
    if not new:
        return []
    apply_settings({"services": current + new}, who)
    return [s["name"] for s in new]


def save_network(body, who):
    """Router, Pi-hole and NAS boxes. Checks for parts you don't have are switched off."""
    from .settings import apply_settings
    router = str(body.get("router_ip", "")).strip()
    pihole = str(body.get("pihole_ip", "")).strip()
    nas = [n for n in body.get("nas") or [] if str(n.get("ip", "")).strip()]
    checks = dict(CFG.get("checks", {}), router_dns=bool(router), pihole=bool(pihole), nas=bool(nas))
    changes = {"pihole_ip": pihole, "nas": nas, "checks": checks}
    if router:
        changes["router_ip"] = router
    return apply_settings(changes, who)


def status():
    """What the wizard starts from (no secrets)."""
    return {"needed": needed(), "connected": bool(CFG.get("pve_hosts") and SECRETS.get("PVE_TOKEN_SECRET")),
            "pve_hosts": CFG.get("pve_hosts", []), "router": CFG.get("router_ip") or default_gateway(),
            "pihole": (CFG.get("pihole") or {}).get("ip", ""), "nas": CFG.get("nas", []),
            "ca": os.path.exists(CA_FILE)}


def needed():
    """Show the wizard on a new install: Proxmox not connected yet and the wizard never finished or skipped."""
    return not CFG.get("wizard_done") and not (CFG.get("pve_hosts") and SECRETS.get("PVE_TOKEN_SECRET"))


def finish(who, skipped=False):
    from .settings import apply_settings
    if not CFG.get("wizard_done"):
        apply_settings({"wizard_done": True}, who)
    audit("wizard.skipped" if skipped else "wizard.done",
          title="Setup wizard skipped - finish in Settings" if skipped else "Setup wizard finished", by=who)
