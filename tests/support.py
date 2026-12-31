"""Shared test setup: a throwaway copy of Lab Doctor that watches the fake lab, imported in this process."""
import importlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from fakelab import FakeLab, READ_TOKEN, POWER_TOKEN, write_site  # noqa: E402,F401

SECRET_VALUES = [READ_TOKEN.split("=")[1], POWER_TOKEN.split("=")[1], "test-hook-0123456789",
                 "0123456789abcdef0123456789abcdef"]
# Tests keep their data in the throwaway copy, never in a data folder set for a real install.
os.environ.pop("LABDOCTOR_DATA_DIR", None)
_LAB = None
_COPY = None
_MODS = None


def lab():
    global _LAB
    if _LAB is None:
        _LAB = FakeLab().start()
    return _LAB


def program_copy():
    """One copy of the program for the whole test run (its modules are imported once)."""
    global _COPY
    if _COPY is None:
        _COPY = tempfile.mkdtemp(prefix="ld-test-")
        for item in ("labdoctor.py", "lab_doctor", "assets", "UPDATE_FILES", "CHANGELOG.md", "set-secret.sh", "allow-restart.sh"):
            src = os.path.join(ROOT, item)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(_COPY, item), ignore=shutil.ignore_patterns("__pycache__"))
            elif os.path.isfile(src):
                shutil.copy2(src, _COPY)
        write_site(_COPY, lab(), 0)
    return _COPY


def ld():
    """The lab_doctor modules of the test copy, as a simple namespace: ld().core, ld().runner ..."""
    global _MODS
    if _MODS is None:
        folder = program_copy()
        sys.path.insert(0, folder)
        names = ["core", "security", "collectors", "backuplog", "depmap", "rootcause", "diagnostics", "intelligence", "remediation", "incidents",
                 "integrations", "checkpoints", "updater", "settings", "runner", "wizard", "web", "metrics", "printer", "apps", "history", "disks", "links", "netmap", "restart"]
        mods = {n: importlib.import_module(f"lab_doctor.{n}") for n in names}
        assert mods["core"].BASE == folder, "tests must never run against a real install"
        assert mods["core"].DATA_DIR == folder, "tests must never write to a real data folder"
        mods["netmap"].PING = lambda args: ""          # tests never ping the real network
        mods["restart"].RUN = lambda cmd: (1, "tests never restart a machine")
        mods["restart"].IS_ROOT = lambda: False
        _MODS = type("LD", (), mods)
    return _MODS


def reset(extra_config=None):
    """Fresh lab scenario, fresh state files and default test config before each test."""
    from fakelab import default_scenario
    m, l, folder = ld(), lab(), program_copy()
    import time
    for _ in range(100):           # let a fix from the previous test finish before cleaning up
        if not m.remediation.FIX_STATE["busy"]:
            break
        time.sleep(0.1)
    time.sleep(0.2)
    l.scenario = default_scenario()
    l.calls.clear()
    l.alerts.clear()
    for f in ("alerts.json", "dismissed.json", "maintenance.json", "events.log", "pve_pins.json", "incidents.json", "backup_logs.json", "disk_state.json", "network_map.json", "restart_pending.json"):
        try:
            os.remove(os.path.join(folder, f))
        except OSError:
            pass
    shutil.rmtree(os.path.join(folder, "audit"), ignore_errors=True)
    write_site(folder, l, 0, extra_config)
    m.core.CFG.clear()
    with open(os.path.join(folder, "config.json")) as f:
        m.core.CFG.update(json.load(f))
    m.core.SECRETS.clear()
    m.core.SECRETS.update(m.core.load_secrets())
    m.core.STATE.update(findings=[], ran_at=None, running=False, apps={"at": None, "cards": []}, links={"at": None, "groups": []})
    m.core.RUNTIME["one_shot"] = False
    m.security.PIN_CHANGED.clear()
    m.remediation.FIX_REGISTRY.clear()
    m.remediation.APPROVALS.clear()
    m.remediation.FIX_LAST.clear()
    m.remediation.FIX_STATE.update(busy=False, fid=None, steps=[], ok=None, result=None)
    m.core.VERSION_CACHE.update(at=0, findings=[])
    m.disks.CACHE.update(at=0, findings=[], view={})
    m.netmap.NET.update(at=0, scanning=False, error="", map=None, link_live=None)
    m.depmap.RAW.clear()
    m.history._CACHE.clear()
    m.depmap.MAP.clear()
    m.depmap.MAP.update(at=0, links=[], nodes=[], guests=[], services=[], storages=[], folders=[], nas=[], errors=[])
    return m


def run(m=None):
    m = m or ld()
    m.runner.run_checks()
    return {f["id"]: f for f in m.core.STATE["findings"]}


def all_text_written(folder=None):
    """Everything Lab Doctor wrote to disk except its keys file: history, audit, state."""
    folder = folder or program_copy()
    out = []
    for root, _, files in os.walk(folder):
        for f in files:
            if f in ("secrets.env",) or f.endswith((".py", ".pyc", ".pem", ".png", ".sh", ".md")):
                continue
            try:
                with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
                    out.append(fh.read())
            except OSError:
                pass
    return "\n".join(out)
