"""Golden master: run a copy of Lab Doctor against the fake lab and record what it does, through its web
interface only. Used to prove that restructuring the code changed nothing a user can see.

    python3 tests/golden.py <program folder> <output.json>
"""
import hashlib
import http.cookiejar
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakelab import FakeLab, write_site  # noqa: E402

PROGRAM = ["labdoctor.py", "lab_doctor", "assets", "set-secret.sh", "allow-restart.sh", "UPDATE_FILES", "CHANGELOG.md"]
PASSWORD = "correct-horse-battery"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def norm(v):
    if isinstance(v, str):
        v = re.sub(r"[0-9a-f]{16,}", "<hex>", v)
        v = re.sub(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b", "<month>", v)   # dates change every month
        return re.sub(r"\d+", "#", v)
    if isinstance(v, list):
        return [norm(x) for x in v]
    if isinstance(v, dict):
        return {k: norm(x) for k, x in sorted(v.items())}
    return v


class Client:
    def __init__(self, base):
        self.base = base
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path, body=None, header=True, anon=False):
        h = {"Content-Type": "application/json"}
        if header:
            h["X-Lab-Doctor"] = "1"
        req = urllib.request.Request(self.base + path, headers=h,
                                     data=None if body is None else json.dumps(body).encode())
        op = urllib.request.build_opener() if anon else self.op
        try:
            r = op.open(req, timeout=60)
            raw = r.read()
            code = r.status
        except urllib.error.HTTPError as e:
            raw, code = e.read(), e.code
        try:
            return code, json.loads(raw)
        except ValueError:
            return code, raw.decode(errors="replace")


def wait_run(c, after):
    for _ in range(120):
        code, d = c.call("/api/report")
        if code == 200 and d.get("ran_at") and d["ran_at"] > after and not d.get("running"):
            return d
        time.sleep(0.5)
    raise RuntimeError("no check run finished")


