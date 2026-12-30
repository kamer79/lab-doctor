"""Proxmox certificate checks (cluster CA or remembered fingerprint), the Settings password and sessions."""
import datetime
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request

from .core import CFG, LAN_CTX, SECRETS, audit, DATA_DIR


PVE_CTX = LAN_CTX


PINS_FILE = os.path.join(DATA_DIR, "pve_pins.json")


CA_FILE = os.path.join(DATA_DIR, "pve-root-ca.pem")


PIN_LOCK = threading.Lock()


PIN_CHANGED = {}                               # host -> new fingerprint seen (not trusted)


def load_pins():
    try:
        with open(PINS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_pins(p):
    with open(PINS_FILE + ".new", "w") as f:
        json.dump(p, f, indent=1)
    os.replace(PINS_FILE + ".new", PINS_FILE)


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        super().connect()
        if os.path.exists(CA_FILE):
            return                              # verified against the cluster CA by the context
        fp = hashlib.sha256(self.sock.getpeercert(binary_form=True)).hexdigest()
        with PIN_LOCK:
            pins = load_pins()
            known = pins.get(self.host)
            if known is None:
                pins[self.host] = fp
                save_pins(pins)
                audit("pin.learned", title=f"Proxmox certificate of {self.host} remembered (first contact)",
                      host=self.host, fingerprint=fp[:16])
            elif known != fp:
                if PIN_CHANGED.get(self.host) != fp:
                    PIN_CHANGED[self.host] = fp
                    audit("pin.mismatch", title=f"Proxmox certificate of {self.host} changed - tokens not sent",
                          host=self.host, fingerprint=fp[:16], expected=known[:16])
                self.sock.close()
                raise ssl.SSLError(f"certificate of {self.host} changed since it was trusted - not sending tokens")
            else:
                PIN_CHANGED.pop(self.host, None)


class PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        if os.path.exists(CA_FILE):
            ctx = ssl.create_default_context(cafile=CA_FILE)
            ctx.check_hostname = False          # nodes are addressed by IP; the CA check still applies
        else:
            ctx = LAN_CTX
        return self.do_open(PinnedHTTPSConnection, req, context=ctx)


PVE_OPENER = urllib.request.build_opener(PinnedHTTPSHandler)


def trust_pin(host, who):
    with PIN_LOCK:
        new = PIN_CHANGED.pop(host, None)
        if not new:
            raise ValueError("No changed certificate waiting for that node")
        pins = load_pins()
        old = pins.get(host, "")
        pins[host] = new
        save_pins(pins)
    audit("pin.trusted", title=f"New Proxmox certificate of {host} trusted", host=host, fingerprint=new[:16],
          previous=old[:16], by=who)


SESSIONS = {}           # token -> expiry


LOGIN_FAILS = {}        # ip -> [timestamps]


LOGIN_LOCK = threading.Lock()


def login_attempt(ip, now, tries=5, window=600):
    """Count a password attempt before it is checked, so many sent at once can't slip past the limit.
    False when this device must wait. login_ok() forgets the attempts after the right password."""
    with LOGIN_LOCK:
        for other in [k for k, v in LOGIN_FAILS.items() if not v or now - v[-1] >= window]:
            del LOGIN_FAILS[other]
        fails = [t for t in LOGIN_FAILS.get(ip, []) if now - t < window]
        if len(fails) >= tries:
            return False
        LOGIN_FAILS[ip] = fails + [now]
        return True


def login_ok(ip, token, now, expires):
    with LOGIN_LOCK:
        LOGIN_FAILS.pop(ip, None)
        for old in [t for t, until in list(SESSIONS.items()) if until <= now]:
            SESSIONS.pop(old, None)
        SESSIONS[token] = expires


SESSION_HOURS = 8   # default; Settings → session_hours


def hash_password(pw, salt=None, rounds=200_000):
    import hashlib
    salt = salt or os.urandom(16).hex()
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), rounds).hex()
    return f"pbkdf2${rounds}${salt}${h}"


def check_password(pw):
    import hmac
    stored = SECRETS.get("ADMIN_PASS_HASH", "")
    try:
        _, rounds, salt, _h = stored.split("$")
        return hmac.compare_digest(hash_password(pw, salt, int(rounds)), stored)
    except ValueError:
        return False


def remove_secret(key):
    path = os.path.join(DATA_DIR, "secrets.env")
    if not os.path.exists(path):
        return
    with open(path) as f:
        lines = [l for l in f if not l.startswith(key + "=")]
    old = os.umask(0o077)
    try:
        with open(path + ".new", "w") as f:
            f.writelines(lines)
        os.replace(path + ".new", path)
        os.chmod(path, 0o600)
    finally:
        os.umask(old)
    SECRETS.pop(key, None)


