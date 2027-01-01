"""The Settings page: allowed changes, validation, integrations and history retention."""
import datetime
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .core import _audit_file, audit, audit_months, BASE, CFG, DEFAULT_REPO, replace_dict, RUNTIME, scrub, SECRETS, DATA_DIR
from .security import CA_CERT, CA_FILE, PIN_CHANGED, PVE_OPENER, TLS_PROBLEM, cert_info, ensure_page_cert, load_pins, page_name_ok
from .collectors import PVE, arr_get, service_addresses
from .diagnostics import github_api, qbit_version
from .intelligence import ai_cfg
from .remediation import list_approvals
from .depmap import clean_overrides as clean_map_changes, reapply as reapply_map
from .incidents import MAINT_GROUPS
from .integrations import send_alert, telegram_chat_id
from .updater import restart_self
from .printer import printer_cfg, read_printer
from .links import ICONS, clean_links
from .disks import ACCEPTABLE, CACHE as DISK_CACHE
from .netmap import clean_layout


# The Settings tab changes only Lab Doctor's own setup (config.json and secrets.env).
# It never touches the lab. It is locked by an admin password set on the machine itself
# (set-secret.sh admin), and every change is written to the audit log (never secret values).
CHECK_GROUPS = [
    ("proxmox", "Proxmox: cluster, nodes, guests, storage, backups, node DNS"),
    ("resources", "Resources: node memory, swap, CPU load, disk wait, storage fullness, container disks"),
    ("internet", "Internet: reachability and a small test download (hourly)"),
    ("router_dns", "Router DNS"),
    ("pihole", "Pi-hole"),
    ("nas", "NAS reachable"),
    ("services", "Services answering"),
    ("arr_health", "Sonarr / Radarr / Prowlarr health pages"),
    ("versions", "Version watch (apps, Lab Doctor and the machine it runs on)"),
    ("printer", "3D printer (Klipper through Moonraker)"),
    ("disks", "Disk health: SMART, SSD wear and ZFS pools on each node"),
    ("links", "Links you marked Watch this (Settings → Links)"),
    ("netmap", "Network map: finds the devices on your network (one ping to each address every few hours)"),
]


# key: (type, min, max) - only these can be changed from the page.
SETTINGS_FIELDS = {
    "interval_seconds": ("int", 60, 3600),
    "alerts_enabled": ("bool",),
    "alert_after_runs": ("int", 1, 5),
    "realert_cooldown_minutes": ("int", 5, 1440),
    "critical_reminder_hours": ("int", 1, 48),
    "node_reporters_enabled": ("bool",),
    "fix_phone_approval": ("bool",),
    "access": ("choice", ("look", "act")),   # 1.11.0: look only, or look plus actions you approve
    "require_login_to_view": ("bool",),
    "session_hours": ("int", 1, 168),
    "bind_address": ("ip",),
    "https": ("bool",),
    "https_port": ("int", 1024, 65535),
    "disk_warn_pct": ("int", 50, 99),
    "ram_warn_pct": ("int", 70, 99),
    "storage_warn_pct": ("int", 50, 99),
    "speed_interval_minutes": ("int", 15, 1440),
    "version_interval_seconds": ("int", 3600, 604800),
    "disk_interval_hours": ("int", 1, 24),
    "netmap_interval_hours": ("int", 1, 24),
    "backup_max_age_days": ("int", 1, 60),
    "events_keep_days": ("int", 0, 3650),
    "audit_keep_months": ("int", 0, 120),
    "lab_description": ("text", 0, 800),
    "audit_checkpoints": ("bool",),
    "audit_checkpoint_hours": ("int", 1, 168),
    "wizard_done": ("bool",),
    "ticker": ("bool",),
    "page_url": ("url",),
    "ha_url": ("url",),
    "router_ip": ("ip",),
    "pve_hosts": ("iplist",),
}


