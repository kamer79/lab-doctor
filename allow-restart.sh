#!/bin/sh
# Lets Lab Doctor restart this machine from its page, and nothing else. Run it once, as root:
#   sh allow-restart.sh            (the user that runs Lab Doctor: the owner of this folder)
#   sh allow-restart.sh someuser   (a different user)
#   sh allow-restart.sh --remove   (take the permission away again)
#   --yes                          (install polkitd without asking: used by the installer)
# It installs Debian's permission service (polkitd) if it is missing, then writes one small rule:
# that user may restart the machine. Shutting down, other users' sessions and everything else stay as before.
# A restart from the page still needs your approval there, and is written in the audit log.
set -eu

RULE=/etc/polkit-1/rules.d/50-lab-doctor-restart.rules

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this as root: type  su -  then run it again."
  exit 1
fi

REMOVE=0; YES=0; USER_ARG=""
for a in "$@"; do
  case "$a" in
    --remove) REMOVE=1 ;;
    --yes|-y) YES=1 ;;
    -*) echo "Unknown option: $a"; exit 1 ;;
    *) USER_ARG=$a ;;
  esac
done

if [ "$REMOVE" = 1 ]; then
  rm -f "$RULE"
  echo "Removed. Lab Doctor can no longer restart this machine (the Restart button goes away after the next check)."
  exit 0
fi

USER_NAME=${USER_ARG:-$(stat -c %U "$(dirname "$0")")}
if ! id "$USER_NAME" >/dev/null 2>&1; then
  echo "There is no user called '$USER_NAME' on this machine."
  exit 1
fi
if [ "$USER_NAME" = "root" ]; then
  echo "Lab Doctor runs as root here, so it needs no extra permission."
  exit 0
fi
case "$USER_NAME" in
  *[!A-Za-z0-9._-]*) echo "Unexpected user name: $USER_NAME"; exit 1 ;;
esac

if command -v dpkg >/dev/null 2>&1 && ! dpkg -s polkitd >/dev/null 2>&1; then
  echo "Debian's permission service (polkitd) is not installed. It is needed so a normal user can be allowed to restart."
  if [ "$YES" = 1 ]; then
    answer=y
  else
    printf "Install it now with apt? [y/N] "
    read -r answer
  fi
  case "$answer" in
    y|Y|yes|YES) apt-get install -y polkitd ;;
    *) echo "Nothing was changed."; exit 1 ;;
  esac
fi

mkdir -p /etc/polkit-1/rules.d
cat > "$RULE" <<EOF
// Lab Doctor: the user '$USER_NAME' may restart this machine (and do nothing else with this rule).
// Written by allow-restart.sh. Remove it with: sh allow-restart.sh --remove
polkit.addRule(function(action, subject) {
    if ((action.id == "org.freedesktop.login1.reboot" ||
         action.id == "org.freedesktop.login1.reboot-multiple-sessions") &&
        subject.user == "$USER_NAME") {
        return polkit.Result.YES;
    }
});
EOF
chmod 644 "$RULE"
echo "Done: '$USER_NAME' may now restart this machine. The Restart button appears on Lab Doctor's page after the next check."
