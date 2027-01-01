"""The web page, its API and the program's start (main)."""
import datetime
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer

from .core import BASE, BIND_PROBLEM, CATEGORIES, CFG, FORCE_REFRESH, LOCK, RUNTIME, SECRETS, STATE, VERSION, audit, audit_months, category, load_secrets, month_link_problem, page_url, read_audit, recent_events, save_secret, scrub, verify_audit, vtuple
from .security import SESSIONS, SESSION_HOURS, TLS_PROBLEM, ca_pem, cert_info, check_password, ensure_page_cert, hash_password, login_attempt, login_ok, page_tls_context, remove_secret, trust_pin
from .diagnostics import ensure_report_token, installer_script, node_report_status, save_node_report
from .intelligence import ai_cfg, ai_summary_for, ai_worker, build_prompt
from .remediation import APPROVALS, APPROVE_PAGE, FIX_STATE, actions_allowed, approval, fix_plan, fix_ready, fixes_ready, list_approvals, restart_followup, revoke_approvals, start_fix
from .incidents import apply_maintenance, dismiss, end_maint, load_maint, maint_label, start_maint, undismiss
from .integrations import heartbeat_loop, send_alert
from .checkpoints import checkpoint_loop, compare as compare_checkpoint, enabled as checkpoints_enabled, last_checkpoint
from .updater import UPDATE_STATE, install_update, latest_release, restart_self, rollback, update_startup_guard, update_view
from .metrics import dashboard
from .disks import disk_view
from .netmap import maybe_scan as netmap_scan, view as netmap_view
from .settings import INT_BY_ID, INT_TESTS, accept_disk, apply_settings, forget_disk, save_config, save_layout, settings_view, test_integration
from .depmap import current as map_current
from .history import chart_item, read as read_history
from .rootcause import map_health, recent_incidents
from .runner import run_checks, scheduler
from . import wizard


def parse_events(n=150):
    out = []
    for line in recent_events(n):
        m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) (\S+) \[(\w+)\] (.*)", line.rstrip())
        if m:
            out.append({"date": m.group(1), "time": m.group(2), "kind": m.group(3), "level": m.group(4),
                        "title": m.group(5)})
    return list(reversed(out))


def setup_status():
    s = SECRETS
    hb = STATE.get("heartbeat")
    nodes = node_report_status()
    hb_detail = ""
    if hb:
        hb_detail = f"last ping {datetime.datetime.fromtimestamp(hb['at']):%H:%M}" + ("" if hb["ok"] else " FAILED")
    return [
        {"name": "Proxmox read-only token", "ok": bool(s.get("PVE_TOKEN_SECRET")), "hint": "Settings → Integrations → Proxmox"},
        {"name": "Phone alerts (Home Assistant)", "ok": bool(s.get("HA_WEBHOOK_ID") and CFG.get("ha_url")),
         "hint": "Settings → Integrations → Phone alerts"},
        {"name": "Telegram fallback", "ok": bool(s.get("TELEGRAM_BOT_TOKEN") and s.get("TELEGRAM_CHAT_ID")),
         "hint": "Settings → Integrations → Telegram"},
        {"name": "Heartbeat (Healthchecks.io)", "ok": bool(s.get("HEARTBEAT_URL")) and (hb is None or hb.get("ok")),
         "hint": "Settings → Integrations → Heartbeat", "detail": hb_detail},
        {"name": "Own update check (GitHub)", "ok": any(f["id"] == "ver.self" and f["level"] in ("ok", "update") for f in STATE["findings"]),
         "hint": "only a private copy needs Settings → Integrations → GitHub"},
        {"name": "Sonarr / Radarr / Prowlarr keys",
         "ok": all(s.get(k) for k in ("SONARR_API_KEY", "RADARR_API_KEY", "PROWLARR_API_KEY")),
         "hint": "Settings → Integrations"},
        {"name": "qBittorrent login", "ok": bool(s.get("QBIT_USER")), "hint": "Settings → Integrations → qBittorrent"},
    ] + ([] if not CFG.get("node_reporters_enabled", False) else [
        {"name": "Node reporters", "ok": bool(nodes) and all(n["age"] < 600 for n in nodes)
         and not any(f["id"] == "reporter.missing" for f in STATE["findings"]),
         "hint": "install on each node (Tools → Node reporters)",
         "detail": ", ".join(f"{n['node']} {'✓' if n['age'] < 600 else 'silent'}" for n in nodes)},
    ])


