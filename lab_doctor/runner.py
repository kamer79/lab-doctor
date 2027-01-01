"""One check run: calls every check, applies dismissals and maintenance, then alerts."""
import os
import time

from .core import BASE, BIND_PROBLEM, CFG, FORCE_REFRESH, LEVELS, LOCK, RUNTIME, SECRETS, STATE, finding, load_secrets, log_event, replace_dict, scrub
from .security import PIN_CHANGED, TLS_PROBLEM
from .collectors import PVE, service_addresses
from .depmap import refresh as refresh_map
from .diagnostics import cached_versions, check_arr_health, check_backup_details, check_backups, check_cluster, check_guest_disks, check_guests, check_internet, check_nas, check_node_dns, check_node_pressure, check_node_reports, check_node_updates, check_nodes_disk, check_pihole, check_router_dns, check_services, check_storage, check_storage_usage, router_dns_unused, settle_node_dns
from .intelligence import ai_queue_problems
from .remediation import FIX_REGISTRY, actions_allowed
from .incidents import apply_dismissals, apply_maintenance
from .rootcause import correlate, update_incidents
from .integrations import process_alerts
from .settings import check_on, prune_history
from .metrics import record as record_metrics
from .printer import check_printer
from .apps import build_cards
from .disks import cached_disks
from .links import build_links, check_links
from .netmap import load_saved as netmap_load, maybe_scan as netmap_scan, own_address, probe_link
from .depmap import current as map_now
from . import restart as restart_mod


