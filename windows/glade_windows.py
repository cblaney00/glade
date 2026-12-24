"""The Glade as a Windows program (his asks, 2026-12-24: "the glade, in app form so it can play in a window
with no desktop functionality", "fake icons that just dont open anywhere, so it works like a demo of what my
desktop works like"). This is the program's starting point. Glade.exe opens the demo: the desktop in a
window (desktop.window, main.DEMO), its apps and squids pretend ones that open nothing. Its play boards
(Wander, Forest Dex, Your party, ...) open the game, which is this same program started with --game.

Built into Glade.exe on GitHub's Windows computers (.github/workflows/windows.yml). It points the Glade at
the font that comes with it, and keeps the "is it already open" notes in Windows' temp folder.
Saves go under your user folder (C:\\Users\\<you>\\.local\\state\\glade).
"""
import os
import sys
import tempfile

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("XDG_RUNTIME_DIR", tempfile.gettempdir())
os.environ["GLADE_FONT"] = os.path.join(HERE, "DepartureMono-Regular.otf")
os.environ["GLADE_DEMO"] = "1"
os.environ.pop("WAYLAND_DISPLAY", None)
if not getattr(sys, "frozen", False):  # run from the source: the Glade is in ../glade (Glade.exe has it built in)
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "glade"))

import updater  # noqa: E402  (Glade.exe updates itself: windows/updater.py)

if updater.hand_over():  # a newer Glade was downloaded last time: that one starts instead
    sys.exit(0)
if "--game" not in sys.argv:
    updater.start()

if "--game" in sys.argv:
    sys.argv = [sys.argv[0], "--game", "--window"]
    import main  # noqa: E402
    main.main()
else:
    import desktop  # noqa: E402
    desktop.window()
