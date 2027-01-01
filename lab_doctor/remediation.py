"""One-click fixes: pre-written recipes that run only after approval, and phone approval links."""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .core import CFG, SECRETS, audit, log_event, page_url, scrub
from .security import PVE_OPENER
from .collectors import PVE
from .rootcause import note_fix, record_verification, services_of, verify_fix
from . import restart as rs

VERIFY_WAITS = (3, 20, 45, 90, 180)       # seconds between checks after a fix: about 6 minutes in all


# A fix is a recipe written in advance for one known problem. It runs only after the owner approves it
# (on the page with the Settings password, or with a one-time phone link). It uses a separate Proxmox
# token that can only power guests on and off. What to act on is taken from Lab Doctor's own latest
# check, never from the request, and is checked again just before acting.
FIX_REGISTRY = {}      # finding id -> recipe, from the latest check run


FIX_STATE = {"busy": False, "fid": None, "steps": [], "result": None, "ok": None, "at": 0}


FIX_LOCK = threading.Lock()


FIX_LAST = {}          # finding id -> time of the last attempt


APPROVALS = {}         # one-time phone code -> {"fid", "expires", "used"}


FIX_COOLDOWN = 600


APPROVAL_MINUTES = 15


RESTART_WAIT = 180      # seconds: if the machine is still up after this, the restart didn't happen


def fixes_ready():
    return bool(SECRETS.get("PVE_POWER_TOKEN_ID") and SECRETS.get("PVE_POWER_TOKEN_SECRET"))


def actions_allowed():
    """1.11.0: chosen at install (or in Settings → Access): "look" = checks and alerts only; "act" = also the actions
    you approve. Installs from before 1.11.0 have no choice saved and keep working as they did."""
    return CFG.get("access", "act") != "look"


def fix_ready(fid):
    """This fix can run: most need the power token; restarting Lab Doctor's own machine through the system doesn't."""
    if not actions_allowed():
        return False
    r = FIX_REGISTRY.get(fid) or {}
    if r.get("recipe") == "host.restart" and r.get("how") == "system":
        return True
    return fixes_ready()


def fix_plan(fid):
    r = FIX_REGISTRY.get(fid)
    if not r:
        return None
    if r["recipe"] == "guest.start":
        what = f"{'container' if r['kind'] == 'lxc' else 'VM'} {r['vmid']} {r['name']}".strip()
        return {"fid": fid, "recipe": r["recipe"], "label": f"Start {what}",
                "steps": [f"Check again that {what} on {r['node']} is still stopped and set to start on boot",
                          "Ask Proxmox to start it (power token, start only)",
                          "Wait for Proxmox to report the start finished (up to 2 minutes)",
                          "Check it is running, then run all checks again"],
                "where": f"Proxmox node {r['node']}", "affects": f"Only {what}. Nothing is changed in its settings."}
    if r["recipe"] == "host.restart":
        tie = rs.qdevice_here()
        guest = r.get("how") == "guest"
        what = f"{'container' if r.get('kind') == 'lxc' else 'VM'} {r.get('vmid')} {r.get('name', '')}".strip() if guest else ""
        return {"fid": fid, "recipe": r["recipe"], "label": f"Restart this machine ({what})" if guest else "Restart this machine",
                "steps": ["Check again that a restart is still needed" + (" and that the cluster keeps enough votes without this tie-breaker" if tie else ""),
                          "Write a note, so Lab Doctor can confirm the restart when it starts again",
                          (f"Ask Proxmox to restart {what} (power token)" if guest else "Ask the system to restart (systemctl reboot)"),
                          "Lab Doctor is off for about 2 minutes, then this page reconnects by itself"],
                "where": f"Proxmox node {r.get('node')}" if guest else "The machine Lab Doctor runs on",
                "affects": "Lab Doctor stops for about 2 minutes and starts again by itself." +
                           (" This machine is also the cluster's tie-breaker: the cluster keeps running on its nodes meanwhile." if tie else "")}
    return None