INTEGRATIONS = [
    {"id": "proxmox", "name": "Proxmox (read-only token)", "icon": "🖥️",
     "fields": [["PVE_TOKEN_ID", "Token ID", "text", "root@pam!labdoctor"], ["PVE_TOKEN_SECRET", "Token secret", "secret"]],
     "steps": ["In Proxmox: Datacenter → Permissions → API Tokens → Add. User root@pam, Token ID labdoctor, keep Privilege Separation ticked.",
               "Datacenter → Permissions → Add → API Token Permission: path /, token root@pam!labdoctor, role PVEAuditor.",
               "Copy the Secret (shown only once), paste it below, Save, then Test."]},
    {"id": "proxmoxpower", "name": "Proxmox power token (one-click fixes)", "icon": "🔧",
     "fields": [["PVE_POWER_TOKEN_ID", "Token ID", "text", "root@pam!labdoctor-fix"], ["PVE_POWER_TOKEN_SECRET", "Token secret", "secret"]],
     "steps": ["In Proxmox: Datacenter → Permissions → Roles → Create. Name LabDoctorPower, privilege VM.PowerMgmt only.",
               "Datacenter → Permissions → API Tokens → Add. User root@pam, Token ID labdoctor-fix, keep Privilege Separation ticked. Copy the Secret.",
               "Datacenter → Permissions → Add → API Token Permission: path /vms, token root@pam!labdoctor-fix, role LabDoctorPower, Propagate ticked.",
               "Paste the Token ID and Secret below, Save, then Test. This token can only start, stop or restart guests - Lab Doctor uses it only after you approve a fix."]},
    {"id": "homeassistant", "name": "Phone alerts (Home Assistant)", "icon": "📱",
     "config": [["ha_url", "Home Assistant address", "http://homeassistant.local:8123"]],
     "fields": [["HA_WEBHOOK_ID", "Webhook ID", "secret"]],
     "steps": ["Create the Lab Doctor alert automation in Home Assistant with a webhook trigger (INSTALL.md 8.1).",
               "Copy the webhook ID from the trigger, paste it below with the Home Assistant address, Save.",
               "Press Test: a test notification should reach your phone."]},
    {"id": "telegram", "name": "Telegram (fallback alerts)", "icon": "✈️",
     "fields": [["TELEGRAM_BOT_TOKEN", "Bot token", "secret"]],
     "steps": ["In Telegram, open @BotFather, send /newbot and follow its questions.",
               "Paste the token it gives you below and press Save.",
               "Now open YOUR new bot in Telegram and send it any message, like hi.",
               "Press Test: Lab Doctor finds your chat and sends a test message."]},
    {"id": "heartbeat", "name": "Heartbeat (Healthchecks.io)", "icon": "💓",
     "fields": [["HEARTBEAT_URL", "Ping URL", "secret"]],
     "steps": ["On healthchecks.io create a check: period 5 minutes, grace 10 minutes, and add your email or Telegram there.",
               "Copy its ping URL, paste it below, Save, then Test."]},
    {"id": "github", "name": "GitHub (only for a private copy of Lab Doctor)", "icon": "🐙",
     "fields": [["GITHUB_TOKEN", "Fine-grained token (read-only)", "secret"]],
     "steps": ["Not needed for the public Lab Doctor: updates are checked without a token. Only if your updates come from a private copy:",
               "GitHub → Settings → Developer settings → Fine-grained tokens → Generate. Repository access: only that repo. Permission: Contents read-only.",
               "Paste it below, Save, then Test."]},
    {"id": "sonarr", "name": "Sonarr", "icon": "📺", "fields": [["SONARR_API_KEY", "API key", "secret"]],
     "steps": ["In Sonarr: Settings → General → Security → API Key. Copy it, paste it below, Save, Test."]},
    {"id": "radarr", "name": "Radarr", "icon": "🎬", "fields": [["RADARR_API_KEY", "API key", "secret"]],
     "steps": ["In Radarr: Settings → General → Security → API Key. Copy it, paste it below, Save, Test."]},
    {"id": "prowlarr", "name": "Prowlarr", "icon": "🔎", "fields": [["PROWLARR_API_KEY", "API key", "secret"]],
     "steps": ["In Prowlarr: Settings → General → Security → API Key. Copy it, paste it below, Save, Test."]},
    {"id": "qbittorrent", "name": "qBittorrent", "icon": "⬇️",
     "fields": [["QBIT_USER", "Username", "secret"], ["QBIT_PASS", "Password", "secret"]],
     "steps": ["Use the qBittorrent Web UI login. Lab Doctor only reads its version, speeds and number of active downloads.", "Save, then Test."]},
    {"id": "printer", "name": "3D printer (Moonraker key, only if asked)", "icon": "🖨️",
     "fields": [["MOONRAKER_API_KEY", "API key", "secret"]],
     "steps": ["Most printers on a home network don't need this: set the printer's address in Settings → 3D printer and press Test.",
               "Only if the test says Moonraker refused: copy the API key from the printer's Fluidd or Mainsail settings, paste it below, Save, Test.",
               "Note: Moonraker has no read-only key. Lab Doctor only reads, but this key could control the printer, so it stays in secrets.env and never appears in logs."]},
]


