# Changelog

Versioning: until 1.0.0, every release is a **0.9.x** step (fixes and add-ons), logged here and published as a pre-release. From 1.0.0: **X.0.0** major rebuild · **X.Y.0** new feature (logged here, oldest to newest) · **X.Y.Z** patch (not logged here; a one-line note on its GitHub release). Every version is tagged and released, so the Update button finds it.

## 0.1.0 — 2026-12-14
First version, running on a small separate Debian machine.
- Read-only Proxmox checks through an API token with the PVEAuditor role: cluster quorum, nodes online, node root disks, guests set to start on boot but stopped, storage availability (grouped per storage, with partial-mount detection), last backup age and result, node DNS servers
- Internet check: packet loss to 1.1.1.1 and 8.8.8.8, test download speed (catches a dead WAN line)
- Router DNS check: compares the router's answer with Cloudflare and verifies the site certificate
- NAS SMB check
- Service checks with automatic container address discovery: Sonarr, Radarr, Prowlarr, qBittorrent, Jellyfin, Plex, Seerr, Immich
- Scrubber removing passwords, keys, tokens and usernames from every output
- Web page on port 8080 with "Run checks now" and "Generate prompt"
- Event log of problems starting and clearing
- `set-secret.sh` to type secrets hidden on the Lab Doctor machine; systemd user service with linger

## 0.2.0 — 2026-12-14
- Version watch, every 6 hours: installed vs latest version of Jellyfin, Plex, Seerr, Immich, Open WebUI, Sonarr, Radarr, Prowlarr and qBittorrent, with release-notes links
- Pending package updates per Proxmox node
- Sonarr / Radarr / Prowlarr Health page checks (needs their API keys)
- `set-secret.sh` stores app keys and the qBittorrent login, and catches a double paste
- Open WebUI added to the service checks

## 0.3.0 — 2026-12-14
- Self version check: Lab Doctor compares its running version with the newest release tag in the GitHub repo and shows what changed since, taken from this changelog
- `set-secret.sh github` stores a read-only GitHub token for the repo
- INSTALL.md: full installation guide with troubleshooting from real cases

## 0.4.0 — 2026-12-14
- Phone alerts through a Home Assistant webhook and the Companion app: critical problems ring on the alarm channel, warnings use a high-priority channel, all-clears a normal one
- Debounced: an alert needs a problem in 2 checks in a row, an all-clear needs it gone for 2 checks; no re-alert within 1 hour of clearing (stops flapping problems from flooding the phone); reminders every 6 hours while a critical problem lasts
- Several new problems at once arrive as one notification
- "Send test alert" button on the page

## 0.5.0 — 2026-12-15
- Telegram fallback: when Home Assistant can't be reached (its node or HA down), alerts go straight to a personal Telegram bot; the chat is found automatically from the first message sent to the bot
- Heartbeat to Healthchecks.io after every check run (carries no lab data), so a dead Lab Doctor, a power cut or an internet cut still raises an alarm from outside
- `set-secret.sh telegram` and `set-secret.sh heartbeat`; "Test Telegram" button next to "Test phone alert"

## 0.6.0 — 2026-12-15
- Secrets now appear in reports, prompts, alerts and logs by their alias, ESPHome style: `[!secret qbit_pass]` instead of a blank `[removed]`, so you can tell which secret was hidden
- Fix: a saved value is only hidden where it stands as a whole word; a 4-letter username no longer cut "node" out of node names such as node2/node3/node4
- Fix: the username rule only matches `user=…`, `username: …` and `login: …`, so ordinary text like "command-line user: explain…" is left alone
- Values that are unknown to Lab Doctor but look like `password=…` or `token: …` are still hidden as `[removed]`

