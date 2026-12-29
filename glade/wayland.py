"""Running the glade as the desktop under Hyprland (or any wlroots-style compositor).

Wayland has a proper place for a desktop: a *layer-shell* surface on the "background"
layer, behind every window and under the bar (which sits on "bottom", behind windows
too), one per monitor. pygame cannot make
those, so GTK does (through gtk-layer-shell), and pygame keeps doing all the drawing
off-screen: each frame its small canvas is handed to cairo and blown up with
nearest-neighbour scaling, so the pixels stay crisp.

The main monitor (the one at the top-left of the layout) shows the glade; the next
one shows the ground in front of it, exactly as under XFCE.

Both programs run here (world.py): the desktop, and the game, which takes the desktop's place
on the same layer while it is open (the desktop hides its surfaces and waits, `paused`). The
keyboard steering pipe is the desktop's; while the game is open the desktop passes what comes
through it on to the game's own pipe.
"""

import json
import os
# Glade makes no sound: never open an audio channel (an idle one keeps the speakers on, and they chirp)
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import re
import socket
import subprocess
import threading
import time
import traceback

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")  # pygame draws off-screen only
# SDL would otherwise catch SIGTERM and turn it into a quit event nobody reads here (GTK
# runs the loop, not pygame), so the glade could not be stopped, e.g. at logout.
os.environ.setdefault("SDL_NO_SIGNAL_HANDLERS", "1")

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

import pygame  # noqa: E402

import loading  # noqa: E402
import main  # noqa: E402
from art import H, W  # noqa: E402

FPS = 30

# The pointer is the compositor's here (see Surface.set_cursor), so the scene must not
# draw its own copy as well.
CURSOR, main.CURSOR = main.CURSOR, pygame.Surface((1, 1), pygame.SRCALPHA)


