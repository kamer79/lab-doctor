"""Self-update: download, test, install and roll back Lab Doctor's own program files."""
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .core import BASE, CFG, DEFAULT_REPO, SECRETS, VERSION, audit, log_event, scrub, vtuple, DATA_DIR
from .diagnostics import changelog_since, github_api
from .intelligence import ai_stop


# Lab Doctor updates only itself, only after a click in Settings, and only to a release from its
# own GitHub repo. Your config, keys, history, audit log and AI files are never replaced.
UPDATE_FILES = ["labdoctor.py", "set-secret.sh", "allow-restart.sh", "labdoctor.service", "README.md", "INSTALL.md", "CHANGELOG.md",
                "LICENSE", "assets", "reporter", "lab_doctor"]


# Never replaced by an update or a roll back, whatever a release lists.
KEEP_LOCAL = {"config.json", "secrets.env", "tls", "pve_pins.json", "pve-root-ca.pem", "events.log", "alerts.json", "dismissed.json", "maintenance.json", "audit",
              "nodes", "backups", "ai", "ai_summaries.json", "update_pending.json", "incidents.json", "backup_logs.json", "metrics.jsonl",
              "installed_files.json", "disk_state.json"}


def release_files(root):
    """The program files a release ships: its own UPDATE_FILES list if it has one, else the built-in list."""
    items = list(UPDATE_FILES)
    try:
        with open(os.path.join(root, "UPDATE_FILES")) as f:
            listed = [l.strip() for l in f if l.strip() and not l.startswith("#")]
        if listed:
            items = listed
    except OSError:
        pass
    safe = [i for i in items if re.fullmatch(r"[A-Za-z0-9_.-]+", i) and i not in KEEP_LOCAL and not i.startswith(".")]
    return safe + (["UPDATE_FILES"] if os.path.isfile(os.path.join(root, "UPDATE_FILES")) else [])


BACKUP_DIR = os.path.join(DATA_DIR, "backups")


# 1.5.2: the program files this install holds, written after every install and roll back. The next update
# removes only files on this list that the new release no longer ships: never anything else in the folder.
INSTALLED_LIST = os.path.join(DATA_DIR, "installed_files.json")


