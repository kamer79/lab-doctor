"""Audit checkpoints: a short line (month, number of records, latest hash) sent off this machine, silently, to
Telegram, so the owner holds a copy outside this machine. A rewritten or shortened audit log no longer matches it.
Lab Doctor never edits or deletes these messages. Someone holding the bot token could: Telegram then marks an
edited message "edited", and deleting works only for about 48 hours. A checkpoint the owner forwards (for example
to Saved Messages) is out of the bot's reach. The Audit tab compares a pasted checkpoint with the log as it is now."""
import re
import time

from .core import CFG, RUNTIME, SECRETS, audit, audit_months, read_audit, scrub, verify_audit
from .integrations import telegram_api, telegram_chat_id

CHECK_EVERY = 300            # how often the timer looks whether a checkpoint is due
SOON_AFTER = 600             # after a fix, setting change or update: send within about 10 minutes, not more often
RETRY_AFTER = 3600           # a failed send is tried again after an hour
LINE_RE = re.compile(r"(\d{4}-\d{2})\D{1,20}?(\d+)\s*records?\D{1,20}?([0-9a-f]{16})", re.I)


def enabled():
    return bool(CFG.get("audit_checkpoints", True) and SECRETS.get("TELEGRAM_BOT_TOKEN"))


def head():
    """The newest record of the newest month: (month, number of records in it, its hash), or None."""
    for month in audit_months():
        recs = read_audit(month, limit=10 ** 7)
        if recs:
            return month, len(recs), recs[0]["hash"]
    return None


def checkpoint_line(h):
    month, count, hsh = h
    return f"{month} · {count} record{'s' if count != 1 else ''} · {hsh}"


def last_checkpoint():
    """The newest checkpoint record (sent or failed), looked up once from the log and then kept in memory."""
    if "checkpoint_last" not in RUNTIME:
        RUNTIME["checkpoint_last"] = None
        for month in audit_months()[:2]:
            for r in read_audit(month, limit=10 ** 7):
                if r.get("kind") == "audit.checkpoint":
                    RUNTIME["checkpoint_last"] = {"at": _ts(r["ts"]), "ok": r.get("ok", False), "line": r.get("line", "")}
                    break
            if RUNTIME["checkpoint_last"]:
                break
    return RUNTIME["checkpoint_last"]


def _ts(iso):
    return time.mktime(time.strptime(iso, "%Y-%m-%dT%H:%M:%S"))


def due(now=None):
    if not enabled():
        return False
    now = now or time.time()
    last = last_checkpoint()
    if not last:
        return True
    gap = now - last["at"]
    if not last["ok"]:
        return gap >= RETRY_AFTER
    if RUNTIME.get("checkpoint_soon") and gap >= SOON_AFTER:
        return True
    return gap >= CFG.get("audit_checkpoint_hours", 24) * 3600


def send_checkpoint(reason="scheduled"):
    """Send the current checkpoint and record that it was sent. Returns None on success, else an error text."""
    h = head()
    if not h:
        return "The audit log is empty"
    line = checkpoint_line(h)
    text = f"🔏 Lab Doctor audit checkpoint\n{line}\n\nPaste the second line into Audit → Compare to check that the log wasn't rewritten. Forward one now and then to Saved Messages: there the bot can't touch it."
    try:
        res = telegram_api("sendMessage", {"chat_id": telegram_chat_id(), "text": text, "disable_notification": "true"})
        err = None if res.get("ok") else scrub(res.get("description", "refused"))
    except Exception as e:
        err = scrub(e)
    RUNTIME["checkpoint_soon"] = False
    audit("audit.checkpoint", title=("Checkpoint sent to Telegram: " if not err else "Checkpoint not sent: ") + line,
          line=line, month=h[0], records=h[1], head=h[2], reason=reason, ok=not err, error=err or "")
    RUNTIME["checkpoint_last"] = {"at": time.time(), "ok": not err, "line": line}
    return err


def checkpoint_tick(now=None):
    if due(now):
        send_checkpoint("after a change" if RUNTIME.get("checkpoint_soon") else "scheduled")


def checkpoint_loop():
    while True:
        try:
            checkpoint_tick()
        except Exception as e:
            print("audit checkpoint:", scrub(e), flush=True)
        time.sleep(CHECK_EVERY)


def compare(text):
    """Compare a checkpoint line with the log as it is now. Returns {"ok": bool, "text": explanation}."""
    m = LINE_RE.search(str(text or ""))
    if not m:
        return {"ok": False, "text": "That doesn't look like a checkpoint. Paste the line that looks like "
                                     "“2026-12 · 154 records · a1b2c3d4e5f60718”."}
    month, count, hsh = m.group(1), int(m.group(2)), m.group(3).lower()
    if month not in audit_months():
        pruned = any(r.get("kind") == "audit.pruned" and r.get("month") == month
                     for mm in audit_months() for r in read_audit(mm, limit=10 ** 7))
        return {"ok": pruned, "text": f"The audit file for {month} was removed by the keep-audit-log setting (that removal is recorded)."
                if pruned else f"The audit file for {month} is gone, and its removal isn't recorded. The log was tampered with."}
    recs = list(reversed(read_audit(month, limit=10 ** 7)))
    if count < 1:
        return {"ok": False, "text": "That checkpoint names no records."}
    if len(recs) < count:
        return {"ok": False, "text": f"{month} now has only {len(recs)} records; the checkpoint saw {count}. "
                                     f"{count - len(recs)} were removed from the end since then."}
    if recs[count - 1].get("hash") != hsh:
        return {"ok": False, "text": f"Record {count} of {month} is not the one the checkpoint saw. The log was rewritten up to that point."}
    ok, bad = verify_audit(month)
    if not ok and bad and bad <= count:
        return {"ok": False, "text": f"Record {count} still matches, but the chain is broken at record {bad}: a record before it was edited."}
    newer = len(recs) - count
    return {"ok": True, "text": f"Matches: the first {count} records of {month} are unchanged since this checkpoint"
                                + (f", and {newer} newer record{'s' if newer != 1 else ''} follow{'s' if newer == 1 else ''}." if newer else ".")}