class Surface:
    """One monitor's layer-shell window, showing one View of the glade."""

    def __init__(self, glade, view, monitor):
        self.glade, self.view = glade, view
        view.external = True
        win = self.win = Gtk.Window()
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "glade")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.BACKGROUND)
        GtkLayerShell.set_monitor(win, monitor)
        self.monitor = monitor
        for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM,
                     GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(win, edge, True)
        # -1: cover the whole monitor, ignoring the bar's reserved strip. The bar sits
        # on the layer above and simply draws over the top of the glade, which keeps
        # the canvas at an exact whole-number scale.
        GtkLayerShell.set_exclusive_zone(win, -1)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
        area = self.area = Gtk.DrawingArea()
        area.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_PRESS_MASK
                        | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.SCROLL_MASK
                        | Gdk.EventMask.SMOOTH_SCROLL_MASK
                        | Gdk.EventMask.LEAVE_NOTIFY_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK)
        area.connect("draw", self.draw)
        area.connect("motion-notify-event", self.motion)
        area.connect("enter-notify-event", self.motion)
        area.connect("leave-notify-event", self.leave)
        area.connect("button-press-event", self.press)
        area.connect("button-release-event", self.release)
        area.connect("scroll-event", self.scroll)
        area.connect("size-allocate", self.resized)
        win.connect("key-press-event", self.key)
        win.add(area)
        win.connect("realize", self.hide_cursor)
        win.show_all()

    def hide_cursor(self, win):
        self.set_cursor()

    def set_cursor(self):
        # The glade's little pixel cursor, at the same scale as the scene, handed to the
        # compositor as the real pointer. Drawn into the canvas it could only move when a
        # whole frame was repainted, which made the mouse feel laggy.
        gw = self.win.get_window()
        if gw is None:
            return
        scale = max(1, self.view.rect.w // self.view.w)
        img = pygame.transform.scale_by(CURSOR, scale)
        w, h = img.get_size()
        # The sprite is only fully opaque or fully clear, so it is already premultiplied.
        data = bytearray(pygame.image.tobytes(img, "BGRA"))
        surf = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, w, h, w * 4)
        gw.set_cursor(Gdk.Cursor.new_from_surface(gw.get_display(), surf, 0, 0))

    def resized(self, area, alloc):
        v = self.view
        v.rect = main.fit(pygame.Rect(0, 0, alloc.width, alloc.height), v.w, v.h)
        self.set_cursor()

    def key(self, win, event):
        """Typing a reply in the Claude panel (the only time this surface takes the keyboard)."""
        panel = self.glade.panel
        if not panel.typing:
            return False
        name = {"Return": "return", "KP_Enter": "return", "Escape": "escape",
                "BackSpace": "backspace"}.get(Gdk.keyval_name(event.keyval) or "", "")
        ch = chr(Gdk.keyval_to_unicode(event.keyval)) if Gdk.keyval_to_unicode(event.keyval) else ""
        panel.key(name, ch)
        return True

    def keyboard(self, wanted):
        """Let this surface take the keyboard when clicked (while the Claude panel is pointed at
        or being typed in), or never (the rest of the time, so it can't keep keys from windows)."""
        mode = GtkLayerShell.KeyboardMode.ON_DEMAND if wanted else GtkLayerShell.KeyboardMode.NONE
        GtkLayerShell.set_keyboard_mode(self.win, mode)
        if wanted and self.glade.panel.typing:
            KEYBOARD.off()  # the glade's steering keys (WASD, Enter, Esc) would swallow the typing
        if wanted and self.glade.panel.typing:
            self.win.present()
            self.took_keys = True
        elif not wanted and getattr(self, "took_keys", False):
            # Handing the keyboard back doesn't give it to any window by itself: his terminal sat
            # there not taking keys until he clicked away and back. So focus the window he was in.
            self.took_keys = False
            if KEYBOARD.window is None and KEYBOARD.last_window:
                KEYBOARD.dispatch("focuswindow", "address:0x" + KEYBOARD.last_window.removeprefix("0x"))

    def motion(self, area, event):
        self.view.pointer = (event.x, event.y)
        return False

    def leave(self, area, event):
        self.view.pointer = None
        # The pointer has left the glade's screen: give the keyboard back at once. (Clicking a
        # window that was already the active one doesn't tell Hyprland to take it back, so the
        # panel's reply box kept the keys and his terminal couldn't be typed in.)
        self.glade.panel.stop_typing()
        if self is self.glade.panel_surface:
            self.keyboard(False)
        return False

    def press(self, area, event):
        if event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS:
            self.view.pointer = (event.x, event.y)
            self.glade.front_raised = True  # its Dex / card / board come forward again
            if not self.glade.panel.hovered(self.view.mouse()):  # (the Claude panel wants plain typing)
                KEYBOARD.clicked()
            self.glade.click(time.monotonic() - self.glade.t0)
        elif event.button == 3 and event.type == Gdk.EventType.BUTTON_PRESS:
            self.view.pointer = (event.x, event.y)
            self.glade.right_click(time.monotonic() - self.glade.t0)
        return True

    def release(self, area, event):
        if event.button == 1:
            self.view.pointer = (event.x, event.y)
            self.glade.release(time.monotonic() - self.glade.t0)
        return True

    def scroll(self, area, event):
        self.view.pointer = (event.x, event.y)
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            dy = event.get_scroll_deltas()[2]
        else:
            dy = {Gdk.ScrollDirection.UP: -1, Gdk.ScrollDirection.DOWN: 1}.get(event.direction, 0)
        if dy and hasattr(self.glade, "scroll"):
            self.glade.scroll(dy)
        return True

    def draw(self, area, cr):
        v = self.view
        cr.set_source_rgb(*(c / 255 for c in main.INK))
        cr.paint()
        r = v.shown()  # always the canvas's top-left corner
        # cairo reads the canvas's own pixels (32-bit, no alpha: the same layout as cairo's
        # RGB24), so nothing is copied; the buffer is let go straight after, so the canvas
        # can be drawn on again.
        buf = v.canvas.get_buffer()
        img = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_RGB24, r.w, r.h, v.canvas.get_pitch())
        cr.translate(v.rect.x, v.rect.y)
        cr.scale(v.rect.w / r.w, v.rect.h / r.h)
        cr.set_source_surface(img, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint()
        cr.set_source_rgb(0, 0, 0)  # (drops cairo's hold on img)
        img.finish()
        del img, buf
        return True


class Front:
    """A panel in front of everything (his ask, 2026-10-27: the stats card, then the Forest Dex,
    the boxes and the Tower's boards too): the glade lives on the
    compositor's bottom layer, under the windows, the bar and the notifications, so while a card
    is open its patch of the picture is shown again in a small window on the overlay layer, right
    where it is. Clicks and pointing there are handed to the glade as if they were on the glade."""

    def __init__(self, glade, surfaces, panel):
        """`panel(glade)`: (the view it is on, its rect on the canvas), or None when it is closed."""
        self.glade, self.surfaces, self.panel = glade, surfaces, panel
        self.win, self.surface, self.box = None, None, None
        self.was_open, self.pressing = False, False

    def make(self, surface):
        win = Gtk.Window()
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "glade-card")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_monitor(win, surface.monitor)
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_exclusive_zone(win, -1)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
        area = Gtk.DrawingArea()
        area.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_PRESS_MASK
                        | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK)
        area.connect("draw", self.draw)
        area.connect("motion-notify-event", self.motion)
        area.connect("enter-notify-event", self.motion)
        area.connect("button-press-event", self.press)
        area.connect("button-release-event", self.release)
        win.add(area)
        self.win, self.area, self.surface = win, area, surface

    def update(self):
        found = self.panel(self.glade)
        if found and not self.was_open:  # it has just opened: bring it forward
            self.glade.front_raised = True
        self.was_open = bool(found)
        if not getattr(self.glade, "front_raised", True):
            found = None  # stepped back behind the windows (a window was picked or dragged over it)
        view, rect = found if found else (None, None)
        surface = next((s for s in self.surfaces if view is not None and s.view is view), None)
        if surface is None or rect is None:
            if self.win is not None and self.win.get_visible():
                self.win.hide()
            return
        if self.win is None or self.surface is not surface:
            if self.win is not None:
                self.win.destroy()
            self.make(surface)
        v = surface.view
        sx, sy = v.rect.w / v.w, v.rect.h / v.h
        r = pygame.Rect(rect).inflate(4, 4).clip(pygame.Rect(0, 0, v.w, v.h))
        box = pygame.Rect(round(v.rect.x + r.x * sx), round(v.rect.y + r.y * sy), round(r.w * sx), round(r.h * sy))
        if box != self.box:
            self.box, self.src = box, r
            GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.LEFT, box.x)
            GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.TOP, box.y)
            self.area.set_size_request(box.w, box.h)
            self.win.resize(box.w, box.h)
        self.src = r
        if not self.win.get_visible():
            self.win.show_all()
            self.view = v
            Surface.set_cursor(self)  # the same little pixel pointer as on the glade
        self.area.queue_draw()

    def motion(self, area, event):
        held = bool(event.get_state() & Gdk.ModifierType.BUTTON1_MASK)
        if held and not self.pressing:  # a window being dragged over it: step back so it can be dropped
            self.glade.front_raised = False
            self.win.hide()
            return True
        return self.surface.motion(area, Shifted(event, self.box))

    def press(self, area, event):
        self.pressing = True
        self.glade.front_raised = True
        return self.surface.press(area, Shifted(event, self.box))

    def release(self, area, event):
        self.pressing = False
        return self.surface.release(area, Shifted(event, self.box))

    def draw(self, area, cr):
        if self.surface is None or self.box is None:
            return True
        v, r = self.surface.view, self.src
        piece = v.canvas.subsurface(r)
        data = bytearray(pygame.image.tobytes(piece, "BGRA"))
        img = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, r.w, r.h, r.w * 4)
        cr.scale(self.box.w / r.w, self.box.h / r.h)
        cr.set_source_surface(img, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint()
        return True


class Shifted:
    """An event from the card's window, moved into the coordinates of the glade's own window."""

    def __init__(self, event, box):
        self.button, self.type = getattr(event, "button", 0), event.type
        self.x, self.y = event.x + (box.x if box else 0), event.y + (box.y if box else 0)


class Keyboard:
    """Letting the keyboard steer the glade.

    A layer-shell surface at the back cannot count on getting the keyboard, so it is
    done with a Hyprland submap called "glade" (see glade.nix): while it is on, the
    arrows, Tab, Enter, Home, Backspace and Esc run `glade-ctl <command>`, which
    writes the command into a pipe this reads. It goes on with Super+Home or a click
    on the glade while no window has the focus, and off again with Esc, as soon as a
    window takes the focus, when an app is opened, or after a few idle minutes —
    so it can never keep those keys from a window."""

    IDLE = 180

    def __init__(self):
        self.glade = None
        self.window = None  # the focused window's address, if any
        self.last_window = None  # the last window that had it (the panel gives the keys back to it)
        self.used = time.monotonic()
        self.sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        self.surfaces = []  # set by run(): the glade's surfaces, to know which a game covers
        self.fs_pending = False
        runtime = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
        self.pipe = os.path.join(runtime, "glade.ctl")  # what glade-ctl writes to (the desktop's)
        self.game_pipe = os.path.join(runtime, "glade-game.ctl")  # the game's, passed on by the desktop

    def start(self, glade, pipe=None):
        self.glade = glade
        if pipe:
            self.pipe = pipe
        self.submap = ""
        glade.on_launch = self.off
        # the moon: while it listens, letters go to the glade ("glademoon" submap)
        glade.on_listen = lambda: self.dispatch("submap", "glademoon")
        glade.on_heard = self.off
        if not self.sig:
            return
        self.off()  # in case a previous glade left it on
        try:
            out = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True, timeout=3).stdout
            self.window = self.last_window = re.search(r'"address": "(0x[0-9a-f]+)"', out).group(1)
        except (OSError, subprocess.SubprocessError, AttributeError):
            self.window = None
        try:
            if os.path.exists(self.pipe) and not os.path.isfile(self.pipe):
                os.unlink(self.pipe)
            os.mkfifo(self.pipe, 0o600)
        except FileExistsError:
            pass
        fd = os.open(self.pipe, os.O_RDONLY | os.O_NONBLOCK)
        os.open(self.pipe, os.O_WRONLY | os.O_NONBLOCK)  # held open so the pipe never reads as closed
        GLib.io_add_watch(fd, GLib.IO_IN, self.read)
        threading.Thread(target=self.events, daemon=True).start()
        GLib.timeout_add_seconds(1, self.idle)

    def dispatch(self, *args):
        try:
            subprocess.Popen(["hyprctl", "dispatch", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

    def on(self):
        self.used = time.monotonic()
        self.dispatch("submap", "glade")

    def off(self):
        if self.sig:
            self.dispatch("submap", "reset")

    def clicked(self):
        if self.sig and self.window is None and not self.glade.keys_on:
            self.on()

    def idle(self):
        if self.glade.keys_on and time.monotonic() - self.used > self.IDLE:
            self.off()
        t = time.monotonic() - self.glade.t0
        listener = getattr(self.glade, "listener", None)  # (the game's)
        if self.submap == "glademoon" and (listener is None or not listener.listening(t)):
            self.off()  # the moon stopped listening: the letters are the windows' again
        return True

    def read(self, fd, cond):
        try:
            data = os.read(fd, 4096).decode(errors="replace")
        except BlockingIOError:
            return True
        if getattr(self.glade, "paused", lambda: False)():  # the game is open: it is the game's
            try:
                out = os.open(self.game_pipe, os.O_WRONLY | os.O_NONBLOCK)
                os.write(out, data.encode())
                os.close(out)
            except OSError:
                pass
            return True
        for cmd in data.split():
            if cmd == "lower":  # the dock brought a window up: the Dex / card / board step back
                self.glade.front_raised = False
            elif cmd.startswith("key-") and len(cmd) == 5:
                self.glade.typed(cmd[4], time.monotonic() - self.glade.t0)
            elif cmd == "keys":
                self.window = None  # Super+Home has just cleared the windows away
                self.on()
            elif self.glade.keys_on:
                self.used = time.monotonic()
                self.glade.key(cmd, time.monotonic() - self.glade.t0)
        return True

    def events(self):
        """Follow Hyprland's event socket: which submap is on, and which window has focus."""
        path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "hypr", self.sig, ".socket2.sock")
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.connect(path)
                    buf = b""
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        buf += chunk
                        *lines, buf = buf.split(b"\n")
                        for line in lines:
                            GLib.idle_add(self.event, line.decode(errors="replace"))
            except OSError:
                pass
            time.sleep(2)

    def event(self, line):
        name, _, data = line.partition(">>")
        if name == "submap":
            self.submap = data
            self.glade.keys_on = data == "glade"
            if not self.glade.keys_on:
                self.glade.picked = None
        elif name == "activewindowv2":
            self.window = data if re.fullmatch(r"(0x)?[0-9a-f]+", data) else None
            self.last_window = self.window or self.last_window
            if self.window and self.submap in ("glade", "glademoon"):
                self.off()  # a window has the focus: the keys are its again
            if self.window:  # (and the Claude panel stops typing; what he typed stays in the box)
                self.glade.panel.stop_typing()
                self.glade.front_raised = False  # a window has the focus: it goes in front of the Dex
                self.glade.window_focused()  # (the desktop's peeks close)
        if name in FULLSCREEN_EVENTS and not self.fs_pending:
            self.fs_pending = True  # a burst of events: look once, a moment later
            GLib.timeout_add(250, self.check_fullscreen)
        return False

    def check_fullscreen(self):
        """Which monitors a full-screen window fills right now (hiding.py): those surfaces
        are not drawn, and after a while the animals hide."""
        self.fs_pending = False
        try:
            mons = json.loads(subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, timeout=3).stdout)
            clients = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, timeout=3).stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return False
        full, hid = set(), set()
        for m in mons:
            ws = m.get("activeWorkspace", {}).get("id")
            here = [c for c in clients if c.get("workspace", {}).get("id") == ws and not c.get("hidden")
                    and c.get("mapped", True)]
            if any(c.get("fullscreen", 0) >= 2 and not not_a_game(c) for c in here):
                full.add((m.get("x"), m.get("y")))
            if covers(m, here):
                hid.add((m.get("x"), m.get("y")))
        covered, unseen = [], []
        for s in self.surfaces:
            g = s.monitor.get_geometry()
            if (g.x, g.y) in full:
                covered.append(s.view)
            if (g.x, g.y) in hid:
                unseen.append(s.view)
        self.glade.set_covered(covered)
        self.glade.set_unseen(unseen)
        return False


