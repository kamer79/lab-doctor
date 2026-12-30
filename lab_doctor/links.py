"""Links (1.8.0): one tab with every page of the lab, so a separate start page (like Homepage) isn't needed.

Two kinds of tiles:
- found by Lab Doctor: the Proxmox nodes, every app under Settings → Services, the 3D printer, Home Assistant;
- your own links (Settings → Links): name, address, group and an emoji. "Watch this" checks one like an app,
  so it alerts when it stops answering. Off, it is only a link.
Icons are emoji from a fixed list: nothing is downloaded. Links sit behind the same login as the rest of the page.
"""
import re
import time
import urllib.parse

from .core import CFG, finding, scrub
from .collectors import http_status

ICONS = ["🔗", "🖥️", "🗄️", "💾", "🌐", "🛡️", "🏠", "💡", "🖨️", "🎬", "📺", "🎵", "📷", "📁", "📦", "🤖", "📊", "🔧", "🔒", "☁️"]
MAX_LINKS = 100
GROUP_NODES, GROUP_APPS, GROUP_HOME = "Proxmox", "Apps", "Home & printer"


def link_id(name):
    """A short stable id for a link's finding: its name in lower case, letters and digits only."""
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40] or "link"


def clean_url(value, label):
    v = str(value or "").strip()
    u = urllib.parse.urlparse(v)
    if u.scheme not in ("http", "https") or not u.hostname or " " in v or len(v) > 300:
        raise ValueError(f"{label}: the address must start with http:// or https://, for example http://192.0.2.10:8080")
    if u.username or u.password or "@" in u.netloc:
        raise ValueError(f"{label}: don't put a user name or password in the address")
    try:
        _ = u.port            # raises on a port outside 1-65535
    except ValueError:
        raise ValueError(f"{label}: the port must be 1-65535")
    return v


def clean_links(items):
    """What Settings → Links may save. Raises ValueError with a readable message."""
    if not isinstance(items, list):
        raise ValueError("Links: expected a list")
    if len(items) > MAX_LINKS:
        raise ValueError(f"Links: at most {MAX_LINKS}")
    out, seen = [], set()
    for item in items:
        name = " ".join(str(item.get("name", "")).split())[:40]
        if not name:
            raise ValueError("Every link needs a name")
        if link_id(name) in seen:
            raise ValueError(f"{name}: two links have this name; give each its own")
        seen.add(link_id(name))
        link = {"name": name, "url": clean_url(item.get("url"), name)}
        group = " ".join(str(item.get("group", "")).split())[:40]
        if group:
            link["group"] = group
        icon = str(item.get("icon") or "🔗")
        link["icon"] = icon if icon in ICONS else "🔗"
        if item.get("watch"):
            link["watch"] = True
        out.append(link)
    return out


def check_links():
    """Findings for the links marked "Watch this": not answering, or answering with an error."""
    out = []
    for link in CFG.get("links", []):
        if not link.get("watch"):
            continue
        fid = f"link.{link_id(link['name'])}"
        code = http_status(link["url"])
        host = urllib.parse.urlparse(link["url"]).netloc
        if code is None:
            out.append(finding(fid, "warn", f"{link['name']} not answering", f"No response from {host}.",
                               "The device or app is off, restarting, or its address changed.",
                               f"Open {link['url']} to see if it loads. If it moved, change its address in Settings → Links; "
                               "if you don't need to watch it any more, switch Watch this off there."))
        elif code >= 500:
            out.append(finding(fid, "warn", f"{link['name']} answers with an error (HTTP {code})",
                               f"{host} is reachable, but reports a problem of its own.",
                               "It is still starting, or something it needs isn't working.",
                               "Wait a few minutes if it was just started. Otherwise check its own log, then restart it."))
        else:
            out.append(finding(fid, "ok", f"{link['name']} answering"))
    return out