def _tree_files(root, items):
    """Every file the given program items hold, as relative paths with "/" (bytecode caches left out)."""
    out = set()
    for item in items:
        path = os.path.join(root, item)
        if os.path.isfile(path) and not os.path.islink(path):
            out.add(item)
        elif os.path.isdir(path) and not os.path.islink(path):
            for d, dirs, files in os.walk(path):
                dirs[:] = [x for x in dirs if x != "__pycache__" and not os.path.islink(os.path.join(d, x))]
                for f in files:
                    out.add(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/"))
    return out


def _installed_files():
    """What the current install shipped. Installs made before 1.5.2 have no list: then only the Python
    files inside lab_doctor/ count, since nothing else ever lives there."""
    try:
        with open(INSTALLED_LIST) as f:
            files = json.load(f)["files"]
        if isinstance(files, list):
            return {str(x) for x in files}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {f for f in _tree_files(BASE, ["lab_doctor"]) if f.endswith(".py")}


def _save_installed(files):
    tmp = INSTALLED_LIST + ".new"
    with open(tmp, "w") as f:
        json.dump({"files": sorted(files)}, f, indent=0)
    os.replace(tmp, INSTALLED_LIST)


def _remove_old_files(old, new):
    """Delete files the previous version shipped that the new one doesn't, then folders left holding
    nothing but bytecode. Never touches user data, links, or anything outside the program items."""
    import shutil
    removed = []
    for rel in sorted(set(old) - set(new)):
        parts = rel.split("/")
        if (parts[0] in KEEP_LOCAL or parts[0].startswith(".") or any(p in ("", ".", "..") for p in parts)
                or not re.fullmatch(r"[A-Za-z0-9_./-]+", rel)):
            continue
        path = os.path.join(BASE, *parts)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        os.remove(path)
        removed.append(rel)
    keep_dirs = {os.path.dirname(f) for f in new}
    for rel in removed:
        parent = os.path.dirname(rel)
        while parent and parent not in keep_dirs and not any(k.startswith(parent + "/") for k in keep_dirs):
            path = os.path.join(BASE, *parent.split("/"))
            if os.path.islink(path) or not os.path.isdir(path) or set(os.listdir(path)) - {"__pycache__"}:
                break
            shutil.rmtree(path, ignore_errors=True)
            parent = os.path.dirname(parent)
    return removed


def _clean_after(old, new, who, why):
    """Cleanup must never break an install or a roll back: errors are only noted."""
    try:
        removed = _remove_old_files(old, new)
        _save_installed(new)
        if removed:
            audit("update.cleanup", title=f"Removed {len(removed)} old program file(s) after {why}", by=who,
                  files=removed[:50])
    except Exception as e:
        audit("update.cleanup_failed", title=f"Could not remove old program files after {why}", by=who, error=scrub(e))


PENDING_FILE = os.path.join(DATA_DIR, "update_pending.json")


KEEP_BACKUPS = 3


UPDATE_STATE = {"busy": False, "step": "", "error": "", "latest": None, "checked": 0, "notes": ""}


def gh_download(path):
    """Raw bytes from the GitHub API (follows the redirect to the download server)."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if SECRETS.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {SECRETS['GITHUB_TOKEN']}"
    req = urllib.request.Request(f"https://api.github.com{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(20_000_000)
        if r.read(1):
            raise RuntimeError("download larger than 20 MB - refused")
        return data


def latest_release():
    repo = CFG.get("repo", DEFAULT_REPO)
    tags = github_api(f"/repos/{repo}/tags?per_page=100")
    versions = [t["name"].lstrip("v") for t in tags if re.fullmatch(r"v?\d+\.\d+\.\d+", t["name"])]
    latest = max(versions, key=vtuple) if versions else None
    notes = ""
    if latest and vtuple(latest) > vtuple(VERSION):
        try:
            notes = changelog_since(github_api(f"/repos/{repo}/contents/CHANGELOG.md?ref=v{latest}", raw=True), VERSION)
        except Exception:
            pass
    UPDATE_STATE.update(latest=latest, checked=time.time(), notes=notes)
    return latest


def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    found = []
    for name in os.listdir(BACKUP_DIR):
        m = re.fullmatch(r"(\d+\.\d+\.\d+)-(\d{8}-\d{6})", name)
        if m:
            found.append((m.group(2), m.group(1), name))
    # Newest first by when the copy was made. Sorting the names as text put 0.9.9 above 0.9.10 and later,
    # so every new copy was pruned straight away and only old ones were kept.
    found.sort(reverse=True)
    return [{"name": name, "version": ver,
             "at": datetime.datetime.strptime(stamp, "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M")}
            for stamp, ver, name in found]


def _copy_set(src_root, dst_root, items=None):
    import shutil
    for item in items if items is not None else release_files(src_root):
        src = os.path.join(src_root, item)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dst_root, item), dirs_exist_ok=True)
        elif os.path.isfile(src):
            tmp = os.path.join(dst_root, item + ".new")
            shutil.copy2(src, tmp)
            os.replace(tmp, os.path.join(dst_root, item))


def _backup_current():
    import shutil
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dst = os.path.join(BACKUP_DIR, f"{VERSION}-{datetime.datetime.now():%Y%m%d-%H%M%S}")
    os.makedirs(dst)
    _copy_set(BASE, dst, sorted(set(release_files(BASE)) | set(UPDATE_FILES)))
    for old in list_backups()[KEEP_BACKUPS:]:
        shutil.rmtree(os.path.join(BACKUP_DIR, old["name"]), ignore_errors=True)
    return os.path.basename(dst)


def _selftest(folder):
    """Start the new code in a test mode: it must load, build its page and print SELFTEST OK."""
    import py_compile
    py_compile.compile(os.path.join(folder, "labdoctor.py"), doraise=True)
    r = subprocess.run([sys.executable, "-I", os.path.join(folder, "labdoctor.py"), "--selftest"],
                       cwd=folder, capture_output=True, text=True, timeout=90)
    if "SELFTEST OK" not in r.stdout:
        raise RuntimeError("the new version failed its start test: " + scrub((r.stdout + r.stderr)[-400:]))


def restart_self(delay=1.5):
    """Replace this process with the newly installed code (same process, so systemd keeps tracking it)."""
    def go():
        time.sleep(delay)
        try:
            ai_stop()
        except Exception:
            pass
        os.execv(sys.executable, [sys.executable, os.path.join(BASE, "labdoctor.py")])
    threading.Thread(target=go, daemon=True).start()


def install_update(target, who):
    import shutil
    import tarfile
    import tempfile
    UPDATE_STATE.update(busy=True, error="")
    work = tempfile.mkdtemp(prefix=".update-", dir=BASE)
    try:
        if not re.fullmatch(r"\d+\.\d+\.\d+", target or "") or vtuple(target) <= vtuple(VERSION):
            raise RuntimeError(f"{target} is not newer than {VERSION}")
        UPDATE_STATE["step"] = f"Downloading {target} from GitHub…"
        data = gh_download(f"/repos/{CFG.get('repo', DEFAULT_REPO)}/tarball/v{target}")
        UPDATE_STATE["step"] = "Unpacking…"
        tar_path = os.path.join(work, "release.tar.gz")
        with open(tar_path, "wb") as f:
            f.write(data)
        with tarfile.open(tar_path) as tf:
            tf.extractall(os.path.join(work, "x"), filter="data")   # refuses links and paths outside the folder
        roots = os.listdir(os.path.join(work, "x"))
        if len(roots) != 1:
            raise RuntimeError("unexpected release layout")
        new = os.path.join(work, "x", roots[0])
        with open(os.path.join(new, "labdoctor.py"), encoding="utf-8") as f:
            m = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M)
        if not m or m.group(1) != target:
            raise RuntimeError(f"release v{target} contains Lab Doctor {m.group(1) if m else '?'} - not installed")
        UPDATE_STATE["step"] = "Testing the new version before installing…"
        _selftest(new)
        UPDATE_STATE["step"] = "Saving a copy of the current version…"
        backup = _backup_current()
        UPDATE_STATE["step"] = "Installing…"
        old_files = _installed_files()
        try:
            _copy_set(new, BASE)
        except Exception as e:   # never leave a mix of two versions: put the saved copy back
            src = os.path.join(BACKUP_DIR, backup)
            _copy_set(src, BASE, [i for i in os.listdir(src) if i not in KEEP_LOCAL])
            audit("update.copy_failed", title=f"Installing {target} failed part-way - {VERSION} put back", by=who,
                  error=scrub(e), backup=backup)
            raise RuntimeError(f"installing failed part-way ({scrub(e)}); version {VERSION} was put back")
        _clean_after(old_files, _tree_files(new, release_files(new)), who, f"the update to {target}")
        with open(PENDING_FILE, "w") as f:
            json.dump({"from": VERSION, "to": target, "backup": backup, "by": who, "at": time.time(), "starts": 0}, f)
        audit("update.installed", title=f"Lab Doctor {VERSION} → {target} installed, restarting", by=who,
              backup=backup, from_version=VERSION, to_version=target)
        log_event("UPDATE", {"level": "info", "title": f"Lab Doctor {VERSION} → {target} (by {who})"})
        UPDATE_STATE["step"] = "Restarting…"
        restart_self()
    except Exception as e:
        UPDATE_STATE.update(busy=False, step="", error=scrub(e))
        audit("update.failed", title=f"Update to {target} failed - nothing was changed", by=who, error=scrub(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def rollback(name, who, reason="clicked Roll back"):
    b = next((x for x in list_backups() if x["name"] == name), None)
    if not b:
        raise RuntimeError("that backup no longer exists")
    src = os.path.join(BACKUP_DIR, b["name"])
    old_files = _installed_files()
    items = [i for i in os.listdir(src) if i not in KEEP_LOCAL]
    _copy_set(src, BASE, items)
    _clean_after(old_files, _tree_files(src, items), who, f"rolling back to {b['version']}")
    audit("update.rollback", title=f"Lab Doctor {VERSION} → {b['version']} (roll back)", by=who, reason=reason,
          backup=b["name"])
    log_event("UPDATE", {"level": "info", "title": f"Rolled back {VERSION} → {b['version']} ({reason})"})
    try:
        os.remove(PENDING_FILE)
    except OSError:
        pass
    UPDATE_STATE.update(busy=True, step="Restarting…", error="")
    restart_self()


def update_startup_guard():
    """Run at start. If a just-installed version keeps failing to start, put the previous one back."""
    try:
        with open(PENDING_FILE) as f:
            p = json.load(f)
    except (OSError, ValueError):
        return
    p["starts"] = p.get("starts", 0) + 1
    with open(PENDING_FILE, "w") as f:
        json.dump(p, f)
    if p["starts"] >= 3 and p.get("backup"):
        rollback(p["backup"], "Lab Doctor", reason=f"{p['to']} failed to start 3 times")
        return

    def confirm():
        time.sleep(60)   # still running a minute later: the update is good
        try:
            os.remove(PENDING_FILE)
        except OSError:
            return
        audit("update.finished", title=f"Lab Doctor {VERSION} running after update from {p['from']}", by=p.get("by"),
              ok=VERSION == p.get("to"))
    threading.Thread(target=confirm, daemon=True).start()


def update_view():
    return {"current": VERSION, "latest": UPDATE_STATE["latest"], "checked": UPDATE_STATE["checked"],
            "notes": UPDATE_STATE["notes"], "busy": UPDATE_STATE["busy"], "step": UPDATE_STATE["step"],
            "error": UPDATE_STATE["error"], "backups": list_backups(), "token": bool(SECRETS.get("GITHUB_TOKEN"))}