def report():
    with LOCK:
        findings = [dict(f, category=category(f["id"]), summary=ai_summary_for(f)) for f in STATE["findings"]]
        data = {k: STATE[k] for k in ("ran_at", "duration", "running")}
        data["apps"] = STATE.get("apps") or {"at": None, "cards": []}
        data["links"] = STATE.get("links") or {"at": None, "groups": []}
    dismissed = [f for f in findings if f.get("dismissed")]
    in_maint = [f for f in findings if f.get("maint") and not f.get("dismissed")]
    findings = [f for f in findings if not f.get("dismissed") and not f.get("maint")]
    data["dismissed"] = dismissed
    data["maint_findings"] = in_maint
    data["maintenance"] = [dict(m, label=maint_label(m)) for m in load_maint() if m["until"] > time.time()]
    data["incidents"] = recent_incidents(30)
    m = map_current()
    for f in findings:
        p = fix_plan(f["id"]) if actions_allowed() else None
        if p:
            f["fix_label"] = p["label"]
            f["fix_ready"] = fix_ready(f["id"])
        if f["level"] in ("warn", "crit"):
            item = chart_item(f, m)
            if item:
                f["chart"] = item           # 1.5.0: "See the chart" opens this item's history
    data.update(fixes_ready=fixes_ready(), fix_state={k: FIX_STATE.get(k) for k in ("busy", "fid", "steps", "ok", "result", "label")})
    data.update(findings=findings, version=VERSION, interval=CFG.get("interval_seconds", 300),
                categories=[{"id": c, "name": n, "icon": i} for c, n, i in CATEGORIES],
                events=parse_events(), setup=setup_status(), now=time.time(), reporters=node_report_status(),
                ai_enabled=ai_cfg()["enabled"], update_notes=CFG.get("update_notes", {}),
                version_interval=CFG.get("version_interval_seconds", 21600), wizard=wizard.needed(),
                install_cmd=f"curl -fsS {page_url()}/reporter/install.sh | sh",
                reporters_enabled=bool(CFG.get("node_reporters_enabled", False)), ticker=CFG.get("ticker", True),
                disks=disk_view())
    return data