def _key(url):
    """scheme, host, port and page: two tiles with the same key open the same thing (a #part is ignored)."""
    u = urllib.parse.urlparse(url)
    try:
        port = u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        port = None
    return (u.scheme, (u.hostname or "").lower(), port, u.path.rstrip("/"))


def _node_tiles(pve, results):
    """Every node of the cluster with its own address, or the addresses under Settings → Lab addresses."""
    down = {f["id"][len("node.offline."):] for f in results if f["id"].startswith("node.offline.")}
    nodes = []
    if pve is not None:
        try:
            nodes = [(e.get("name") or e["ip"], e["ip"]) for e in pve.get("/cluster/status") or []
                     if e.get("type") == "node" and e.get("ip")]
        except Exception:
            nodes = []
    if not nodes:
        nodes = [(ip, ip) for ip in CFG.get("pve_hosts", [])]
        known = False
    else:
        known = True
    return [{"name": name, "url": f"https://{ip}:8006", "icon": "🖥️", "group": GROUP_NODES,
             "state": "down" if name in down else "up" if known else ""} for name, ip in sorted(nodes)]


# A fitting picture for well-known apps; anything else gets a box.
APP_ICONS = (("jellyfin", "🎬"), ("plex", "🎬"), ("emby", "🎬"), ("radarr", "🎬"), ("sonarr", "📺"), ("seerr", "📺"),
             ("prowlarr", "🔎"), ("qbit", "⬇️"), ("torrent", "⬇️"), ("immich", "📷"), ("photo", "📷"),
             ("nextcloud", "☁️"), ("pi-hole", "🛡️"), ("pihole", "🛡️"), ("adguard", "🛡️"), ("vault", "🔒"),
             ("truenas", "🗄️"), ("nas", "🗄️"), ("grafana", "📊"), ("uptime", "📊"), ("home", "🏠"),
             ("spool", "🖨️"), ("ollama", "🤖"), ("webui", "🤖"), ("portainer", "🐳"), ("docker", "🐳"), ("paperless", "📁"))


def app_icon(name):
    n = str(name).lower()
    return next((icon for word, icon in APP_ICONS if word in n), "📦")


def build_links(results, apps, pve=None):
    """Every tile in its group, for the Links tab. Your own links win over a found one with the same address."""
    by_id = {f["id"]: f for f in results}
    own = []
    for link in CFG.get("links", []):
        tile = {"name": link["name"], "url": link["url"], "icon": link.get("icon", "🔗"),
                "group": link.get("group") or "My links", "own": True, "state": ""}
        if link.get("watch"):
            f = by_id.get(f"link.{link_id(link['name'])}")
            tile["watch"] = True
            tile["state"] = "" if f is None else "up" if f["level"] == "ok" else "down"
        own.append(tile)
    found = _node_tiles(pve, results)
    for c in (apps or {}).get("cards", []):
        if not c.get("link"):
            continue
        state = "up" if c.get("up") else "down" if c.get("up") is False else ""
        if c.get("kind") == "printer":
            found.append({"name": c["name"], "url": c["link"], "icon": "🖨️", "group": GROUP_HOME,
                          "state": "down" if c.get("state") in ("error", "shutdown") else state})
        else:
            found.append({"name": c["name"], "url": c["link"], "icon": app_icon(c["name"]),
                          "group": GROUP_APPS, "state": state})
    ha = CFG.get("ha_url")
    if ha:
        found.append({"name": "Home Assistant", "url": ha, "icon": "🏠", "group": GROUP_HOME, "state": ""})
    taken = {_key(t["url"]) for t in own}
    tiles = list(own)
    for t in found:
        if _key(t["url"]) not in taken:
            taken.add(_key(t["url"]))
            tiles.append(t)
    groups, order = {}, []
    for t in tiles:
        for k in ("name", "url", "group"):
            t[k] = scrub(t[k])
        if t["group"] not in groups:
            groups[t["group"]] = []
            order.append(t["group"])
        groups[t["group"]].append(t)
    return {"at": time.time(), "groups": [{"name": g, "tiles": groups[g]} for g in order]}
