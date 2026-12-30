"""Plain language: the optional built-in AI and the scrubbed prompt for an outside AI."""
import datetime
import hashlib
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .core import CFG, RUNTIME, STATE, audit, log_event, recent_events, scrub, DATA_DIR


AI_FILE = os.path.join(DATA_DIR, "ai_summaries.json")


AI_LOCK = threading.Lock()


AI_STATE = {"proc": None, "last_used": 0, "queue": [], "busy": False, "summaries": None}


AI_SYSTEM = ("You rewrite Lab Doctor alerts for a homelab owner who is not a command-line user. "
             "Rewrite the facts below as 3 short, friendly sentences: what happened, why, and what to do. "
             "Keep every name and number exactly as given. Add nothing that is not in the facts.")


def ai_cfg():
    c = CFG.get("ai", {})
    home = os.path.expanduser("~")
    return {
        "enabled": c.get("enabled", False),
        "server": c.get("server", os.path.join(home, "ai/llama/llama-server")),
        "model": c.get("model", os.path.join(home, "ai/models/qwen3.5-0.8b-q8.gguf")),
        "libs": c.get("libs", os.path.join(home, "ai/sysroot/usr/lib/x86_64-linux-gnu") + ":" + os.path.join(home, "ai/llama")),
        "port": c.get("port", 8091),
        "threads": c.get("threads", 4),
        "idle_unload_seconds": c.get("idle_unload_seconds", 300),
    }


def ai_summaries():
    if AI_STATE["summaries"] is None:
        try:
            with open(AI_FILE) as f:
                AI_STATE["summaries"] = json.load(f)
        except Exception:
            AI_STATE["summaries"] = {}
    return AI_STATE["summaries"]


def ai_key(f):
    h = hashlib.sha1("|".join(str(f.get(k, "")) for k in ("title", "cause", "fix")).encode()).hexdigest()[:10]
    return f["id"] + "|" + h


def ai_server_up(c):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{c['port']}/health", timeout=2) as r:
            r.read()
        return True
    except Exception:
        return False


