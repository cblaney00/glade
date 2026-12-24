"""The Glade game as a Windows program (his ask, 2026-12-24: "the glade, in app form so it can play in a
window with no desktop functionality"). This is the program's starting point: it is `glade --game --window`,
the game alone in an ordinary window, with nothing of the desktop (no apps, no Claude panel, no Hyprland).

Built into Glade.exe on GitHub's Windows computers (.github/workflows/windows.yml). It points the game at the
font that comes with it, and keeps the "is the game already open" note in Windows' temp folder.
Saves go where they go on Linux, under your user folder (C:\\Users\\<you>\\.local\\state\\glade).
"""
import os
import sys
import tempfile

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("XDG_RUNTIME_DIR", tempfile.gettempdir())
os.environ["GLADE_FONT"] = os.path.join(HERE, "DepartureMono-Regular.otf")
os.environ.pop("WAYLAND_DISPLAY", None)
if not getattr(sys, "frozen", False):  # run from the source: the game is in ../glade (Glade.exe has it built in)
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "glade"))
sys.argv = [sys.argv[0], "--game", "--window"]

import main  # noqa: E402

main.main()