INT_BY_ID = {i["id"]: i for i in INTEGRATIONS}


INT_TESTS = {}


def check_on(name):
    return CFG.get("checks", {}).get(name, True)


def save_config(new):
    path = os.path.join(DATA_DIR, "config.json")
    with open(path + ".new", "w") as f:
        json.dump(new, f, indent=2, ensure_ascii=False)
    os.replace(path + ".new", path)
    replace_dict(CFG, dict(new))


def save_layout(value, who):
    """1.10.0: your own layout of the network (areas, where devices are, the cables you know)."""
    layout = clean_layout(value)
    old = CFG.get("net_layout") or {}
    new = json.loads(json.dumps(CFG))
    new["net_layout"] = dict(layout, at=int(datetime.datetime.now().timestamp()))
    save_config(new)
    audit("netmap.layout", title="Network layout changed", by=who, areas=len(layout["areas"]), cables=len(layout["cables"]),
          devices_placed=len(layout["place"]), was_areas=len(old.get("areas", [])), was_cables=len(old.get("cables", [])))
    return new["net_layout"]


def accept_disk(key, reason, who):
    """1.8.0 "I know, it's needed": keep a disk whose health can't be read, with your reason. Its card goes away,
    the reason shows on the Map, and Lab Doctor warns if it goes missing."""
    from .core import LOCK, STATE
    key = str(key or "")
    disk = ACCEPTABLE.get(key)
    if not disk:
        raise ValueError("That card is out of date: press Run checks now, then try again")
    reason = " ".join(str(reason or "").split())[:120]
    if not reason:
        raise ValueError("Say in a few words why it is needed (for example: boot stick, must stay plugged in)")
    new = json.loads(json.dumps(CFG))
    new.setdefault("known_disks", {})[key] = {"node": disk["node"], "model": disk["model"], "reason": reason,
                                              "at": int(datetime.datetime.now().timestamp())}
    save_config(new)
    ACCEPTABLE.pop(key, None)
    gone = lambda f: f.get("accept") == key                  # noqa: E731
    DISK_CACHE["findings"] = [f for f in DISK_CACHE["findings"] if not gone(f)]
    for item in DISK_CACHE["view"].get(disk["node"], []):
        if item.get("key") == key:
            item["known"] = reason
    with LOCK:
        STATE["findings"] = [f for f in STATE["findings"] if not gone(f)]
    audit("disk.accepted", title=f"{disk['node']}: {disk['model']} kept on purpose", reason=scrub(reason), by=who)


def forget_disk(key, who):
    """Stop watching a disk you marked as needed (you removed it on purpose)."""
    key = str(key or "")
    known = CFG.get("known_disks") or {}
    if key not in known:
        raise ValueError("Not in the list any more")
    new = json.loads(json.dumps(CFG))
    k = new["known_disks"].pop(key)
    save_config(new)
    DISK_CACHE["at"] = 0                                       # read the disks again at the next check
    audit("disk.forgotten", title=f"{k.get('node')}: {k.get('model')} no longer kept on purpose", by=who)


def _valid_ip(v):
    import ipaddress
    try:
        ipaddress.ip_address(str(v).strip())
        return True
    except ValueError:
        return False