def ai_start(c):
    if AI_STATE["proc"] and AI_STATE["proc"].poll() is None and ai_server_up(c):
        return True
    env = dict(os.environ, LD_LIBRARY_PATH=c["libs"])
    AI_STATE["proc"] = subprocess.Popen(
        [c["server"], "-m", c["model"], "--port", str(c["port"]), "--host", "127.0.0.1", "-c", "2048",
         "-t", str(c["threads"]), "--jinja", "--no-webui"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        if ai_server_up(c):
            return True
        if AI_STATE["proc"].poll() is not None:
            return False
        time.sleep(1)
    return False


def ai_stop():
    p = AI_STATE["proc"]
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except Exception:
            p.kill()
    AI_STATE["proc"] = None


def ai_write(f, c):
    facts = f"Problem: {f['title']} ({f['level']})"
    if f.get("detail"):
        facts += f"\nDetails: {f['detail']}"
    if f.get("cause"):
        facts += f"\nLikely cause (decided by Lab Doctor's playbook): {f['cause']}"
    if f.get("fix"):
        facts += f"\nFix (decided by the playbook): {f['fix']}"
    body = {"messages": [{"role": "system", "content": AI_SYSTEM}, {"role": "user", "content": scrub(facts)}],
            "max_tokens": 200, "temperature": 0.3, "chat_template_kwargs": {"enable_thinking": False}}
    t = time.time()
    req = urllib.request.Request(f"http://127.0.0.1:{c['port']}/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        text = json.load(r)["choices"][0]["message"]["content"].strip()
    return scrub(text), time.time() - t, body["messages"]


def ai_worker():
    while True:
        c = ai_cfg()   # read each time, so changes in Settings apply without a restart
        if not c["enabled"]:
            if AI_STATE["proc"]:
                ai_stop()
            time.sleep(5)
            continue
        with AI_LOCK:
            job = AI_STATE["queue"].pop(0) if AI_STATE["queue"] else None
            AI_STATE["busy"] = job is not None
        if job is None:
            if AI_STATE["proc"] and time.time() - AI_STATE["last_used"] > c["idle_unload_seconds"]:
                ai_stop()  # free the RAM when idle
            time.sleep(5)
            continue
        key, f = job
        try:
            if not ai_start(c):
                raise RuntimeError("model did not start")
            text, secs, sent = ai_write(f, c)
            AI_STATE["last_used"] = time.time()
            audit("ai.summary", finding=f["id"], title=f["title"], model=os.path.basename(c["model"]),
                  where="built-in (this machine)", sent=sent, received=text, seconds=round(secs, 1))
            with AI_LOCK:
                ai_summaries()[key] = {"text": text, "seconds": round(secs), "at": time.time()}
                tmp = AI_FILE + ".new"
                with open(tmp, "w") as fh:
                    json.dump(ai_summaries(), fh)
                os.replace(tmp, AI_FILE)
        except Exception as e:
            log_event("AI-FAILED", {"level": "info", "title": f"Summary for '{f['title']}' failed: {scrub(e)}"})
            audit("ai.summary.failed", finding=f["id"], title=f["title"], model=os.path.basename(c["model"]),
                  error=scrub(e))


def ai_queue_problems(results):
    """Ask for a plain-language summary of each warn/crit finding that doesn't have one yet."""
    if RUNTIME["one_shot"] or not ai_cfg()["enabled"]:
        return
    with AI_LOCK:
        known = ai_summaries()
        queued = {k for k, _ in AI_STATE["queue"]}
        for f in results:
            if f["level"] in ("crit", "warn"):
                k = ai_key(f)
                if k not in known and k not in queued:
                    AI_STATE["queue"].append((k, dict(f)))


def ai_summary_for(f):
    s = ai_summaries().get(ai_key(f))
    return s["text"] if s else None


def lab_setup():
    """The owner's own description (Settings → About my lab), or a short summary from the dependency map."""
    own = str(CFG.get("lab_description", "")).strip()
    if own:
        return scrub(own)
    from .depmap import MAP
    nodes = [n["name"] for n in MAP.get("nodes", [])]
    if not nodes:
        return "a Proxmox VE home lab (no details yet)."
    text = f"Proxmox VE with {len(nodes)} node{'s' if len(nodes) != 1 else ''} ({', '.join(nodes)}), {len(MAP.get('guests', []))} VMs and containers"
    nas = [n["name"] for n in MAP.get("nas", [])]
    if nas:
        text += f"; NAS: {', '.join(nas)}"
    return text + "."


def build_prompt():
    problems = [f for f in STATE["findings"] if f["level"] in ("crit", "warn")]
    healthy = [f["title"] for f in STATE["findings"] if f["level"] == "ok"]
    lines = [
        "I run a home lab and need help troubleshooting. Please explain the likely cause and give a safe,",
        "step-by-step fix. I am not a command-line user: explain every command and where to run it",
        "(Proxmox web shell of which node, or inside which container). Ask me for anything missing",
        "instead of guessing. Prefer the Proxmox web interface where possible.",
        "",
        "Setup: " + lab_setup(),
        "",
        f"Lab Doctor check run: {datetime.datetime.fromtimestamp(STATE['ran_at']):%d %b %Y %H:%M}" if STATE["ran_at"] else "No check run yet.",
        "",
        "PROBLEMS FOUND:" if problems else "No problems found by the automatic checks.",
    ]
    for f in problems:
        lines.append(f"- [{f['level'].upper()}] {f['title']}")
        if f.get("root_title"):
            lines.append(f"    Probably caused by: {f['root_title']} (from the dependency map)")
        if f.get("affects"):
            lines.append(f"    Probably causes: {', '.join(a['title'] for a in f['affects'])}")
        for key in ("detail", "cause", "fix"):
            if f.get(key):
                lines.append(f"    {key.capitalize() if key != 'cause' else 'Lab Doctor suspects'}: {f[key]}")
    if healthy:
        lines += ["", "Working normally: " + "; ".join(healthy)]
    events = recent_events()
    if events:
        lines += ["", "Recent changes:"] + ["  " + e.rstrip() for e in events]
    lines += ["", "What I observe myself: <describe what you see here>"]
    return scrub("\n".join(lines))
