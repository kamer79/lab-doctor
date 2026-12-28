"""3D printer check (1.3.0): a Klipper printer through Moonraker's API. Read only.

Moonraker has no read-only key: a trusted address or an API key gets full control of the printer. Lab Doctor only
sends reads (GET, and one Spoolman read passed through Moonraker), and keeps an optional key in secrets.env.
A printer that doesn't answer is information, not a problem: printers are often switched off.
"""
import json
import urllib.error
import urllib.request

from .core import CFG, SECRETS, finding, scrub
from .collectors import LAN_CTX

# Moonraker notes these on setups like OpenNept4une that add their own files; they are not problems.
IGNORED_ANOMALIES = ("untracked source files",)


def printer_cfg():
    p = CFG.get("printer") or {}
    return {"name": p.get("name") or "3D printer", "ip": p.get("ip", ""), "port": int(p.get("port") or 7125),
            "filament_min_g": int(p.get("filament_min_g", 100)), "temp_max_c": int(p.get("temp_max_c", 70))}


def _get(base, path, body=None, timeout=8):
    headers = {"Accept": "application/json"}
    if SECRETS.get("MOONRAKER_API_KEY"):
        headers["X-Api-Key"] = SECRETS["MOONRAKER_API_KEY"]
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=LAN_CTX) as r:
        return json.load(r).get("result")


def read_printer(base):
    """Everything the check needs, in one dict. Raises if Moonraker doesn't answer."""
    info = _get(base, "/server/info")
    out = {"server": info, "klipper": None, "print": None, "temps": {}, "spool": None, "updates": None}
    if info.get("klippy_state") in ("ready", "error", "shutdown", "startup"):
        try:
            out["klipper"] = _get(base, "/printer/info")
        except Exception:
            pass
    if info.get("klippy_state") == "ready":
        try:
            objs = _get(base, "/printer/objects/list").get("objects", [])
            names = sorted({o.split(" ", 1)[1] for o in objs if o.startswith(("temperature_sensor ", "temperature_host "))
                            and " " in o})
            query = {"print_stats": ["state", "message", "filename"]}
            for n in names:
                obj = next((o for o in objs if o == f"temperature_sensor {n}"), f"temperature_host {n}")
                query[obj] = ["temperature"]
            st = _get(base, "/printer/objects/query", {"objects": query}).get("status", {})
            out["print"] = st.get("print_stats")
            for k, v in st.items():
                if k.startswith(("temperature_sensor ", "temperature_host ")) and isinstance(v.get("temperature"), (int, float)):
                    out["temps"][k.split(" ", 1)[1]] = round(v["temperature"], 1)
        except Exception:
            pass
    if "spoolman" in (info.get("components") or []):
        try:
            sid = (_get(base, "/server/spoolman/spool_id") or {}).get("spool_id")
            if sid:
                res = _get(base, "/server/spoolman/proxy", {"use_v2_response": True, "request_method": "GET",
                                                            "path": f"/v1/spool/{int(sid)}"})
                s = (res or {}).get("response") or {}
                f = s.get("filament") or {}
                if s.get("remaining_weight") is not None:
                    out["spool"] = {"id": int(sid), "left_g": round(float(s["remaining_weight"])),
                                    "total_g": round(float(f.get("weight") or 0)),
                                    "name": " ".join(x for x in ((f.get("vendor") or {}).get("name"), f.get("name"),
                                                                 f.get("material")) if x)}
        except Exception:
            pass
    if "update_manager" in (info.get("components") or []):
        try:
            out["updates"] = _get(base, "/machine/update/status")     # what Moonraker last found; Lab Doctor never refreshes it
        except Exception:
            pass
    return out


def waiting_updates(status):
    """[(name, installed, newest)] of the parts with a newer version, plus system packages."""
    out = []
    for name, v in ((status or {}).get("version_info") or {}).items():
        if name == "system":
            if v.get("package_count"):
                out.append(("system packages", "", f"{v['package_count']} waiting"))
            continue
        cur, new = v.get("version"), v.get("remote_version")
        if cur and new and new not in ("?", cur):
            out.append((name, cur, new))
    return out