def _clean_field(key, value):
    spec = SETTINGS_FIELDS[key]
    kind = spec[0]
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{key}: must be on or off")
        return value
    if kind == "choice":
        if value not in spec[1]:
            raise ValueError(f"{key}: must be one of " + ", ".join(spec[1]))
        return value
    if kind == "int":
        v = int(value)
        if not spec[1] <= v <= spec[2]:
            raise ValueError(f"{key}: must be between {spec[1]} and {spec[2]}")
        return v
    if kind == "text":
        v = " ".join(str(value).split())
        if len(v) > spec[2]:
            raise ValueError(f"{key}: at most {spec[2]} characters")
        return v
    if kind == "url":
        v = str(value).strip().rstrip("/")
        if not v and key == "page_url":
            return ""                          # empty: use this machine's own address
        if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[^\s]*)?", v):
            raise ValueError(f"{key}: must look like http://homeassistant.local:8123 or http://192.0.2.10:8123")
        if key == "page_url":
            host = urllib.parse.urlparse(v).hostname or ""
            if not _valid_ip(host) and not page_name_ok(host):
                raise ValueError("This page's address: use an IP address, or a name that ends in .lan, .local or "
                                 ".home.arpa (for example https://labdoctor.lan:8443). The page certificate can only "
                                 "cover home-network names.")
        return v
    if kind == "ip":
        if not _valid_ip(value):
            raise ValueError(f"{key}: not an IP address")
        return str(value).strip()
    if kind == "iplist":
        items = [str(x).strip() for x in value if str(x).strip()]
        if not items or not all(_valid_ip(x) for x in items):
            raise ValueError(f"{key}: give one or more IP addresses")
        return items
    raise ValueError(key)


def _clean_services(items):
    out = []
    for s in items:
        name = str(s.get("name", "")).strip()[:40]
        if not name:
            raise ValueError("Every service needs a name")
        port = int(s.get("port") or 0)
        if not 1 <= port <= 65535:
            raise ValueError(f"{name}: port must be 1-65535")
        svc = {"name": name, "port": port}
        ip, match = str(s.get("ip", "")).strip(), str(s.get("match", "")).strip().lower()[:40]
        if ip:
            if not _valid_ip(ip):
                raise ValueError(f"{name}: not an IP address")
            svc["ip"] = ip
        elif match:
            svc["match"] = match
        else:
            raise ValueError(f"{name}: give an IP address or a container name to look for")
        for key, label in (("path", "check path"), ("open", "page to open")):
            value = str(s.get(key, "") or "").strip()
            if value:
                if not value.startswith("/") or " " in value:
                    raise ValueError(f"{name}: the {label} must start with /")
                svc[key] = value[:100]
        scheme = str(s.get("scheme") or "http").strip().lower()
        if scheme not in ("http", "https"):
            raise ValueError(f"{name}: choose http or https")
        if scheme == "https":
            svc["scheme"] = "https"
        out.append(svc)
    names = [s["name"].lower() for s in out]
    if len(names) != len(set(names)):
        raise ValueError("Two services have the same name")
    return out


def _clean_nas(items):
    out = []
    for n in items:
        name = str(n.get("name", "")).strip()[:40]
        ip = str(n.get("ip", "")).strip()
        if not name or not _valid_ip(ip):
            raise ValueError("Every NAS needs a name and an IP address")
        item = {"name": name, "ip": ip}
        if str(n.get("fix", "")).strip():
            item["fix"] = str(n["fix"]).strip()[:500]
        out.append(item)
    return out


def _clean_update_notes(value):
    """Per-app update steps and commands. Text only: Lab Doctor shows them for copying and never runs them."""
    if not isinstance(value, dict):
        raise ValueError("Update notes: wrong format")
    out = {}
    for app, note in value.items():
        app = str(app).strip()
        if not app or len(app) > 60:
            raise ValueError("Update notes: app name must be 1-60 characters")
        if not isinstance(note, dict):
            raise ValueError(f"Update notes for {app}: wrong format")
        steps = str(note.get("steps", "")).replace("\r", "").strip()
        cmds = "\n".join(l.rstrip() for l in str(note.get("commands", "")).replace("\r", "").split("\n")).strip()
        if len(steps) > 3000 or len(cmds) > 3000:
            raise ValueError(f"Update notes for {app}: keep steps and commands under 3000 characters each")
        if steps or cmds:
            out[app] = {"steps": steps, "commands": cmds}
    if len(out) > 60:
        raise ValueError("Update notes: at most 60 apps")
    return out