def covers(mon, clients):
    """Whether these windows hide the whole monitor (a grid of points, every one under a window)."""
    scale = mon.get("scale", 1.0) or 1.0
    x0, y0 = mon.get("x", 0), mon.get("y", 0)
    w, h = mon.get("width", 0) / scale, mon.get("height", 0) / scale
    if not clients or w <= 0 or h <= 0:
        return False
    if any(c.get("fullscreen", 0) >= 1 for c in clients):
        return True
    rects = [(c["at"][0], c["at"][1], c["at"][0] + c["size"][0], c["at"][1] + c["size"][1])
             for c in clients if c.get("at") and c.get("size")]
    n = 24
    for i in range(n + 1):
        for j in range(n + 1):
            px, py = x0 + 2 + (w - 4) * i / n, y0 + 2 + (h - 4) * j / n
            if not any(a <= px < c and b <= py < d for a, b, c, d in rects):
                return False
    return True


# full-screen windows that are not games: the glade keeps going behind them (his rule, 2026-10-27)
NOT_GAMES = ("discord", "vesktop", "webcord")


def not_a_game(client):
    name = (client.get("class", "") + " " + client.get("initialClass", "")).lower()
    return any(n in name for n in NOT_GAMES)


# what can make a window full screen, or take one away
FULLSCREEN_EVENTS = {"fullscreen", "workspace", "workspacev2", "focusedmon", "focusedmonv2", "openwindow",
                     "closewindow", "movewindow", "movewindowv2", "activespecial", "monitoradded",
                     "monitorremoved"}