MANIFEST = {"name": "Lab Doctor", "short_name": "Lab Doctor", "id": "/", "start_url": "/", "scope": "/", "display": "standalone",
            "background_color": "#0D1B2A", "theme_color": "#0D1B2A",
            "icons": [{"src": "/logo.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]}

# 1.7.0: the page lives in lab_doctor/static: page.html, app.css and app.js. They are put together here into
# one page at start, so the browser still gets a single file with the style and the code inside it.
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def _static(name):
    with open(os.path.join(STATIC_DIR, name), encoding="utf-8") as f:
        return f.read()


def build_page():
    return (_static("page.html").replace("/*@app.css*/", _static("app.css"), 1)
            .replace("/*@app.js*/", _static("app.js"), 1))


PAGE = build_page()


class Handler(BaseHTTPRequestHandler):
    def end_headers(self):
        """Every answer: no guessing of file types, no showing the page inside another site, and no address
        passed on to other sites (an approval link has its one-time code in the address)."""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj, extra_headers=()):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra_headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _body(self, limit=50_000):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > limit:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except Exception:
            return {}

    def _session(self):
        m = re.search(r"(?:^|;\s*)ld_session=([A-Za-z0-9_\-]+)", self.headers.get("Cookie", ""))
        tok = m.group(1) if m else None
        if tok and SESSIONS.get(tok, 0) > time.time():
            return tok
        if tok:
            SESSIONS.pop(tok, None)
        return None

    def _authed(self):
        """Settings calls need a login and the page's own header (blocks other sites posting here)."""
        if self.command == "POST" and self.headers.get("X-Lab-Doctor") != "1":
            self._json(403, {"error": "Refused"})
            return False
        if not self._session():
            self._json(401, {"error": "Please log in again"})
            return False
        return True

    PUBLIC_GET = ("/", "/logo.png", "/favicon.ico", "/icon-512.png", "/manifest.webmanifest", "/api/session")

    def _secure(self):
        """Cookies sent over HTTPS are marked Secure, so a browser never sends them over plain HTTP."""
        return "; Secure" if getattr(self.server, "is_https", False) else ""

    def _view_ok(self):
        """Reading the page's data needs a login unless Settings allows open viewing on the LAN."""
        path = self.path.split("?")[0]
        if path in self.PUBLIC_GET or re.fullmatch(r"/(api/)?approve/[A-Za-z0-9_\-]{10,40}(/progress)?", path):
            return True
        if not CFG.get("require_login_to_view", True) and path not in ("/reporter/install.sh", "/prompt") \
                and not path.startswith("/api/audit"):
            return True
        if self._session():
            return True
        self._json(401, {"error": "Please log in", "login": True})
        return False

    def do_GET(self):
        if self.path == "/ca.crt":                  # public certificate, needed before a device trusts the page
            send_ca(self)
            return
        if not self._view_ok():
            return
        if self.path == "/" or self.path.startswith("/?proof="):      # a proof's "Check now" link opens the page
            self._send(200, PAGE)
        elif self.path == "/reporter/install.sh":
            SECRETS.update(load_secrets())
            self._send(200, installer_script(), "text/x-shellscript; charset=utf-8")
        elif self.path == "/manifest.webmanifest":     # lets a phone install the page as an app (1.1.0)
            self._send(200, json.dumps(MANIFEST), "application/manifest+json")
        elif self.path in ("/logo.png", "/favicon.ico", "/icon-512.png"):
            try:
                with open(os.path.join(BASE, "assets", "lnd-logo-512.png" if self.path == "/icon-512.png" else "lnd-logo.png"), "rb") as fh:
                    data = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "max-age=86400")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                self._send(404, "Not found")
        elif self.path == "/prompt":
            text = build_prompt()
            audit("prompt.generated", purpose="for an outside AI", text=text)
            self._send(200, text, "text/plain; charset=utf-8")
        elif self.path.startswith("/api/audit"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            month = (q.get("month") or [None])[0]
            if month and not re.fullmatch(r"\d{4}-\d{2}", month):
                month = None
            ok, bad = verify_audit(month)
            self._send(200, json.dumps({"months": audit_months(), "month": month or datetime.datetime.now().strftime("%Y-%m"),
                                        "chain_ok": ok, "broken_at": bad, "link_problem": month_link_problem(month),
                                        "checkpoints": {"on": checkpoints_enabled(), "last": last_checkpoint(),
                                                        "telegram": bool(SECRETS.get("TELEGRAM_BOT_TOKEN"))},
                                        "records": read_audit(month)}),
                       "application/json")
        elif self.path == "/api/dashboard":
            self._json(200, dashboard())
        elif self.path.startswith("/api/history?"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            code, data = read_history((q.get("item") or [""])[0], (q.get("range") or ["day"])[0])
            self._json(code, data)
        elif self.path == "/api/session":
            SECRETS.update(load_secrets())
            self._json(200, {"admin_set": bool(SECRETS.get("ADMIN_PASS_HASH")), "logged_in": bool(self._session()),
                             "wizard": wizard.needed()})
        elif self.path == "/api/settings":
            if self._authed():
                SECRETS.update(load_secrets())
                self._json(200, settings_view())
        elif self.path == "/api/wizard":
            if self._authed():
                SECRETS.update(load_secrets())
                self._json(200, wizard.status())
        elif self.path == "/api/wizard/discover":
            if self._authed():
                try:
                    self._json(200, wizard.discover())
                except Exception as e:
                    self._json(502, {"error": scrub(e)})
        elif self.path == "/api/fix/progress":
            self._json(200, {k: FIX_STATE.get(k) for k in ("busy", "fid", "steps", "ok", "result", "label")})
        elif self.path.startswith("/api/fix/plan/"):
            if self._authed():
                fid = urllib.parse.unquote(self.path.rsplit("/", 1)[1])
                plan = fix_plan(fid)
                self._json(200 if plan else 404, plan or {"error": "No fix for this problem in the latest check"})
        elif re.fullmatch(r"/approve/[A-Za-z0-9_\-]{10,40}", self.path):
            self._send(200, APPROVE_PAGE)
        elif re.fullmatch(r"/api/approve/[A-Za-z0-9_\-]{10,40}/progress", self.path):
            a = APPROVALS.get(self.path.split("/")[3])
            if not a or not a["used"] or a["expires"] < time.time():
                self._json(404, {"error": "Not available"})
            else:
                self._json(200, {k: FIX_STATE.get(k) for k in ("busy", "fid", "steps", "ok", "result", "label")})
        elif re.fullmatch(r"/api/approve/[A-Za-z0-9_\-]{10,40}", self.path):
            a = approval(self.path.rsplit("/", 1)[1])
            plan = a and fix_plan(a["fid"])
            if not plan:
                self._json(404, {"error": "This link was used, has expired, or the problem has already cleared."})
            else:
                title = next((f["title"] for f in STATE["findings"] if f["id"] == a["fid"]), "")
                self._json(200, {"plan": plan, "title": title, "expires": a["expires"]})
        elif self.path == "/api/update":
            if self._authed():
                self._json(200, update_view())
        elif self.path == "/api/report":
            self._send(200, json.dumps(report()), "application/json")
        elif self.path == "/api/netmap":
            self._send(200, json.dumps(netmap_view()), "application/json")
        elif self.path == "/api/depmap":
            m = {k: v for k, v in map_current().items()}
            m["changes"] = CFG.get("depmap") or {"add": [], "hide": []}
            m["health"] = map_health(STATE.get("findings") or [])
            self._send(200, json.dumps(m), "application/json")
        else:
            self._send(404, "Not found")

    def do_POST(self):
        if self.path == "/api/node-report":
            SECRETS.update(load_secrets())
            token = self.headers.get("X-Report-Token", "")
            length = int(self.headers.get("Content-Length") or 0)
            expected = SECRETS.get("NODE_REPORT_TOKEN", "")
            if not token or not expected or not hmac.compare_digest(token.encode(), expected.encode()):
                self._send(403, "bad token", "text/plain; charset=utf-8")
                return
            if length <= 0 or length > 500_000:
                self._send(413, "too large", "text/plain; charset=utf-8")
                return
            try:
                node = save_node_report(json.loads(self.rfile.read(length)))
                self._send(200, f"ok {node}", "text/plain; charset=utf-8")
            except Exception as e:
                self._send(400, scrub(e), "text/plain; charset=utf-8")
            return
        if self.path == "/api/login":
            if self.headers.get("X-Lab-Doctor") != "1":
                self._json(403, {"error": "Refused"})
                return
            ip = self.client_address[0]
            now = time.time()
            SECRETS.update(load_secrets())
            if not SECRETS.get("ADMIN_PASS_HASH"):
                self._json(400, {"error": "No admin password yet. Set one on the Lab Doctor machine: ./set-secret.sh admin"})
                return
            if not login_attempt(ip, now):
                self._json(429, {"error": "Too many wrong passwords. Wait 10 minutes."})
                return
            if not check_password(str(self._body().get("password", ""))):
                audit("login.failed", title=f"Wrong Settings password from {ip}", by=ip)
                time.sleep(1)
                self._json(401, {"error": "Wrong password"})
                return
            tok = __import__("secrets").token_urlsafe(32)
            login_ok(ip, tok, now, now + CFG.get("session_hours", SESSION_HOURS) * 3600)
            audit("login", title=f"Settings opened from {ip}", by=ip)
            self._json(200, {"ok": True}, [("Set-Cookie", f"ld_session={tok}; Path=/; HttpOnly; SameSite=Strict{self._secure()}; Max-Age={int(CFG.get('session_hours', SESSION_HOURS)) * 3600}")])
            return
        if self.path == "/api/audit/compare":
            if self.headers.get("X-Lab-Doctor") != "1":
                self._json(403, {"error": "Refused"})
                return
            if not self._view_ok():
                return
            self._json(200, compare_checkpoint(str(self._body().get("line", ""))[:300]))
            return
        if self.path == "/api/logout":
            tok = self._session()
            SESSIONS.pop(tok, None)
            self._json(200, {"ok": True}, [("Set-Cookie", f"ld_session=; Path=/; HttpOnly; SameSite=Strict{self._secure()}; Max-Age=0")])
            return
        if self.path == "/api/settings":
            if not self._authed():
                return
            try:
                changed = apply_settings(self._body(), self.client_address[0])
                self._json(200, {"ok": True, "changed": changed, "settings": settings_view()})
            except (ValueError, TypeError, AttributeError) as e:
                self._json(400, {"error": str(e)})
            return
        m = re.fullmatch(r"/api/integration/([a-z]+)/(save|test|remove)", self.path)
        if m:
            if not self._authed():
                return
            iid, action = m.groups()
            integ = INT_BY_ID.get(iid)
            if not integ:
                self._json(404, {"error": "Unknown integration"})
                return
            who = self.client_address[0]
            SECRETS.update(load_secrets())
            if action == "save":
                body = self._body()
                allowed = {f[0] for f in integ["fields"]}
                saved = []
                for key, value in (body.get("fields") or {}).items():
                    value = str(value).strip()
                    if key in allowed and value:
                        if "\n" in value or "\r" in value or len(value) > 500:
                            self._json(400, {"error": "That value looks wrong (too long or several lines)"})
                            return
                        half = len(value) // 2
                        if len(value) % 2 == 0 and len(value) >= 16 and value[:half] == value[half:]:
                            value = value[:half]   # pasted twice
                        save_secret(key, value)
                        saved.append(key)
                if iid == "telegram" and "TELEGRAM_BOT_TOKEN" in saved:
                    remove_secret("TELEGRAM_CHAT_ID")   # a new bot means a new chat
                cfg_changes = {k: v for k, v in (body.get("config") or {}).items()
                               if k in {c[0] for c in integ.get("config", [])} and str(v).strip()}
                try:
                    if cfg_changes:
                        apply_settings(cfg_changes, who)
                except ValueError as e:
                    self._json(400, {"error": str(e)})
                    return
                if saved:
                    audit("secret.set", title=f"{integ['name']}: {', '.join(saved)} saved", integration=iid, keys=saved, by=who)
                INT_TESTS.pop(iid, None)
                self._json(200, {"ok": True, "saved": saved, "settings": settings_view()})
            elif action == "test":
                ok, msg = test_integration(iid)
                INT_TESTS[iid] = {"ok": ok, "msg": msg, "at": time.time()}
                audit("integration.test", title=f"{integ['name']} test: {'passed' if ok else 'failed'}", integration=iid,
                      ok=ok, result=msg, by=who)
                self._json(200, {"ok": ok, "msg": msg, "settings": settings_view()})
            else:
                keys = [f[0] for f in integ["fields"]] + (["TELEGRAM_CHAT_ID"] if iid == "telegram" else [])
                removed = [k for k in keys if SECRETS.get(k)]
                for k in removed:
                    remove_secret(k)
                INT_TESTS.pop(iid, None)
                audit("secret.removed", title=f"{integ['name']} disconnected", integration=iid, keys=removed, by=who)
                self._json(200, {"ok": True, "settings": settings_view()})
            return
        m = re.fullmatch(r"/api/approve/([A-Za-z0-9_\-]{10,40})", self.path)
        if m:
            if self.headers.get("X-Lab-Doctor") != "1":
                self._json(403, {"error": "Refused"})
                return
            a = approval(m.group(1))
            if not a or not fix_plan(a["fid"]):
                self._json(404, {"error": "This link was used, has expired, or the problem has already cleared."})
                return
            a["used"] = True   # one use only, even if the fix is refused below
            err = start_fix(a["fid"], f"phone link from {self.client_address[0]}", "phone")
            self._json(409 if err else 200, {"error": err} if err else {"ok": True})
            return
        if self.path.startswith("/api/wizard/"):
            if not self._authed():
                return
            self._wizard_post(self.path.rsplit("/", 1)[1], self._body(), f"setup wizard ({self.client_address[0]})")
            return
        if self.path == "/api/tls/renew":
            if not self._authed():
                return
            if ensure_page_cert(force=True, who=self.client_address[0]):
                self._json(200, {"ok": True, "tls": cert_info()})
                restart_self(2)   # the running server keeps the old certificate until it restarts
            else:
                self._json(500, {"error": TLS_PROBLEM.get("error", "failed")})
            return
        if self.path == "/api/pins/trust":
            if not self._authed():
                return
            try:
                trust_pin(str(self._body().get("host", ""))[:64], self.client_address[0])
                self._json(200, {"ok": True, "settings": settings_view()})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            return
        if self.path in ("/api/maintenance/start", "/api/maintenance/end", "/api/approvals/revoke"):
            if not self._authed():
                return
            b, who = self._body(), self.client_address[0]
            try:
                if self.path.endswith("start"):
                    start_maint(b.get("kind"), b.get("target", ""), b.get("minutes", 60), b.get("note", ""), who)
                elif self.path.endswith("end"):
                    end_maint(str(b.get("id", "")), who)
                else:
                    revoke_approvals(str(b.get("ref", ""))[:16] or "none", who)
                with LOCK:
                    results = [dict(f) for f in STATE["findings"]]
                for f in results:
                    f.pop("maint", None)
                apply_maintenance(results)
                with LOCK:
                    STATE["findings"] = results
                self._json(200, {"ok": True, "approvals": list_approvals()})
            except (ValueError, TypeError) as e:
                self._json(400, {"error": str(e)})
            return
        if self.path == "/api/netmap/scan":
            if not self._authed():
                return
            from .collectors import PVE
            started = netmap_scan(PVE(), force=True)
            if started:
                audit("netmap.scan", title="Network scan started from the page", by=self.client_address[0])
            self._json(200, {"ok": True, "started": started})
            return
        if self.path == "/api/netmap/layout":
            if not self._authed():
                return
            try:
                self._json(200, {"ok": True, "layout": save_layout(self._body(400_000).get("layout"), self.client_address[0])})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            return
        if self.path in ("/api/disks/accept", "/api/disks/forget"):
            if not self._authed():
                return
            b = self._body()
            try:
                if self.path == "/api/disks/accept":
                    accept_disk(b.get("key"), b.get("reason"), self.client_address[0])
                else:
                    forget_disk(b.get("key"), self.client_address[0])
                self._json(200, {"ok": True})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            return
        if self.path in ("/api/dismiss", "/api/undismiss"):
            if not self._authed():
                return
            fid = str(self._body().get("id", ""))[:120]
            try:
                (dismiss if self.path == "/api/dismiss" else undismiss)(fid, self.client_address[0])
                self._json(200, {"ok": True})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            return
        m = re.fullmatch(r"/api/fix/approve/([A-Za-z0-9_.\-]{1,80})", self.path)
        if m:
            if not self._authed():
                return
            err = start_fix(m.group(1), self.client_address[0], "page")
            self._json(409 if err else 200, {"error": err} if err else {"ok": True})
            return
        if self.path.startswith("/api/update/"):
            if not self._authed():
                return
            who = self.client_address[0]
            SECRETS.update(load_secrets())
            action = self.path.rsplit("/", 1)[1]
            if UPDATE_STATE["busy"] and action != "check":
                self._json(409, {"error": "An update is already running"})
                return
            try:
                if action == "check":
                    latest_release()
                elif action == "install":
                    target = UPDATE_STATE["latest"]
                    if not target or vtuple(target) <= vtuple(VERSION):
                        raise RuntimeError("No newer version found - press Check first")
                    audit("update.started", title=f"Update {VERSION} → {target} started", by=who)
                    UPDATE_STATE.update(busy=True, step="Starting…", error="")
                    threading.Thread(target=install_update, args=(target, who), daemon=True).start()
                elif action == "rollback":
                    rollback(str(self._body().get("backup", "")), who)
                else:
                    self._json(404, {"error": "Unknown action"})
                    return
                self._json(200, update_view())
            except urllib.error.HTTPError as e:
                self._json(502, {"error": f"GitHub refused (HTTP {e.code})" + (" - check the GitHub token in Integrations" if SECRETS.get("GITHUB_TOKEN") else " - try again later")})
            except Exception as e:
                self._json(400, {"error": scrub(e)})
            return
        if self.path in ("/run", "/test-alert", "/test-telegram") and not self._authed():
            return
        if self.path == "/run":
            FORCE_REFRESH.update(versions=True, speed=True, disks=True)   # a manual run also refreshes versions and the test download
            threading.Thread(target=run_checks, daemon=True).start()
            time.sleep(0.3)
            self._send(200, "started", "text/plain; charset=utf-8")
        elif self.path in ("/test-alert", "/test-telegram"):
            SECRETS.update(load_secrets())
            via = "telegram" if self.path == "/test-telegram" else None
            ok = send_alert("🧪 Lab Doctor test", "If you can read this on your phone, alerts work.", "warn",
                            "labdoctor-test", via=via)
            self._send(200, "Test alert sent." if ok else "Test alert FAILED - see Recent changes.",
                       "text/plain; charset=utf-8")
        else:
            self._send(404, "Not found")

    def _wizard_post(self, step, body, who):
        try:
            if step == "fingerprint":
                if os.path.exists(wizard.CA_FILE):
                    return self._json(200, {"ca": True})
                host = str(body.get("host", "")).strip()[:64]
                wizard.connect_check_host(host)
                fp = wizard.peek_fingerprint(host)
                return self._json(200, {"ca": False, "host": host, "fingerprint": fp, "shown": wizard.colon_hex(fp)})
            if step == "proxmox":
                return self._json(200, wizard.connect_proxmox(body.get("host", ""), body.get("token_id", ""),
                                                              body.get("secret", ""), body.get("fingerprint", ""), who))
            if step == "services":
                return self._json(200, {"added": wizard.add_services(body.get("services"), who)})
            if step == "network":
                return self._json(200, {"changed": wizard.save_network(body, who)})
            if step in ("done", "skip"):
                wizard.finish(who, skipped=step == "skip")
                if step == "done" and CFG.get("pve_hosts"):
                    threading.Thread(target=run_checks, daemon=True).start()
                return self._json(200, {"ok": True})
            self._json(404, {"error": "Unknown step"})
        except (ValueError, TypeError, AttributeError) as e:
            self._json(400, {"error": scrub(e)})
        except OSError as e:
            self._json(502, {"error": f"Can't reach it: {scrub(e)}"})

    def log_message(self, *args):
        pass


def send_ca(handler):
    """The Lab Doctor CA certificate as a plain download. Public: it holds no key.
    1.1.1: a plain file type, because with the certificate type Chrome on Android 11+ hands the file to Android,
    which refuses it ("must be installed in Settings") and it is never saved.
    1.1.2: also on the plain-HTTP port, because Android Chrome downloads in a separate service that doesn't know the
    user accepted the HTTPS warning, so from the HTTPS page the download stays "paused" until the CA is trusted.
    Over plain HTTP the file could be swapped on the network, so the page asks to compare its fingerprint."""
    try:
        data = ca_pem().encode()
    except OSError:
        data = None
    if data is None:
        handler.send_response(404)
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return
    handler.send_response(200)
    handler.send_header("Content-Type", "application/octet-stream")
    handler.send_header("Content-Disposition", 'attachment; filename="lab-doctor-ca.crt"')
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


class RedirectHandler(BaseHTTPRequestHandler):
    """The old plain-HTTP address: forwards browsers to the HTTPS page and refuses everything else,
    so no password, cookie or data ever travels unencrypted."""

    def log_message(self, *a):
        pass

    def _target(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
            host = urllib.parse.urlparse(CFG.get("page_url", "")).hostname or "127.0.0.1"
        path = self.path if self.path.startswith("/") else "/"
        return f"https://{host}:{CFG.get('https_port', 8443)}{path}"

    def do_GET(self):
        if self.path == "/ca.crt":                  # the one thing served here: a phone can't download it over HTTPS yet
            return send_ca(self)
        self.send_response(301)
        self.send_header("Location", self._target())
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET

    def do_POST(self):
        body = json.dumps({"error": "Lab Doctor only accepts this over HTTPS: " + self._target()}).encode()
        self.send_response(403)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class QuietTLSServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass   # a browser refusing the self-made certificate, or plain HTTP sent to the HTTPS port


def _listen(bind, port, handler):
    try:
        return ThreadingHTTPServer((bind, port), handler)
    except OSError as e:   # a wrong address must never lock you out of the page
        print(f"Cannot listen on {bind}:{port} ({e}); listening on all addresses instead", flush=True)
        BIND_PROBLEM["error"] = f"{bind}: {e}"
        return ThreadingHTTPServer(("0.0.0.0", port), handler)


def _https_page_url():
    """Alerts and phone links point at the HTTPS page once it is on."""
    u = urllib.parse.urlparse(CFG.get("page_url", ""))
    if u.scheme == "http" and u.hostname:
        new = dict(CFG, page_url=f"https://{u.hostname}:{CFG.get('https_port', 8443)}")
        save_config(new)
        audit("settings.changed", title="Page address in alerts changed to HTTPS", by="Lab Doctor",
              changes=json.dumps({"page_url": {"from": u.geturl(), "to": new["page_url"]}}))


def main():
    if "--set-admin-password" in sys.argv:
        import getpass
        pw = getpass.getpass("New Settings password (nothing will show): ")
        if len(pw) < 8:
            print("Use at least 8 characters. Nothing saved.")
            return
        if getpass.getpass("Type it again: ") != pw:
            print("The two didn't match. Nothing saved.")
            return
        save_secret("ADMIN_PASS_HASH", hash_password(pw))
        print("Saved. Only a scrambled form of the password is stored. Open Settings on the page to use it.")
        return
    if "--set-access" in sys.argv:                      # 1.11.0: the installer saves your choice here
        i = sys.argv.index("--set-access")
        value = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        if value not in ("look", "act"):
            print("Use: --set-access look   or   --set-access act")
            sys.exit(2)
        new = json.loads(json.dumps(CFG))
        new["access"] = value
        save_config(new)
        audit("access.chosen", title="Look only" if value == "look" else "Look, plus actions you approve", by="installer")
        print("Saved: Lab Doctor may " + ("only look (checks and alerts)." if value == "look" else
              "look, and do the actions you approve (start a guest, restart this machine)."))
        return
    if "--selftest" in sys.argv:
        assert "<html" in PAGE and "settingsTab" in PAGE
        json.dumps(settings_view())
        json.dumps(update_view())
        json.dumps(report())
        build_prompt()
        print("SELFTEST OK", VERSION)
        return
    if "--once" in sys.argv:
        RUNTIME["one_shot"] = True
        run_checks()
        for f in STATE["findings"]:
            print(f"[{f['level']:4}] {f['title']}" + (f" | {f['detail']}" if f["detail"] else ""))
        print(f"-- {STATE['duration']:.1f} s")
        return
    ensure_report_token()
    update_startup_guard()
    try:
        restart_followup()               # 1.10.0: did the restart asked from the page really happen?
    except Exception as e:
        print("restart follow-up:", scrub(e), flush=True)
    threading.Thread(target=ai_worker, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    threading.Thread(target=checkpoint_loop, daemon=True).start()
    port = CFG.get("port", 8080)
    bind = CFG.get("bind_address", "0.0.0.0")
    if CFG.get("https", True) and ensure_page_cert():
        https_port = CFG.get("https_port", 8443)
        try:
            server = QuietTLSServer((bind if bind else "0.0.0.0", https_port), Handler)
            server.socket = page_tls_context().wrap_socket(server.socket, server_side=True,
                                                           do_handshake_on_connect=False)
            server.is_https = True
            RUNTIME["https"] = True
            _https_page_url()
            plain = _listen(bind, port, RedirectHandler)
            threading.Thread(target=plain.serve_forever, daemon=True).start()
            print(f"Lab Doctor {VERSION} on https port {https_port} (port {port} forwards to it)", flush=True)
            server.serve_forever()
            return
        except OSError as e:
            TLS_PROBLEM["error"] = f"cannot listen on port {https_port}: {e}"
    RUNTIME["https"] = False
    print(f"Lab Doctor {VERSION} on port {port} (plain HTTP)", flush=True)
    _listen(bind, port, Handler).serve_forever()