def capture(program, out_path):
    work = tempfile.mkdtemp(prefix="ld-golden-")
    for item in PROGRAM:
        src = os.path.join(program, item)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(work, item), ignore=shutil.ignore_patterns("__pycache__"))
        elif os.path.isfile(src):
            shutil.copy2(src, work)
    lab = FakeLab().start()
    port = free_port()
    write_site(work, lab, port)
    salt = "00" * 16
    h = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), bytes.fromhex(salt), 200_000).hex()
    with open(os.path.join(work, "secrets.env"), "a") as f:
        f.write(f"ADMIN_PASS_HASH=pbkdf2$200000${salt}${h}\n")
    proc = subprocess.Popen([sys.executable, "labdoctor.py"], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = {}
    try:
        c = Client(f"http://127.0.0.1:{port}")
        for _ in range(60):
            try:
                c.call("/api/session")
                break
            except OSError:
                time.sleep(0.25)
        out["anon"] = {p: c.call(p, anon=True)[0] for p in
                       ["/", "/api/session", "/api/report", "/prompt", "/api/audit", "/api/settings", "/api/update",
                        "/reporter/install.sh", "/api/fix/progress"]}
        out["anon_post"] = {p: c.call(p, {}, anon=True)[0] for p in ["/run", "/test-alert", "/api/dismiss"]}
        out["login_wrong"] = c.call("/api/login", {"password": "nope"})[0]
        out["login_no_header"] = c.call("/api/login", {"password": PASSWORD}, header=False)[0]
        out["login"] = c.call("/api/login", {"password": PASSWORD})[0]
        r1 = wait_run(c, 0)
        keep = ("id", "level", "title", "detail", "cause", "fix", "fix_label")
        out["run1"] = norm([{k: f.get(k) for k in keep} for f in r1["findings"]])
        out["report_keys"] = sorted(r1.keys())
        out["run_no_header"] = c.call("/run", {}, header=False)[0]
        c.call("/run", {})
        r2 = wait_run(c, r1["ran_at"])
        out["run2"] = norm([{k: f.get(k) for k in keep} for f in r2["findings"]])
        time.sleep(1)
        out["alerts"] = norm([{k: a.get(k) for k in ("title", "message", "level")} | {"approve": "approve_url" in a}
                              for a in lab.alerts])
        code, prompt = c.call("/prompt")
        out["prompt"] = sorted(norm(prompt if isinstance(prompt, str) else json.dumps(prompt)).splitlines())
        out["prompt_has_secret"] = any(s in str(prompt) for s in ("11111111-2222", "66666666-7777", "test-hook-0123"))
        code, plan = c.call("/api/fix/plan/guest.stopped.102")
        out["fix_plan"] = norm(plan)
        out["fix_unknown"] = c.call("/api/fix/approve/guest.stopped.999", {})[0]
        fa = c.call("/api/fix/approve/guest.stopped.102", {})
        out["fix_approve"] = fa[0]
        if os.environ.get("GOLDEN_DEBUG"):
            print("DEBUG approve:", fa, plan, [f["id"] for f in r2["findings"]], file=sys.stderr)
        for _ in range(60):
            code, p = c.call("/api/fix/progress")
            if not p.get("busy"):
                break
            time.sleep(0.5)
        out["fix_result"] = norm({"ok": p.get("ok"), "result": p.get("result"), "steps": [s["text"] for s in p["steps"]]})
        out["fix_again"] = c.call("/api/fix/approve/guest.stopped.102", {})[0]
        out["pve_posts"] = [(m, p, t) for m, p, t in lab.calls if m == "POST"]
        out["read_token_never_posts"] = all(t == "power" for m, p, t in lab.calls if m == "POST")
        out["power_token_gets"] = sorted({p for m, p, t in lab.calls if m == "GET" and t == "power"})
        time.sleep(2)
        code, now = c.call("/api/report")
        r3 = now if now.get("ran_at") != r2["ran_at"] else wait_run(c, r2["ran_at"])
        out["after_fix_has_stuck"] = any(f["id"] == "guest.stopped.102" for f in r3["findings"])
        out["dismiss"] = c.call("/api/dismiss", {"id": "node.n1.ram"})[0]
        code, d = c.call("/api/report")
        out["dismissed_ids"] = [f["id"] for f in d.get("dismissed", [])]
        out["maint_start"] = c.call("/api/maintenance/start", {"kind": "node", "target": "n1", "minutes": 30, "note": "t"})[0]
        code, d = c.call("/api/report")
        out["maint_ids"] = sorted(f["id"] for f in d.get("maint_findings", []))
        out["maint_windows"] = norm([m["label"] for m in d.get("maintenance", [])])
        out["maint_end"] = c.call("/api/maintenance/end", {"id": d["maintenance"][0]["id"]})[0]
        code, sv = c.call("/api/settings")
        out["settings_keys"] = sorted(sv.keys())
        out["integrations"] = [(i["id"], i["state"]) for i in sv["integrations"]]
        out["test_proxmox"] = norm(c.call("/api/integration/proxmox/test", {})[1].get("msg"))
        out["test_power"] = norm(c.call("/api/integration/proxmoxpower/test", {})[1].get("msg"))
        out["settings_bad"] = norm(c.call("/api/settings", {"interval_seconds": 5}))
        out["settings_ok"] = norm(c.call("/api/settings", {"interval_seconds": 600})[1].get("changed"))
        code, a = c.call("/api/audit")
        out["audit_chain_ok"] = a["chain_ok"]
        out["audit_kinds"] = sorted({r["kind"] for r in a["records"]})
        out["audit_has_secret"] = any(s in json.dumps(a) for s in ("11111111-2222", "66666666-7777", "test-hook-0123"))
        out["logout"] = c.call("/api/logout", {})[0]
        out["after_logout"] = c.call("/api/report")[0]
    finally:
        proc.terminate()
        log = proc.communicate(timeout=10)[0].decode(errors="replace")
        if os.environ.get("GOLDEN_DEBUG"):
            print(log[-3000:], file=sys.stderr)
        lab.stop()
        shutil.rmtree(work, ignore_errors=True)
    out["server_errors"] = [l for l in log.splitlines() if "Traceback" in l or "Error" in l]
    with open(out_path, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    return out


if __name__ == "__main__":
    capture(sys.argv[1], sys.argv[2])
    print("captured", sys.argv[2])
