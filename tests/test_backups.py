"""Deeper backup checks (0.9.17): each guest's newest backup, guests in no job, size and duration anomalies,
backup storage readable, PBS verification, and an honest note when the token can't see the backup files."""
import time
import unittest

from support import lab, reset, run

DAY = 86400


def layout(content=None, jobs=None, not_backed_up=(), tasks=None, refused=()):
    s = lab().scenario
    s["storage_defs"] = [{"storage": "local", "content": "rootdir"}, {"storage": "nas", "shared": 1, "content": "backup,iso"}]
    s["backup_jobs"] = jobs if jobs is not None else [{"id": "daily", "storage": "nas", "all": 1, "enabled": 1}]
    s["not_backed_up"] = list(not_backed_up)
    s["backup_content"] = {"nas": content or []}
    s["content_refused"] = list(refused)
    if tasks is not None:
        s["backups"] = {"n1": tasks}


def b(vmid, days_ago, gb, state=None):
    out = {"volid": f"nas:backup/vzdump-lxc-{vmid}-{days_ago}.tar.zst", "vmid": vmid, "ctime": int(time.time() - days_ago * DAY),
           "size": int(gb * 2**30), "content": "backup"}
    if state:
        out["verification"] = {"state": state}
    return out


def history(vmid, sizes):
    """Weekly backups, oldest first, newest one day ago."""
    n = len(sizes)
    return [b(vmid, 1 + 7 * (n - 1 - i), g) for i, g in enumerate(sizes)]


class BackupDetails(unittest.TestCase):
    def ids(self):
        return {f["id"]: f for f in self.m.core.STATE["findings"] if f["id"].startswith("backup.")}

    def setUp(self):
        self.m = reset()

    def test_all_good(self):
        layout(history(101, [5, 5, 5, 5]) + history(102, [2, 2, 2]) + history(201, [9]))
        run(self.m)
        got = self.ids()
        self.assertEqual(got["backup.details.ok"]["level"], "ok", got)
        self.assertFalse([f for f in got.values() if f["level"] in ("warn", "crit")], got)

    def test_guest_without_recent_backup_and_guest_in_no_job(self):
        layout([b(101, 20, 5), b(201, 1, 9)], not_backed_up=[{"vmid": 102, "name": "stuckapp"}])
        run(self.m)
        got = self.ids()
        self.assertIn("CT 101 webapp (20 days)", got["backup.stale"]["detail"])
        self.assertIn("CT 102 stuckapp", got["backup.notcovered.102"]["title"])
        self.assertNotIn("backup.notcovered", got, "with a backup job, each guest gets its own card")
        self.assertNotIn("102", got["backup.stale"]["detail"], "a guest in no job is reported once, not twice")

    def test_a_guest_left_out_on_purpose_stays_quiet_but_a_new_one_warns(self):
        layout(history(101, [5, 5]), not_backed_up=[{"vmid": 102}])
        run(self.m)
        self.m.incidents.dismiss("backup.notcovered.102", "test")
        layout(history(101, [5, 5]), not_backed_up=[{"vmid": 102}, {"vmid": 201}])
        run(self.m)
        got = self.ids()
        self.assertTrue(got["backup.notcovered.102"].get("dismissed"), "the dismissed guest stays dismissed")
        self.assertFalse(got["backup.notcovered.201"].get("dismissed"), "a new guest without backups still warns")

    def test_no_backup_job_at_all_is_one_card(self):
        layout([], jobs=[], not_backed_up=[{"vmid": 101}, {"vmid": 102}])
        run(self.m)
        got = self.ids()
        self.assertIn("2 guests are in no backup job", got["backup.notcovered"]["title"])
        self.assertFalse([k for k in got if k.startswith("backup.notcovered.")])

    def test_size_anomalies(self):
        layout(history(101, [5, 5.2, 4.9, 5.1, 1.5]) + history(102, [1, 1, 1, 1, 4]) + history(201, [9]))
        run(self.m)
        got = self.ids()
        self.assertEqual(got["backup.size.101"]["level"], "warn")
        self.assertIn("30% of its usual size", got["backup.size.101"]["title"])
        self.assertEqual(got["backup.size.102"]["level"], "info")
        self.assertIn("4.0× its usual size", got["backup.size.102"]["title"])

    def test_failed_verification(self):
        layout([b(101, 1, 5, "ok"), b(102, 1, 2, "failed"), b(201, 1, 9)])
        run(self.m)
        self.assertIn("CT 102 stuckapp", self.ids()["backup.verify"]["detail"])

    def test_slow_run(self):
        now = time.time()
        runs = [{"starttime": now - (8 - i) * DAY, "endtime": now - (8 - i) * DAY + 1200, "status": "OK"} for i in range(6)]
        runs.append({"starttime": now - DAY, "endtime": now - DAY + 3 * 3600, "status": "OK"})
        layout(history(101, [5, 5, 5]) + history(102, [2]) + history(201, [9]), tasks=runs)
        run(self.m)
        self.assertIn("took 3 h 0 min, usually 20 min", self.ids()["backup.slow.n1"]["title"])

    def test_job_to_missing_storage(self):
        layout(history(101, [5]) + history(102, [2]) + history(201, [9]),
               jobs=[{"id": "daily", "storage": "nas", "all": 1}, {"id": "old", "storage": "gone-nas", "all": 1}])
        run(self.m)
        self.assertIn("'gone-nas'", self.ids()["backup.job.old"]["title"])

    def test_nothing_visible_says_so_once(self):
        layout([])                                   # no backup files listed and no task logs readable
        run(self.m)
        got = self.ids()
        self.assertEqual(got["backup.unseen"]["level"], "info")
        self.assertNotIn("backup.stale", got, "not every guest called never backed up")

    def test_listing_refused_is_a_note_and_proxmox_stays_up(self):
        layout([], refused=["nas"])
        run(self.m)
        got = self.ids()
        self.assertEqual(got["backup.storage.nas"]["level"], "info")
        self.assertIn("no permission", got["backup.storage.nas"]["title"])
        self.assertNotIn("guest.stopped.102", [f["id"] for f in self.m.core.STATE["findings"] if f["level"] == "crit"])
        self.assertTrue(any(f["id"] == "guest.stopped.102" for f in self.m.core.STATE["findings"]), "other Proxmox checks still ran")


