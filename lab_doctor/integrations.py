"""Alerts out: Home Assistant (phone), Telegram, the heartbeat ping, and alert debouncing."""
import datetime
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from .core import CFG, RUNTIME, SECRETS, STATE, audit, page_url, load_alert_state, log_event, save_alert_state, save_secret, scrub
from .remediation import FIX_REGISTRY, fix_plan, fix_ready, new_approval
from .incidents import active_maint, maint_covers


def send_ha(title, message, level, tag, approve_url=None):
    """POST to the Home Assistant webhook. Returns None on success, else an error text."""
    url, hook = CFG.get("ha_url"), SECRETS.get("HA_WEBHOOK_ID")
    if not url or not hook:
        return "Home Assistant alerts not set up"
    payload = {"title": scrub(title), "message": scrub(message)[:900], "level": level, "tag": tag,
               "url": page_url()}
    if approve_url:
        payload["approve_url"] = approve_url
    body = json.dumps(payload).encode()
    req = urllib.request.Request(f"{url.rstrip('/')}/api/webhook/{hook}", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return None if r.status < 300 else f"HTTP {r.status}"
    except Exception as e:
        return scrub(e)


def telegram_api(method, params=None):
    token = SECRETS.get("TELEGRAM_BOT_TOKEN")
    data = urllib.parse.urlencode(params).encode() if params else None
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=data)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def telegram_chat_id():
    """The chat to message: saved, or found from the last private message sent to the bot."""
    if SECRETS.get("TELEGRAM_CHAT_ID"):
        return SECRETS["TELEGRAM_CHAT_ID"]
    updates = telegram_api("getUpdates").get("result", [])
    chats = [u["message"]["chat"]["id"] for u in updates
             if u.get("message", {}).get("chat", {}).get("type") == "private"]
    if not chats:
        raise RuntimeError("no chat yet - open the bot in Telegram and send it a message")
    save_secret("TELEGRAM_CHAT_ID", str(chats[-1]))
    return SECRETS["TELEGRAM_CHAT_ID"]


def send_telegram(title, message, approve_url=None):
    """Returns None on success, else an error text."""
    if not SECRETS.get("TELEGRAM_BOT_TOKEN"):
        return "Telegram not set up"
    try:
        text = scrub(f"{title}\n{message}\n\n{page_url()}")[:3400]
        if approve_url:
            text += f"\n\n🔧 Review and approve the fix (15 min, home network only):\n{approve_url}"
        res = telegram_api("sendMessage", {"chat_id": telegram_chat_id(), "text": text,
                                           "disable_web_page_preview": "true"})
        return None if res.get("ok") else scrub(res.get("description", "refused"))
    except Exception as e:
        return scrub(e)


def send_alert(title, message, level, tag, via=None, approve_url=None):
    """Home Assistant first; Telegram if Home Assistant can't be reached (or when asked for)."""
    if via != "telegram":
        err = send_ha(title, message, level, tag, approve_url)
        audit("alert", channel="phone (Home Assistant)", level=level, title=title, message=message,
              ok=not err, error=err or "", approve_button=bool(approve_url))
        if not err:
            log_event("ALERT-SENT", {"level": level, "title": f"{title} (phone)"})
            return True
        log_event("ALERT-FAILED", {"level": level, "title": f"Home Assistant: {err}"})
        if via == "ha-only":
            return False
    err = send_telegram(title, message, approve_url)
    audit("alert", channel="Telegram", level=level, title=title, message=message, ok=not err, error=err or "",
          approve_button=bool(approve_url))
    if not err:
        log_event("ALERT-SENT", {"level": level, "title": f"{title} (Telegram)"})
        return True
    log_event("ALERT-FAILED", {"level": level, "title": f"Telegram: {err}"})
    return False


HEARTBEAT_EVERY = 300          # matches the Healthchecks.io setup in Settings: period 5 minutes, grace 10


def checks_alive(now=None):
    """True while the check loop is keeping its rhythm: the last run ended within two check intervals
    (at least 15 minutes), or the first run since start is still due. A stuck loop stops the heartbeat."""
    now = now or time.time()
    allowed = max(2 * CFG.get("interval_seconds", 300), 900)
    last = STATE.get("ran_at") or RUNTIME.get("started_at") or now
    return now - last <= allowed


def heartbeat_tick(now=None):
    """One step of the heartbeat timer: ping while the checks keep running, hold the ping back if they stalled."""
    if checks_alive(now):
        heartbeat()
    elif SECRETS.get("HEARTBEAT_URL"):
        STATE["heartbeat"] = {"ok": False, "at": time.time(), "error": "checks stalled; ping held back"}


