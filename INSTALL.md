# Lab Doctor — Installation Guide

From a blank mini PC to a running Lab Doctor, then updating, then fixes for problems already met.
Written for someone who is **not** a command-line user: every command says where to run it and what it does.

**Where to type each command** (look at the prompt at the start of the line):

| Prompt you see | You are on | How you got there |
|---|---|---|
| `PS C:\…>` | your Windows PC (PowerShell) | Start → type PowerShell |
| `root@labdoctor:~#` | the Lab Doctor machine, as root | Lab Doctor machine keyboard and screen, logged in as root |
| `you@labdoctor:~$` | the Lab Doctor machine, as your user | `ssh you@192.0.2.40` from PowerShell, or the Lab Doctor machine keyboard |

> ⚠️ If a step says "on your PC" and the prompt shows `you@labdoctor`, type `exit` until you see `PS C:\…>` again. Running PC commands inside a Lab Doctor machine window was the cause of a real problem (see Troubleshooting T1).

Replace these example values with yours: Lab Doctor machine `192.0.2.40` (hostname `labdoctor`), user `you`, router `192.0.2.1`, Proxmox nodes `192.0.2.11`, `192.0.2.12`, … (192.0.2.x is a range reserved for examples; it is never a real address).

---

## 1. Before you start

**What you need:** a machine for Lab Doctor running Debian 13 or Ubuntu 24.04 (a mini PC, a VM or an LXC container: 1 CPU core, 1 GB RAM, 8 GB disk is plenty), best outside the cluster it watches; a fixed address for it; network access from it to each Proxmox node on port 8006 and to github.com; Proxmox VE 9 with a login that can create API tokens; a browser on the same network. Sections 2–6 set up a dedicated mini PC; on a VM or container you already have, go straight to section 7.

*Quick test in a container on your cluster* (Proxmox web UI):
1. Your node → **local** → **CT Templates** → **Templates** → search `debian-13` → **debian-13-standard** → **Download**. *(A container uses this template, not the Debian ISO.)*
2. **Create CT** (top right), with **Advanced** ticked at the bottom. Every field, tab by tab (anything not listed: leave empty):