def _clean_printer(value):
    """The 3D printer's address and limits; an empty address removes the printer."""
    ip = str(value.get("ip", "")).strip()
    if not ip:
        return None
    if not _valid_ip(ip):
        raise ValueError("3D printer: the address must be an IP address, like 192.0.2.50")
    out = {"ip": ip, "name": " ".join(str(value.get("name") or "3D printer").split())[:40] or "3D printer"}
    for key, lo, hi, default, words in (("port", 1, 65535, 7125, "Moonraker port"), ("filament_min_g", 0, 5000, 100, "filament warning"),
                                        ("temp_max_c", 30, 120, 70, "temperature warning")):
        try:
            v = int(value.get(key, default))
        except (TypeError, ValueError):
            raise ValueError(f"3D printer: {words} must be a whole number")
        if not lo <= v <= hi:
            raise ValueError(f"3D printer: {words} must be between {lo} and {hi}")
        out[key] = v
    return out


def apply_settings(changes, who):
    """Validate and save. Returns the list of keys changed. Raises ValueError with a readable message."""
    new = json.loads(json.dumps(CFG))
    for key, value in changes.items():
        if key in SETTINGS_FIELDS:
            new[key] = _clean_field(key, value)
        elif key == "checks":
            known = {g for g, _ in CHECK_GROUPS}
            new["checks"] = {g: bool(v) for g, v in value.items() if g in known}
        elif key == "services":
            new["services"] = _clean_services(value)
        elif key == "nas":
            new["nas"] = _clean_nas(value)
        elif key == "links":
            new["links"] = clean_links(value)
        elif key == "update_notes":
            new["update_notes"] = _clean_update_notes(value)
        elif key == "depmap":
            new["depmap"] = clean_map_changes(value)
        elif key == "ai":
            secs = int(value.get("idle_unload_seconds", 300))
            if not 60 <= secs <= 3600:
                raise ValueError("Built-in AI: unload time must be 1-60 minutes")
            new.setdefault("ai", {}).update(enabled=bool(value.get("enabled")), idle_unload_seconds=secs)
        elif key == "printer":
            new_p = _clean_printer(value)
            if new_p:
                new["printer"] = new_p
            else:
                new.pop("printer", None)
        elif key == "pihole_ip":
            if value:
                if not _valid_ip(value):
                    raise ValueError("Pi-hole: not an IP address")
                new.setdefault("pihole", {})["ip"] = str(value).strip()
            else:
                new.pop("pihole", None)
        else:
            raise ValueError(f"{key} can't be changed from the page")
    changed = [k for k in sorted(set(new) | set(CFG)) if new.get(k) != CFG.get(k)]
    if changed:
        diff = {k: {"from": CFG.get(k), "to": new.get(k)} for k in changed}
        save_config(new)
        if {"bind_address", "https", "https_port"} & set(changed):
            restart_self(2)   # the listening address only changes at start
        elif "page_url" in changed and RUNTIME.get("https"):
            before = (cert_info() or {}).get("fingerprint")
            if ensure_page_cert(who=who) and (cert_info() or {}).get("fingerprint") != before:
                restart_self(2)   # a new page name is in the new certificate; the server loads it at start
        if "depmap" in changed:
            reapply_map()     # the Map tab shows the change at once, no new Proxmox read
        audit("settings.changed", title="Settings changed: " + ", ".join(changed), by=who,
              changes=scrub(json.dumps(diff, ensure_ascii=False))[:4000])
    return changed