def heartbeat_loop():
    """Ping on its own timer, so a long check interval (up to 1 hour) doesn't look like Lab Doctor is down."""
    while True:
        heartbeat_tick()
        time.sleep(HEARTBEAT_EVERY)


def heartbeat():
    """Tell the outside dead-man's switch that Lab Doctor is alive. Carries no lab data."""
    url = SECRETS.get("HEARTBEAT_URL")
    if not url:
        return
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            r.read()
        STATE["heartbeat"] = {"ok": True, "at": time.time()}
    except Exception as e:
        STATE["heartbeat"] = {"ok": False, "at": time.time(), "error": scrub(e)}
        print("heartbeat failed:", scrub(e), flush=True)


def process_alerts(results):
    """Debounced alerts: needs N runs in a row to alert and N runs absent to clear."""
    if RUNTIME["one_shot"] or not CFG.get("alerts_enabled", True):
        return
    need = CFG.get("alert_after_runs", 2)
    cooldown = CFG.get("realert_cooldown_minutes", 60) * 60
    remind = CFG.get("critical_reminder_hours", 6) * 3600
    now = time.time()
    st = load_alert_state()
    active = {f["id"]: f for f in results if f["level"] in ("warn", "crit") and not f.get("dismissed") and not f.get("maint")
              and not f.get("root")}
    # under maintenance, or caused by another problem (its alert names this one): neither alerted nor "cleared"
    frozen = {f["id"] for f in results if f.get("maint") or (f.get("root") and f["level"] in ("warn", "crit"))}
    new_problems, cleared, reminders = [], [], []
    for fid, f in active.items():
        s = st.setdefault(fid, {"seen": 0, "gone": 0, "alerted": 0, "cleared_at": 0})
        s.update(seen=s["seen"] + 1, gone=0, level=f["level"], title=f["title"])
        if not s["alerted"] and s["seen"] >= need and (not s["cleared_at"] or now - s["cleared_at"] > cooldown):
            s["alerted"] = now
            new_problems.append(f)
        elif s["alerted"] and f["level"] == "crit" and now - s.get("reminded", s["alerted"]) > remind:
            s["reminded"] = now
            reminders.append(f)
    live = active_maint()
    for fid, s in list(st.items()):
        if fid in active or fid in frozen:
            continue
        if any(maint_covers(m, {"id": fid, "title": s.get("title", "")}) for m in live):
            continue   # cleared during maintenance: the "Cleared" message waits until maintenance ends
        s.update(gone=s["gone"] + 1, seen=0)
        if s["alerted"] and s["gone"] >= need:
            cleared.append(s.get("title", fid))
            s.update(alerted=0, cleared_at=now)
            s.pop("reminded", None)
        if not s["alerted"] and s["gone"] > need and (not s["cleared_at"] or now - s["cleared_at"] > cooldown):
            del st[fid]
    stamp = datetime.datetime.now().strftime("%H:%M")
    if new_problems:
        level = "crit" if any(f["level"] == "crit" for f in new_problems) else "warn"
        approve_url = None
        if len(new_problems) == 1:
            f = new_problems[0]
            title, message = f["title"], f.get("fix") or f.get("cause") or f.get("detail") or ""
            if f.get("affects"):
                n = len(f["affects"])
                title += f" ({n} affected)"
                message = "Affected: " + ", ".join(a["title"] for a in f["affects"][:8]) + \
                    (f" and {n - 8} more" if n > 8 else "") + (".\n\n" + message if message else ".")
        else:
            title = f"{len(new_problems)} homelab problems"
            message = "\n".join(f"• {f['title']}" + (f" ({len(f['affects'])} affected)" if f.get("affects") else "")
                                for f in new_problems)
        fixable = [f for f in new_problems if f["id"] in FIX_REGISTRY and fix_ready(f["id"])]
        if fixable and CFG.get("fix_phone_approval", True):
            approve_url = new_approval(fixable[0]["id"])
            message = (message + "\n\n" if len(new_problems) > 1 else "") + \
                f"🔧 One-click fix available: {fix_plan(fixable[0]['id'])['label']}."
        send_alert(("🔴 " if level == "crit" else "🟠 ") + title, message, level, f"labdoctor-{stamp}",
                   approve_url=approve_url)
    for f in reminders:
        send_alert("🔴 Still a problem: " + f["title"], f.get("fix", ""), "crit", f"labdoctor-remind-{f['id']}")
    if cleared:
        title = "🟢 Cleared: " + cleared[0] if len(cleared) == 1 else f"🟢 {len(cleared)} problems cleared"
        send_alert(title, "\n".join(f"• {t}" for t in cleared), "clear", f"labdoctor-clear-{stamp}")
    save_alert_state(st)