def check_printer():
    """(findings, card). The card is None when no printer is set up."""
    p = printer_cfg()
    if not p["ip"]:
        return [], None
    name = p["name"]
    base = f"http://{p['ip']}:{p['port']}"
    card = {"name": name, "kind": "printer", "up": False, "stats": [], "link": f"http://{p['ip']}"}
    try:
        d = read_printer(base)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return [finding("printer.key", "warn", f"{name}: Moonraker refused Lab Doctor (HTTP {e.code})",
                            cause="Moonraker asks for an API key from this address.",
                            fix="Settings → Integrations → 3D printer: save Moonraker's API key (shown in the "
                                "printer's Fluidd or Mainsail settings), or add this machine's address to "
                                "trusted_clients in moonraker.conf.")], dict(card, state="refused")
        return [finding("printer.off", "info", f"{name} is off or not answering", f"No answer from {p['ip']}:{p['port']}.")], dict(card, state="off")
    except Exception:
        return [finding("printer.off", "info", f"{name} is off or not answering", f"No answer from {p['ip']}:{p['port']}.")], dict(card, state="off")

    out = []
    srv = d["server"] or {}
    state = srv.get("klippy_state", "disconnected")
    msg = scrub(((d["klipper"] or {}).get("state_message") or "").strip())[:300]
    card.update(up=True, state=state)
    if state in ("error", "shutdown"):
        out.append(finding("printer.klipper", "warn", f"{name}: Klipper is in {state}", msg or None,
                           "Klipper stopped: a heater or sensor problem, a lost connection to the printer board, "
                           "an emergency stop, or a mistake in printer.cfg.",
                           "Read the message, fix its cause, then press Firmware Restart on the printer's page (Fluidd or Mainsail)."))
    elif state != "ready":
        out.append(finding("printer.klipper", "info", f"{name}: Klipper is {state}", msg or None))
    if srv.get("failed_components") or srv.get("warnings"):
        parts = [f"failed to load: {', '.join(srv['failed_components'])}"] if srv.get("failed_components") else []
        parts += [scrub(w)[:200] for w in (srv.get("warnings") or [])[:4]]
        out.append(finding("printer.moonraker", "warn", f"{name}: Moonraker reports a problem", "; ".join(parts),
                           "Usually a mistake in moonraker.conf, or an add-on that didn't start.",
                           "Open moonraker.conf and moonraker.log from the printer's page (Fluidd or Mainsail); fix the line it names, then restart Moonraker."))
    pr = d["print"] or {}
    if pr.get("state") == "error":
        out.append(finding("printer.print", "warn", f"{name}: the last print stopped with an error",
                           scrub(f"{pr.get('filename') or 'print'}: {pr.get('message') or 'no message'}")[:300],
                           "Klipper stopped the print (often a heater, sensor or move error).",
                           "Read the message in the printer's console, fix the cause, then start the print again."))
    sp = d["spool"]
    if sp and sp["left_g"] < p["filament_min_g"]:
        out.append(finding("printer.filament", "warn", f"{name}: filament low, {sp['left_g']} g left",
                           f"Spool {sp['id']}: {sp['name']}. Warns below {p['filament_min_g']} g (Settings → 3D printer).",
                           "Not enough for most prints.", "Have a new spool ready; after changing it, set the new spool active in Spoolman."))
    for sensor, t in sorted(d["temps"].items()):
        if t > p["temp_max_c"]:
            out.append(finding(f"printer.temp.{sensor}", "warn", f"{name}: {sensor} is at {t:.0f} °C",
                               f"Warns above {p['temp_max_c']} °C (Settings → 3D printer).",
                               "The printer's board or its computer is running hot: a fan stopped, dust, or a hot room.",
                               "Check the electronics fan turns and the vents are clear."))
    ups = waiting_updates(d["updates"])
    if ups:
        f = finding("ver.printer", "update", f"{name}: {len(ups)} update{'s' if len(ups) != 1 else ''} waiting",
                    "; ".join(f"{n} {c} → {nw}" if c else f"{n}: {nw}" for n, c, nw in ups[:8]),
                    fix="Open the printer's page (Fluidd or Mainsail) → its Update Manager, and update when nothing "
                        "is printing. Lab Doctor never updates anything.")
        f.update(app=name, installed="", latest="")
        out.append(f)
    if not [f for f in out if f["level"] in ("warn", "crit")]:
        out.append(finding("printer.ok", "ok", f"{name} is {'ready' if state == 'ready' else state}"))

    stats = [["Klipper", state]]
    if pr.get("state"):
        stats.append(["Job", pr["state"] + (f" · {pr['filename']}" if pr.get("filename") and pr["state"] in ("printing", "paused") else "")])
    if sp:
        stats.append(["Filament", f"{sp['left_g']} g left" + (f" of {sp['total_g']} g" if sp["total_g"] else ""),
                      "warn" if sp["left_g"] < p["filament_min_g"] else ""])
    for sensor, t in sorted(d["temps"].items()):
        stats.append([sensor, f"{t:.0f} °C", "warn" if t > p["temp_max_c"] else ""])
    if d["updates"] is not None:
        stats.append(["Updates", f"{len(ups)} waiting" if ups else "all current", "update" if ups else ""])
    card.update(stats=stats, version=((d["klipper"] or {}).get("software_version") or "").split("-g")[0])
    return out, card
