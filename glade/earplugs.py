"""The Earplugs board's helper (his ask, 2026-12-29): while it is on, the computer holds on to
his Bluetooth earbuds ("Earplugs").

Every few seconds a background thread checks that they are connected and, if not, asks for
them (`bluetoothctl connect`). His phone often grabs them first; as soon as they are in his
ear and on, the computer takes them. It never gives up while on: only a flat battery or
turning the board off ends it. Turning it off only stops asking (it does not hang up), and it
starts off every time the Glade starts (his pick). Being a thread, it carries on in Superfast.
"""

import re
import shutil
import subprocess
import threading
import time

NAME = "Earplugs"
MAC = "BC:A0:80:F4:F2:8F"  # his Samsung earbuds, if the name cannot be found
EVERY = 3  # seconds between checks


def _ctl(*args, timeout=20):
    exe = shutil.which("bluetoothctl") or "/run/current-system/sw/bin/bluetoothctl"
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _mac():
    for line in _ctl("devices", timeout=5).splitlines():
        m = re.match(r"Device ([0-9A-F:]{17}) (.*)", line.strip())
        if m and m.group(2).strip().lower() == NAME.lower():
            return m.group(1)
    return MAC


class Keeper:
    def __init__(self):
        self.on = False
        self.connected = False
        self._wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def toggle(self):
        self.on = not self.on
        self._wake.set()

    def _run(self):
        mac = None
        while True:
            self._wake.wait(EVERY)
            self._wake.clear()
            if not self.on:
                continue
            mac = mac or _mac()
            info = _ctl("info", mac, timeout=5)
            self.connected = "Connected: yes" in info
            if self.connected or not self.on:
                continue
            if "Powered: yes" not in _ctl("show", timeout=5):
                _ctl("power", "on", timeout=5)
            _ctl("trust", mac, timeout=5)
            _ctl("connect", mac)
            self.connected = "Connected: yes" in _ctl("info", mac, timeout=5)
            time.sleep(1)
