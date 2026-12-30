# Contributing to Lab Doctor

Thanks for helping. Lab Doctor is a small, careful tool: it watches a homelab and changes something only when its owner approves. Contributions are welcome when they keep it that way.

## Good first contributions
- **A known app:** its usual port and health path, so the setup wizard recognises it (`CATALOG` in `lab_doctor/wizard.py`).
- **A known failure:** something that broke in your lab, how it showed and how you fixed it. Open an issue with the *Known failure* template; real cases become checks and fix texts.
- **Clearer words:** Lab Doctor is used by people who are not command-line users. Plain, short text on the page and in INSTALL.md is a real improvement.

## Rules every change keeps
1. **Standard library only.** No pip packages; Lab Doctor installs with Python 3 alone.
2. **Checks only look.** Anything that changes a machine is a one-click fix: shown first, run only after the owner approves it, with the narrowest Proxmox token that can do it, and recorded in the audit log.
3. **Secrets never leave `secrets.env`.** Every page, alert, log, report and prompt passes the scrubber. Tests check that no secret value is written anywhere.
4. **Nothing from your own lab in the repository.** Use the documentation addresses `192.0.2.x` and generic names (`pve1`, `MyNAS`). `tests/test_privacy.py` checks this.
5. **No cloud calls by default.** The outside-AI prompt is made only when the owner presses the button, and it is scrubbed.
6. **Program and data kept apart.** Program files are listed in `UPDATE_FILES`; the updater installs only those and never replaces `config.json` or `secrets.env`. Data files are opened through `core.DATA_DIR` (set with `LABDOCTOR_DATA_DIR`, by default the program folder), never through `BASE`.
7. **The page is plain files.** `lab_doctor/static/page.html`, `app.css` and `app.js`, joined at start. No build step and no outside libraries.

## Running the tests
```sh
python3 -W error::ResourceWarning -m unittest discover -s tests
```
About two minutes. They start a fake Proxmox, a fake app and a fake Home Assistant on `127.0.0.1` and never touch a real lab or network. GitHub runs them, plus `ruff check` (rules in `ruff.toml`), `shellcheck`, a syntax check of `lab_doctor/static/app.js` and `python3 -I labdoctor.py --selftest`, on every push and pull request.

`tests/golden_expected.json` records what a user can see. If your change is meant to alter it, record it again with `python3 tests/golden.py . tests/golden_expected.json` and explain the difference in the pull request.

## Pull requests
- One change per pull request, with a test that fails without it.
- Say what you tested on a real lab, if anything (Proxmox version, number of nodes).
- Add a line under the next version in `CHANGELOG.md`.
- By contributing you agree your work is released under the MIT license of this project.
