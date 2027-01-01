<p align="center">
  <img src="assets/lnd-logo-512.png" width="120" alt="Lab Next Door logo">
</p>

<h1 align="center">🩺 Lab Doctor</h1>
<p align="center"><b>A <a href="https://kamer79.github.io/labnextdoor/">Lab Next Door</a> project</b> · by Karim Amer<br><i>Build. Break. Learn.</i></p>

A small troubleshooting tool for a Proxmox homelab.
It spots known failures, explains them in plain language with the known fix, alerts your phone,
and builds a password-free report ("Generate prompt") to paste into an outside AI when needed.

<p align="center">
  <img src="docs/screenshots/overview.png" width="800" alt="Lab Doctor overview page: all checks green">
</p>
<p align="center">
  <img src="docs/screenshots/root-cause.png" width="800" alt="Root-cause alert: Node pve1 is offline, affects 9 apps, with likely cause and known fix">
</p>
<p align="center"><sub>Screenshots from a demo lab with made-up nodes and apps. Top: everything healthy. Bottom: one node down, and the 9 apps it took with it shown as one problem with its cause and fix.</sub></p>

**Rule: its checks only look. It changes something only when you click to approve it**, and only these. When you install it you choose **Look only** (none of the fixes below) or **Look, plus actions you approve**; it never gets full admin rights:

| Approved action | What it changes | Needs |
|---|---|---|
| One-click fix: start a stopped guest | Starts that one VM or container | Settings password or a one-time phone link; power-only Proxmox token |
| Restart Lab Doctor's own machine (after an update) | Restarts the machine Lab Doctor runs on | Settings password; power-only Proxmox token (Lab Doctor in a guest) or a one-time `allow-restart.sh` as root (its own machine) |
| Settings | Lab Doctor's own config and keys | Settings password |
| Dismiss, maintenance mode | What Lab Doctor alerts about | Settings password |
| Update, roll back | Lab Doctor's own program files | Settings password |

Every one of these is recorded in the audit log.

## What you need

| | |
|---|---|
| **A machine for Lab Doctor** | Debian 13 or Ubuntu 24.04 (tested), with systemd. A mini PC, a Raspberry Pi, a VM or an LXC container all work. **1 CPU core, 1 GB RAM, 8 GB disk** is plenty |
| **Where** | Best **outside** the cluster it watches, so it can still warn you when the cluster is down. A VM or container on the cluster works, but then it goes down with its node |
| **A fixed address** | A DHCP reservation in your router, or a static IP outside the DHCP range. Bookmarks, phone alert links and the page certificate use it |
| **Network** | It must reach each Proxmox node on port **8006**, and **github.com** to install and update |
| **Proxmox VE** | Tested with Proxmox VE 9. You need to be able to create an API token (Datacenter → Permissions); Lab Doctor itself only gets read-only rights |
| **A browser** | On a PC or phone on the same network |
| **Optional** | Home Assistant with the Companion app (phone alerts), a Telegram bot (fallback alerts), a free Healthchecks.io account (tells you when Lab Doctor itself is down) |

## Quick start

On a small Debian 13 or Ubuntu 24.04 machine or container that is **not** part of the cluster it watches:

```sh
curl -fsSL https://github.com/kamer79/lab-doctor/releases/latest/download/install.sh | sh
```

Prefer to read a script before running it? Download it, look, then run it:

```sh
curl -fsSLO https://github.com/kamer79/lab-doctor/releases/latest/download/install.sh
less install.sh
sh install.sh
```

- Run it **as your normal user** to install into `~/labdoctor` as your own service, or **as root** (for example in a fresh container) to create a `labdoctor` user and a system service.
- It installs one exact release, tests it before starting it, and stops if Lab Doctor is already installed. It asks for the admin password at the end.
- Then open `https://<machine address>:8443`. The browser warns once about the certificate Lab Doctor made itself. The **setup wizard** then connects Proxmox (with a read-only token, after you compare the certificate), finds your nodes, guests, NAS and apps, and sets up alerts.
- Give the machine a **fixed address** (a DHCP reservation in your router is enough): alert links and the page certificate use it.
- No `curl`? Use `wget -qO- <same address> | sh`, or `apt install curl`.