## 0.7.0 — 2026-12-15
- New Pi-hole check: Pi-hole must resolve real names (security.debian.org, github.com), give the genuine address (compared with Cloudflare plus a certificate check), and block an ad domain (doubleclick.net). Catches a Pi-hole that answers SERVFAIL for everything, as happened on 15 Dec 2026 when Unbound could only forward to Google's encrypted DNS and that was unreachable
- Router DNS warning becomes info ("nothing in the lab uses it") when the node DNS check ran, no node uses the router, and the DHCP DNS servers in config do not include it
- New config keys: `pihole` (ip, block_test) and `dhcp_dns` (the DNS servers the router's DHCP hands out)

## 0.8.0 — 2026-12-16
- Redesigned web page: status pill and "next check in" countdown in the header, overview tiles per area (Cluster & nodes, Storage & backups, Network, Services, Updates), "Needs attention" first, healthy checks folded into collapsible sections
- Tabs: Overview · Updates (installed vs latest table with release-note links, node packages) · History (alerts and problem log with filters) · Tools (Generate prompt, alert tests, setup status)
- Setup status shows which parts are configured (Proxmox token, phone alerts, Telegram, heartbeat with last ping, GitHub, app keys) — names only, never values
- Live refresh without reloading the page; works on phone screens

## 0.9.0 — 2026-12-16
- Lab Next Door branding: logo in the page header and as the browser-tab icon, "by Lab Next Door" under the name, accents in the brand blue (#378ADD) and orange (#F5800A), footer "a Lab Next Door project · Build. Break. Learn."
- README: Lab Next Door logo and branding, updated feature list and roadmap

## 0.9.1 — 2026-12-16
- Node reporters: a small read-only reporter on each Proxmox node sends its share status to Lab Doctor every 2 minutes (push model: Lab Doctor gets no access to the nodes; mount options and credentials are never read or sent)
- New checks from the reports: a stuck or unreadable network share (critical, with the exact 7 Dec 2026 remount steps and the containers that use it), a share in fstab that is not mounted, old SMB versions (1.0/2.0/2.1), containers that can no longer see their shared folder (critical for the download client), recent CIFS/NFS errors in the kernel log, and a reporter that went silent
- One-line installer served by Lab Doctor (`curl -fsS http://<lab-doctor>:8080/reporter/install.sh | sh`), Node reporters panel in Tools, and a setup-status line per node

## 0.9.2 — 2026-12-16
- Fix: container folders whose path contains a space (e.g. Jellyfin's "Shared Movies") are now checked; node reporter version 2
- SMB 1.0 is now a note with safer advice (very old NAS devices may only speak SMB 1.0); SMB 2.0/2.1 stays a warning
- Lab Doctor tells you when a node runs an older reporter and shows the line to update it

## 0.9.3 — 2026-12-16
- **Settings tab**, locked by an admin password set on the Lab Doctor machine (`./set-secret.sh admin`; only a scrambled PBKDF2 hash is stored). Login lasts 8 hours; 5 wrong passwords block that device for 10 minutes; requests from other websites are refused
- **Integrations** can be connected, changed, tested or disconnected at any time after install, each with its own step-by-step guide: Proxmox token, phone alerts (Home Assistant), Telegram, Healthchecks.io heartbeat, GitHub, Sonarr, Radarr, Prowlarr, qBittorrent. Keys are write-only: stored in `secrets.env` (owner-only), never shown again, never logged. A key pasted twice is caught
- **Checks** can be switched on or off by group (Proxmox, internet, router DNS, Pi-hole, NAS, services, arr health pages, version watch, node reporters), with the check interval and the disk and backup thresholds
- **Alerts**: on/off, how many checks in a row before alerting, cooldown and critical reminder interval
- **Services** and **lab addresses** (Proxmox nodes, router, Pi-hole, NAS, page address) are edited on the page instead of in `config.json`; every value is checked before saving
- **History**: choose how long event history and audit months are kept (default: forever)
- **Audit log** (always on): a tamper-evident, hash-chained record, one file per month in `audit/`, of every alert sent or failed, every prompt generated for an outside AI, every settings change (what changed, from which device), every key saved or removed (names only), every integration test and every Settings login or wrong password. New Audit tab shows the records and whether the chain is intact
- Setup status and fix hints now point to Settings instead of `set-secret.sh`
- Note: the page is plain HTTP, so the Settings password and keys travel unencrypted inside the home network. HTTPS comes with the 1.0.0 wizard

## 0.9.4 — 2026-12-17
- **Update Lab Doctor from the page:** Settings → Lab Doctor version → **Check now** / **Update now**. Needs the Settings password; Lab Doctor never updates by itself and only installs releases from its own GitHub repo
- Before installing, the new release is downloaded with the read-only GitHub token, unpacked safely (no links or paths outside the folder), its version number confirmed, and started in a test mode; if any step fails, nothing is changed
- The current version is saved in `backups/` first (last 3 kept). Only program files are replaced: `config.json`, `secrets.env`, history, audit log, node reports and AI files are never touched
- **Roll back** to any saved version with one click. If a new version fails to start 3 times in a row, Lab Doctor puts the previous version back by itself
- Every update, failure and roll back is recorded in the audit log (who, from which device, which versions)
- **Built-in AI is now part of releases, marked experimental and switched off by default.** Turn it on in Settings → Built-in AI once the model is installed; switching it on or off and changing the idle time apply without a restart
- No git needed on the Lab Doctor machine

## 0.9.5 — 2026-12-17
- **One-click fixes, each approved by you.** First recipe: **start a container or VM that is set to start on boot but is stopped.** The problem card gets a 🔧 button; it first shows exactly what will run, where, and what it can affect, and runs only after **Approve and run** (Settings password needed)
- **Approve from the phone:** when an alert includes a problem with a fix, the Home Assistant notification gets a **Review & approve fix** button (Telegram gets the link). It opens a confirmation page on the home network; nothing runs until you press Approve there. Each link works once and expires after 15 minutes. Can be switched off in Settings → Alerts
- New integration **Proxmox power token**: a second token with a custom role holding only `VM.PowerMgmt` on `/vms`. Its Test shows an error if the token has more rights than that. The read-only token is still used for everything else
- Safety: what to act on comes from Lab Doctor's own latest check, never from the request; the guest is checked again just before acting; one fix at a time; the same fix at most once every 10 minutes; all checks run again afterwards
- Audit log: fix offered (phone link sent), fix approved (who, from where, page or phone, the plan), fix result (each step and the outcome)

## 0.9.6 — 2026-12-17
- Fix: **node package updates are now checked on every run** (a quick local read from Proxmox) instead of every 6 hours with the app version watch, so a node you just upgraded clears at the next check
- **Run checks now** also refreshes the app version watch
- Fix: one Proxmox check failing no longer stops the services, arr health and update checks for that run; Lab Doctor re-tests the Proxmox connection and carries on if it works

## 0.9.7 — 2026-12-17
- **Dismiss** button on problems and updates (needs the Settings password). A dismissed problem leaves *Needs attention*, sends no alerts, and is listed under a folded **🙈 Dismissed** section with a **Restore** button
- It comes back by itself when it clears (absent for 2 checks in a row) and later appears again, or straight away if it becomes critical while dismissed. A one-check blip does not bring it back
- Dismissing does not send a "Cleared" message. Dismissals survive restarts and updates (`dismissed.json`)
- Audit log: every dismiss, restore and automatic return, with the reason

## 0.9.8 — 2026-12-18
- **Maintenance mode** (Settings → Maintenance, needs the Settings password): silence a node, a check group or the whole lab for 30 minutes to 24 hours, with an optional note. Covered problems send no alerts and wait in a folded **🛠 Silenced by maintenance** list; a banner on the Overview shows what is in maintenance and until when, with **End now**. Monitoring resumes by itself; a problem that cleared during maintenance gets its "Cleared" message only afterwards. Node maintenance also covers cluster quorum messages. Start and end (by hand or time up) are recorded in the audit log
- **Resource pressure** (new check group "Resources", on by default): node memory (warning at 90 %, adjustable; critical at 97 %), swap in use, 15-minute CPU load per CPU, disk wait, and how full each Proxmox storage is (shared storages counted once; warning at 85 %, adjustable; critical at 95 %). Replaces the older storage-fullness warning
- **Test download** (a small file, about 140 KB, not a bandwidth test) now runs hourly by default instead of every check; adjustable from 15 minutes to a day, and **Run checks now** still runs it
- **Phone approval links** are listed in Settings → Alerts and can be closed with **Revoke all**; starting a fix closes that problem's other open links. Each revocation is audited

## 0.9.9 — 2026-12-18
- **Updates take their file list from the new release** (an `UPDATE_FILES` list), so the coming modular version, which adds new program folders, installs correctly with the Update button. Your config, keys, history, audit log, backups and AI files are never replaced, whatever a release lists; names with paths outside the folder are ignored
- Roll back restores everything the saved version holds
- Dismissing a problem also closes its open phone approval links
- **Proxmox certificates are now checked** before any key is sent. By default each node's certificate is remembered on first contact and must match every time after; if it changes, Lab Doctor stops sending keys to that node, raises a critical problem and waits for you to press **Trust new certificate** (Settings → Integrations → Proxmox). Optional stronger mode: place the cluster's `pve-root-ca.pem` next to `labdoctor.py` and certificates are checked against it instead
- **The page asks for the password to view it** (default on; can be switched off in Settings → Access). The audit log, the outside-AI prompt and the node installer always need it. **Run checks now** and the alert tests now need a login too. Phone approval links still work on their own (each is its own one-time key)
- **Settings → Access:** how long a login lasts (1 hour to 7 days, default 8 hours) and which network address the page listens on (default all; if the address can't be used, Lab Doctor falls back to all and shows a warning, so you can't lock yourself out)
- **Updates undo themselves if copying fails part-way:** the version saved moments earlier is put back, so you never end up with a mix of two versions
- README: "read-only" replaced by an exact list of what Lab Doctor can change and how each is approved

## 0.9.10 — 2026-12-19
- **The code is split into modules** (`lab_doctor/`: core, security, collectors, diagnostics, intelligence, remediation, incidents, integrations, updater, settings, runner, web). Still one install, one service, standard library only; `labdoctor.py` now only starts the program and holds the version. Each module only uses the ones before it in that list (one deliberate exception: a finished fix asks for a new check run)
- **Nothing a user can see changed:** a recording of 39 behaviours taken before the split (findings, alerts, prompt, fixes, logins, refusals, settings, audit) is identical after it
- **Automated tests** (48, about a minute, standard library only) against a fake lab started on the test machine (fake Proxmox over HTTPS with its own test certificate authority, a fake app, a fake Home Assistant). They cover: normal checks, a node down, the Proxmox API down or answering garbage, quorum loss, memory/swap/load/disk wait, storage fullness, backups, check groups switched off; alert debounce, all-clear, dismiss and maintenance silence; scrubbing, certificate checks (CA and remembered fingerprint, impostor refused before any key is sent), power-token rights, unknown or repeated fixes, approval links (single use, expiry, revoke, closed on dismiss), no key written anywhere; updates (keeps config and keys, ignores unsafe file lists, refuses a wrong version or a release that fails its start test, undoes a half-finished copy, roll back, start-up guard); the web page (nothing readable without login, other websites refused, bad settings refused, lock after 5 wrong passwords); and that **the 0.9.9 updater can install this version**
- Tests run on GitHub after every push (Python 3.12 and 3.13), with a lint check for undefined names

## 0.9.11 — 2026-12-19
- **HTTPS for the page.** Lab Doctor makes its own certificate with OpenSSL (valid 2 years, covering this machine's address and name, renewed by itself 30 days before it ends or when the machine's address changes). The page is served at **https://<address>:8443**; the private key stays on the machine (owner-only, never in the repo or an update)
- **The old address (http://<address>:8080) only forwards** to the HTTPS page, including bookmarks and phone approval links. It never serves data and refuses every login or action, so no password or cookie travels unencrypted
- The login cookie is marked **Secure** (the browser only sends it over HTTPS)
- Alerts and phone links point at the HTTPS page by themselves (the page address in Settings changes once, recorded in the audit log)
- **Settings → Access:** HTTPS on or off, its port, and the certificate's **fingerprint**, validity and addresses, so you can check that a browser warning shows Lab Doctor's own certificate; **Make a new certificate** on request
- If HTTPS can't start (no OpenSSL, port in use), the page stays reachable over plain HTTP and Lab Doctor shows a warning
- Tests: 6 new (valid certificate for the address, owner-only key, the old address only forwards and refuses data, Secure cookie, alerts point at HTTPS, new certificate on request); 54 in all

## 0.9.12 — 2026-12-19
- **Lab Doctor CA.** Lab Doctor now has its own small certificate authority and signs the page certificate with it. Install the CA **once per device** (Settings → Access → **Download Lab Doctor CA**, with steps for Windows, Android and Firefox) and the browser warning is gone for good, also after the page certificate renews. The CA is **limited by name constraints** to private addresses (10/8, 172.16/12, 192.168/16, 127/8) and local names, so even a stolen CA key can't fake real websites. Its key stays on the machine (owner-only). Settings shows the CA's SHA-256 fingerprint and the SHA-1 thumbprint Windows shows while installing
- The 0.9.11 self-signed page certificate is replaced by a CA-signed one on the first start (browsers warn once more until the CA is installed)
- **🛠 Maintenance button in the header** on every tab: opens maintenance mode in a pop-up, shows how many windows are on, and lists active ones with **End now**
- **⏱ Automatic checks** panel at the top of Settings → Checks: run checks every …, **look for new app versions every …** (new; hour to week, default 6 hours), test download every …. Clicking the "next in …" timer in the header opens it. **A new check time now applies right away** instead of after the current wait
- **Update notes per app** (Updates tab): for apps like Immich that need their own steps, write the steps and the commands once; each command gets a **Copy** button, plus **Copy all commands**. Lab Doctor only shows them and **never runs them**. Saved in config.json, changes in the audit log
- Tests: 7 new (CA download without login, CA can't vouch for google.com, CA kept on renew, old self-signed certificate replaced, new check time applies at once, update notes cleaned and limited, update-check interval limits); 61 in all

## 0.9.13 — 2026-12-19
- **Fix: stuck tab after an update or a new certificate.** A browser that accepted Lab Doctor's certificate by "Proceed" (CA not installed) silently refuses the new certificate for the page's background requests, so an open tab kept showing "not reachable — retrying" or "Restarting…" forever with no hint. Now:
  - after a few seconds the tab shows **"This tab can't reach Lab Doctor"** with what to do and a **Reload page** button (reloading lets the browser show its warning with Proceed); if reloading says "can't be reached", Lab Doctor itself is down
  - while unreachable it retries every 3 seconds and the message goes away by itself when Lab Doctor answers again
  - after **Update now**, if the new version can't be reached for about 20 seconds, the page reloads by itself (at most once every 2 minutes)
- Checked in Chrome: accepted-by-Proceed → new certificate → message after ~6 s → Reload → warning with Proceed → page back. Also checked that Chrome trusts the page with no warning once the Lab Doctor CA is installed (its address limits are accepted)

## 0.9.14 — 2026-12-19
- **Dependency map (new Map tab).** Built on every check from Proxmox (read only): guest → node, guest → the storages its disks sit on, bind-mounted folders → the storage that holds them, guest → network bridge, local storage → its node, shared storage → the NAS that serves it (by server address), service → the guest it runs in (by address or name)
- **Every link says where it comes from:** *Proxmox* (read directly), *matched* (found by Lab Doctor) or *yours* (set by you)
- **Editable on the page** (Settings password; saved in config.json; every change in the audit log): choose the guest a service runs in, hide a wrong link (and restore it), add a missing link (for example a service that needs another container, or a container that needs the NAS). Links you set that point at something Proxmox no longer shows are flagged
- **What depends on it?** on any node, storage or NAS: everything affected, directly or through something else
- **Maintenance on a node covers what depends on it:** its guests, the services inside them and its local storage, besides the node itself. A shared storage or the NAS is not covered by a node window
- Tests: 6 new (links and where they come from, dependents of a node and of the NAS, owner changes kept across checks and audited, bad changes refused, maintenance coverage, page needs login); 67 in all. Golden master: a node window now also silences a service whose address belongs to a container on that node (intended)

## 0.9.15 — 2026-12-20
- **Map: folders mounted on the nodes.** Folders a node mounts itself (fstab, systemd, not a Proxmox storage) and passes into containers now appear on the Map as their own items, one per mount (`/mnt/X/...` and `/mnt/pve/X/...` count as one), linked to the containers that use them and to their node. Lab Doctor can't see where such a mount comes from, so **Folders mounted on the nodes → comes from** lets you choose its NAS or shared storage once; "What depends on it?" on that NAS then includes those containers and their services (for example the whole download chain)
- A folder inside a ZFS pool storage is now linked to that storage
- A container that mounts several subfolders of one mount is listed once
- **Support the project:** a "Support via PayPal" button in the page footer (opens paypal.me in a new tab; nothing is sent from Lab Doctor). On GitHub, a Sponsor button (.github/FUNDING.yml) and a "Support the project" section in the README
- Tests: 3 new (one item per mount linked to guest and node, the owner's choice kept across checks and reaching the NAS, mount grouping); 70 in all

## 0.9.16 — 2026-12-20
- **Root-cause correlation.** Using the dependency map, a problem caused by another one is tied to it: when a node is offline, a NAS or a storage is unreachable, a node's mount is stuck or a container is stopped, the services and storages that depend on it no longer get their own card and alert. The cause shows **"⤷ Affects N: …"** (click to see them) and each affected problem says **"Caused by: …"** in All checks
- **One alert instead of many:** "MyNAS (10.9.9.9) not reachable (5 affected)" with the affected list. Affected problems send no alert and no "cleared" message of their own while their cause is active; if one remains after the cause clears, it alerts on its own as before
- A stopped container is only ever explained by its node going offline, never by a NAS or storage it uses
- **Incidents (History tab):** every top-level problem is tracked from detected to resolved, with a timeline: detected (and what it affects), became critical, now also affects, fix approved, Proxmox result, fix verified or not, resolved after N min. Resolved only after it stays away for the same number of runs that alerts use; maintenance and dismissal pause it. Kept in incidents.json (latest 200; never replaced by an update)
- **A fix counts as done only when the service answers again.** After a one-click start, Lab Doctor checks again (after about 3 s, 20 s, 45 s, 1.5 and 3 min) until the problem is gone and every service in that container answers. The result says **"Verified: answering again: Immich"** or **"not confirmed yet: …"**; both are in the audit log (fix.verified / fix.unverified) and the incident timeline
- The outside-AI prompt says which problems probably cause which
- Map: an address shared by several guests no longer decides which guest a service runs in
- Tests: 9 new (NAS takes its storage and services with it, unrelated service stays apart, stopped container explained by its node only, a hidden cause hides nothing, one alert names what is affected, incident open/grow/resolve with debounce, maintenance doesn't resolve, verification rules, a real fix verified and recorded); 79 in all

## 0.9.17 — 2026-12-20
- **Deeper backup checks** (read-only, with the existing Proxmox token; a part that can't be read becomes a note and never marks Proxmox as down):
  - **Each guest's newest backup:** one warning listing guests with no backup in the last N days (Settings → backup age), instead of only the newest backup of all
  - **Guests in no backup job**, from Proxmox's own "not backed up" list
  - **Size anomalies:** the newest backup against that guest's usual size (median of the previous five): under 50% warns (data missing, a mount absent during the backup), over 2.5× is a note (cache or logs included)
  - **Duration anomalies:** a backup run that took over 3× its usual time (and at least 10 minutes longer) is a note
  - **Backup storage readable:** each storage that holds backups is listed; one that can't be read warns (or is a note when the token lacks permission); a backup job that writes to a storage that no longer exists warns
  - **Proxmox Backup Server verification:** backups that failed verification warn
  - **Honest when it can't see:** if backup jobs write to a storage and backups ran recently but Proxmox lists no backup files to the read-only token, Lab Doctor says so once ("can't see the backup files on …") and keeps the per-guest checks off for that storage, instead of calling every guest "never backed up"
- A backup listing that fails because its storage is down is grouped under that storage (root-cause correlation)
- Tests: 8 new (all good, stale and not-covered guests, size anomalies both ways, failed verification, slow run, job to a missing storage, can't-see note, refused listing as a note while the other Proxmox checks still run); 87 in all

## 0.9.18 — 2026-12-20
- **Backup checks from the backup task logs.** In Proxmox, listing backup files needs rights that also allow restoring a backup over a guest, so Lab Doctor doesn't ask for them. Instead it reads the log of each backup run (allowed with the read-only token), which says per guest whether the backup worked, Proxmox's error if not, the archive size and how long it took. Each finished log is read once (at most 25 new ones per check) and kept as a short summary in backup_logs.json (no file names or paths; never replaced by an update; 120 days)
- **"The last backup of N guests failed"**, with Proxmox's message for each guest (for example a failed compression or tar error)
- **Overdue follows each guest's rhythm:** taken from the schedules of the enabled jobs that include it (a job limited to one node counts only for that node's guests), or else from its own history. A guest backed up only by a monthly job isn't late after a week; old, disabled jobs no longer set the rhythm
- **Size anomalies** now use the archive sizes from the logs
- The "can't see the backup files" note is gone; if neither logs nor files are readable, one note says so and why Lab Doctor doesn't ask for more rights
- Tests: 8 new (a real log parsed, including a freeze warning that isn't a failure and an interrupted run; last backup failed; rhythm from history; rhythm from the job schedule; current job beats old history; node-limited jobs; sizes from logs; each log read once and no file names kept); 95 in all


## 0.9.19 — 2026-12-21
- **Rollback copies kept correctly.** The saved copies were sorted by name as text, so 0.9.9 counted as newer than 0.9.10 and later; every copy made since 0.9.10 was pruned right after it was made, and a rollback would have gone back to 0.9.9. They are now sorted by when they were made, so the last 3 versions are kept
- **Heartbeat on its own timer.** The Healthchecks.io ping used to go out only at the end of a check run, so with a long check interval (up to 1 hour) Healthchecks.io reported Lab Doctor as down between runs. It now pings every 5 minutes, matching the setup steps (period 5 minutes, grace 10). It still proves the checks are running: if no check run has finished within two check intervals (at least 15 minutes), the ping is held back and Healthchecks.io raises the alarm
- Tests: 6 new (copies kept by date with the real version names, a check run doesn't ping, the timer pings while hourly checks keep their rhythm, holds back when they stall, at least 15 minutes for short intervals, first run still due after start); 101 in all

## 0.9.20 — 2026-12-21
- **Audit checkpoints.** The audit log's hash chain shows a changed or inserted record, but not records cut from the end or a whole file rewritten with fresh hashes. Lab Doctor now sends a short checkpoint (month, number of records, latest hash; no lab details) **silently to Telegram**, once a day by default and about 10 minutes after a fix, a settings or key change, an update or a roll back. The owner keeps a copy outside the Lab Doctor machine. Lab Doctor never edits or deletes these messages; someone holding the bot token could (Telegram marks an edited message "edited", and deleting works only for about 48 hours), so the message and the Audit tab suggest forwarding one now and then to Saved Messages, out of the bot's reach. Each checkpoint is recorded in the audit log; a failed send is tried again after an hour
- **Audit → Compare:** paste the line from any checkpoint message and Lab Doctor says whether the log still holds those records unchanged, or how it differs (records removed from the end, log rewritten, month file gone)
- **Months linked into one chain:** a new month's first record carries the last hash of the month before, so a deleted or shortened month shows on the Audit tab. Months removed by **Keep audit log** are recorded and don't count. Months written before 0.9.20 are not linked
- **Settings → History and audit log:** switch checkpoints on or off, and send one every 6 hours, 12 hours, day or week. Needs Telegram (Settings → Integrations)
- Tests: 11 new (months linked; a shortened or deleted month noticed; a month removed by the keep setting accepted; sent silently and recorded without the bot token; schedule and soon after a change, at most every 10 minutes; a failed send retried after an hour; off or no Telegram sends nothing; compare matches with newer records, notices a shortened log and a log rewritten with fresh hashes that the chain alone can't see, refuses text that isn't a checkpoint); 112 in all

## 0.9.21 — 2026-12-21
First step towards the public 1.0.0: **no details of the author's own lab remain in the program or its documents.** Nothing changes on a machine that already runs Lab Doctor: its own addresses and names live in its local `config.json`, which updates never replace.
- **Settings → Addresses → About my lab:** a short description of your lab for the outside-AI prompt (up to 800 characters). Empty: the prompt says how many nodes, guests and NAS the Map knows. The description used to be fixed in the code
- **This page's address** may be left empty: alert links then use this machine's own address (HTTPS port 8443)
- **Router address not set:** the router DNS check is skipped with a note, instead of checking a built-in example address
- Updates come from the project's repository unless Settings names another
- `config.json` is no longer part of the repository; `config.example.json` shows the format with example addresses (192.0.2.x, reserved for documentation)
- Generic examples and fix texts throughout (router, NAS, backup storage); INSTALL.md rewritten with example values and without steps that only applied to the author's setup
- Page footer and README link to the Lab Next Door website
- Tests: 2 new (a privacy check of every published file: no home-network addresses, no email addresses and none of the author's lab names, which are stored only as fingerprints; the check itself catches what it should); 114 in all. Golden master: the outside-AI prompt's setup line is now the generic summary (intended)

## 0.9.22 — 2026-12-21
Second step towards 1.0.0: **a setup wizard on the page**, so a new install is set up in the browser instead of by editing files.
- **Opens by itself on a new install** (Proxmox not connected yet), after the admin password is set. Six steps: Welcome · Proxmox · What we found · Network · Alerts · Done. Every step can be skipped, the wizard can be closed at any time, and **⚙️ Settings → 🧭 Setup wizard** opens it again. A machine that is already set up never sees it
- **Proxmox, safely:** before any token is sent, the wizard shows the node's certificate fingerprint, written the way the Proxmox web UI shows it, and asks you to compare it. If the certificate changes between that look and Connect, nothing is sent. The other nodes are then found from the cluster and their certificates read from Proxmox over that trusted connection, instead of being trusted blindly on first contact. With the cluster CA file in place, no comparison is needed
- **Only read-only tokens are accepted:** a token with any right beyond reading (anything but `.Audit`) is refused and nothing is saved
- **What we found:** nodes, guests (with container addresses) and storages, and the apps it recognises by guest name (Sonarr, Radarr, Jellyfin, Plex, Immich, Home Assistant and about 20 more) with their usual port. Tick the ones to check; containers are found by name, so they follow address changes; a VM's address is typed. Services already set are never removed
- **Network:** the router is guessed from this machine's own gateway, a Pi-hole container is spotted by name, and NAS boxes are suggested from the Proxmox storages (SMB, NFS, backup server). Checks for parts you leave empty are switched off
- **Alerts:** the Home Assistant, Telegram and Heartbeat cards from Settings, each with its Test button
- **Done** runs the first check. The wizard only reads Proxmox; it writes only Lab Doctor's own settings and keys, through the same checks as Settings, and every step is in the Audit tab (never the keys)
- **New install, no password yet:** the page now says how to set it (`./set-secret.sh admin`) instead of showing a login box that can't work
- Tests: 13 new (the shown fingerprint is the node's, and looking sends nothing; connect pins every node and saves the token, with no secret in any file; a wrong fingerprint sends no token; a token that can change things is refused; a secret pasted twice still works; a wrong secret explained; bad input refused before connecting; cluster CA needs no fingerprint; suggestions from Proxmox with only reads; services added, never removed; network switches off checks for missing parts; finish or skip recorded; gateway read); the wizard's addresses added to the no-login test; 127 in all. Golden master: the page data has a new `wizard` flag (intended)

## 0.9.23 — 2026-12-21
Third step towards 1.0.0: **install with one command**, and the documents a public project needs.
- **`install.sh`, the one-line installer:** `curl -fsSL https://github.com/kamer79/lab-doctor/releases/latest/download/install.sh | sh` (from 1.0.0; the link always gives the newest release). It installs the one release it was published with, checks that it really is that version, keeps only the program files, tests it before starting it, and asks for the admin password. As a normal user it installs into `~/labdoctor` as that user's service; as root (for example in a fresh container) it creates a `labdoctor` user with no password and no login and runs a system service under it. It never touches Proxmox and stops if Lab Doctor is already installed. If anything fails, nothing is left behind
- **Updates without a GitHub token:** a public repository needs none, so the own update check and the Update button work out of the box; the GitHub integration is now only for a private copy
- **Fix:** an install with no repository setting (every new install since 0.9.21) would have downloaded updates from a wrong address. It now uses the project's repository, like the update check already did
- **Fix:** a few web requests and files were left for Python to close later (the heartbeat every 5 minutes among them); they are now closed right away
- **README:** a Quick start at the top; **INSTALL.md** section 7 rewritten around the installer, with the manual way kept; **CONTRIBUTING.md** (the rules every change keeps, running the tests), **SECURITY.md** (private reporting, what Lab Doctor protects and what it can't), and issue templates (bug, known failure, idea)
- Tests: 6 new (the installer's version matches the program; it installs only the program files into a private folder and refuses a second install; refuses a release that isn't the version it says, and a missing one, leaving nothing behind; refuses odd input; a new install updates from the project's repository); 133 in all

## 0.9.24 — 2026-12-21
Test version for the first install on a fresh container.
- **Setup wizard:** the Welcome step asks you to give the Lab Doctor machine a fixed address and shows the one it has now; Done repeats it. A DHCP address that changes breaks bookmarks, the links in phone alerts and the page certificate. README and INSTALL.md say the same

## 0.9.25 — 2026-12-22
Fixes from the first install on a fresh container (Debian 13, unprivileged, on the author's cluster): the installer and the setup wizard worked first time; these are the two things that came out wrong.
- **Fix: "Internet unreachable" when ping isn't allowed.** In an unprivileged container, Lab Doctor's user may not ping ("Operation not permitted"), and that was read as "no answer", a false critical alert. Lab Doctor now notices it, times TCP connections to the same addresses instead (a connection made or refused both prove the host answered), and says so in the check's details. A dead line is still reported
- **NAS check:** a NAS counts as up when it answers SMB, NFS or Proxmox Backup Server, not only SMB
- **Setup wizard, Network:** a storage whose server doesn't answer now (for example one left over from a retired backup server) is shown but no longer pre-filled as a NAS to watch
- **README → What you need** and **INSTALL.md section 1:** the prerequisites in one place (Debian 13 or Ubuntu 24.04, 1 core / 1 GB / 8 GB, a fixed address, port 8006 to the nodes and github.com, Proxmox VE 9, a browser, optional alert services), and a quick test in a container
- **INSTALL.md:** a quick test in a container, field by field for every tab of Proxmox's Create CT, including the IPv4 setting (DHCP, not the default Static) that leaves a new container without an address
- Tests: 5 new (not allowed is not "no answer" and is remembered; the internet check says how it measured; a dead host still reported; normal ping output still read; NFS counts as file sharing); a wizard test checks the unanswered NAS isn't pre-filled; 138 in all

## 1.0.0 — 2026-12-22
**First public release**, under the MIT license.

Lab Doctor watches a Proxmox homelab from a small separate machine: cluster and nodes, guests, storage and backups, the network, the apps, and their updates. It explains each problem in plain words with the known fix, groups the problems that share one cause, alerts your phone, and fixes some problems in one click, only after you approve. Python 3 standard library only.

- **Install with one command**, `curl -fsSL https://github.com/kamer79/lab-doctor/releases/latest/download/install.sh | sh`, then the **setup wizard** in the browser connects Proxmox with a read-only token (after you compare its certificate) and suggests the nodes, NAS and apps to watch
- **What it does** is in the README; how each part came to be, with the real problems behind it, is in the 0.x notes above and in LESSONS-LEARNED.md
- Since 0.9.25: the privacy test reads your own lab's names from `tests/private_words.txt`, a local file that is never published (in `.gitignore`), instead of keeping fingerprints of them in the repository; INSTALL.md's QDevice section is written for any cluster with an even number of nodes
- Updates from the page work without any GitHub token. The development history before 1.0.0 stays private; this repository starts here

## 1.1.0 — 2026-12-27
- **"This machine" check:** Lab Doctor now also watches the Debian system it runs on: updates waiting (security fixes first), when it last looked for updates, a restart still needed after a new system core (kernel), and whether automatic security updates are on. Read only and without root: it never installs anything, and each finding says how to do it. Shown on the Updates tab, checked with the version watch.
- **Proofs instead of "checkpoints":** the Telegram message is now written in plain words ("Lab Doctor proof: nothing to do"), with a **Check now** link that opens the Audit tab and checks it by itself. The Audit tab and Settings use the same words.
- **Fewer proof messages:** one a week by default (was a day); after a fix, setting change or update, at most one a day; none when nothing new was written in the log. Installs that already chose an interval keep it (Settings → History and audit log).
- **Apps found by name are grouped under a node that goes down.** An app with no fixed address used to show only "address not found" when its node went offline; it now shows "not answering (its node is offline)" under that node's problem, like the others.
- **Install on your phone:** the page can now be added as an app (Chrome → Install), with its own icon and no browser bar. The phone must trust Lab Doctor's certificate first (Settings → HTTPS → Download Lab Doctor CA).
- **Roadmap:** update guides for each app, assisted updates (snapshot first, one-click rollback), and why automatic updates are on hold.
- Tests: 14 new (the "This machine" check, proofs: weekly, at most daily after a change, none when nothing changed, plain message with a working link; a node going down takes an app found by name with it; the phone app description and icons)

## 1.2.0 — 2026-12-28
- **New "Day to day" tab:** charts of your lab for a quick daily look. Four boxes (how long Lab Doctor was running, internet speed, newest backup, new problems this week) and five charts: Lab Doctor itself (each day of the last 30), internet speed (7 days, with the "slow" line), new problems per day (14 days), the newest backup of each guest (failed ones first), and each node's CPU and memory (24 hours). Point at or tap a chart for the exact value; **Show the numbers** gives a plain table.
- **Where the numbers come from:** Lab Doctor keeps one small sample every 10 minutes for 90 days (`metrics.jsonl`, about 2 MB). Nothing new is asked from Proxmox. Backups and problems come from history Lab Doctor already kept, so those charts are filled from day one; the others fill in as it runs.
- **Ticker on the Overview:** a moving strip of lab facts (uptime, speed, newest backup, busiest node, updates waiting) and tips. Problems never go there; they stay in "Needs attention". Tap a fact to open its chart. It has a pause button, stops when pointed at, stays still for phones set to reduce motion, and can be switched off (Settings → Overview page).
- **Side menu on a computer:** the tabs are cards on the left, each with an icon, a short line of what is in it and its badge. Every tab now uses the screen up to 1600 px; on a wide screen the Overview shows "Needs attention" next to "All checks". Phones keep the tabs on top.
- **📈 See the chart** on internet, node and backup problems opens the matching chart.
- **Android certificate steps:** don't open the downloaded file directly (some phones then install it as "VPN and apps", which Chrome ignores); use Install from storage → CA certificate, and how to spot a wrong install.
- Fixed: the Audit tab was blank when not logged in; it now asks for the Settings password.
- Tests: 11 new (samples count problems like the page, at most every 10 minutes, test downloads kept once, nothing kept by one-time runs, 90-day cleanup and a broken line, uptime with days off and with late samples, problems per day, failed backups never cut off, the dashboard answer, the page parts and the switch)

## 1.3.0 — 2026-12-29
- **New "Apps" tab:** each app as a card sized to what it shows. Every card has UP or DOWN, how fast it answered, its version and an update mark when a newer one is out; the name opens the app. Apps with live numbers get a bigger card: **Sonarr and Radarr** (queue, missing episodes or films), **Prowlarr** (indexers failing), **qBittorrent** (download and upload speed, active torrents), and **Shared storage** (free space and how full each shared storage is). The other apps get a small card. Anything down comes first. A problem on a card also shows under Overview → Needs attention, with its fix.
- **3D printer check (Klipper through Moonraker):** Settings → 3D printer, enter its address. Lab Doctor tells you when Klipper is in error or shut down, when Moonraker reports a warning, when a print failed, when filament is low (Spoolman, default under 100 g) and when a board is too hot (default above 70 °C), and lists updates waiting (Klipper, Moonraker, the web page, system packages). The printer gets its own card on the Apps tab. A printer that is switched off is only noted, never an alarm.
- **Read only:** Moonraker has no read-only key, so Lab Doctor only reads from it and never presses anything on the printer. Most printers answer on the home network without a key; if yours asks for one, save it with `set-secret.sh printer`.
- Tests: 12 new (printer: low filament, hot board, updates waiting, shut down and failed print, switched off, key refused, key never shown, only reads, settings checks; apps: live numbers with only reads, the cards after a check, the Apps tab on the page)

## 1.4.0 — 2026-12-29
- **The Map tab now draws your lab:** nodes with their guests, the shared storages and the NAS they come from, as Lab Doctor knows them from Proxmox. Each block has a live colour **and** a mark (✓ OK, ! needs a look, ✕ problem, ‖ maintenance, – stopped), so it reads without colour too. A guest shows the worst problem of the apps running in it.
- **Point at a block** for its address; **tap or click it** for its details (type, node, address, services, storages, open problems) and to light up what it is tied to, for example every guest that uses a shared storage. **What depends on it?** works from there too. Blocks can be reached with the keyboard (Tab, then Enter).
- **Save as picture (PNG)** or **SVG**, with the date and the legend inside, to keep with your notes or share.
- Colours follow each check without reloading. It fits any screen: columns on a computer, one under the other on a phone. The list with your link changes is one tap away (**📋 List and changes**). Not the real cabling yet: that comes in a later step.
- Tests: 7 new (the worst open problem per map item, dismissed problems left out, maintenance shown as such, the page parts, names written as text only, status never by colour alone, keyboard use)

## 1.5.0 — 2026-12-29
- **🔎 Look closer, on the Day to day tab:** choose a node, a guest or a storage, and a day, week or month. You get its CPU and memory, its network in and out, and for a guest its disk reads and writes; for a storage, how full it was. The numbers come from **Proxmox's own history** (the same as its Summary graphs), read with the read-only token, so they reach back a month from the first day.
- **Problems marked on the chart:** a shaded part shows when a problem on it was open, starting with a dashed line, and the list under the charts says when each started and how long it lasted. A guest also shows its apps' problems, including ones caused by something else (for example the NAS).
- **📈 See the chart** on a problem card now opens the chart of the node, guest or storage it is about. On the Map, a block's details have a **📈 Charts** button.
- Like every chart: point at it or tap it for the exact values, and **Show the numbers** gives a plain table. The choice is remembered.
- Fixed: the Apps tab could show the word "null" when there were only big cards or only small ones. A test now checks the whole page for this mistake.
- Tests: 9 new (guest, node and storage history in the right units, gaps kept, read only with the read-only token, kept for 5 minutes, only items on the map, a refused history says what to do, problems marked, cards point at their chart, the page parts and "null" never shown)

## 1.6.0 — 2026-12-30
- **Disk health, read-only:** every hour Lab Doctor asks Proxmox about each disk on each node, with the same read-only token (PVEAuditor). Nothing runs on the nodes and nothing is changed.
- **What it watches:** a disk that reports a failing health check (SMART), SSDs and NVMe disks with less than 20% of their life left (a problem under 10%), NVMe warnings and data integrity errors, bad sectors on hard disks (a problem when their number grows), new cable errors (old ones never go away, so only new ones count), hot disks, and ZFS pools: not ONLINE, data errors, not checked (scrubbed) for over 40 days, or over 80% full.
- **In plain words:** each card says what it means and what to do, for example "This disk is starting to fail: copy important data off it and plan a replacement." A USB stick whose health can't be read is a note, not a problem.
- **On the Map:** a node's details list its disks and pools (type, size, health, life left, temperature), and a disk problem colours its node.
- **Settings:** switch it off under Checks (**Disk health**), or read the disks every hour, 6 hours or day under Timing. **Run checks now** reads them at once.
- Counters that only matter when they grow are remembered in `disk_state.json` by each disk's serial number, which stays on the Lab Doctor machine and never appears on the page or in alerts.
- **Pi-hole in the version watch:** Pi-hole 6 shows when a newer version is out, read without its password, whether Pi-hole is set up as a service or only under Settings → Pi-hole.
- Tests: 19 new (disk answers shaped like Proxmox 9: healthy lab, every kind of problem, growing counters, serial numbers kept private, ZFS pools, the map, reading once an hour, switching off, a refused token, settings; Pi-hole versions)

## 1.7.0 — 2026-12-31
Tidier inside, nothing changes on the page.
- **The page has its own files:** its layout, look and code moved out of `web.py` into `lab_doctor/static/` (`page.html`, `app.css`, `app.js`). Lab Doctor joins them at start, so the browser gets exactly the same single page as before. `web.py` went from about 1,750 lines to 714, and GitHub now checks `app.js` for mistakes directly.
- **Data in its own folder (optional):** set `LABDOCTOR_DATA_DIR` and your config, secrets, keys, history, audit log and backups live there instead of next to the program. Not set, everything stays where it is today, so nothing moves on an update. `set-secret.sh` uses the same folder. This prepares the other platforms planned for 2.0 (Docker, Home Assistant add-on), where the program and your data must be kept apart.
- Tests: 6 new (the page built from its three files and shipped by updates; data files in the data folder, a new data folder readable by its owner only, no setting means no change, the start-up test writes nothing into the program folder)

## 1.8.0 — 2026-12-31
- **🔗 Links tab:** every page of your lab as tiles in groups, opened with one tap, so a separate start page (like Homepage) isn't needed. Lab Doctor fills it in by itself: your Proxmox nodes, every app under Settings → Services (with its "page to open"), the 3D printer and Home Assistant. A green or red dot shows whether each one answers.
- **Your own links:** add, change or remove them under **Settings → 🔗 Links**: name, address, group and an emoji from a list (nothing is downloaded). Tick **watch** to check one like an app: it then alerts when it stops answering. Unticked, it is only a link. Your own link wins over a found one with the same address. Links sit behind the same login as the rest of the page.
- **Container disk nearly full:** a running container whose own disk is above the warning level (Settings → Checks, 85% by default) is a warning, above 95% a problem, with how much space is left and how to make it bigger in Proxmox. VMs don't report their disk use to Proxmox, so this covers containers only.
- **"I know, it's needed":** a USB stick whose health can't be read (a boot stick, for example) can be kept on purpose with a short reason. Its note goes away, the reason shows on the Map under its node, and Lab Doctor warns if that stick ever goes missing. The stick is recognised by its serial number, which is never saved or shown; only a scrambled form is kept. Forget one under Settings → Checks.
- **Created by:** the bottom of the page now says who made Lab Doctor, with links to the Lab Next Door website, YouTube, GitHub and Facebook.
- Tests: 19 new (links saved and checked, bad addresses refused, watched links alert, tiles found without typing, your link wins, two apps on one address; container disks: warning, problem, setting, VMs left out; kept USB sticks: note hidden, reason on the Map, serial never shown, new device name, missing stick warns, forgetting; the page parts and the footer links)

## 1.9.0 — 2026-12-31
- **Map → 🌐 Network, a clear view of your setup, drawn by itself:** a few times a day Lab Doctor sends one ping to each address of its own home network and reads the machine's address list, so it also finds devices that ignore ping. It names what it already knows (Proxmox nodes with their guests and apps, router, NAS, Pi-hole, printer, Home Assistant, your links). Other devices show their maker, read from the first half of their network address with a small built-in list (nothing is downloaded).
- **Grouped by how fast they answer:** devices next to Lab Doctor, devices across a slower link (a Wi-Fi bridge, repeater or mesh, found by a clear jump in answer time) and devices on Wi-Fi themselves. Each device's best time over its last 12 scans decides its place, so a busy moment doesn't move it. The slower link is measured on every check and turns orange or red when it slows down or drops packets.
- **The way out:** router → your internet provider's router → internet, traced with ping.
- Devices that stop answering turn red; one not seen for 7 days leaves the map. **Scan now** on the map, the interval under Settings → Automatic checks (hour, 6 hours or day), and a switch under Checks.
- It only reads. It can't see cables or switch ports: your own layout and cables come next (1.10.0). Today's Drawing and List views stay.
- Tests: 11 new (a fake network: areas, names, makers, silent devices, the way out, a busy moment, a device that left, the live link, never scanning outside a home network)

## 1.10.0 — 2026-12-31
- **Map → 🌐 Network → 🏠 Your layout:** your own picture of the lab next to the one found by itself. Add areas or rooms (Office rack, Living room…), put each device in its place (tap it, then tap the area, or drag it, on a phone too) and draw the cables and Wi-Fi links you know, with an optional note such as "port 3". Devices Lab Doctor can't find (a simple switch, a modem) can be added by hand, and any device can get your own name. The colours stay live: a device that stops answering turns red, and so does every cable to it. Devices are remembered by their network card, so a new IP address doesn't move them. Saved in Lab Doctor's settings at once; every change goes in the audit log.
- **Restart from the page:** when Lab Doctor's own machine needs a restart to finish an update, the notice gets a **Restart this machine** button, approved like the one-click fixes and written in the audit log. Inside a Proxmox container or VM it uses the power-only token to restart that guest. On its own machine it asks the system, which needs a one-time permission: as root, `sh allow-restart.sh` in Lab Doctor's folder (it installs Debian's permission service if missing and allows restarting, nothing else; `--remove` takes it away). If the machine is also the cluster's tie-breaker (QDevice), it refuses while the restart would cost the cluster its votes. After the restart, Lab Doctor confirms it really happened. Setup for each kind of install: INSTALL.md, section 10.4.
- **Updates tab on a phone:** the "notes" and "+ Steps" buttons no longer run off the screen.
- **Privacy check:** the automatic test that keeps people's own lab details out of the published files now also catches network-card addresses (MACs) copied from a real network.
- Tests: 14 new (layouts: tidying, plain-word refusals, saving and audit, device keys, login needed; restart: which way, votes without the tie-breaker, refusal, guest restart, confirmation after the restart). Tests can never restart a machine.

## 1.11.0 — 2027-01-01
- **Choose what Lab Doctor may do, when you install it:** the installer asks once. **Look only** (checks and alerts, the default) or **Look, plus actions you approve** (start a guest that should be running, restart this machine after an update, each only after you press Approve). With the second choice, run as root, it sets up the restart permission at the same moment, so there is no extra step after installing; as a normal user it shows the one command to run as root. There is no full-admin choice: Lab Doctor never runs with full rights. Without a keyboard, or with `LD_ACCESS=look` / `LD_ACCESS=act`, no question is asked.
- **Settings → Access → What Lab Doctor may do:** shows the choice, and for each action whether it is ready or what it still needs (the power token, or the one root command). Changing it needs the Settings password and goes in the audit log.
- **Look only means look only:** no fix or restart buttons on the page, no approve links in phone alerts, and the server refuses a fix even if asked directly.
- Installs from before 1.11.0 keep working as they did (actions you approve stay available).
- Tests: 5 new (look only, only two choices, what each action needs, the installer question and its answer without a keyboard).
