"""Shared basics: settings and keys on disk, the scrubber, findings, the event log and the audit log."""
import datetime
import hashlib
import json
import os
import re
import ssl
import threading
import time


# The folder that holds labdoctor.py and the program files (one level above this package).
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 1.7.0: your data (config, secrets, keys, history, backups) can live in its own folder, set with
# LABDOCTOR_DATA_DIR. Not set: the data stays next to the program, as it always has.
DATA_DIR = os.path.abspath(os.path.expanduser(os.environ.get("LABDOCTOR_DATA_DIR") or BASE))
os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)


# The version lives in labdoctor.py only (the updater reads it there).
with open(os.path.join(BASE, "labdoctor.py"), encoding="utf-8") as _f:
    VERSION = re.search(r'^VERSION = "([^"]+)"', _f.read(), re.M).group(1)


def load_json(name, default):
    path = os.path.join(DATA_DIR, name)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def load_secrets():
    secrets = {}
    path = os.path.join(DATA_DIR, "secrets.env")
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    secrets[key.strip()] = value.strip()
    return secrets


def replace_dict(target, new):
    """Give a shared dict new contents without ever leaving it empty: page requests read it at the same time."""
    target.update(new)
    for key in [k for k in list(target) if k not in new]:
        target.pop(key, None)


CFG = load_json("config.json", {})


DEFAULT_REPO = "kamer79/lab-doctor"      # where updates come from, unless Settings names another


def page_url():
    """The address people open the page at: the one set in Settings, or this machine's own LAN address."""
    if CFG.get("page_url"):
        return CFG["page_url"].rstrip("/")
    import socket
    ip = "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))        # picks the outgoing interface; sends nothing
            ip = s.getsockname()[0]
    except OSError:
        pass
    if CFG.get("https", True):
        return f"https://{ip}:{CFG.get('https_port', 8443)}"
    return f"http://{ip}:{CFG.get('port', 8080)}"


SECRETS = load_secrets()


LAN_CTX = ssl.create_default_context()        # apps on the LAN with self-signed certificates (no Proxmox tokens)


LAN_CTX.check_hostname = False


LAN_CTX.verify_mode = ssl.CERT_NONE


SCRUB_PATTERNS = [
    (re.compile(r"(?i)\b(pass(word)?|passwd|pwd|secret|token|api[_-]?key|apikey)(\s*[=:]\s*)(?!\[!secret )\S+"), r"\1\3[removed]"),
    # Usernames only in key=value form, or "username:" / "login:" - a bare "user:" is ordinary English.
    (re.compile(r"(?i)\b(user(?:name)?|login)(\s*=\s*)(?!\[!secret )\S+"), r"\1\2[removed]"),
    (re.compile(r"(?i)\b(username|login)(:[ \t]*)(?!\[!secret )\S+"), r"\1\2[removed]"),
    (re.compile(r"(?i)PVEAPIToken=\S+"), "PVEAPIToken=[removed]"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "[id removed]"),
    (re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"), "[long key removed]"),
    (re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"), r"\1[removed]@"),
]


def secret_alias(key):
    """How a hidden secret appears in reports and logs, like ESPHome's !secret."""
    return f"[!secret {key.lower()}]"


def _secret_matchers():
    # Longest values first, so a value that contains a shorter one is hidden whole.
    # Only whole words are replaced: a username "lab" must not cut "lab" out of "labdoctor".
    out = []
    for key, value in sorted(SECRETS.items(), key=lambda kv: -len(kv[1] or "")):
        if value and len(value) >= 4:
            out.append((re.compile(r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])"), secret_alias(key)))
    return out


_MATCHER_CACHE = {"key": None, "matchers": []}


def scrub(text):
    text = str(text)
    snapshot = tuple(sorted(SECRETS.items()))
    if _MATCHER_CACHE["key"] != snapshot:  # secrets are reloaded while running
        # The matchers first: another thread must never see the new key with the old matchers.
        _MATCHER_CACHE["matchers"] = _secret_matchers()
        _MATCHER_CACHE["key"] = snapshot
    for pattern, alias in _MATCHER_CACHE["matchers"]:
        text = pattern.sub(alias, text)
    for pattern, repl in SCRUB_PATTERNS:
        text = pattern.sub(repl, text)
    return text


LEVELS = {"crit": 0, "warn": 1, "update": 2, "info": 3, "ok": 4}


def finding(fid, level, title, detail="", cause="", fix=""):
    return {"id": fid, "level": level, "title": title, "detail": detail, "cause": cause, "fix": fix}


FORCE_REFRESH = {}


BIND_PROBLEM = {}


SPEED_CACHE = {"at": 0, "kbps": None, "error": None}


VERSION_CACHE = {"at": 0, "findings": []}


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4])


AUDIT_DIR = os.path.join(DATA_DIR, "audit")


AUDIT_LOCK = threading.Lock()


def _audit_file(month=None):
    return os.path.join(AUDIT_DIR, (month or datetime.datetime.now().strftime("%Y-%m")) + ".jsonl")


def _last_hash(path):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 65536))
            lines = f.read().splitlines()
        return json.loads(lines[-1])["hash"] if lines else "start"
    except Exception:
        return "start"