def integration_status(i):
    keys = [f[0] for f in i["fields"]]
    have = [k for k in keys if SECRETS.get(k)]
    cfg_ok = all(CFG.get(c[0]) for c in i.get("config", []))
    if i["id"] == "telegram" and SECRETS.get("TELEGRAM_BOT_TOKEN") and not SECRETS.get("TELEGRAM_CHAT_ID"):
        state = "half"   # token saved, chat not found yet
    elif len(have) == len(keys) and cfg_ok:
        state = "set"
    else:
        state = "half" if have else "unset"
    t = INT_TESTS.get(i["id"])
    if state == "set" and t and not t["ok"]:
        state = "failing"
    return {"id": i["id"], "name": i["name"], "icon": i["icon"], "steps": i["steps"], "state": state,
            "fields": [{"key": k, "label": lbl, "kind": kind, "placeholder": (rest or [""])[0], "saved": bool(SECRETS.get(k))}
                       for k, lbl, kind, *rest in i["fields"]],
            "config": [{"key": k, "label": lbl, "placeholder": ph, "value": CFG.get(k, "")} for k, lbl, ph in i.get("config", [])],
            "test": t,
            "pins": ([{"host": h, "fp": fp[:16], "changed": h in PIN_CHANGED} for h, fp in sorted(load_pins().items())]
                     + [{"host": h, "fp": "", "changed": True} for h in PIN_CHANGED if h not in load_pins()])
                    if i["id"] == "proxmox" else None,
            "ca": os.path.exists(CA_FILE) if i["id"] == "proxmox" else None}


def test_integration(iid):
    """Run a harmless read-only test. Returns (ok, message)."""
    try:
        if iid == "proxmox":
            v = PVE().get("/version")
            return True, f"Proxmox answered (version {v.get('version', '?')})"
        if iid == "proxmoxpower":
            tid, sec = SECRETS["PVE_POWER_TOKEN_ID"], SECRETS["PVE_POWER_TOKEN_SECRET"]
            perms, last = None, None
            for host in CFG.get("pve_hosts", []):
                req = urllib.request.Request(f"https://{host}:8006/api2/json/access/permissions",
                                             headers={"Authorization": f"PVEAPIToken={tid}={sec}"})
                try:
                    with PVE_OPENER.open(req, timeout=8) as r:
                        perms = json.load(r)["data"]
                        break
                except urllib.error.HTTPError:
                    raise
                except Exception as e:
                    last = e
            if perms is None:
                return False, f"No Proxmox node answered ({scrub(last)})"
            privs = set()
            for p in perms.values():
                privs |= {k for k, v in p.items() if v}
            if "VM.PowerMgmt" not in perms.get("/vms", {}):
                return False, "Token works but has no VM.PowerMgmt on /vms - add the API Token Permission (step 3)"
            extra = sorted(privs - {"VM.PowerMgmt", "VM.Audit"})
            if extra:
                return False, "Token has more rights than needed: " + ", ".join(extra[:6]) + " - give it only the LabDoctorPower role"
            return True, "Token works and can only power guests on and off."
        if iid in ("homeassistant", "telegram"):
            if iid == "telegram":
                telegram_chat_id()
            ok = send_alert("🧪 Lab Doctor test", "If you can read this, this alert channel works.", "warn",
                            "labdoctor-test", via="telegram" if iid == "telegram" else "ha-only")
            return ok, "Test message sent - check your phone." if ok else "Not delivered - see History → Failures."
        if iid == "heartbeat":
            with urllib.request.urlopen(SECRETS["HEARTBEAT_URL"], timeout=10) as r:
                r.read()
            return True, "Healthchecks.io received a ping."
        if iid == "github":
            r = github_api(f"/repos/{CFG.get('repo', DEFAULT_REPO)}")
            return True, f"GitHub answered for {r.get('full_name')}"
        if iid == "printer":
            p = printer_cfg()
            if not p["ip"]:
                return False, "Set the printer's address first: Settings → 3D printer"
            info = read_printer(f"http://{p['ip']}:{p['port']}")["server"]
            return True, f"Moonraker answered: Klipper is {info.get('klippy_state')} (Moonraker {info.get('moonraker_version')})"
        if iid in ("sonarr", "radarr", "prowlarr", "qbittorrent"):
            name = {"sonarr": "Sonarr", "radarr": "Radarr", "prowlarr": "Prowlarr", "qbittorrent": "qBittorrent"}[iid]
            pve = PVE() if SECRETS.get("PVE_TOKEN_SECRET") else None
            addr = service_addresses(pve).get(name)
            if not addr:
                return False, f"{name} not found - check it in Settings → Services"
            if iid == "qbittorrent":
                return True, f"qBittorrent login worked (version {qbit_version(addr)})"
            st = arr_get(name, addr, "/system/status")
            return True, f"{name} accepted the key (version {st.get('version')})"
        return False, "Nothing to test"
    except KeyError:
        return False, "Not set yet"
    except urllib.error.HTTPError as e:
        return False, f"Refused (HTTP {e.code}) - the key or token is probably wrong"
    except Exception as e:
        return False, scrub(e)


