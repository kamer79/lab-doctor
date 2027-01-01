#!/bin/sh
# Lab Doctor installer, by Lab Next Door. https://github.com/kamer79/lab-doctor
#
# Installs one exact release (below) on a Debian or Ubuntu machine and starts it as a service.
# Read it before you run it; it does only what these comments say:
#   - checks Python 3, OpenSSL and ping are there (as root it installs any that are missing, with apt)
#   - downloads the release from GitHub and keeps only the program files listed in its UPDATE_FILES
#   - as a normal user: installs into ~/labdoctor and runs it as that user's systemd service
#   - as root: creates a user "labdoctor" (no password, no login) and runs it as a system service under that user
#   - asks you to set the admin password, if it can reach your keyboard
#   - asks what Lab Doctor may do: look only (the default), or look plus the actions you approve.
#     With the second choice, as root, it also lets the Lab Doctor user restart this machine (allow-restart.sh:
#     that one permission, nothing else). Lab Doctor never gets full admin rights.
# It never touches Proxmox or anything else on your network, and it stops if Lab Doctor is already installed.
#
# Usage:  sh install.sh
# Other release:  LD_VERSION=x.y.z sh install.sh
# Without questions:  LD_ACCESS=look (or act) sh install.sh
set -eu

LD_VERSION="${LD_VERSION:-1.11.0}"
LD_REPO="${LD_REPO:-kamer79/lab-doctor}"
LD_API="${LD_API:-https://api.github.com}"           # changed only by the automated tests

say() { printf '\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\033[31mStopped: %s\033[0m\n' "$*" >&2; exit 1; }