| Tab | Field | Value |
|---|---|---|
| General | Node · CT ID · Hostname | your node · what Proxmox suggests · `labdoctor` |
| | Unprivileged container · Nesting · Add to HA | ticked · ticked · unticked |
| | Password | a root password, for the console |
| Template | Storage · Template | local · debian-13-standard |
| Disks | Storage · Disk size | where your other containers live · **8** GiB |
| | Backup | ticked to include it in your backups (untick for a throwaway test) |
| CPU | Cores | **1** |
| Memory | Memory · Swap | **1024** · **512** MiB |
| Network | Bridge · VLAN Tag · Firewall | your LAN bridge (usually vmbr0) · empty · unticked |
| | **IPv4** | **DHCP** (the default is *Static*: change it, or the container gets no address) · then reserve the address in your router |
| | IPv6 | Static, empty (or SLAAC if your network uses IPv6) |
| DNS | DNS domain · DNS servers | empty (use the host's) |
| Confirm | Start after created | ticked → **Finish** |

3. Open the container → **Console**, log in as root, check it has an address: `ip -4 addr show eth0` (an `inet` line). Then `apt update && apt install -y curl` and the command in 7.1 (as root it creates its own `labdoctor` user). To paste into the console, use **Console ▾ → xterm.js**.


- [ ] Pick a **fixed IP outside the router's DHCP range** (for example, if DHCP starts at .100, then .40 is safe). Check it is free first: `ping 192.0.2.40` from your PC should get no reply.
- [ ] Back up anything needed from the old disk (Windows is wiped).
- [ ] Check disk health (CrystalDiskInfo on Windows): Good = keep, Caution/Bad = replace with an SSD.
- [ ] Debian netinst ISO (amd64) and Rufus on your PC; a USB stick of 1 GB or more.

## 2. BIOS settings (mini PC)

Enter the BIOS (usually **Del** or **F2** at power-on) and set:
- **Restore on AC Power Loss → Power On**: the machine comes back by itself after a power cut
- **Wake on LAN → Enabled** (optional)

Save and exit.

## 3. Install Debian (minimal, no desktop)

1. Write the ISO to the USB stick with **Rufus** (defaults are fine).
2. Boot the Lab Doctor machine from the USB, choose **Install** (text installer).
3. Hostname `labdoctor`; set a **root password** and create your normal user (in this guide: **you**).
4. Partitioning: *Guided – use entire disk*, all files in one partition.
5. **Software selection**: tick only **SSH server** and **standard system utilities**; untick every desktop.
   - This screen may be skipped on some machines. That is fixed in step 4.
6. Finish, remove the USB, reboot.

## 4. First boot fixes (on the Lab Doctor machine, as root)

Log in on the Lab Doctor machine screen as **root**.

**4.1 Fixed IP.** Edit the network file:
```sh
nano /etc/network/interfaces
```
*Opens a simple text editor.* Replace the `dhcp` block of your network card (`eno1` here) with:
```
auto eno1
iface eno1 inet static
    address 192.0.2.40/24
    gateway 192.0.2.1
```
Save with **Ctrl+O, Enter**, exit with **Ctrl+X**.

**4.2 DNS.** Use Cloudflare and Quad9 instead of the router (some routers give wrong answers, see T5):
```sh
printf 'nameserver 1.1.1.1\nnameserver 9.9.9.9\n' > /etc/resolv.conf
```

**4.3 Software sources.** Writes the three Debian sources (needed if the installer set no mirror, see T4):
```sh
cat > /etc/apt/sources.list <<'EOF'
deb https://deb.debian.org/debian trixie main contrib non-free non-free-firmware
deb https://deb.debian.org/debian trixie-updates main contrib non-free non-free-firmware
deb https://security.debian.org/debian-security trixie-security main contrib non-free non-free-firmware
EOF
echo 'Acquire::ForceIPv4 "true";' > /etc/apt/apt.conf.d/99force-ipv4
```
*The second line makes downloads use IPv4 only, which avoids stalls on some networks.*

**4.4 Apply and install the basics:**
```sh
systemctl restart networking
apt update && apt upgrade -y
apt install -y openssh-server git
```
*`apt update` refreshes the package list; `upgrade` installs updates; the last line adds remote login (SSH) and git.*

## 5. Log in from your PC with a key (no password)

**5.1 Make a key** (on your PC, `PS C:\…>`):
```powershell
ssh-keygen -t ed25519
```
Press **Enter** for the default location and **Enter twice** for no passphrase. If it says the file already exists, answer **n**: you already have a key.

**5.2 Give the key to the Lab Doctor machine** (on your PC, one line). It asks for your user's password one last time:
```powershell
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh you@192.0.2.40 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```
The first time, it shows the Lab Doctor machine's fingerprint and asks `yes/no`. Compare it with the one the Lab Doctor machine reports for itself (on the Lab Doctor machine: `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`); type **yes** only if they match.

**5.3 Test** (on your PC):
```powershell
ssh you@192.0.2.40 hostname
```
✅ Prints `labdoctor` without asking for a password. If not, see T1 and T2.

## 6. QDevice (optional: an extra vote for the cluster)

Only for a Proxmox cluster with an **even** number of nodes (2, 4…): the QDevice adds one vote, so the cluster keeps quorum when half of the nodes are down. A small always-on Lab Doctor machine is a good place for it. With an odd number of nodes, skip this section; remove the QDevice if you later make the number odd.

1. On the Lab Doctor machine as root: `apt install -y corosync-qnetd`
2. On **each** Proxmox node (web shell): `apt install -y corosync-qdevice`
3. Allow root login on the Lab Doctor machine **temporarily** (as root on the Lab Doctor machine):
   ```sh
   echo 'PermitRootLogin yes' > /etc/ssh/sshd_config.d/qdevice-temp.conf && systemctl restart ssh
   ```
4. On **one** Proxmox node's shell: `pvecm qdevice setup 192.0.2.40` (asks for the Lab Doctor machine root password). If it loops on "Host key verification failed", see T8.
5. Remove the temporary root login straight away (on the Lab Doctor machine as root):
   ```sh
   rm /etc/ssh/sshd_config.d/qdevice-temp.conf && systemctl restart ssh
   ```
6. Check on any node: `pvecm status` should show **Total votes** = your number of nodes + 1, and **Flags: Quorate Qdevice**.

## 7. Install Lab Doctor

**7.1 One command** (as your user on the Lab Doctor machine, e.g. after `ssh you@192.0.2.40`):
```sh
curl -fsSL https://github.com/kamer79/lab-doctor/releases/latest/download/install.sh | sh
```
*Downloads the installer of the newest release and runs it.* It checks that Python 3, OpenSSL and ping are there, downloads that exact release from GitHub, keeps only the program files, tests it, starts it as your user's service, and asks you to choose the **admin password** (at least 8 characters; nothing shows while you type). It stops without changing anything if Lab Doctor is already installed.
- **It asks what Lab Doctor may do** (from 1.11.0):
  1. **Look only**: checks and alerts, nothing can be changed. The safest choice, and the default (also when no keyboard is there to answer).
  2. **Look, plus actions you approve**: start a guest that should be running, and restart this machine after an update, each only after you press Approve. Run as root, the installer also gives the Lab Doctor user the restart permission right away (section 10.4). As a normal user, it shows the one command to run as root.

  *There is no full-admin choice: Lab Doctor never runs with full rights, so someone who got into its page still could not take over the machine.* You can change the choice any time in **⚙️ Settings → Access → What Lab Doctor may do**. To answer without the question: `LD_ACCESS=look` or `LD_ACCESS=act` before `sh`.
- Prefer to read it first? `curl -fsSLO <same address>`, then `less install.sh`, then `sh install.sh`.
- "curl: command not found": as root, `apt install curl`, or use `wget -qO- <same address> | sh`.
- "missing: …": as root, run the `apt install …` line it shows, then run the installer again.
- At the end it may ask for one more step, once: `su -c 'loginctl enable-linger you'` (asks for the **root** password). *Keeps Lab Doctor running when you log out and after a reboot (see T9).*
- In a fresh container where you only have root: run the same command as root. It creates a user `labdoctor` (no password, can't log in) and runs Lab Doctor as a system service under that user. Secrets are then set with `runuser -u labdoctor -- /home/labdoctor/labdoctor/set-secret.sh <name>`.

**7.2 Open it:** https://192.0.2.40:8443. *The address should not change:* if the machine got it from DHCP, reserve it in your router (section 1), or bookmarks, alert links and the page certificate stop matching after a change. The browser warns once ("Your connection is not private") because Lab Doctor made its own certificate; choose **Advanced → Proceed**. Section 13 shows how to make the warning go away for good. Log in with the admin password: the **setup wizard** opens (section 9.4).

**7.3 A read-only Proxmox token** (the wizard asks for it). In Proxmox:
1. **Datacenter → Permissions → API Tokens → Add**: User `root@pam`, Token ID `labdoctor`, **Privilege Separation ticked** → copy the **Secret** (shown once).
2. **Datacenter → Permissions → Add → API Token Permission**: Path `/`, Token `root@pam!labdoctor`, Role **PVEAuditor**, Propagate ticked.

**7.4 App keys (optional).** On the page: **⚙️ Settings → Integrations** → Sonarr, Radarr, Prowlarr, qBittorrent → **Set up**, paste, **Save**, **Test**. Where to find each:
- Sonarr / Radarr / Prowlarr: their web page → **Settings → General → Security → API Key**
- qBittorrent: the username and password of its web page

*Or from your PC, typed hidden on the Lab Doctor machine:* `ssh -t you@192.0.2.40 ~/labdoctor/set-secret.sh sonarr` (also `radarr`, `prowlarr`, `qbittorrent`, `printer`, `proxmox`, `telegram`, `heartbeat`, `admin`).

**7.5 Check it** (optional, as your user on the Lab Doctor machine):
```sh
cd ~/labdoctor && python3 labdoctor.py --once
```
*Runs every check once and prints the results.* `[crit]` and `[warn]` lines are real problems or a missing setting.

**7.6 Without the installer** (if you'd rather do each step yourself), as your user:
```sh
git clone --branch v1.0.0 --depth 1 https://github.com/kamer79/lab-doctor.git ~/labdoctor
```
*Downloads one release (replace v1.0.0 with the newest on the Releases page).* Then:
```sh
cd ~/labdoctor && chmod 700 . && chmod +x set-secret.sh && ./set-secret.sh admin
mkdir -p ~/.config/systemd/user && cp ~/labdoctor/labdoctor.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now labdoctor
```
*Locks the folder to your user, sets the admin password, and starts Lab Doctor as your user's service.* Then the `loginctl enable-linger` step from 7.1.

## 8. Alerts

**8.1 Phone alerts through Home Assistant**
1. Give Home Assistant a fixed address (a DHCP reservation on the router) and enter it in **Settings → Integrations → Home Assistant**, e.g. `http://homeassistant.local:8123`.
2. In Home Assistant, create an automation (Settings → Automations → Create → **Edit in YAML**). Replace `<random-id>` with a long random text and `mobile_app_<phone>` with your phone's notify action (Settings → Developer tools → Actions, search "mobile_app"):
   ```yaml
   alias: Lab Doctor alerts
   mode: queued
   triggers:
     - trigger: webhook
       webhook_id: <random-id>
       allowed_methods: [POST]
       local_only: true
   actions:
     - action: notify.mobile_app_<phone>
       data:
         title: "{{ trigger.json.title }}"
         message: "{{ trigger.json.message }}"
         data:
           tag: "{{ trigger.json.tag }}"
           group: lab-doctor
           priority: high
           ttl: 0
           channel: "{{ 'alarm_stream' if trigger.json.level == 'crit' else ('Lab Doctor - Cleared' if trigger.json.level == 'clear' else 'Lab Doctor - Problem') }}"
           importance: "{{ 'default' if trigger.json.level == 'clear' else 'high' }}"
           clickAction: "{{ trigger.json.url }}"
           actions:
             - action: URI
               title: Open Lab Doctor
               uri: "{{ trigger.json.url }}"
   ```
3. Store the same `<random-id>` on the Lab Doctor machine: add the line `HA_WEBHOOK_ID=<random-id>` to `~/labdoctor/secrets.env` (only your user can read it).
4. On the page, tap **Test phone alert**. On the phone, make sure the new **Lab Doctor - Problem** channel is not set to Gentle/silent (Android: Settings → Apps → Home Assistant → Notifications).

**8.2 Telegram fallback** (used when Home Assistant can't be reached). Do the steps in this order:
1. In Telegram, open **@BotFather** (blue verified tick) → `/newbot` → give a name and a username ending in `bot`. Copy the **token**.
2. Store the token first (PC): `ssh -t you@192.0.2.40 ~/labdoctor/set-secret.sh telegram`
3. Then search your bot by its exact **@username**, open it, tap **Start** and send `hi`.
4. On the page, tap **Test Telegram**. Lab Doctor finds your chat from that message and remembers it.

**8.3 Heartbeat** (alerts you when the Lab Doctor machine itself goes silent: power cut, internet cut, crash)
1. Sign up at healthchecks.io (free plan) → **Add Check** → Period **5 minutes**, Grace **10 minutes** → add the **Telegram** integration from its Integrations page.
2. Copy the check's **ping URL** and store it: `ssh -t you@192.0.2.40 ~/labdoctor/set-secret.sh heartbeat`
3. Within 5 minutes the check turns green ("up"). The ping carries no lab data.

## 9. Settings (change things after install)

From 0.9.3 almost everything in sections 7.4 and 8 can also be done on the page, at any time: **⚙️ Settings** tab.

**9.1 Set the Settings password, once** (on the Lab Doctor machine, or from your PC):
```powershell
ssh -t you@192.0.2.40 ~/labdoctor/set-secret.sh admin
```
*Type a password of at least 8 characters, press Enter, type it again. Nothing shows while you type. Only a scrambled form is stored, so nobody can read it back, not even from `secrets.env`.*

**9.2 Use it:** open the page → **⚙️ Settings** → type the password. You stay logged in for 8 hours on that browser.
- **Integrations:** each card shows *Connected*, *Half set up*, *Not set* or *Test failed*. **Set up / Change** shows the steps in the right order and the boxes to paste keys into; **Save**, then **Test**; **Disconnect** deletes that integration's keys from the Lab Doctor machine.
- **Checks, Alerts, Services, Lab addresses, History:** change the values and press that section's Save button. For an app whose address starts with `https://` (Portainer on 9443, for example), tick **https** next to its port. Wrong values are refused with a message; nothing is half-saved.

**9.3 Good to know**
- Keys typed here are never shown again and never written to any log, only their names.
- Every change, key saved or removed, test, login and wrong password is recorded in the **Audit** tab, with the device it came from.
- From 0.9.11 the page uses HTTPS, so the password and keys are encrypted on your network (see section 13).
- Forgot the password? Run 9.1 again; it replaces the old one.
- Settings writes `config.json`; the Update button never replaces it.

**9.4 Setup wizard (from 0.9.22).** On a new install the page opens a short wizard after you log in: connect Proxmox, pick the apps to check, the router, Pi-hole and NAS, then alerts. Every step can be skipped; open it again any time from **⚙️ Settings → 🧭 Setup wizard**.
- *Compare the certificate first.* The wizard shows the Proxmox node's certificate fingerprint before it sends any key. In the Proxmox web UI click the node → **System → Certificates** → double-click **pve-ssl.pem** (or **pveproxy-ssl.pem** if you uploaded your own) and check the **Fingerprint** is the same. Only then tick *It is the same* and paste the token.
- *Read-only tokens only.* A token that can change anything is refused. Use the PVEAuditor role (section 7).
- The wizard only reads Proxmox. It never changes anything there.

## 10. One-click fixes (from 0.9.5)

Lab Doctor can fix some known problems, **only after you approve each one**. The first fix starts a container or VM that is set to start on boot but is stopped.

**10.1 Create a power-only Proxmox token** (in the Proxmox web page):
1. **Datacenter → Permissions → Roles → Create**: Name `LabDoctorPower`, Privileges: tick only **VM.PowerMgmt**.
2. **Datacenter → Permissions → API Tokens → Add**: User `root@pam`, Token ID `labdoctor-fix`, keep **Privilege Separation** ticked. Copy the **Secret** (shown once).
3. **Datacenter → Permissions → Add → API Token Permission**: Path `/vms`, Token `root@pam!labdoctor-fix`, Role `LabDoctorPower`, **Propagate** ticked.
4. On the Lab Doctor page: **⚙️ Settings → Integrations → Proxmox power token → Set up**, paste the Token ID and Secret, **Save**, then **Test**. The test fails if the token can do more than power guests on and off.

*This token can only start, stop or restart guests. It cannot change settings, delete anything or open a shell.*

**10.2 Use it:** a problem with a fix shows a **🔧** button on its card. Press it, read what will happen, then **Approve and run**. You see each step and the result; all checks run again afterwards.

**10.3 Approve from the phone:** alerts with a fixable problem get a **Review & approve fix** button. It opens a confirmation page; nothing runs until you press **Approve and run** there. The link works once, for 15 minutes, and only on your home network (or through Tailscale).
For the button, the Home Assistant automation from 8.1 needs the version with two buttons. Replace its `actions:` with:
```yaml
actions:
  - alias: With or without a one-click fix
    if:
      - condition: template
        value_template: "{{ trigger.json.approve_url is defined }}"
    then:
      - action: notify.mobile_app_<phone>
        data:
          title: "{{ trigger.json.title }}"
          message: "{{ trigger.json.message }}"
          data:
            tag: "{{ trigger.json.tag }}"
            group: lab-doctor
            priority: high
            ttl: 0
            channel: "{{ 'alarm_stream' if trigger.json.level == 'crit' else 'Lab Doctor - Problem' }}"
            importance: high
            clickAction: "{{ trigger.json.url }}"
            actions:
              - action: URI
                title: Review & approve fix
                uri: "{{ trigger.json.approve_url }}"
              - action: URI
                title: Open Lab Doctor
                uri: "{{ trigger.json.url }}"
    else:
      - (the notify action from 8.1, unchanged)
```

Every offer, approval and result is in the **Audit** tab.

**10.4 Restart Lab Doctor's own machine (from 1.10.0).** *Needs "Look, plus actions you approve" (7.1, or Settings → Access). If you chose it while installing as root, the setup below is already done.* When Debian has installed a new system core (kernel), the notice **This machine needs a restart to finish an update** can get a **Restart this machine** button. You approve it like any fix; Lab Doctor is off for about 2 minutes, then confirms the restart really happened. Which way it restarts depends on where Lab Doctor runs:

| Lab Doctor runs… | What it needs | One-time setup |
|---|---|---|
| In a Proxmox container or VM | The power-only token from 10.1 | Nothing more: it restarts its own guest |
| On its own machine (a mini PC, a Raspberry Pi…) | The system's permission to restart | Once, as root: `allow-restart.sh` (see below) |
| In Docker | Not possible: restart the host yourself | – |

**Setup on its own machine.** By default Lab Doctor runs as a normal user, which may not restart the machine. On that machine:
1. Become root: `su -` and type the root password.
2. Run the script from Lab Doctor's folder: `sh /home/<you>/labdoctor/allow-restart.sh` (if the installer made the user `labdoctor`: `sh /home/labdoctor/labdoctor/allow-restart.sh`).
3. If Debian's permission service (**polkitd**) is missing, it asks before installing it with apt. Then it writes one small rule: that user may restart the machine, **nothing else** (no shutting down, no other admin rights).
4. The button appears after the next check. Until then the notice says what to run.

To take the permission away: `sh allow-restart.sh --remove` as root.

*If this machine is also your cluster's QDevice (section 6), Lab Doctor checks the votes first and refuses while the restart would cost the cluster its quorum (for example, when a node is already down).*

## 11. Maintenance mode (from 0.9.8)

Before you upgrade or restart something, tell Lab Doctor so it doesn't alarm you:
1. Press **🛠 Maintenance** at the top of any tab (from 0.9.12).
2. **What:** a node, a check group, or the whole lab. **For:** 30 minutes to 24 hours. **Note:** optional (for example "Proxmox upgrade").
3. Press **Start maintenance**.

While it runs, the Overview shows a 🛠 banner with **End now**; problems it covers send no alerts and wait under **🛠 Silenced by maintenance**. When the time is up, monitoring resumes by itself and anything still wrong alerts as usual.

## 12. The Map tab (from 0.9.14)

**The drawing (from 1.4.0).** The Map tab opens on a drawing of your lab: each node with its guests, and above them the shared storages and the NAS they come from. Every block has a colour and a mark: ✓ OK, ! needs a look, ✕ problem, ‖ maintenance, – stopped. Point at a block for its address; tap or click it for its details and to light up what it is tied to (tap it again or **Clear** to stop). **Save as picture (PNG)** or **Save as SVG** keeps a copy with the date and the legend. The drawing shows what Proxmox tells Lab Doctor, not the real network cables. Press **📋 List and changes** for the list below, where you correct links.

The **Map** tab shows how the lab hangs together: each node with its guests, the services running in them, the storages their disks and folders sit on, the network bridge, and which shared storage depends on which NAS. It is rebuilt on every check, **reading Proxmox only**.

Every link says where it comes from:
- **Proxmox**: read directly (a guest's node, its disks, its bridge).
- **matched**: found by Lab Doctor (a service by its name or address, a bind-mounted folder inside a storage, a share whose server is your NAS).
- **yours**: set by you.

What you can change (Settings password needed; every change is in the audit log):
- **Services → Runs in:** pick the guest a service runs in when Lab Doctor matched it wrongly or not at all.
- **✕ on a link:** hide a wrong link. It goes to **Hidden links**, where **Restore** brings it back.
- **➕ Add a missing link:** for what Proxmox can't see, for example Sonarr needs qBittorrent's container, or a container needs the NAS.

**Folders mounted on the nodes** (from 0.9.15): folders a node mounts itself and passes into containers, such as `/mnt/wd_downloads`. Lab Doctor can't see where they come from, so choose it once under **comes from** (your NAS, or a shared storage). Do this for each folder that lives on a NAS: then the NAS's "What depends on it?" includes those containers.

**Network and your layout (from 1.9.0 and 1.10.0).** **🌐 Network** shows the setup Lab Doctor finds on the network by itself (**🔎 Found by itself**). **🏠 Your layout** is your own picture: press **✏️ Edit layout**, add areas or rooms with **＋ Area**, tap a device and then an area to put it there (or drag it), add what Lab Doctor can't find (a simple switch, a modem) with **＋ Device by hand**, and draw the cables and Wi-Fi links you know with **🔌 Connect two**. The colours stay live: a device that stops answering turns red, and so does every cable to it. Every change needs the Settings password and is in the audit log.

**What depends on it?** on a node, storage or NAS lists everything that would be affected if it went down. **Maintenance on a node now also covers** its guests, the services in them and its local storage, so working on a node doesn't alarm you about every app on it.

**One problem, one card (from 0.9.16).** When something the map knows others depend on goes down (a node, a NAS, a storage, a stuck mount, a stopped container), the problems it causes are grouped under it: the card says **⤷ Affects N** and you get one alert, for example "MyNAS not reachable (6 affected)". **History → Incidents** shows each problem from detected to resolved. After a one-click fix, Lab Doctor checks again for a few minutes and only reports success when the services in that container answer again.

## 12a. Look closer: deeper charts (from 1.5.0)

At the bottom of **📈 Day to day**, **🔎 Look closer** shows one node, guest or storage over a **day, week or month**: CPU and memory, network in and out, disk reads and writes for a guest, and how full a storage was. The numbers come from Proxmox's own history, the same as its Summary graphs, so they are there from the first day.

A shaded part means a problem on it was open then; the list under the charts says when each started and how long it lasted. **📈 See the chart** on a problem card, and **📈 Charts** in a Map block's details, open the right one.

It uses the read-only token from section 7. If it says Proxmox didn't let the token read the history, check that the token has the **PVEAuditor** role on **/** with Propagate ticked (Datacenter → Permissions, as in section 7).

## 12b. The Apps tab and the 3D printer (from 1.3.0)

The **Apps** tab shows each app as a card: UP or DOWN, how fast it answered, its version, and ⬆ when an update is out. Click a name to open the app. Sonarr, Radarr, Prowlarr and qBittorrent show live numbers when their keys or login are saved (section 7.4); without them they get a small card with UP or DOWN only. Shared storages show their free space.

**Add a 3D printer** (Klipper with Moonraker, as on Fluidd or Mainsail):
1. **⚙️ Settings** → **🖨️ 3D printer** → enter its address (Moonraker port is 7125 unless you changed it).
2. Change the warning levels if you like: filament below 100 g (needs Spoolman in Moonraker), a board hotter than 70 °C.
3. **Save printer**, then **Run checks now**. The printer shows on the Apps tab and its problems under Needs attention.

Lab Doctor only reads from the printer. Moonraker has no read-only key, so if your printer asks for one, the key you save could also control it; it is kept in `secrets.env` like the others (**Settings → Integrations → 3D printer**, or `set-secret.sh printer`). To remove the printer, empty its address and save.

## 13. Access, HTTPS and certificates (from 0.9.9 and 0.9.11)

**Logging in to view.** The page asks for the Settings password before showing anything. You stay logged in for 8 hours by default; change it in **⚙️ Settings → Access**. Phone approval links work without logging in (each link is its own one-time key).

**Proxmox certificates.** Lab Doctor sends its Proxmox keys only to a node whose certificate it trusts:
- *Default:* on first contact it remembers each node's certificate. If one changes later (for example after you renew it), Lab Doctor stops sending keys there and shows a critical problem. If **you** changed the certificate, open **Settings → Integrations → Proxmox** and press **Trust new certificate**. If you didn't, check your network first.
- *Stronger, optional:* copy the cluster's certificate authority to the Lab Doctor machine. From your PC (PowerShell), two commands:
  ```powershell
  scp root@192.0.2.11:/etc/pve/pve-root-ca.pem .
  scp pve-root-ca.pem you@192.0.2.40:~/labdoctor/
  ```
  *The first copies the cluster CA (a public certificate, not a secret) from a node to your PC; the second puts it next to Lab Doctor.* From then on, every node certificate is checked against it, and renewals signed by the cluster need no approval.

**HTTPS (from 0.9.11).** The page is at **https://192.0.2.40:8443**. The old address `http://192.0.2.40:8080` still works but only forwards you there.
The first time on each browser or phone, it warns that the connection is "not private". That is expected: Lab Doctor made its own certificate, and no company your browser knows has signed it. To continue:
- **Chrome / Edge (PC or Android):** **Advanced** → **Proceed to 192.0.2.40 (unsafe)**.
- **Firefox:** **Advanced…** → **Accept the Risk and Continue**.

To make sure it is really Lab Doctor's certificate, compare the fingerprint in **Settings → Access** with the one the browser shows (click the warning or padlock → certificate → SHA-256 fingerprint). They must match. If they ever differ on your home network, don't log in.
You will see the warning again only after a new certificate (every 2 years, after **Make a new certificate**, or if the Lab Doctor machine's address changes).

**Trust Lab Doctor once per device (from 0.9.12).** In **Settings → Access**, click **Download Lab Doctor CA** and install it:
- **Windows (Chrome, Edge):** open `lab-doctor-ca.crt` → **Install Certificate…** → **Current User** → **Place all certificates in the following store** → **Browse…** → **Trusted Root Certification Authorities** → **Finish** → **Yes**. The warning shows a SHA-1 thumbprint; it must match the one in Settings → Access. Close the browser completely and reopen the page.
- **Android:** don't open the downloaded file directly: some phones then install it as "VPN and apps", which Chrome ignores. Instead: Settings → Security → More security settings → Encryption & credentials → **Install a certificate** (on some phones **Install from storage**) → **CA certificate** → **Install anyway** → pick `lab-doctor-ca.crt`. (Menu names differ by phone maker.) It must then show under **Trusted credentials → User**. If it shows under **User credentials** instead, remove it there and install it again this way. Close Chrome completely and reopen the page; then menu ⋮ → **Install app** puts Lab Doctor on the home screen.
- **Firefox** keeps its own list: Settings → Privacy & Security → Certificates → View Certificates → Authorities → Import → tick "Trust this CA to identify websites".

The CA can only vouch for home-network addresses and local names, never for real websites. If you trusted the 0.9.11 page certificate on Windows, you can delete it: Start → "Manage user certificates" → Trusted Root Certification Authorities → Certificates → "Lab Doctor (labdoctor)" → Delete.

**Open the page by name (from 1.2.1).** To use a name like `https://labdoctor.lan:8443` instead of the address:
1. In your local DNS, point the name at the Lab Doctor machine (in Pi-hole: **Local DNS Records** → domain `labdoctor.lan`, IP `192.0.2.40`).
2. Open the page → **⚙️ Settings** → **🏠 Lab addresses** → **This page's address** → `https://labdoctor.lan:8443` → **Save addresses**.
3. Lab Doctor makes a new page certificate that includes the name and restarts; reload the page. A device that has the Lab Doctor CA trusts the name with no warning. Alert links use the name from then on.

The name must end in `.lan`, `.local` or `.home.arpa`, or be the machine's own name: the CA can only vouch for home-network names. `.local` names are often answered by the devices themselves (mDNS), so `.lan` or `.home.arpa` in your own DNS is the safer choice.

**"This tab can't reach Lab Doctor".** Shown when an open tab loses contact, most often right after an update or a new certificate on a device that hasn't installed the Lab Doctor CA. Press **Reload page** (or F5), accept the browser warning (check the fingerprint, then Advanced → Proceed) and log in again. Install the Lab Doctor CA to stop it for good.

**Listening address.** By default the page listens on every network address of the machine. To limit it to one, set it in **Settings → Access**; Lab Doctor restarts to apply it. If the address doesn't belong to the machine, it falls back to all addresses and shows a warning.

---

## Updating Lab Doctor

**On the page** (needs the Settings password; a private copy of Lab Doctor also needs the GitHub integration):
1. Open the page → **⚙️ Settings** → **Lab Doctor version** → **Check now**.
2. If a newer version shows, read what changed, then press **Update now** and confirm.
3. Lab Doctor downloads the release, tests it, saves the current version, installs and restarts. The page reloads by itself on the new version (about 10 seconds).

*Your `config.json`, `secrets.env`, history, audit log and AI files are never replaced.*

**Keeping your data in another folder (optional, from 1.7.0):** by default your config, secrets, history and backups sit in `~/labdoctor` next to the program. To keep them apart, add the line `Environment=LABDOCTOR_DATA_DIR=%h/labdoctor-data` under `[Service]` in `~/.config/systemd/user/labdoctor.service`, move those files there, then run `systemctl --user daemon-reload` and `systemctl --user restart labdoctor`. Most people never need this.

**Roll back:** same panel → **Roll back to** → pick a saved version → **Roll back**. The last 3 versions are kept. If a new version fails to start 3 times in a row, Lab Doctor rolls back by itself and records it in the Audit tab.

---

## Troubleshooting (real cases)

| # | Symptom | Cause | Fix |
|---|---|---|---|
| **T1** | `ssh you@… hostname` still asks for a password after adding the key; `~/.ssh/authorized_keys` is **0 bytes** | The key command was typed in a window already logged in to the Lab Doctor machine (prompt `you@labdoctor`), where the PC's key file doesn't exist | `exit` until the prompt is `PS C:\…>`, then repeat 5.2 |
| **T2** | From the PC, SSH **times out**; ping is slow (40–2000 ms) and loses packets; `tracert -d -h 3 192.0.2.40` shows a **100.x.x.x** first hop | Tailscale sends LAN traffic through a subnet router over the internet, even at home | Tailscale tray icon → **Settings → untick "Use Tailscale subnets"** while at home; tick it again when away. Afterwards tracert shows one hop |
| **T3** | Lab Doctor: "Proxmox refused the token (HTTP 401)" | Wrong secret. Seen: the secret was **pasted twice** (72 characters instead of 36) | Store it again: `set-secret.sh proxmox`. The script now detects a double paste. HTTP **403** instead means the PVEAuditor permission at `/` is missing |
| **T4** | `apt install openssh-server`: "has no installation candidate" | The installer set no Debian mirror (software selection skipped) | Write the sources in step 4.3, then `apt update` |
| **T5** | `apt update` gives **404** or certificate errors from an odd address | The router's DNS answered with a wrong address | Use 1.1.1.1 / 9.9.9.9 (step 4.2). Lab Doctor checks the router's DNS every 5 minutes |
| **T6** | Downloads extremely slow (seen: 2.5 KB/s, 6 h estimate) though the network link is fine | One **WAN line down** on a multi-WAN load balancer, still getting part of the traffic | Check the WAN status page on the router; disable the dead line or turn on its line detection. Lab Doctor flags slow test downloads |
| **T7** | `su -c poweroff` → "command not found" | Plain `su` keeps your user's command path, which lacks system commands | `su - -c poweroff` (note the extra `-`), or a short press of the power button |
| **T8** | `pvecm qdevice setup` loops on "Host key verification failed" | The node's SSH doesn't trust the other nodes' keys under the name used | Connect once to each node with `ssh -o HostKeyAlias=<node> -o UserKnownHostsFile=/etc/pve/nodes/<node>/ssh_known_hosts root@<node-ip>`, or run the commands from each node's own web shell |
| **T9** | Lab Doctor stops when nobody is logged in to its machine | User services stop at logout by default | `loginctl enable-linger you` as root (step 7.1) |
| **T10** | Lab Doctor: a storage "not available" on some nodes only | The folder is mounted on one node, but the storage is defined for all | Datacenter → Storage → (name) → Edit → **Nodes**: only the nodes that mount it |

| **T11** | Test Telegram fails: "no chat yet"; the bot has received no messages though you sent "hi" | The message went to a different bot with the same display name (only the **@username** is unique) | Search the exact @username from BotFather, send `hi`, test again. Delete any extra bot with BotFather `/deletebot` |
| **T12** | Phone alerts stop arriving | Home Assistant changed address, or the phone channel was set to Gentle | Reserve HA's address on the router (8.1 step 1); check the channel settings; the Telegram fallback covers HA being unreachable |

New cases get added here each time a problem is solved.