def run_checks():
    with LOCK:
        if STATE["running"]:
            return
        STATE["running"] = True
    start = time.time()
    replace_dict(SECRETS, load_secrets())
    results = []
    pve = PVE()
    pve_ok = True
    pve_checks = [check_cluster, check_nodes_disk, check_guests, check_storage, check_backups, check_backup_details, check_node_dns]
    if check_on("resources"):
        pve_checks += [check_node_pressure, check_storage_usage, check_guest_disks]
    if not check_on("proxmox"):
        pve_checks = []
        try:  # still used quietly to find services by container name
            pve.get("/version")
        except Exception:
            pve_ok = False
    for check in pve_checks:
        try:
            results += check(pve)
        except Exception as e:
            pve_ok = False
            results.append(finding(f"err.{check.__name__}", "info", f"{check.__name__.replace('check_', '').replace('_', ' ').title()}: not checked", scrub(e)))
            if "token not set" in str(e) or "refused the token" in str(e):
                break
    if not pve_ok and pve_checks:
        try:  # one check failing doesn't mean Proxmox is unreachable
            pve.get("/version")
            pve_ok = True
        except Exception:
            pass
    groups = {check_internet: "internet", check_router_dns: "router_dns", check_pihole: "pihole", check_nas: "nas"}
    for check in (check_internet, check_router_dns, check_pihole, check_nas):
        if not check_on(groups[check]):
            continue
        try:
            results += check()
        except Exception as e:
            results.append(finding(f"err.{check.__name__}", "info", f"{check.__name__} failed", scrub(e)))
    if pve_ok:
        refresh_map(pve)                 # dependency map: read-only, from the same Proxmox answers (cached per run)
    if router_dns_unused(results, pve_ok):
        for f in results:
            if f["id"] == "dns.router.bad":
                f.update(id="dns.router.unused", level="info",
                         title=f["title"] + " (nothing in the lab uses it)",
                         fix="No action needed while the nodes, DHCP and Pi-hole avoid the router for DNS.")
    results = settle_node_dns(results)
    try:
        if check_on("services"):
            results += check_services(pve if pve_ok else None)
    except Exception as e:
        results.append(finding("err.services", "info", "Service checks failed", scrub(e)))
    try:
        results += check_node_reports(pve if pve_ok else None)
    except Exception as e:
        results.append(finding("err.nodes", "info", "Node reports not checked", scrub(e)))
    try:
        if check_on("arr_health"):
            results += check_arr_health(service_addresses(pve if pve_ok else None))
    except Exception as e:
        results.append(finding("err.arr", "info", "Sonarr/Radarr/Prowlarr health not checked", scrub(e)))
    try:
        if check_on("versions"):
            results += cached_versions(pve if pve_ok else None, force=FORCE_REFRESH.pop("versions", False))
    except Exception as e:
        results.append(finding("err.versions", "info", "Version watch failed", scrub(e)))
    try:
        if check_on("versions"):
            results += check_node_updates(pve if pve_ok else None)
    except Exception as e:
        results.append(finding("err.nodeupd", "info", "Node updates not checked", scrub(e)))
    try:
        if check_on("disks"):
            results += cached_disks(pve if pve_ok else None, force=FORCE_REFRESH.pop("disks", False))
    except Exception as e:
        results.append(finding("err.disks", "info", "Disk health not checked", scrub(e)))
    try:
        if check_on("links"):
            results += check_links()
    except Exception as e:
        results.append(finding("err.links", "info", "Watched links not checked", scrub(e)))
    printer_card = None
    try:
        if check_on("printer"):
            pf, printer_card = check_printer()
            results += pf
    except Exception as e:
        results.append(finding("err.printer", "info", "3D printer not checked", scrub(e)))
    apps = None
    try:
        apps = build_cards(results, service_addresses(pve if pve_ok else None), pve if pve_ok else None, printer_card)
    except Exception as e:
        print("app cards:", e, flush=True)
    try:
        if check_on("netmap") and not RUNTIME["one_shot"]:
            netmap_load(pve if pve_ok else None)
            netmap_scan(pve if pve_ok else None)          # in the background, when due
            probe_link()
    except Exception as e:
        print("network map:", e, flush=True)
    links = None
    try:
        links = build_links(results, apps, pve if pve_ok else None)
    except Exception as e:
        print("links:", e, flush=True)
    if CFG.get("https", True) and TLS_PROBLEM:
        results.append(finding("doctor.https", "warn", "The page is not using HTTPS", TLS_PROBLEM.get("error", ""),
                               "Passwords and the login cookie travel unencrypted on your network until this is fixed.",
                               "Settings → Access → Make a new certificate; if OpenSSL is missing: apt install openssl."))
    if BIND_PROBLEM:
        results.append(finding("doctor.bind", "warn", "The page could not use the network address set in Settings",
                               BIND_PROBLEM["error"], "That address doesn't belong to this machine.",
                               "Settings → Access → set an address this machine has, or 0.0.0.0 for all."))
    for host in list(PIN_CHANGED):
        results.append(finding(f"cluster.cert.{host}", "crit", f"Proxmox certificate of {host} changed - Lab Doctor stopped sending its keys there",
                               cause="The node's certificate was renewed or replaced, or something on the network is pretending to be the node.",
                               fix="If you renewed or replaced the certificate: Settings → Integrations → Proxmox → Trust new certificate. If you didn't, check the network before trusting it."))
    try:                                                  # 1.10.0: can Lab Doctor restart its own machine? (Settings → Access too)
        act, why = restart_mod.action(pve if pve_ok else None, map_now().get("guests", []), own_address(),
                                      bool(SECRETS.get("PVE_POWER_TOKEN_ID") and SECRETS.get("PVE_POWER_TOKEN_SECRET")))
    except Exception as e:
        act, why = None, scrub(e)
    replace_dict(restart_mod.STATUS, {"ready": bool(act), "how": (act or {}).get("how", ""), "why": why})
    for f in results:
        if f["id"] == "ver.host.restart" and actions_allowed():
            if act:
                f["_action"] = act
            elif why == "permission":
                f["fix"] += (" To restart it from this page instead: as root, run once  sh " + os.path.join(BASE, "allow-restart.sh") +
                             "  (it allows restarting and nothing else). A Restart button then appears here.")
    registry = {f["id"]: f.pop("_action") for f in results if f.get("_action")}
    replace_dict(FIX_REGISTRY, registry)
    results = [{k: scrub(v) for k, v in f.items()} for f in results]
    try:
        apply_dismissals(results)
    except Exception as e:
        print("dismissals:", e, flush=True)
    try:
        apply_maintenance(results)
    except Exception as e:
        print("maintenance:", e, flush=True)
    try:
        correlate(results)               # problems caused by another one (a node, NAS, storage, mount or container)
    except Exception as e:
        print("correlation:", e, flush=True)
    results.sort(key=lambda f: LEVELS.get(f["level"], 9))
    previous = {f["id"]: f for f in STATE["findings"] if f["level"] in ("warn", "crit")}
    current = {f["id"]: f for f in results if f["level"] in ("warn", "crit")}
    for fid in current.keys() - previous.keys():
        log_event("PROBLEM", current[fid])
    for fid in previous.keys() - current.keys():
        log_event("CLEARED", previous[fid])
    try:
        if not RUNTIME["one_shot"]:
            update_incidents(results)
    except Exception as e:
        print("incidents:", e, flush=True)
    try:
        process_alerts(results)
    except Exception as e:
        log_event("ALERT-ERROR", {"level": "info", "title": scrub(e)})
    try:
        ai_queue_problems(results)
    except Exception as e:
        log_event("AI-FAILED", {"level": "info", "title": scrub(e)})
    if not RUNTIME["one_shot"]:
        try:
            prune_history()
        except Exception as e:
            print("history cleanup failed:", e, flush=True)
    try:
        record_metrics(results, pve if pve_ok else None)      # numbers for the Overview dashboard (1.2.0)
    except Exception as e:
        print("dashboard numbers:", e, flush=True)
    with LOCK:
        STATE.update(findings=results, ran_at=time.time(), duration=time.time() - start, running=False)
        if apps is not None:
            STATE["apps"] = apps
        if links is not None:
            STATE["links"] = links


def scheduler():
    while True:
        try:
            run_checks()
        except Exception as e:
            with LOCK:
                STATE["running"] = False
            print("check run failed:", e, flush=True)
        # Wait in short steps and re-read the setting, so a new check time in Settings applies right away
        # (a "Run checks now" in between also restarts the wait).
        while True:
            with LOCK:
                last = STATE.get("ran_at") or time.time()
            left = last + CFG.get("interval_seconds", 300) - time.time()
            if left <= 0:
                break
            time.sleep(min(5, left))