case "$LD_VERSION" in *[!0-9.]*|"") fail "LD_VERSION must look like 1.2.3" ;; esac
case "$LD_REPO" in */*) ;; *) fail "LD_REPO must look like owner/name" ;; esac
[ "$(uname -s)" = Linux ] || fail "Lab Doctor runs on Linux (Debian or Ubuntu)."
command -v systemctl >/dev/null 2>&1 || fail "systemd is needed to run Lab Doctor as a service."

if [ "$(id -u)" -eq 0 ]; then
  MODE=system; RUN_USER=labdoctor; DIR=/home/labdoctor/labdoctor
else
  MODE=user; RUN_USER=$(id -un); DIR="$HOME/labdoctor"
fi

say "Lab Doctor $LD_VERSION installer"
echo "Installs into $DIR, runs as user $RUN_USER."

# ------------------------------------------------------------------ what it needs
missing=""
command -v python3 >/dev/null 2>&1 || missing="$missing python3"
command -v openssl >/dev/null 2>&1 || missing="$missing openssl"
command -v ping >/dev/null 2>&1 || missing="$missing iputils-ping"
[ -e /etc/ssl/certs/ca-certificates.crt ] || missing="$missing ca-certificates"
if [ -n "$missing" ]; then
  if [ "$MODE" = system ] && command -v apt-get >/dev/null 2>&1; then
    say "Installing what Lab Doctor needs:$missing"
    # shellcheck disable=SC2086  # $missing is a list of package names: it must split into words
    apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q $missing
  else
    fail "missing:$missing. As root, run: apt install$missing   then run this installer again."
  fi
fi
python3 - <<'EOF' || fail "Python 3.11.4 or newer is needed (Debian 13 or Ubuntu 24.04 have it)."
import sys, tarfile
sys.exit(0 if sys.version_info >= (3, 11) and hasattr(tarfile, "data_filter") else 1)
EOF

[ -e "$DIR/labdoctor.py" ] && fail "Lab Doctor is already installed in $DIR. Update it on its page: Settings → Lab Doctor version."

if [ "$MODE" = system ] && ! id "$RUN_USER" >/dev/null 2>&1; then
  say "Creating user $RUN_USER (no password, can't log in)"
  useradd --create-home --home-dir /home/labdoctor --shell /usr/sbin/nologin "$RUN_USER"
fi

# ------------------------------------------------------------------ download and unpack
say "Downloading Lab Doctor $LD_VERSION from github.com/$LD_REPO"
mkdir -p "$DIR"
chmod 700 "$DIR"
python3 -I - "$LD_API" "$LD_REPO" "$LD_VERSION" "$DIR" <<'EOF' || { rm -rf "$DIR"; fail "download or unpack failed (see above). Nothing was installed."; }
import io, os, re, shutil, sys, tarfile, tempfile, urllib.request
api, repo, version, target = sys.argv[1:5]
headers = {"Accept": "application/vnd.github+json", "User-Agent": "lab-doctor-installer"}
if os.environ.get("LD_GITHUB_TOKEN"):                 # only for a private copy
    headers["Authorization"] = "Bearer " + os.environ["LD_GITHUB_TOKEN"]
req = urllib.request.Request(f"{api}/repos/{repo}/tarball/v{version}", headers=headers)
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(20_000_000)
except Exception as e:
    sys.exit(f"Could not download release v{version}: {e}")
work = tempfile.mkdtemp()
try:
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(work, filter="data")            # refuses links and paths outside the folder
    roots = os.listdir(work)
    if len(roots) != 1:
        sys.exit("Unexpected release layout")
    src = os.path.join(work, roots[0])
    with open(os.path.join(src, "labdoctor.py"), encoding="utf-8") as f:
        m = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M)
    if not m or m.group(1) != version:
        sys.exit(f"Release v{version} contains Lab Doctor {m.group(1) if m else '?'} - not installed")
    with open(os.path.join(src, "UPDATE_FILES"), encoding="utf-8") as f:
        items = [l.strip() for l in f if l.strip() and not l.startswith("#")]
    for item in items + ["UPDATE_FILES", "config.example.json"]:
        if "/" in item or item.startswith("."):
            continue
        s, d = os.path.join(src, item), os.path.join(target, item)
        if os.path.isdir(s):
            shutil.copytree(s, d)
        elif os.path.isfile(s):
            shutil.copy2(s, d)
finally:
    shutil.rmtree(work, ignore_errors=True)
print("Unpacked", len(os.listdir(target)), "items")
EOF
chmod +x "$DIR/set-secret.sh" "$DIR/allow-restart.sh"

say "Testing it before starting"
(cd "$DIR" && python3 -I labdoctor.py --selftest) || { rm -rf "$DIR"; fail "the start-up test failed. Nothing was installed."; }

# ------------------------------------------------------------------ the admin password
ask_password() {
  if [ -r /dev/tty ] && [ -w /dev/tty ] && (: </dev/tty) 2>/dev/null; then
    say "Choose the admin password (at least 8 characters). It locks Settings and the page."
    (cd "$DIR" && python3 -I labdoctor.py --set-admin-password </dev/tty) || true
  fi
}
ask_password

# ------------------------------------------------------------------ what Lab Doctor may do
ACCESS="${LD_ACCESS:-}"
case "$ACCESS" in look|act|"") ;; *) fail "LD_ACCESS must be look or act" ;; esac
if [ -z "$ACCESS" ] && [ -r /dev/tty ] && [ -w /dev/tty ] && (: </dev/tty) 2>/dev/null; then
  say "What may Lab Doctor do on your lab?"
  echo "  1) Look only: checks and alerts. It can't change anything. (safest)"
  echo "  2) Look, plus actions you approve: start a guest that should be running, and restart"
  echo "     this machine after an update. Each one runs only after you press Approve."
  echo "  Lab Doctor never gets full admin rights. You can change this later in Settings -> Access."
  printf "Your choice [1]: "
  read -r answer </dev/tty || answer=1
  case "$answer" in 2) ACCESS=act ;; *) ACCESS=look ;; esac
fi
[ -n "$ACCESS" ] || ACCESS=look
(cd "$DIR" && python3 -I labdoctor.py --set-access "$ACCESS")
if [ "$ACCESS" = act ]; then
  if [ "$MODE" = system ] && [ "${LD_SKIP_SERVICE:-}" != 1 ]; then
    say "Letting user $RUN_USER restart this machine (that permission only)"
    sh "$DIR/allow-restart.sh" --yes "$RUN_USER" || echo "Could not set it up now. Later, as root: sh $DIR/allow-restart.sh $RUN_USER"
  else
    ACCESS_NOTE="To let Lab Doctor restart this machine after an update, once, as root:
    su -c 'sh $DIR/allow-restart.sh $RUN_USER'      (asks for the root password; allows restarting, nothing else)"
  fi
  ACCESS_NOTE="${ACCESS_NOTE:+$ACCESS_NOTE
}To let it start a stopped guest: after the setup wizard, Settings -> Integrations -> Proxmox power token."
fi

# ------------------------------------------------------------------ the service
if [ "${LD_SKIP_SERVICE:-}" = 1 ]; then                # automated tests only
  echo "Installed in $DIR (service not started)."
  exit 0
fi
if [ "$MODE" = system ]; then
  chown -R "$RUN_USER:$RUN_USER" /home/labdoctor
  cat > /etc/systemd/system/labdoctor.service <<EOF
[Unit]
Description=Lab Doctor - homelab checks (changes only on approval)
Wants=network-online.target
After=network-online.target

[Service]
User=$RUN_USER
Group=$RUN_USER
WorkingDirectory=$DIR
ExecStart=/usr/bin/python3 $DIR/labdoctor.py
Restart=always
RestartSec=10
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now labdoctor
  SECRET_CMD="runuser -u $RUN_USER -- $DIR/set-secret.sh admin"
else
  mkdir -p "$HOME/.config/systemd/user"
  cp "$DIR/labdoctor.service" "$HOME/.config/systemd/user/"
  if systemctl --user daemon-reload 2>/dev/null && systemctl --user enable --now labdoctor; then
    :
  else
    fail "could not start your user service (log in over SSH or at the console, not with su, and run this again)."
  fi
  if [ "$(loginctl show-user "$RUN_USER" --property=Linger --value 2>/dev/null)" != yes ]; then
    loginctl enable-linger "$RUN_USER" 2>/dev/null || true
  fi
  if [ "$(loginctl show-user "$RUN_USER" --property=Linger --value 2>/dev/null)" != yes ]; then
    LINGER_NOTE="One more step, once, so Lab Doctor keeps running after you log out and after a reboot:
    su -c 'loginctl enable-linger $RUN_USER'      (asks for the root password)"
  fi
  SECRET_CMD="$DIR/set-secret.sh admin"
fi

# ------------------------------------------------------------------ done
IP=$(python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect(("192.0.2.1", 9)); print(s.getsockname()[0])
except OSError:
    print("127.0.0.1")')
printf 'Waiting for the page'
i=0
while [ $i -lt 30 ]; do
  if python3 -I -c 'import ssl, sys, urllib.request
c = ssl.create_default_context(); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE
urllib.request.urlopen("https://127.0.0.1:8443/api/session", context=c, timeout=2)' 2>/dev/null; then
    break
  fi
  printf '.'; sleep 1; i=$((i + 1))
done
echo

say "Lab Doctor $LD_VERSION is installed and running."
echo "Open:  https://$IP:8443"
echo "Your browser warns once about the certificate: Lab Doctor made it itself. Settings → Access shows how to trust it."
if ! grep -q '^ADMIN_PASS_HASH=' "$DIR/secrets.env" 2>/dev/null; then
  echo
  echo "Set the admin password before you open the page:"
  echo "    $SECRET_CMD"
fi
echo "The page then walks you through connecting Proxmox (setup wizard)."
[ -n "${LINGER_NOTE:-}" ] && { echo; echo "$LINGER_NOTE"; }
[ -n "${ACCESS_NOTE:-}" ] && { echo; echo "$ACCESS_NOTE"; }
exit 0
