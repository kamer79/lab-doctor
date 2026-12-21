# Lessons learned

Real problems met while building and running Lab Doctor, what caused them, and what we changed so they don't
come back. New entries go at the top. Each entry: what happened, why, the fix, and the rule we keep from it.

---

## 2026-12-21 · Rollback copies were pruned at once, and a long check interval looked like "down" (fixed in 0.9.19)

**What happened**
1. On the real Lab Doctor machine the rollback list held only 0.9.7, 0.9.8 and 0.9.9, eight updates later. A rollback would
   have jumped back nine versions.
2. Healthchecks.io reported "Lab Doctor is down" while it was running fine, after the check interval had been set
   to 1 hour.

**Why**
1. The copies were sorted by folder name as text. As text, "0.9.9" comes after "0.9.10", so from 0.9.10 on each
   new copy counted as the oldest and was pruned right after it was made.
2. The heartbeat ping went out only at the end of a check run. The Healthchecks.io check expects a ping every
   5 minutes (grace 10), so between hourly runs it saw silence.

**Fix (0.9.19)**
1. Copies are sorted by the time they were made.
2. The heartbeat has its own 5-minute timer. It is held back if no check run has finished within two intervals
   (at least 15 minutes), so a stuck check loop still raises the alarm.

**Rules we keep**
1. **Never sort version numbers as text.** Compare them as numbers, or sort by a timestamp.
2. **A test fixture must use real-looking data.** Single-digit versions (0.9.7–0.9.9) hid the bug; the new test
   uses the names found on the real machine.
3. **A liveness signal must not depend on a setting the user can stretch.** Tie it to its own timer and let it
   prove the work is still happening.

---

## 2026-12-20 · Backup files were invisible to a read-only token (fixed in 0.9.18)

**What happened**
0.9.17 listed the backup files on each storage to check each guest's backups. On the real lab Proxmox returned
an empty list, although the owner could see weekly backups of every guest in the web interface.

**Why**
Proxmox only lists a backup file to a user or token that has *Datastore.AllocateSpace* on the storage and
*VM.Backup* on the guest. Those rights are also enough to restore that backup over the guest. There is no
read-only right for "just seeing" backups (a 2025 Proxmox patch proposes one).

**Fix (0.9.18)**
Lab Doctor reads the backup *task logs* instead, which its read-only token may read. They say per guest whether
the backup worked, the error, the size and the duration, and they revealed three guests whose last backup had
failed. The tool kept its rule that checks can only look.

**Rules we keep**
1. **Never widen a token's rights to make a check work** if those rights could change something. Find a read-only
   source of the same fact first.
2. **Run a new check against the real lab before release.** The test lab can't know how Proxmox filters answers by
   permission, and it didn't: the first real run showed the empty list.
3. **Judge "too old" by the current schedule, not only by history.** Old disabled jobs had run weekly; judging by
   history made monthly guests look overdue.

---

## 2026-12-19 · A certificate change locked users out of an open tab (fixed in 0.9.13)

**What happened**
0.9.11 gave the page HTTPS with a self-signed certificate; the user accepted the browser warning with
*Advanced → Proceed*. 0.9.12 replaced that certificate with one signed by the new Lab Doctor CA. Right after
**Update now**, the open tab showed "Lab Doctor not reachable — retrying…" forever. Lab Doctor itself was running
fine on the new version. To the user it looked like being locked out, with no hint of what to do.

**Why**
- When you press *Proceed*, the browser accepts **that one certificate** for the site, not the site itself.
- After the restart the server presented a **new** certificate. The browser refused it for the page's background
  requests (`fetch`), **without showing any warning**. The warning page with *Proceed* only appears on a
  full page load (typing the address, F5).
- The page treated every failed request as "the server is restarting" and kept retrying, so nothing ever led
  the user to reload.
- Our tests didn't see it: the test client trusted the CA directly, and the browser test accepted any certificate
  (`ignore_https_errors`). Nothing tested **a real browser's state carried across a certificate change**.

**Fix (0.9.13)**
- After a few seconds without contact the tab shows **"This tab can't reach Lab Doctor"**, explains the usual cause
  and offers **Reload page**. Reloading lets the browser show its warning; if it says "can't be reached",
  Lab Doctor itself is down.
- While unreachable it retries every 3 seconds and the message clears itself when Lab Doctor answers.
- After **Update now**, if the new version can't be reached for about 20 seconds, the page reloads by itself
  (at most once every 2 minutes, so it can't loop).
- Verified in Chrome with a real profile: accept by *Proceed* → new certificate → message after ~6 s → Reload →
  warning with *Proceed* → page back. Also verified that, with the Lab Doctor CA installed, Chrome loads the page
  with no warning (the CA's name constraints are accepted).

**Rules we keep**
1. **A certificate change is a breaking change for every browser that clicked *Proceed*.** Plan it like one:
   say so in the release notes and expect each such device to see the warning once more.
2. **Install a CA once instead of trusting each certificate.** Renewals signed by the same CA need nothing from
   users. That's why the Lab Doctor CA exists (0.9.12).
3. **Test upgrades from the previous version's real state**, not a clean install: old version → accept as a user
   would → update → check the tab that was already open.
4. **Never "retry" silently forever.** If the page can't reach its server, say so after a few seconds, name the
   likely causes and give the one action that fixes them.
5. **Browser tests must not switch off certificate checks** when certificates are what's being tested.

**Smaller things learned on the way**
- Windows' certificate install warning shows a **SHA-1 thumbprint**, while browsers show the **SHA-256
  fingerprint**. Settings → Access now shows both, so the user can compare what each screen actually displays.
- The 0.9.11 certificate was named "Lab Doctor (localhost)" (first name in its list), not after the machine.
  From 0.9.12 the names come from the machine's hostname.