def audit(kind, **data):
    """Append one record to this month's audit file. Records are never edited or removed.

    Each record carries the hash of the record before it, so any later change, insertion
    or deletion breaks the chain and shows up in verify_audit()."""
    if RUNTIME["one_shot"]:
        return
    with AUDIT_LOCK:
        os.makedirs(AUDIT_DIR, exist_ok=True)
        path = _audit_file()
        link = {}
        prev = _last_hash(path)
        if prev == "start":
            # A new month starts where the month before ended, so a deleted month breaks the chain too.
            this = os.path.basename(path)[:-6]
            earlier = [m for m in audit_months() if m < this]
            if earlier:
                link = {"prev_month": earlier[0]}
                prev = _last_hash(_audit_file(earlier[0]))
        rec = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "kind": kind,
               "lab_doctor": VERSION, **{k: scrub(v) if isinstance(v, str) else v for k, v in data.items()},
               **link, "prev": prev}
        rec["hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if kind in CHECKPOINT_AFTER:
        RUNTIME["checkpoint_soon"] = True


# Records after which an audit checkpoint goes out soon, instead of waiting for the next scheduled one.
CHECKPOINT_AFTER = {"fix.approved", "fix.result", "settings.changed", "secret.set", "secret.removed",
                    "update.finished", "update.rollback", "pin.trusted", "audit.pruned"}


def read_audit(month=None, limit=300):
    try:
        with open(_audit_file(month), encoding="utf-8") as f:
            recs = [json.loads(l) for l in f if l.strip()]
    except FileNotFoundError:
        recs = []
    return list(reversed(recs[-limit:]))


def verify_audit(month=None):
    """True if no record in the month's file was changed, inserted or removed (except at the end)."""
    prev = "start"
    try:
        with open(_audit_file(month), encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                rec = json.loads(line)
                h = rec.pop("hash")
                if n == 1 and rec.get("prev_month"):
                    prev = rec.get("prev")      # links to the month before; month_link_problem() checks that end
                if rec.get("prev") != prev or hashlib.sha256(
                        json.dumps(rec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16] != h:
                    return False, n
                prev = h
    except FileNotFoundError:
        return True, 0
    return True, None


def month_link_problem(month=None):
    """None if this month's first record links to the end of the month before it (or needs no link).
    A month that was removed on purpose by the keep-audit-log setting is recorded and doesn't count."""
    try:
        with open(_audit_file(month), encoding="utf-8") as f:
            first = json.loads(f.readline() or "{}")
    except (FileNotFoundError, ValueError):
        return None
    before = first.get("prev_month")
    if not before:
        return None                       # the first month, or written before months were linked (0.9.20)
    if not os.path.exists(_audit_file(before)):
        for m in audit_months():
            for r in read_audit(m, limit=100000):
                if r.get("kind") == "audit.pruned" and r.get("month") == before:
                    return None
        return f"The audit file for {before} is missing; it was not removed by the keep-audit-log setting."
    if _last_hash(_audit_file(before)) != first.get("prev"):
        return f"The end of {before} no longer matches the start of this month: records were removed or changed there."
    return None


def audit_months():
    if not os.path.isdir(AUDIT_DIR):
        return []
    return sorted((n[:-6] for n in os.listdir(AUDIT_DIR) if n.endswith(".jsonl")), reverse=True)


ALERT_STATE_FILE = os.path.join(DATA_DIR, "alerts.json")


def load_alert_state():
    try:
        with open(ALERT_STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_alert_state(state):
    tmp = ALERT_STATE_FILE + ".new"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, ALERT_STATE_FILE)


def save_secret(key, value):
    path = os.path.join(DATA_DIR, "secrets.env")
    lines = []
    if os.path.exists(path):
        with open(path) as f:
            lines = [l for l in f if not l.startswith(key + "=")]
    lines.append(f"{key}={value}\n")
    old = os.umask(0o077)
    try:
        with open(path + ".new", "w") as f:
            f.writelines(lines)
        os.replace(path + ".new", path)
        os.chmod(path, 0o600)
    finally:
        os.umask(old)
    SECRETS[key] = value


STATE = {"findings": [], "ran_at": None, "duration": 0, "running": False, "apps": {"at": None, "cards": []}, "links": {"at": None, "groups": []}}


RUNTIME = {"one_shot": False,   # True for a single command-line run (--once)
           "started_at": time.time()}


LOCK = threading.Lock()


def log_event(kind, f):
    if RUNTIME["one_shot"]:
        return
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {kind} [{f['level']}] {f['title']}\n"
    with open(os.path.join(DATA_DIR, "events.log"), "a") as fh:
        fh.write(line)


def recent_events(n=15):
    path = os.path.join(DATA_DIR, "events.log")
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return fh.readlines()[-n:]


CATEGORIES = [
    ("cluster", "Cluster & nodes", "🖥️"),
    ("storage", "Storage & backups", "💾"),
    ("network", "Network", "🌐"),
    ("services", "Services", "🧩"),
    ("updates", "Updates", "⬆️"),
    ("doctor", "Lab Doctor", "🩺"),
]


def category(fid):
    head = fid.split(".")[0]
    if fid.startswith("ver."):
        return "updates"
    if fid.startswith("dns.node"):
        return "cluster"
    if head in ("cluster", "node", "disk", "guest", "guests"):
        return "cluster"
    if head in ("storage", "backup", "nas", "mount", "smbver", "ct", "kernel", "drive", "zfs"):
        return "storage"
    if head in ("internet", "dns"):
        return "network"
    if head in ("svc", "arr", "printer", "link"):
        return "services"
    return "doctor"