def pve_power_post(path):
    """POST with the power token. Tries each node in turn, like the read-only client."""
    tid, sec = SECRETS.get("PVE_POWER_TOKEN_ID"), SECRETS.get("PVE_POWER_TOKEN_SECRET")
    last = None
    for host in CFG.get("pve_hosts", []):
        req = urllib.request.Request(f"https://{host}:8006/api2/json{path}", data=b"", method="POST",
                                     headers={"Authorization": f"PVEAPIToken={tid}={sec}"})
        try:
            with PVE_OPENER.open(req, timeout=15) as r:
                return json.load(r)["data"]
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise RuntimeError(f"Proxmox refused the power token (HTTP {e.code}) - check its permission on /vms")
            last = f"HTTP {e.code}"
        except Exception as e:
            last = e
    raise RuntimeError(f"No Proxmox node answered ({scrub(last)})")


def _fix_step(text):
    FIX_STATE["steps"].append({"t": time.time(), "text": text})


def run_fix(fid, who, via):
    r = FIX_REGISTRY.get(fid)
    plan = fix_plan(fid)
    FIX_STATE.update(fid=fid, steps=[], result=None, ok=None, at=time.time(), label=plan["label"])
    audit("fix.approved", title=f"Fix approved: {plan['label']}", finding=fid, recipe=r["recipe"], by=who, via=via,
          plan=plan["steps"])
    note_fix(fid, f"Fix approved ({'phone' if via == 'phone' else 'page'}): {plan['label']}")
    ok, result = False, ""
    try:
        if r["recipe"] == "guest.start":
            node, kind, vmid = r["node"], r["kind"], r["vmid"]
            pve = PVE()
            _fix_step(plan["steps"][0])
            status = pve.get(f"/nodes/{node}/{kind}/{vmid}/status/current")
            if status.get("status") == "running":
                ok, result = True, "It is already running - nothing to do."
                return
            if not int(pve.get(f"/nodes/{node}/{kind}/{vmid}/config").get("onboot", 0)):
                result = "It is no longer set to start on boot - not started."
                return
            _fix_step(plan["steps"][1])
            upid = pve_power_post(f"/nodes/{node}/{kind}/{vmid}/status/start")
            _fix_step(plan["steps"][2])
            task = {}
            for _ in range(60):
                time.sleep(2)
                task = PVE().get(f"/nodes/{node}/tasks/{urllib.parse.quote(upid, safe='')}/status")
                if task.get("status") == "stopped":
                    break
            if task.get("status") != "stopped":
                result = "Proxmox did not finish the start within 2 minutes - check the task log in Proxmox."
                return
            if task.get("exitstatus") != "OK":
                result = f"Proxmox reported: {scrub(task.get('exitstatus'))}"
                return
            _fix_step(plan["steps"][3])
            time.sleep(3)
            now = PVE().get(f"/nodes/{node}/{kind}/{vmid}/status/current").get("status")
            ok = now == "running"
            result = "Started and running." if ok else f"Proxmox started it but it is now '{now}' - it may be crashing; check its log."
        elif r["recipe"] == "host.restart":
            result = _restart(r, plan, fid, who)
    except Exception as e:
        rs.clear()
        result = scrub(e)
    finally:
        _fix_step(("✓ " if ok else "✗ ") + result)
        audit("fix.result", title=f"Fix {'worked' if ok else 'did not work'}: {plan['label']}", finding=fid,
              ok=ok, result=result, steps=[s["text"] for s in FIX_STATE["steps"]], by=who)
        log_event("FIX-OK" if ok else "FIX-FAILED", {"level": "info", "title": f"{plan['label']}: {result}"})
        note_fix(fid, ("Proxmox: " if ok else "✗ Fix failed: ") + result)
        from .runner import run_checks  # late import: runner uses this module
        if ok:      # done only when the problem is gone and the services in it answer again
            threading.Thread(target=verify_after_fix, args=(fid, plan["label"], result, who, run_checks), daemon=True).start()
        else:
            FIX_STATE.update(busy=False, ok=False, result=result)
            threading.Thread(target=run_checks, daemon=True).start()