KEYBOARD = Keyboard()


def monitors():
    display = Gdk.Display.get_default()
    mons = [display.get_monitor(i) for i in range(display.get_n_monitors())]
    # main = top-left of the layout, then the rest top-to-bottom, left-to-right
    def key(m):
        g = m.get_geometry()
        return ((g.x, g.y) != (0, 0), g.y, g.x)
    return sorted(mons, key=key)


def run(make):
    """`make`: desktop.Desktop or game.Game."""
    pygame.init()
    pygame.display.set_mode((1, 1))
    mons = monitors()
    g0 = mons[0].get_geometry()
    lower = None
    if len(mons) > 1:
        g1 = mons[1].get_geometry()
        lower = pygame.Rect(0, 0, g1.width, g1.height)
    glade = make(None, main.fit(pygame.Rect(0, 0, g0.width, g0.height), W, H), lower)
    is_game = hasattr(glade, "rest")
    glade.pausable = True
    glade.quit = Gtk.main_quit
    KEYBOARD.start(glade, KEYBOARD.game_pipe if is_game else None)
    surfaces = [Surface(glade, glade.top, mons[0])]
    if glade.bottom:
        surfaces.append(Surface(glade, glade.bottom, mons[1]))
    KEYBOARD.surfaces = surfaces
    if KEYBOARD.sig:
        KEYBOARD.check_fullscreen()  # a game may already be full screen
        # windows moved or resized send no event: look again every few seconds too
        GLib.timeout_add_seconds(3, lambda: KEYBOARD.check_fullscreen() or True)
    panel_surface = surfaces[-1]  # the Claude panel lives on the lower screen (or the only one)
    glade.panel.on_typing = panel_surface.keyboard
    glade.panel_surface = panel_surface

    # the stats card (the desktop's too), the Dex and the boards, in front of the windows
    fronts = [Front(glade, surfaces, lambda g: (getattr(g.card.view, "base", g.card.view), g.card.rect) if g.card is not None else None)]
    if is_game:
        fronts += [Front(glade, surfaces, lambda g: (g.top, g.dex.rect) if g.dex is not None else None),
                  Front(glade, surfaces, lambda g: (g.top, g.board.rect) if g.board is not None else None)]
    hidden, shown, calm_skip = [False], [False], [False]
    last = [time.monotonic()]
    seen = set()  # errors already written to the log

    def tick():
        """One frame. A mistake in it is logged (once) and the next frame tries again: an
        error that escaped here would stop the timer, and the glade would freeze for good."""
        try:
            frame()
        except Exception as e:
            key = (type(e).__name__, str(e))
            if key not in seen:
                seen.add(key)
                traceback.print_exc()
        return True

    def frame():
        now = time.monotonic()
        if glade.calm():  # calm (main.py): every other frame is skipped
            calm_skip[0] = not calm_skip[0]
            if calm_skip[0]:
                return
        elapsed = now - last[0]
        dt, last[0] = min(0.1, elapsed), now
        if getattr(glade, "paused", lambda: False)():  # the desktop, while the game is open
            if not hidden[0]:
                hidden[0] = True
                for s in surfaces:
                    s.win.hide()
            return
        if hidden[0]:  # the game has closed: back it comes
            hidden[0] = False
            last[0] = now
            for s in surfaces:
                s.win.show_all()
                s.set_cursor()
            return
        if getattr(glade, "still", lambda: False)() and not glade.busy():  # Superfast (desktop.py): the picture stands still
            # (a storm or animals hiding play to the end first, glade.busy)
            if now - glade.poked > 1.5:
                glade.t0 += elapsed  # time stops, so nothing moves on (a click lets boards open)
            dt = 0.0
            if not glade.still_frame(now):
                return
        glade.render(dt)
        if not getattr(glade, "running", True):
            return
        for s in surfaces:
            if not glade.hidden(s.view):  # under a full-screen game or windows: no need to show it
                s.area.queue_draw()
        if is_game and not shown[0]:  # the game's first frame is up: the desktop can step aside
            shown[0] = True
            import world
            world.mark_ready()
        for front in fronts:
            front.update()
        loading.between_frames(now + 1 / FPS)  # the far places load in the time left over

    GLib.timeout_add(1000 // FPS, tick)
    Gtk.main()