# ---- from the backup task logs (0.9.18): what Proxmox writes for each guest, as on a real node ----

def guest_lines(vmid, ok=True, gb=5.0, err="zstd --threads=1 failed - wrong exit status 1"):
    out = [f"INFO: Starting Backup of VM {vmid} (lxc)", "INFO: backup mode: snapshot"]
    if ok:
        out += [f"INFO: archive file size: {gb:.2f}GB", f"INFO: Finished Backup of VM {vmid} (00:05:10)"]
    else:
        out += [f"ERROR: Backup of VM {vmid} failed - {err}", "INFO: Failed at 2026-12-01 03:07:50"]
    return out


def task(days_ago, *guests, upid=None):
    """One backup run: (upid, task entry, log lines)."""
    start = int(time.time() - days_ago * DAY)
    upid = upid or f"UPID:n1:0000{start}:vzdump::root@pam:"
    lines = ["INFO: starting new backup job: vzdump --all 1 --storage nas --mode snapshot"]
    for g in guests:
        lines += guest_lines(*g)
    status = "OK" if all(len(g) < 2 or g[1] for g in guests) else "job errors"
    return upid, {"upid": upid, "starttime": start, "endtime": start + 1800, "status": status}, lines


def runs(*tasks):
    s = lab().scenario
    s["backups"] = {"n1": [t for _, t, _ in tasks]}
    s["task_logs"] = {u: lines for u, _, lines in tasks}