def _restart(r, plan, fid, who):
    """Returns only when the restart did not happen (as a text); when it does, Lab Doctor simply stops here."""
    _fix_step(plan["steps"][0])
    if rs.qdevice_here():
        try:
            safe, text = rs.votes_after(PVE().get("/cluster/status"))
        except Exception as e:
            return f"Not restarted: couldn't check the cluster's votes ({scrub(e)})"
        if not safe:
            return f"Not restarted: {text}. Bring the other nodes back first."
    _fix_step(plan["steps"][1])
    rs.mark({"at": time.time(), "by": who, "fid": fid, "label": plan["label"]})
    _fix_step(plan["steps"][2])
    if r.get("how") == "guest":
        pve_power_post(f"/nodes/{r['node']}/{r['kind']}/{int(r['vmid'])}/status/reboot")
    else:
        code, out = rs.RUN(["systemctl", "reboot"])
        if code != 0:
            rs.clear()
            return "The system refused the restart: " + (scrub(out)[:200] or f"exit code {code}") + \
                ". Run allow-restart.sh once as root (see the notice)."
    audit("host.restart", title="Restart of this machine requested", finding=fid, by=who, how=r.get("how"))
    _fix_step(plan["steps"][3])
    time.sleep(RESTART_WAIT)
    rs.clear()
    return f"Asked for a restart, but the machine is still running after {RESTART_WAIT // 60} minutes. Restart it by hand."


def restart_followup():
    """At start-up: report whether the restart Lab Doctor asked for really happened."""
    got = rs.after_start()
    if not got:
        return None
    ok, text, info = got
    fid = info.get("fid", "ver.host.restart")
    FIX_STATE.update(busy=False, fid=fid, ok=ok, result=text, label=info.get("label", "Restart this machine"), at=time.time(),
                     steps=[{"t": time.time(), "text": ("✓ " if ok else "✗ ") + text}])
    note_fix(fid, ("✓ " if ok else "✗ ") + text)
    log_event("FIX-OK" if ok else "FIX-FAILED", {"level": "info", "title": text})
    return ok


def verify_after_fix(fid, label, started, who, run_checks):
    from .core import STATE
    svcs = services_of(fid)
    _fix_step("Checking that it works" + (f": waiting for {', '.join(x[4:] for x in svcs)} to answer" if svcs else ""))
    ok, text = False, "not checked"
    try:
        for wait in VERIFY_WAITS:
            time.sleep(wait)
            run_checks()                        # returns at once if a run is going on: wait for that one
            for _ in range(120):
                if not STATE["running"]:
                    break
                time.sleep(0.5)
            ok, text = verify_fix(fid, STATE["findings"])
            if ok:
                break
    except Exception as e:
        text = scrub(e)
    finally:
        record_verification(fid, label, ok, text, who)
        result = (f"Verified: {text}." if ok else f"{started} But not confirmed yet: {text}. Check it, or try again later.")
        _fix_step(("✓ Verified: " if ok else "✗ Not confirmed: ") + text)
        FIX_STATE.update(busy=False, ok=ok, result=result)


def start_fix(fid, who, via):
    """Validate and start a fix in the background. Returns an error text or None."""
    if not actions_allowed():
        return "Lab Doctor is set to look only. To allow actions you approve: Settings → Access → What Lab Doctor may do"
    if fid not in FIX_REGISTRY:
        return "This problem is no longer in the latest check - nothing to fix"
    if not fix_ready(fid):
        return "One-click fixes are not set up (Settings → Integrations → Proxmox power token)"
    with FIX_LOCK:
        if FIX_STATE["busy"]:
            return "Another fix is running - wait for it to finish"
        wait = FIX_COOLDOWN - (time.time() - FIX_LAST.get(fid, 0))
        if wait > 0:
            return f"This fix was tried a moment ago - wait {int(wait // 60) + 1} min before trying again"
        FIX_STATE["busy"] = True
        FIX_LAST[fid] = time.time()
    revoke_approvals(fid, who, reason="the fix was started, so its other links were closed")
    threading.Thread(target=run_fix, args=(fid, who, via), daemon=True).start()
    return None