def prune_history():
    """Keep events.log and the audit log within the limits set in Settings (0 = keep everything)."""
    days = CFG.get("events_keep_days", 0)
    path = os.path.join(DATA_DIR, "events.log")
    if days and os.path.exists(path):
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d")
        with open(path) as f:
            lines = f.readlines()
        keep = [l for l in lines if l[:10] >= cutoff]
        if len(keep) != len(lines):
            with open(path + ".new", "w") as f:
                f.writelines(keep)
            os.replace(path + ".new", path)
    months = CFG.get("audit_keep_months", 0)
    if months:
        now = datetime.date.today()
        y, m = now.year, now.month - months
        while m <= 0:
            y, m = y - 1, m + 12
        cutoff = f"{y:04d}-{m:02d}"
        for month in audit_months():
            if month < cutoff:
                os.remove(_audit_file(month))
                audit("audit.pruned", title=f"Audit month {month} removed (older than {months} months)", month=month)


def _node_names():
    try:
        return sorted(n["node"] for n in PVE().get("/cluster/resources?type=node"))
    except Exception:
        return []


def access_view():
    """1.11.0: what Lab Doctor may do, and for each action whether it is ready or what it still needs."""
    from .remediation import actions_allowed, fixes_ready
    from . import restart as rs
    st = rs.STATUS
    return {"mode": "act" if actions_allowed() else "look", "power_token": fixes_ready(),
            "restart": {"ready": bool(st.get("ready")), "how": st.get("how", ""), "why": st.get("why", ""),
                        "cmd": "sh " + os.path.join(BASE, "allow-restart.sh")}}


def settings_view():
    return {
        "values": {k: CFG.get(k) for k in SETTINGS_FIELDS},
        "access": access_view(),
        "defaults": {"interval_seconds": 300, "alerts_enabled": True, "alert_after_runs": 2, "realert_cooldown_minutes": 60,
                     "critical_reminder_hours": 6, "node_reporters_enabled": False, "fix_phone_approval": True, "access": "act", "require_login_to_view": True, "session_hours": 8, "bind_address": "0.0.0.0", "https": True, "https_port": 8443, "disk_warn_pct": 85,
                     "backup_max_age_days": 8, "ram_warn_pct": 90, "storage_warn_pct": 85, "speed_interval_minutes": 60, "version_interval_seconds": 21600, "disk_interval_hours": 1, "netmap_interval_hours": 6, "events_keep_days": 0, "audit_keep_months": 0, "audit_checkpoints": True, "audit_checkpoint_hours": 168},
        "checks": [{"id": g, "name": n, "on": check_on(g)} for g, n in CHECK_GROUPS],
        "services": CFG.get("services", []),
        "nas": CFG.get("nas", []),
        "links": CFG.get("links", []),
        "known_disks": [dict(k, key=key) for key, k in sorted((CFG.get("known_disks") or {}).items(), key=lambda x: x[1].get("at", 0))],
        "link_icons": ICONS,
        "pihole_ip": CFG.get("pihole", {}).get("ip", ""),
        "printer": printer_cfg(),
        "ai": {"enabled": ai_cfg()["enabled"], "idle_unload_seconds": ai_cfg()["idle_unload_seconds"],
               "model": os.path.basename(ai_cfg()["model"]), "installed": os.path.exists(ai_cfg()["server"])},
        "integrations": [integration_status(i) for i in INTEGRATIONS],
        "approvals": list_approvals(),
        "nodes": _node_names(),
        "maint_groups": MAINT_GROUPS,
        "tls": dict(cert_info() or {}, active=bool(RUNTIME.get("https")), problem=TLS_PROBLEM.get("error", ""),
                    ca=cert_info(CA_CERT), http_port=CFG.get("port", 8080)),
    }
