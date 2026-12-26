# Security

Lab Doctor holds keys to your Proxmox cluster and alert channels, so security reports are very welcome.

## Reporting a problem
Please **don't open a public issue** for a security problem. Use GitHub's private reporting instead: the repository's **Security** tab → **Report a vulnerability**. I'll answer as soon as I can. Fixes are released as a new version, and the report is credited unless you'd rather not.

Useful to include: the Lab Doctor version (page header), what someone could do, and the steps to show it.

## What Lab Doctor is designed to protect
- **Keys** live only in `secrets.env` on the Lab Doctor machine (readable by its user only) and are scrubbed from every page, log, alert, report and prompt.
- **Proxmox** is read with a token that has only the PVEAuditor role. The setup wizard refuses a token that can change anything. Fixes use a second token that can only power guests on and off, and run only after the owner approves each one.
- **Proxmox certificates:** keys are sent only to a node whose certificate was compared by the owner, read from the cluster, checked against the cluster CA, or remembered on first contact; a changed certificate stops all key traffic to that node.
- **The page** uses HTTPS with its own certificate authority, limited to home-network addresses and local names. Viewing and changing anything needs the admin password, which is set on the machine itself.
- **The audit log** records every change, approval, update and login in a hash chain; optional "proofs" (checkpoints) keep a copy of its latest hash in Telegram, with a link that checks the log against it.
- **Updates** come from this repository's release tags, are tested before they are installed, and can be rolled back.

## Out of scope
Someone who already has a shell on the Lab Doctor machine as its user, or root on it, can read its keys. Keep that machine as locked down as your Proxmox nodes.

## Supported versions
Only the newest release gets security fixes. Update from the page: **Settings → Lab Doctor version**.