# ---------------------------------------------------------------- HTTPS for the page
# Lab Doctor makes its own certificate with OpenSSL (on every Debian machine), so the password and the
# login cookie are encrypted on the network. Browsers warn once because nobody they know signed it;
# Settings → Access shows its fingerprint so you can check that the certificate is really this one.
TLS_DIR = os.path.join(DATA_DIR, "tls")
TLS_CERT = os.path.join(TLS_DIR, "page-cert.pem")
TLS_KEY = os.path.join(TLS_DIR, "page-key.pem")
CA_CERT = os.path.join(TLS_DIR, "ca-cert.pem")     # "Lab Doctor CA": install once per device, renewals need nothing
CA_KEY = os.path.join(TLS_DIR, "ca-key.pem")
CA_DAYS = 3650
CA_NETS = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
# The CA may only vouch for private addresses and local names, so even a stolen CA key can't fake real websites.
CA_LIMITS = ("nameConstraints=critical,permitted;IP:127.0.0.0/255.0.0.0,permitted;IP:10.0.0.0/255.0.0.0,"
             "permitted;IP:172.16.0.0/255.240.0.0,permitted;IP:192.168.0.0/255.255.0.0,permitted;DNS:localhost,"
             "permitted;DNS:.local,permitted;DNS:.lan,permitted;DNS:.home.arpa")
TLS_PROBLEM = {}
TLS_DAYS = 825
TLS_RENEW_DAYS = 30


def _is_ip(v):
    try:
        ipaddress.ip_address(str(v))
        return True
    except ValueError:
        return False


def _host_name():
    h = socket.gethostname().split(".")[0].lower()
    return h if re.fullmatch(r"[a-z0-9-]{1,63}", h) else "labdoctor"


NAME_ENDS = (".local", ".lan", ".home.arpa")


def page_name_ok(name):
    """A name the Lab Doctor CA may vouch for: a local name (.lan, .local, .home.arpa) or this machine's own name."""
    n = str(name or "").lower().rstrip(".")
    return bool(re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,62})(\.[a-z0-9]([a-z0-9-]{0,62}))*", n) and len(n) <= 253
                and (n.endswith(NAME_ENDS) or n in ("localhost", _host_name())))


def page_addresses():
    """The addresses people use to open the page: this machine's LAN address, any fixed one in Settings, loopback."""
    ips = {"127.0.0.1"}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))          # picks the outgoing interface; sends nothing
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    for v in (CFG.get("bind_address"), urllib.parse.urlparse(CFG.get("page_url", "")).hostname):
        if v and v != "0.0.0.0" and _is_ip(v):
            ips.add(v)
    # only what the Lab Doctor CA may vouch for: private and loopback addresses, local names
    ips = {i for i in ips if any(ipaddress.ip_address(i) in ipaddress.ip_network(n) for n in CA_NETS)}
    names = {"localhost", _host_name()}
    full = socket.gethostname().lower()
    if re.fullmatch(r"[a-z0-9.-]{1,253}", full) and full.endswith(NAME_ENDS):
        names.add(full)
    host = urllib.parse.urlparse(CFG.get("page_url", "")).hostname
    if host and not _is_ip(host) and page_name_ok(host):     # the page name set in Settings (open the page by name)
        names.add(host.lower().rstrip("."))
    return sorted(ips), sorted(names)


def cert_info(path=None):
    """Fingerprint, expiry and addresses of the page certificate (or another one), or None if there is none."""
    path = path or TLS_CERT
    if not os.path.exists(path):
        return None
    with open(path) as f:
        pem = f.read()
    der = ssl.PEM_cert_to_DER_cert(pem)
    fp = hashlib.sha256(der).hexdigest().upper()
    info = {"fingerprint": ":".join(fp[i:i + 2] for i in range(0, len(fp), 2)), "expires": None, "ips": [], "names": [],
            "sha1": hashlib.sha1(der).hexdigest().upper()}         # Windows shows this "thumbprint" when installing
    try:
        out = subprocess.run(["openssl", "x509", "-in", path, "-noout", "-enddate", "-ext", "subjectAltName"],
                             capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"notAfter=(.+)", out)
        if m:
            info["expires"] = datetime.datetime.strptime(m.group(1).strip().replace("  ", " "),
                                                         "%b %d %H:%M:%S %Y %Z").timestamp()
        info["ips"] = re.findall(r"IP Address:([0-9.]+)", out)
        info["names"] = re.findall(r"DNS:([A-Za-z0-9.-]+)", out)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return info