Step by step from a blank mini PC, with troubleshooting: **[INSTALL.md](INSTALL.md)**.

## Where it runs

| Item | Value |
|---|---|
| Host | Any small Debian or Ubuntu machine on your network: a mini PC, a Raspberry Pi or a small VM/container. It should not run on the cluster it watches, so it can still tell you when the cluster is down |
| Web page | `https://<its address>:8443` (plain `http://<its address>:8080` redirects there) |
| Runs as | a normal user, as the systemd user service `labdoctor` (linger enabled) |
| Needs | Python 3 standard library only, nothing to install |

## What it does

**Checks, every 5 minutes**
- **Cluster & nodes:** quorum, nodes online, root disks, guests set to start on boot but stopped, node DNS servers
- **Storage & backups:** Proxmox storages (with partial-mount detection), last backup age and result, NAS shares over SMB
- **Disk health:** SMART status, SSD wear, bad sectors, cable errors and temperature of every disk on every node, and ZFS pool state, scrubs and fullness, read from Proxmox with the read-only token
- **Container disks:** running containers whose own disk is nearly full
- **Links you watch:** your own links with Watch this ticked, checked like an app
- **Network map:** one ping to each address of the home network every few hours (switch it off under Settings → Checks), for Map → Network
- **Network:** packet loss and test download speed (catches a dead WAN line), router DNS and Pi-hole answers checked against Cloudflare plus a certificate check, Pi-hole ad blocking
- **Services:** Sonarr, Radarr, Prowlarr, qBittorrent, Jellyfin, Plex, Seerr, Immich, Open WebUI, Portainer, Pi-hole (addresses found automatically), plus the Sonarr / Radarr / Prowlarr Health pages
- **3D printer (optional):** Klipper and Moonraker state, failed print, low filament (Spoolman), hot boards and updates waiting, read only

**Version watch, every 6 hours:** installed vs latest version of each app, pending package updates on each Proxmox node, and Lab Doctor's own newest release.

**Alerts**

| Situation | You're told by |
|---|---|
| Normal problem | Home Assistant Companion app (critical ones ring on silent) |
| The Home Assistant node or Home Assistant down | Telegram bot, sent directly by Lab Doctor |
| Lab Doctor's host down, power or internet cut | Healthchecks.io heartbeat → Telegram |

Alerts are debounced: a problem must last 2 checks, the all-clear needs 2 clean checks, and the same problem stays silent for 1 hour after clearing.

**Web page:** status and countdown, overview tiles per area, "Needs attention" first, an Apps tab with a card per app (UP or DOWN, speed, version and live numbers), a Links tab with every page of your lab in groups (found by itself, plus your own), a Map tab that draws the lab with live colours, Updates table, History of problems and alerts, Tools (Generate prompt, alert tests, setup status). Works on a phone.

## Files

| File | Purpose |
|---|---|
| `labdoctor.py` | Starts the program; holds the version number |
| `lab_doctor/` | The program, one module per job (see below) |
| `tests/` | Automated tests with a fake lab (run on GitHub after every push) |
| `UPDATE_FILES` | The program files an update installs |
| `install.sh` | The installer (see Quick start) |
| `config.json` | **Not in the repo.** Your addresses, thresholds and services (no secrets), written by the setup wizard and Settings. `config.example.json` shows the format |
| `set-secret.sh` | Stores one secret on the host, typed hidden: `proxmox`, `sonarr`, `radarr`, `prowlarr`, `qbittorrent`, `github`, `telegram`, `heartbeat` |
| `allow-restart.sh` | Optional, run once as root: lets Lab Doctor restart its own machine from the page (nothing else). `--remove` takes it away |
| `labdoctor.service` | systemd user service |
| `assets/` | Lab Next Door logo |
| `INSTALL.md` | Full installation guide and troubleshooting from real cases |
| `CHANGELOG.md` | What changed in each feature release |
| `LESSONS-LEARNED.md` | Real problems we hit, why they happened, and the rules we keep from them |
| `secrets.env` | **Not in the repo.** Lives only on the host, `chmod 600` |

