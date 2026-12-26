"""Audit checkpoints: months linked into one chain, a silent checkpoint sent off the machine on a schedule and
soon after changes, and a pasted checkpoint compared with the log (matches, shortened, rewritten, month gone)."""
import hashlib
import json
import os
import shutil
import time
import unittest

from support import program_copy, reset


class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.m = reset()
        self.c, self.core = self.m.checkpoints, self.m.core
        self.sent = []
        self._orig = (self.c.telegram_api, self.c.telegram_chat_id)
        self.c.telegram_api = lambda method, params=None: (self.sent.append(params), {"ok": True})[1]
        self.c.telegram_chat_id = lambda: "42"
        self.core.SECRETS["TELEGRAM_BOT_TOKEN"] = "123:test"
        for k in ("checkpoint_last", "checkpoint_soon"):
            self.core.RUNTIME.pop(k, None)
        self.dir = os.path.join(program_copy(), "audit")

    def tearDown(self):
        self.c.telegram_api, self.c.telegram_chat_id = self._orig
        for k in ("checkpoint_last", "checkpoint_soon"):
            self.core.RUNTIME.pop(k, None)
        shutil.rmtree(self.dir, ignore_errors=True)

    def records(self, n, kind="login"):
        for i in range(n):
            self.core.audit(kind, title=f"record {i}")

    def month(self):
        return self.core.audit_months()[0]

    def lines(self, month):
        with open(os.path.join(self.dir, month + ".jsonl"), encoding="utf-8") as f:
            return f.readlines()

    def write(self, month, lines):
        with open(os.path.join(self.dir, month + ".jsonl"), "w", encoding="utf-8") as f:
            f.writelines(lines)

    def old_month(self):
        """Turn what was written so far into an earlier month, so the next record starts a new month."""
        cur = self.month()
        os.rename(os.path.join(self.dir, cur + ".jsonl"), os.path.join(self.dir, "2000-01.jsonl"))
        return "2000-01"

    # months linked into one chain
    def test_new_month_continues_the_chain(self):
        self.records(3)
        old = self.old_month()
        last = json.loads(self.lines(old)[-1])["hash"]
        self.records(1)
        first = json.loads(self.lines(self.month())[0])
        self.assertEqual((first["prev_month"], first["prev"]), (old, last))
        self.assertEqual(self.core.verify_audit(self.month()), (True, None))
        self.assertIsNone(self.core.month_link_problem(self.month()))

    def test_deleted_or_shortened_month_is_noticed(self):
        self.records(3)
        old = self.old_month()
        self.records(1)
        keep = self.lines(old)
        self.write(old, keep[:-1])                                   # last record of the old month removed
        self.assertIn("no longer matches", self.core.month_link_problem(self.month()))
        os.remove(os.path.join(self.dir, old + ".jsonl"))            # whole month removed by hand
        self.assertIn("missing", self.core.month_link_problem(self.month()))

    def test_month_removed_by_the_keep_setting_is_fine(self):
        self.records(3)
        old = self.old_month()
        self.records(1)
        os.remove(os.path.join(self.dir, old + ".jsonl"))
        self.core.audit("audit.pruned", title=f"Audit month {old} removed", month=old)
        self.assertIsNone(self.core.month_link_problem(self.month()))

    # sending
    def test_sends_silently_and_records_it(self):
        self.records(4)
        self.assertTrue(self.c.due())
        self.c.checkpoint_tick()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]["disable_notification"], "true")
        self.assertIn(f"{self.month()} · 4 records · ", self.sent[0]["text"])
        rec = self.core.read_audit(self.month())[0]
        self.assertEqual((rec["kind"], rec["records"], rec["ok"]), ("audit.checkpoint", 4, True))
        self.assertNotIn("123:test", json.dumps(rec), "the bot token is never recorded")

    def test_schedule_and_soon_after_a_change(self):
        self.records(2)
        self.c.checkpoint_tick()
        now = time.time()
        self.assertFalse(self.c.due(now + 60), "not again right away")
        self.core.CFG["audit_checkpoint_hours"] = 6
        self.assertTrue(self.c.due(now + 6 * 3600 + 1))
        self.core.CFG["audit_checkpoint_hours"] = 168
        self.core.audit("settings.changed", title="Settings changed")
        self.assertFalse(self.c.due(now + 3 * 3600), "after a change: not more often than once a day")
        self.assertTrue(self.c.due(now + 24 * 3600 + 1), "but sooner than the weekly one")

    def test_a_proof_a_week_by_default(self):
        self.core.CFG.pop("audit_checkpoint_hours", None)
        self.records(2)
        self.c.checkpoint_tick()
        now = time.time()
        self.assertFalse(self.c.due(now + 6 * 24 * 3600))
        self.assertTrue(self.c.due(now + 7 * 24 * 3600 + 1))

    def test_no_proof_when_nothing_changed(self):
        self.records(2)
        self.c.checkpoint_tick()
        later = time.time() + 8 * 24 * 3600
        self.c.checkpoint_tick(later)
        self.assertEqual(len(self.sent), 1, "the diary didn't change, so no new message")
        self.assertFalse(self.c.due(later + 60), "and it looks again only at the next turn")
        self.records(1)
        self.c.checkpoint_tick(later + 8 * 24 * 3600)
        self.assertEqual(len(self.sent), 2, "something new happened: a new proof")

    def test_message_is_plain_and_has_a_check_link(self):
        self.core.CFG["page_url"] = "https://192.168.0.0:8443"
        self.records(3)
        self.c.checkpoint_tick()
        text = self.sent[0]["text"]
        self.assertTrue(text.startswith("🔏 Lab Doctor proof: nothing to do\n"))
        line = text.splitlines()[1]
        month, count, hsh = [x.strip() for x in line.replace("records", "").split("·")]
        self.assertIn(f"Check now: https://192.168.0.0:8443/?proof={month}.{count}.{hsh}#audit", text)
        for word in ("hash", "checkpoint", "rewritten"):
            self.assertNotIn(word, text.lower(), "plain words only")
        self.assertTrue(self.c.compare(line)["ok"])

    def test_failed_send_is_retried_after_an_hour(self):
        self.records(2)
        self.c.telegram_api = lambda method, params=None: {"ok": False, "description": "chat not found"}
        self.c.checkpoint_tick()
        rec = self.core.read_audit(self.month())[0]
        self.assertFalse(rec["ok"])
        now = time.time()
        self.assertFalse(self.c.due(now + 600))
        self.assertTrue(self.c.due(now + 3601))

    def test_switched_off_or_no_telegram_sends_nothing(self):
        self.records(2)
        self.core.CFG["audit_checkpoints"] = False
        self.c.checkpoint_tick()
        self.core.CFG["audit_checkpoints"] = True
        self.core.SECRETS.pop("TELEGRAM_BOT_TOKEN")
        self.c.checkpoint_tick()
        self.assertEqual(self.sent, [])

    # comparing
    def checkpoint(self):
        self.c.checkpoint_tick()
        return self.sent[-1]["text"].splitlines()[1]

    def test_compare_matches_with_newer_records(self):
        self.records(5)
        line = self.checkpoint()
        self.records(2)
        r = self.c.compare(line)
        self.assertTrue(r["ok"], r)
        self.assertIn("first 5 records", r["text"])
        self.assertIn("3 newer records", r["text"])                 # 2 + the checkpoint record itself

    def test_compare_notices_a_shortened_log(self):
        self.records(5)
        line = self.checkpoint()
        self.write(self.month(), self.lines(self.month())[:3])
        r = self.c.compare(line)
        self.assertFalse(r["ok"])
        self.assertIn("only 3 records", r["text"])

    def test_compare_notices_a_rewritten_log_with_fresh_hashes(self):
        self.records(5)
        line = self.checkpoint()
        prev, out = "start", []
        for n, l in enumerate(self.lines(self.month())):             # rewrite record 2 and re-hash the whole chain
            rec = json.loads(l)
            rec.pop("hash")
            if n == 1:
                rec["title"] = "something else"
            rec["prev"] = prev
            rec["hash"] = prev = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
            out.append(json.dumps(rec, ensure_ascii=False) + "\n")
        self.write(self.month(), out)
        self.assertEqual(self.core.verify_audit(self.month()), (True, None), "the chain alone can't see this")
        r = self.c.compare(line)
        self.assertFalse(r["ok"])
        self.assertIn("was changed", r["text"])

    def test_compare_refuses_text_that_is_not_a_checkpoint(self):
        self.assertFalse(self.c.compare("hello")["ok"])
        self.assertIn("is missing", self.c.compare("1999-05 · 3 records · 0123456789abcdef")["text"])


if __name__ == "__main__":
    unittest.main()
