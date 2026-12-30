#!/bin/sh
# Stores one Lab Doctor secret on this machine only (secrets.env, readable by this user only).
# Usage: set-secret.sh admin | proxmox | sonarr | radarr | prowlarr | qbittorrent | printer | github | telegram | heartbeat
# Same folder as Lab Doctor's data: LABDOCTOR_DATA_DIR if set, else next to this script.
cd "${LABDOCTOR_DATA_DIR:-$(dirname "$0")}" || exit 1
umask 077

ask_hidden() {  # $1 = prompt; result in REPLY_HIDDEN
  printf "%s (nothing will show): " "$1"
  stty -echo; read -r REPLY_HIDDEN; stty echo; echo
  # Guard against pasting twice: keep one copy if the text is the same thing repeated.
  len=${#REPLY_HIDDEN}; half=$((len / 2))
  if [ "$len" -ge 16 ] && [ $((len % 2)) -eq 0 ]; then
    a=$(printf %s "$REPLY_HIDDEN" | cut -c1-$half); b=$(printf %s "$REPLY_HIDDEN" | cut -c$((half + 1))-"$len")
    [ "$a" = "$b" ] && REPLY_HIDDEN=$a && echo "(It looked pasted twice - kept one copy.)"
  fi
}

save() {  # $1 = key, $2 = value
  grep -v "^$1=" secrets.env 2>/dev/null > secrets.env.new
  printf '%s=%s\n' "$1" "$2" >> secrets.env.new
  mv secrets.env.new secrets.env
  chmod 600 secrets.env
}

case "$1" in
  admin)
    # The Settings tab password. Only a scrambled (hashed) form is stored.
    exec python3 labdoctor.py --set-admin-password ;;
  proxmox)
    printf "Proxmox token ID [root@pam!labdoctor]: "; read -r ID
    [ -z "$ID" ] && ID='root@pam!labdoctor'
    ask_hidden "Paste the token Secret"; [ -z "$REPLY_HIDDEN" ] && { echo "Nothing saved."; exit 1; }
    save PVE_TOKEN_ID "$ID"; save PVE_TOKEN_SECRET "$REPLY_HIDDEN" ;;
  sonarr|radarr|prowlarr)
    NAME=$(echo "$1" | tr '[:lower:]' '[:upper:]')
    ask_hidden "Paste the $1 API key"; [ -z "$REPLY_HIDDEN" ] && { echo "Nothing saved."; exit 1; }
    save "${NAME}_API_KEY" "$REPLY_HIDDEN" ;;
  printer)
    ask_hidden "Paste the Moonraker API key (only if the printer asks for one)"; [ -z "$REPLY_HIDDEN" ] && { echo "Nothing saved."; exit 1; }
    save MOONRAKER_API_KEY "$REPLY_HIDDEN" ;;
  github)
    ask_hidden "Paste the GitHub fine-grained token (read-only)"; [ -z "$REPLY_HIDDEN" ] && { echo "Nothing saved."; exit 1; }
    save GITHUB_TOKEN "$REPLY_HIDDEN" ;;
  telegram)
    ask_hidden "Paste the Telegram bot token from BotFather"; [ -z "$REPLY_HIDDEN" ] && { echo "Nothing saved."; exit 1; }
    save TELEGRAM_BOT_TOKEN "$REPLY_HIDDEN" ;;
  heartbeat)
    ask_hidden "Paste the Healthchecks.io ping URL"; [ -z "$REPLY_HIDDEN" ] && { echo "Nothing saved."; exit 1; }
    save HEARTBEAT_URL "$REPLY_HIDDEN" ;;
  qbittorrent)
    printf "qBittorrent username: "; read -r U
    ask_hidden "qBittorrent password"; [ -z "$U" ] || [ -z "$REPLY_HIDDEN" ] && { echo "Nothing saved."; exit 1; }
    save QBIT_USER "$U"; save QBIT_PASS "$REPLY_HIDDEN" ;;
  *)
    echo "Usage: $0 admin | proxmox | sonarr | radarr | prowlarr | qbittorrent | printer | github | telegram | heartbeat"; exit 1 ;;
esac
echo "Saved. Only user $(whoami) can read secrets.env. Lab Doctor picks it up within 5 minutes."