## How the code is organised

Standard library only, one install, one service. Each module only uses the ones above it in this list:

| Module | Job |
|---|---|
| `core` | Config and keys on disk, the scrubber, findings, event log, audit log |
| `security` | Proxmox certificate checks, the password and sessions |
| `collectors` | Talking to the lab: Proxmox API, ping/DNS/TLS/HTTP probes, the apps' APIs |
| `rootcause` | Root-cause correlation (one card and alert per cause), incidents from detected to resolved, fix verification |
| `backuplog` | Per-guest backup results read once from Proxmox's backup task logs |
| `depmap` | The dependency map: service → guest → node → storage / NAS / network, from Proxmox plus your changes |
| `apps` | The Apps tab: a card per app with its live numbers (arr apps, qBittorrent, shared storage) |
| `netmap` | Map → Network: devices found on the home network, grouped by how fast they answer |
| `links` | The Links tab: tiles found by Lab Doctor plus your own, and the check of links you watch |
| `disks` | Disk health from Proxmox, and the disks you keep on purpose |
| `printer` | The 3D printer check, read only through Moonraker |
| `history` | Deeper charts: a node, guest or storage over a day, week or month, from Proxmox's own history |
| `diagnostics` | The checks, version watch, node reports |
| `wizard` | The first-run setup wizard (reads Proxmox only) |
| `intelligence` | Built-in AI (optional) and the outside-AI prompt |
| `remediation` | One-click fixes and phone approval links |
| `restart` | Restarting Lab Doctor's own machine: which way, the cluster-vote check, the check after the restart |
| `incidents` | Dismissed problems and maintenance windows |
| `integrations` | Alerts out: Home Assistant, Telegram, heartbeat |
| `updater` | Download, test, install, roll back |
| `settings` | The Settings page |
| `runner` | One check run, start to finish |
| `web` | The web page, its API and `main` |

**Tests:** `python3 -m unittest discover -s tests` (about a minute). They start a fake Proxmox, fake apps, a fake printer and a fake Home Assistant on the test machine and never touch a real lab. `tests/golden_expected.json` records what a user can see; after an intended change, record it again with `python3 tests/golden.py . tests/golden_expected.json` and review the difference.

## Security rules

1. Read-only access: Proxmox API token with the built-in **PVEAuditor** role; never the root password.
2. No secret files are read on the nodes.
3. Every page, report, prompt, alert and log passes a fixed scrubber; known secrets show only by their alias (e.g. `[!secret qbit_pass]`).
4. Fixes are shown, never run automatically.
5. AI stays local (a small model on the Lab Doctor machine, switched off by default). No cloud AI calls; the outside-AI prompt is only made when you press Generate prompt, and it is scrubbed first.
6. Alerts carry a one-line summary only; the heartbeat carries no lab data.

## Install / update

See **Quick start** above, or **[INSTALL.md](INSTALL.md)** for every step from a blank mini PC, alerts, updating and troubleshooting. Updates are installed from the page (**Settings → Lab Doctor version**), tested first, and can be rolled back.

## Contributing and security

Ideas, bug reports and pull requests are welcome: see **[CONTRIBUTING.md](CONTRIBUTING.md)**. Found a security problem? Please report it privately: **[SECURITY.md](SECURITY.md)**.

## Versions

The running version shows in the page header and in `VERSION` in `labdoctor.py` (the only place it is written).

**Before 1.0.0** Lab Doctor was built and run in a private repository as a series of 0.9.x steps; what each one changed is kept in CHANGELOG.md. **1.0.0** is the first public release.

From 1.0.0 on:

| Change | Version bump | Logged in CHANGELOG.md | GitHub release + tag |
|---|---|---|---|
| Major rebuild | X.0.0 | Yes | Yes |
| New feature | X.Y.0 | Yes (oldest to newest) | Yes |
| Patch / fix | X.Y.Z | No (a one-line note on its GitHub release) | Yes, so the Update button finds it |

