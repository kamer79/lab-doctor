#!/usr/bin/env python3
"""Lab Doctor - a small, self-hosted watchdog for a Proxmox homelab, by Lab Next Door.

This file only starts the program; the code lives in the lab_doctor/ folder next to it.
Its checks only look. It changes something only when you approve it (see README.md).
Python 3 standard library only. Keys live in secrets.env (owner-only) and are scrubbed from every output.

    python3 labdoctor.py              run the service (web page + checks every few minutes)
    python3 labdoctor.py --once       one check run, printed
    python3 labdoctor.py --selftest   start-up test used by the updater
"""
import os
import sys

VERSION = "1.10.1"  # X.0.0 rebuild, X.Y.0 feature (CHANGELOG.md), X.Y.Z patch

# Find the lab_doctor folder next to this file, even when started in isolated mode (python3 -I),
# which is how the updater test-starts a new version.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    from lab_doctor.web import main
    main()