def ensure_ca(who="Lab Doctor"):
    """Make the Lab Doctor CA once. Its key never leaves this machine (owner-only file)."""
    if os.path.exists(CA_CERT) and os.path.exists(CA_KEY):
        return True
    os.makedirs(TLS_DIR, mode=0o700, exist_ok=True)
    host = _host_name()
    limits = CA_LIMITS + f",permitted;DNS:{host}"
    old = os.umask(0o077)
    try:
        r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-sha256",
                            "-keyout", CA_KEY + ".new", "-out", CA_CERT + ".new", "-days", str(CA_DAYS),
                            "-subj", f"/CN=Lab Doctor CA ({host})",
                            "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                            "-addext", limits],
                           capture_output=True, text=True, timeout=120)
    finally:
        os.umask(old)
    if r.returncode != 0 or not os.path.exists(CA_CERT + ".new"):
        TLS_PROBLEM["error"] = "making the Lab Doctor CA failed: " + (r.stderr or "")[-200:]
        return False
    os.replace(CA_KEY + ".new", CA_KEY)
    os.replace(CA_CERT + ".new", CA_CERT)
    os.chmod(CA_KEY, 0o600)
    info = cert_info(CA_CERT)
    audit("tls.ca", title="Lab Doctor CA created (install it once on each device to trust the page)", by=who,
          fingerprint=info["fingerprint"])
    return True


def _signed_by_ca():
    r = subprocess.run(["openssl", "verify", "-CAfile", CA_CERT, TLS_CERT], capture_output=True, text=True, timeout=10)
    return r.returncode == 0


def ensure_page_cert(force=False, who="Lab Doctor"):
    """Make (or renew) the page certificate when needed. Returns True when HTTPS can be served."""
    if not shutil.which("openssl"):
        TLS_PROBLEM["error"] = "OpenSSL is not installed on this machine (apt install openssl)"
        return False
    if not ensure_ca(who):
        return False
    ips, names = page_addresses()
    info = cert_info()
    reason = "requested" if force else None
    if not reason and info is None:
        reason = "first start with HTTPS"
    elif not reason and not _signed_by_ca():
        reason = "now signed by the Lab Doctor CA"
    elif not reason and info.get("expires") and info["expires"] - datetime.datetime.now().timestamp() < TLS_RENEW_DAYS * 86400:
        reason = "expires soon"
    elif not reason and not set(ips) <= set(info.get("ips", [])):
        reason = "this machine's address changed"
    elif not reason and not set(names) <= set(n.lower() for n in info.get("names", [])):
        reason = "a new page name"
    if not reason:
        TLS_PROBLEM.clear()
        return True
    os.makedirs(TLS_DIR, mode=0o700, exist_ok=True)
    san = ",".join([f"IP:{i}" for i in ips] + [f"DNS:{n}" for n in names])
    tmp_key, tmp_cert = TLS_KEY + ".new", TLS_CERT + ".new"
    old = os.umask(0o077)
    try:
        r = subprocess.run(["openssl", "req", "-x509", "-CA", CA_CERT, "-CAkey", CA_KEY,
                            "-newkey", "rsa:2048", "-nodes", "-sha256",
                            "-keyout", tmp_key, "-out", tmp_cert, "-days", str(TLS_DAYS),
                            "-subj", f"/CN=Lab Doctor ({_host_name()})",
                            "-addext", f"subjectAltName={san}",
                            "-addext", "basicConstraints=critical,CA:FALSE",
                            "-addext", "keyUsage=critical,digitalSignature,keyEncipherment",
                            "-addext", "extendedKeyUsage=serverAuth"],
                           capture_output=True, text=True, timeout=60)
    finally:
        os.umask(old)
    if r.returncode != 0 or not os.path.exists(tmp_cert):
        TLS_PROBLEM["error"] = "making the certificate failed: " + (r.stderr or "")[-200:]
        return False
    os.replace(tmp_key, TLS_KEY)
    os.replace(tmp_cert, TLS_CERT)
    os.chmod(TLS_KEY, 0o600)
    TLS_PROBLEM.clear()
    info = cert_info()
    audit("tls.certificate", title=f"New HTTPS certificate for the page ({reason})", by=who, reason=reason,
          fingerprint=info["fingerprint"], addresses=", ".join(ips + names))
    return True


def page_tls_context():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(TLS_CERT, TLS_KEY)
    return ctx


def ca_pem():
    with open(CA_CERT) as f:
        return f.read()