def new_approval(fid):
    import secrets as _s
    now = time.time()
    for c in [c for c, a in APPROVALS.items() if a["expires"] < now]:
        del APPROVALS[c]
    code = _s.token_urlsafe(16)
    APPROVALS[code] = {"fid": fid, "expires": now + APPROVAL_MINUTES * 60, "used": False, "created": now,
                       "label": fix_plan(fid)["label"], "ref": __import__("hashlib").sha256(code.encode()).hexdigest()[:8]}
    audit("fix.offered", title=f"Phone approval link sent: {fix_plan(fid)['label']}", finding=fid,
          valid_minutes=APPROVAL_MINUTES)
    return f"{page_url()}/approve/{code}"


def list_approvals():
    now = time.time()
    return [{"ref": a["ref"], "label": a.get("label", ""), "expires": a["expires"], "created": a.get("created", 0)}
            for a in APPROVALS.values() if not a["used"] and a["expires"] > now]


def revoke_approvals(ref, who, reason="revoked by hand"):
    n = 0
    for a in APPROVALS.values():
        if not a["used"] and (ref == "all" or a["ref"] == ref or a["fid"] == ref):
            a["used"] = True
            n += 1
            audit("fix.link.revoked", title=f"Phone approval link revoked: {a.get('label', '')}", link=a["ref"], by=who,
                  reason=reason)
    return n


def approval(code):
    a = APPROVALS.get(code)
    if not a or a["used"] or a["expires"] < time.time():
        return None
    return a


APPROVE_PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Approve fix · Lab Doctor</title><link rel="icon" href="/logo.png"><style>
body{margin:0;font:16px/1.5 system-ui,sans-serif;background:#0d1117;color:#e6edf3;padding:18px}main{max-width:520px;margin:auto}
.box{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:16px;margin:12px 0}h1{font-size:20px;margin:0 0 4px}
.m{color:#8b949e;font-size:14px}ol{padding-left:20px}button{font:inherit;border:0;border-radius:10px;padding:12px 18px;width:100%;margin-top:8px;cursor:pointer}
.go{background:#378ADD;color:#fff}.no{background:#30363d;color:#e6edf3}img{width:36px;height:36px;border-radius:8px;vertical-align:middle;margin-right:8px}
</style></head><body><main><div><img src="/logo.png" alt=""><b>Lab Doctor</b> <span class="m">by Lab Next Door</span></div><div id="c" class="box">Loading…</div></main>
<script>
const code=location.pathname.split('/').pop(),c=document.getElementById('c');
function el(t,a={},...k){const e=document.createElement(t);for(const[x,v]of Object.entries(a))e.setAttribute(x,v);for(const y of k)e.append(y.nodeType?y:document.createTextNode(y));return e}
async function show(){const r=await fetch('/api/approve/'+code);const d=await r.json();
 if(!r.ok){c.replaceChildren(el('h1',{},'Link not valid'),el('p',{class:'m'},d.error||'This approval link was used, expired, or the problem has cleared.'));return}
 const p=d.plan;c.replaceChildren(el('h1',{},'🔧 '+p.label),el('p',{class:'m'},'Problem: '+d.title),el('p',{},'What will happen:'),el('ol',{},...p.steps.map(s=>el('li',{},s))),
  el('p',{class:'m'},'Where: '+p.where+'. '+p.affects+' Valid until '+new Date(d.expires*1000).toLocaleTimeString()+'.'),
  Object.assign(el('button',{class:'go'},'Approve and run'),{onclick:go}),Object.assign(el('button',{class:'no'},'Not now'),{onclick:()=>{c.replaceChildren(el('h1',{},'Nothing was done.'),el('p',{class:'m'},'You can close this page.'))}}))}
async function go(){c.replaceChildren(el('h1',{},'Running…'));const r=await fetch('/api/approve/'+code,{method:'POST',headers:{'X-Lab-Doctor':'1'}});const d=await r.json();
 if(!r.ok){c.replaceChildren(el('h1',{},'Not run'),el('p',{class:'m'},d.error||'Refused'));return}poll()}
async function poll(){const d=await(await fetch('/api/approve/'+code+'/progress')).json();
 c.replaceChildren(el('h1',{},d.busy?'Running…':d.ok?'✅ Done':'❌ Did not work'),el('ol',{},...d.steps.map(s=>el('li',{},s.text))));if(d.busy)setTimeout(poll,2000)}
show();
</script></body></html>"""