class FromTheTaskLogs(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        layout([])                     # no backup files visible: the logs are the source

    def ids(self):
        return {f["id"]: f for f in self.m.core.STATE["findings"] if f["id"].startswith("backup.")}

    def test_parse_a_real_log(self):
        guests, storage = self.m.backuplog.parse_log(
            ["INFO: starting new backup job: vzdump 119 114 --mode snapshot --storage nas-backup"] + guest_lines(114, gb=4.35)
            + ["ERROR: unable to freeze guest fs - failed to freeze /: Resource deadlock avoided"]   # a warning, not a failure
            + guest_lines(112, gb=0.95) + guest_lines(301, ok=False) + ["INFO: Starting Backup of VM 302 (lxc)"])
        self.assertEqual(storage, "nas-backup")
        by = {g["vmid"]: g for g in guests}
        self.assertTrue(by[114]["ok"] and by[112]["ok"])
        self.assertEqual(round(by[114]["size"] / 2**30, 2), 4.35)
        self.assertEqual(by[114]["secs"], 310)
        self.assertFalse(by[301]["ok"])
        self.assertIn("zstd", by[301]["error"])
        self.assertFalse(by[302]["ok"], "started but never finished counts as failed")

    def test_last_backup_failed(self):
        runs(task(8, (101,), (102,), (201,)), task(1, (101,), (102, False), (201,)))
        run(self.m)
        f = self.ids()["backup.guests.failed.nas"]
        self.assertIn("CT 102 stuckapp: zstd", f["detail"])
        self.assertIn("to 'nas'", f["title"])
        self.assertNotIn("101", f["detail"])
        self.assertIn("next to each guest", f["cause"], "a normal failure keeps Proxmox's own message as the cause")

    def test_backups_that_failed_because_the_nas_was_away_name_the_nas(self):
        self.m.depmap.MAP.update(links=[{"from": "storage:nas", "to": "nas:MyNAS"}])
        down = "unable to activate storage 'nas' - directory '/mnt/pve/nas' does not exist or is unreachable"
        runs(task(8, (101,), (102,)), task(1, (101, False, 5, "Host is down"), (102, False, 5, down)))
        run(self.m)
        f = self.ids()["backup.guests.failed.nas"]
        self.assertIn("2 guests to 'nas'", f["title"])
        self.assertIn("on MyNAS", f["cause"])
        self.assertIn("MyNAS is on", f["fix"])
        self.assertEqual(self.m.rootcause.subject(f), ("storage:nas", False), "tied to its storage, so a NAS outage groups it")

    def test_overdue_follows_the_guests_own_rhythm(self):
        weekly = [task(d, (101,)) for d in (36, 29, 22, 15)]                 # weekly, but nothing for 15 days
        monthly = [task(d, (201,), upid=f"UPID:n1:m{d}:vzdump::") for d in (80, 50, 20)]   # monthly, 20 days ago: fine
        runs(*weekly, *monthly, task(1, (102,)))
        run(self.m)
        d = self.ids()["backup.stale"]["detail"]
        self.assertIn("CT 101 webapp (15 days)", d)
        self.assertNotIn("201", d, "a monthly guest isn't late after 20 days")

    def test_size_from_logs_and_the_ok_summary(self):
        runs(*[task(d, (101, True, g), (102,), (201,)) for d, g in ((29, 5), (22, 5.1), (15, 4.9), (8, 5), (1, 1.2))])
        run(self.m)
        got = self.ids()
        self.assertIn("24% of its usual size", got["backup.size.101"]["title"])
        runs(*[task(d, (101,), (102,), (201,)) for d in (22, 15, 8, 1)])
        self.m.backuplog.save_cache({})
        run(self.m)
        self.assertIn("from the backup logs", self.ids()["backup.details.ok"]["title"])

    def test_each_log_is_read_once(self):
        runs(task(8, (101,)), task(1, (101,)))
        run(self.m)
        run(self.m)
        reads = [p for m, p, t in lab().calls if "/log" in p]
        self.assertEqual(len(reads), 2, "two finished runs, two reads, however many checks")
        import json, os
        with open(os.path.join(self.m.core.BASE, "backup_logs.json")) as f:
            text = f.read()
        self.assertNotIn("vzdump-", text, "no file names kept")
        self.assertEqual(len(json.loads(text)), 2)

    def test_rhythm_from_the_job_schedule_when_history_is_short(self):
        lab().scenario["backup_jobs"] = [{"id": "monthly", "storage": "nas", "all": 1, "schedule": "*-*-01 01:00"},
                                         {"id": "weekly", "storage": "nas", "vmid": "101", "schedule": "sun 02:00"}]
        runs(task(20, (101,), (201,)))         # one backup each, 20 days ago
        run(self.m)
        d = self.ids()["backup.stale"]["detail"]
        self.assertIn("CT 101 webapp (20 days)", d, "weekly: late")
        self.assertNotIn("201", d, "only in the monthly job: not late yet")

    def test_schedule_interval(self):
        si = self.m.diagnostics.schedule_interval
        self.assertEqual(si("*-*-01 01:00"), 30 * DAY)
        self.assertEqual(si("sun 01:00"), 7 * DAY)
        self.assertEqual(si("mon,thu 02:00"), int(3.5 * DAY))
        self.assertEqual(si("02:00"), DAY)
        self.assertEqual(si("something odd"), 0)

    def test_current_job_beats_old_history_and_node_limits_count(self):
        # weekly backups in the past (an old job), now only a monthly job for node n1: not late after 20 days
        lab().scenario["backup_jobs"] = [{"id": "m", "storage": "nas", "all": 1, "node": "n1", "schedule": "*-*-01 05:00"},
                                         {"id": "other", "storage": "nas", "all": 1, "node": "n9", "schedule": "sun 01:00"}]
        runs(*[task(d, (101,)) for d in (41, 34, 27, 20)])
        run(self.m)
        self.assertNotIn("backup.stale", self.ids(), "monthly job now; the weekly job on another node doesn't count")