Any earlier release can be restored from its tag.

## Roadmap

**Done**
- [x] 0.1–0.2 · Read-only checks, web page, Generate prompt, runs as a service on a small separate machine, version watch, arr Health pages
- [x] 0.3 · Self version check against this repo, INSTALL.md, MIT license
- [x] 0.4 · Phone alerts via Home Assistant, with debounce, cooldown and critical reminders
- [x] 0.5 · Telegram fallback and Healthchecks.io heartbeat
- [x] 0.6 · Secret aliases in every output
- [x] 0.7 · Pi-hole check; router DNS check aware of what the lab actually uses
- [x] 0.8 · Redesigned web page (tiles, tabs, updates table, history, setup status)
- [x] 0.9 · Lab Next Door branding
- [x] 0.9.1–0.9.2 · Node reporters (paused for now)
- [x] 0.9.3 · Settings tab (password-locked): connect, test or disconnect integrations at any time; switch checks on or off; edit services and addresses · tamper-evident audit log
- [x] 0.9.4 · Update and Roll back buttons (tested before install, automatic roll back if the new version won't start) · built-in AI shipped switched off
- [x] 0.9.5 · One-click fixes, each approved on the page or from the phone (first recipe: start a stopped guest that should be running) with a power-only Proxmox token

**Next** (order adopted 17 Dec 2026 after an outside project review: a dependable diagnostic engine first, AI where it genuinely helps)
- [x] 0.9.8 · Maintenance mode (silence a node or check group for a set time, resumes by itself) · resource pressure (node RAM, swap, CPU load, IO wait, storage fullness) · test download hourly instead of every run · phone approval links listed and revocable
- [x] 0.9.9 · Updates take their file list from the release (needed to install the modular version) · Proxmox certificates checked (cluster CA or remembered fingerprint) · login to view · listening address · update copy failures undone · dismissing closes approval links
- [x] 0.9.10 · Code split into modules (core, collectors, diagnostics, remediation, intelligence, integrations, security, web) with a shared entity model, still one service and standard library only · automated regression, failure and security tests (node down, API down or malformed, storage and network faults, interrupted update, link replay and revocation, token rights, secret leakage) · option to listen only on a chosen network address; no other visible change
- [x] 0.9.11 · HTTPS: Lab Doctor makes its own certificate (OpenSSL on the machine), so the password and login cookie are encrypted on the network; the browser warns once and you accept it
- [x] 0.9.12 · Lab Doctor CA (install once per device, limited to home addresses), 🛠 Maintenance button in the header, ⏱ Automatic checks panel (check and update-check timing, applies right away), per-app update notes with copyable commands
- [x] 0.9.13 · Fix: a tab that loses Lab Doctor after an update or new certificate says why and offers Reload (no more endless "retrying")
- [x] 0.9.14 · Dependency map: service → guest → node → storage/network, filled mostly from Proxmox, editable on the page; each link marked discovered, configured or inferred; maintenance on a node then covers its guests and services
- [x] 0.9.15 · Map: folders mounted on the nodes (linked once to their NAS, so the download chain shows under it) · Support via PayPal button
- [x] 0.9.16 · Root-cause correlation: one incident and one alert ("pve1 is down; 9 services affected") instead of many; incidents tracked from detected to resolved; a fix counts as done only when the service answers again
- [x] 0.9.17 · Deeper backup checks: size and duration anomalies, backup storage readable
- [x] 0.9.18 · Backup checks from the backup task logs (no extra rights): per-guest failures with Proxmox's message, overdue by each guest's job schedule
- [x] 0.9.19 · Rollback copies kept by date · heartbeat on its own timer (a long check interval no longer looks like "down")
- [x] 0.9.20 · Audit checkpoints: a silent Telegram copy of the log's latest hash, Audit → Compare, months linked into one chain
- [x] 0.9.21 · No details of the author's lab left in the program or documents (first step to 1.0.0); "About my lab" setting for the outside-AI prompt
- [x] 0.9.22 · Setup wizard on the page: Proxmox connected after you compare its certificate, read-only tokens only, nodes, guests, NAS and known apps found and suggested, alerts set up; reopen any time from Settings
- [x] 0.9.23 · One-line installer (`install.sh`: one exact release, tested before start, user or root mode), updates without a GitHub token, CONTRIBUTING.md, SECURITY.md and issue templates
- [x] 0.9.24 · Wizard asks for a fixed address for the Lab Doctor machine; first install on a fresh test container
- [x] 0.9.25 · Fixes from the first container install: internet check works where ping isn't allowed, NAS check accepts NFS and backup server, wizard skips NAS that don't answer; prerequisites and field-by-field container steps in the docs
- [x] **1.0.0 · First public release (MIT)**: tested end to end on a fresh container (installer, setup wizard, first checks, an update from the page); privacy check of every published file; the repository starts with one clean commit
- [x] 1.1.0 · "This machine" check of Lab Doctor's own Debian; plain-words Telegram "proofs" with a Check now link, one a week; apps found by name grouped under a node that goes down; the page installs as a phone app
- [x] 1.2.0 · "Day to day" tab: Lab Doctor's own uptime, internet speed, problems per day, backups and node CPU and memory; a ticker of lab facts and tips; a side menu on computers
- [x] 1.2.1 · Small fixes: failed backups grouped by their storage, and named as caused by the NAS when it couldn't be reached; "in no backup job" is now one card per guest, so a guest left out on purpose can be dismissed alone; open the page by name (labdoctor.lan) with a matching certificate
- [x] 1.3.0 · Apps tab: each app as a card sized to what it shows, with UP or DOWN, response time, version and live numbers (queue and missing items in the arr apps, indexers failing, download speed, free space on the shared storages) · 3D printer check (Klipper through Moonraker): printer problems, low filament, hot boards and updates waiting. All read-only
- [x] 1.4.0 · Visual map, step 1: a drawing of the lab Lab Doctor already knows (nodes, guests, shared storage, NAS) with live status colours and marks; point at a block for its address, tap it for details and what it is tied to; save it as a picture (PNG or SVG)
- [x] 1.5.0 · Deeper charts: each node, guest and storage over a day, week or month, from Proxmox's own history (CPU, memory, network, disk, space used); problems marked on the chart where they started; "See the chart" on a problem card opens it
- [x] 1.5.1 · Fixes from an outside review: a node using the router for DNS is a problem only when the router gives wrong answers; an app that answers with a server error (HTTP 5xx) is no longer shown as fine; phone approval links work when the page address was left empty; apps on https can be set up; stricter login limit and browser protections; a changed Proxmox certificate is shown even during whole-lab maintenance
- [x] 1.5.2 · Updates remove program files a new release no longer ships (never your own files or data), and so does a roll back; apps on https ports (443, 8443, 9443) are set to https by the wizard and in Settings, and an app that only answers on https says so plainly; the setup wizard asks Proxmox about a few containers at a time; more code checks on every change
- [x] 1.5.3 · Portainer's version is watched like the other apps; Generate prompt asks you to log in instead of showing an error; GitHub checks moved to the current actions
- [ ] Before the next public post: a fresh install by someone new, new screenshots, README check
- [x] 1.6.0 · Disk health, read-only: SMART status, SSD wear, bad sectors, cable errors, temperature and ZFS pools from Proxmox with the read-only token; disks listed on the Map; Pi-hole in the version watch
- [x] 1.6.1 · An app's name on the Apps tab opens the app, not the page Lab Doctor checks (Plex opens /web, Jellyfin its home page); an optional "page to open" per app in Settings
- [x] 1.7.0 · Tidier code: the page moved out of `web.py` into its own files, and your data can live in its own folder with `LABDOCTOR_DATA_DIR` (needed for the platforms below)
- [x] 1.8.0 · 🔗 Links tab (found pages plus your own, with Watch this), container disk nearly full, "I know, it's needed" for USB sticks whose health can't be read, Created by and links on the page
- [x] 1.9.0 · Map → 🌐 Network: your setup found on the network by itself (a ping to each address every few hours), grouped by how fast devices answer (next to Lab Doctor, across a slower link such as Wi-Fi, on Wi-Fi), with the way to the internet and the link measured live
- [x] 1.10.0 · Map → your own layout: name areas (rooms, rack), put devices in them (tap or drag) and draw the cables you know, still coloured live; Restart this machine from the page after an update
- [x] 1.11.0 · Choose at install what Lab Doctor may do: look only, or look plus the actions you approve (never full admin); shown and changed in Settings → Access
- [ ] 2.0 · More platforms. Lab Doctor itself on a Debian machine or Proxmox container (best, as it sits outside what it watches), Docker, a Home Assistant add-on or Windows; Android, iOS and Windows as viewers of the page and its alerts
- [ ] Map: real cable links read from a managed switch or router where it allows it (SNMP / LLDP), next to your own layout
- [ ] `catalog.json` of known apps and `playbooks/` of known failures that the community can extend
- [ ] Built-in AI: keeps rewriting problems in plain words; judged on real incidents before it is called ready. Diagnosis stays rule-based; AI explains, never invents a fix
- [ ] Update guides: the setup wizard asks once how each app was installed (community script, Docker, Home Assistant add-on, other); the Updates tab then shows the matching steps with copy buttons. Guides ship inside each release (checked by the tests), never fetched live; your own notes still come first
- [ ] Assisted updates: before you update an app, Lab Doctor takes a snapshot after your approval (snapshot rights only); you run the update yourself; Lab Doctor checks the app answers again and offers one-click rollback if it doesn't
- [ ] More one-click fixes (restart an app that stopped answering; NAS share remount recipe with a locked node helper)
- [ ] Windows laptop app for when the whole lab is down
- [ ] Add-on · ESP32 sentinel: independent watchdog (keeps working when the Lab Doctor machine, Home Assistant or the network are down), rack status display and local alarm
- [ ] Escalation loop: the built-in AI consults a more advanced AI (local first; a free online AI only for critical issues, with opt-in), runs only read-only checks, and asks for your approval before every next step; every round recorded in the audit log

**On hold**
- [ ] Lighter node reporters (no forced kills, longer interval, tested on one node first). Paused after the 16 Dec 2026 quorum losses
- [ ] Automatic updates done by Lab Doctor itself: not before Lab Doctor has run for a long time and proven stable and secure, because it would need much stronger rights (root access to the nodes). Proxmox node updates will never be automatic

## How it was built (with AI)

Lab Doctor was built with the help of AI, and I'd rather say so plainly.

- **Who did what:** much of the code and the documents were written by Claude (Anthropic's AI assistant, through Claude Code) working with me. I decided what to build and in what order, set the rules it must keep (read-only by default, nothing changed without approval, no secrets in any log, nothing from my own lab in the repository), ran every version on my own Proxmox cluster, and approved every release. The commits say so too.
- **How it is checked:** every change has to pass the automated tests (fake Proxmox, fake apps, fake Home Assistant; no real lab needed), a linter and a start-up test, here and on GitHub. Real problems from my lab became checks, tests and entries in LESSONS-LEARNED.md.
- **AI inside Lab Doctor is a different thing:** the optional built-in AI runs a small model **on the Lab Doctor machine only**, is switched off by default, and only rewrites problems in plain words. Lab Doctor never calls a cloud AI; the outside-AI prompt is made only when you press the button, and it is scrubbed first.

If you find something the AI and I got wrong, please open an issue.

---
## Support the project

Lab Doctor is free and open source, built in the evenings in a home lab. If it helps keep your lab healthy, you can buy me a coffee ☕

<p align="center"><a href="https://paypal.me/KarimAmer914"><img alt="Support via PayPal" src="https://img.shields.io/badge/Support%20via-PayPal-0070E0?style=for-the-badge"></a></p>

Bug reports, ideas and stories of what Lab Doctor caught in your lab are just as welcome.

<p align="center"><sub>Lab Doctor · a <a href="https://kamer79.github.io/labnextdoor/">Lab Next Door</a> project · Build. Break. Learn. · © 2026 Karim Amer · MIT License</sub></p>
