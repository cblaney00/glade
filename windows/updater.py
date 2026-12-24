"""Glade.exe keeps itself up to date (his ask, 2026-12-24: "the glade should update itself"), like R62D and
52 Choose 2: each time it opens it looks at the newest release on GitHub (cblaney00/glade, tags b<n>, made by
.github/workflows/windows.yml on every change). A newer Glade-windows.zip is downloaded into
%LOCALAPPDATA%\\Glade\\versions\\<n> while you play, and used the next time it opens. No internet: it plays
what it has.
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile

RELEASES = "https://api.github.com/repos/cblaney00/glade/releases?per_page=15"
ASSET = "Glade-windows.zip"
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
VERSIONS = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Glade", "versions")


def own_build():
    try:
        with open(os.path.join(HERE, "build.txt")) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def _exe(n):
    return os.path.join(VERSIONS, str(n), "Glade", "Glade.exe")


def newest_here():
    """The highest build already downloaded, if any."""
    try:
        names = [int(n) for n in os.listdir(VERSIONS) if n.isdigit() and os.path.exists(_exe(n))]
    except OSError:
        return 0
    return max(names, default=0)


def hand_over():
    """If a newer Glade was downloaded before, start that one instead (True: this one should close)."""
    if not getattr(sys, "frozen", False):
        return False
    me, n = own_build(), newest_here()
    if n <= me:
        return False
    try:
        subprocess.Popen([_exe(n)] + sys.argv[1:], cwd=os.path.dirname(_exe(n)))
        return True
    except OSError:
        return False


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Glade-Windows", "Accept": "application/vnd.github+json, */*"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def fetch():
    """Download the newest release if it is newer than what is here (for next time)."""
    try:
        have = max(own_build(), newest_here())
        best, asset = 0, None
        for rel in json.loads(_get(RELEASES)):
            tag = rel.get("tag_name", "")
            if rel.get("draft") or not (tag.startswith("b") and tag[1:].isdigit()):
                continue
            for a in rel.get("assets", []):
                if a.get("name") == ASSET and int(tag[1:]) > best:
                    best, asset = int(tag[1:]), a
        if not asset or best <= have:
            return
        data = _get(asset["browser_download_url"])
        want = (asset.get("digest") or "").replace("sha256:", "")
        if want and hashlib.sha256(data).hexdigest() != want:
            return
        tmp = os.path.join(VERSIONS, f"{best}.tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp)
        if not os.path.exists(os.path.join(tmp, "Glade", "Glade.exe")):
            shutil.rmtree(tmp, ignore_errors=True)
            return
        os.replace(tmp, os.path.join(VERSIONS, str(best)))
        tidy(keep={best, own_build()})
    except Exception:  # never let the update stop the Glade
        pass


def tidy(keep):
    """Older downloaded builds go (not the one running now, which Windows keeps locked)."""
    try:
        for n in os.listdir(VERSIONS):
            if not (n.isdigit() and int(n) in keep):
                shutil.rmtree(os.path.join(VERSIONS, n), ignore_errors=True)
    except OSError:
        pass


def start():
    if getattr(sys, "frozen", False):
        threading.Thread(target=fetch, daemon=True).start()
