"""The demo's pretend top bar and dock (his ask, 2026-12-24: "make sure it show my top hyperland bar and
dock"). On his computer those are Waybar and glade-dock (nixos-config, desktops/glade); in the demo
window (desktop.window, main.DEMO) they are only drawn, in the same night-and-carved-wood look, with the
Glade's own little app pictures (main.ICONS) instead of real logos. Clicking them does nothing.

Drawn straight onto the window after the two screens, at the window's own size: the bar along the top of
the top screen (40 of its 1080 pixels on his monitor), the dock at the bottom middle of the lower one
(590 x 73 of its 1600 x 900).
"""

import time

import pygame

import main

NIGHT = (17, 13, 38)
BOARD = (66, 42, 78)
INK = (24, 14, 34)
TEXT = (255, 238, 214)
MOSS = (110, 255, 190)
VIOLET = (186, 140, 255)
AMBER = (255, 196, 120)
PINK = (255, 172, 228)
CYAN = (110, 226, 255)

LEFT = [("Glade", MOSS), ("Apps", VIOLET), ("Games", AMBER)]
DOCK = ["terminal", "files", "browser", "discord", "music", "games", "code"]
OPEN = {"terminal", "browser"}  # a dot under these, as if they were open


class Chrome:
    def __init__(self):
        self.fonts = {}
        self.icons = {}
        self.bar = self.dock = pygame.Rect(0, 0, 0, 0)

    def font(self, size):
        if size not in self.fonts:
            self.fonts[size] = pygame.font.Font(main.font_path(), size)
        return self.fonts[size]

    def icon(self, key, size):
        if (key, size) not in self.icons:
            pic = main.ICONS.get(key)
            self.icons[key, size] = pygame.transform.scale(pic, (size, round(size * 14 / 16))) if pic else None
        return self.icons[key, size]

    def covers(self, pos):
        return self.bar.collidepoint(pos) or self.dock.collidepoint(pos)

    def pill(self, s, rect, text, color, f):
        pygame.draw.rect(s, BOARD, rect, border_radius=max(2, rect.h // 4))
        pygame.draw.rect(s, color, rect, max(1, rect.h // 14), border_radius=max(2, rect.h // 4))
        t = f.render(text, True, TEXT)
        s.blit(t, t.get_rect(center=rect.center))

    def draw(self, s, top, lower):
        k = top.h / 1080
        bh = max(14, round(40 * k))
        self.bar = pygame.Rect(top.x, top.y, top.w, bh)
        s.fill(NIGHT, self.bar)
        pygame.draw.line(s, (68, 147, 123), (top.x, top.y + bh - 1), (top.right - 1, top.y + bh - 1))
        f = self.font(max(8, round(bh * 0.42)))
        pad, gap, ph = round(bh * 0.25), round(bh * 0.25), bh - round(bh * 0.25) * 2
        x = top.x + pad
        for text, color in LEFT:  # Glade, Apps, Games
            w = f.size(text)[0] + ph * 2
            self.pill(s, pygame.Rect(x, top.y + pad, w, ph), text, color, f)
            x += w + gap
        right = ["Power", time.strftime("%a %d %b  %I:%M %p"), "Wi-Fi", "Vol 75%"]
        colors = [PINK, CYAN, MOSS, VIOLET]
        x = top.right - pad
        for text, color in zip(right, colors):
            w = f.size(text)[0] + ph
            x -= w
            self.pill(s, pygame.Rect(x, top.y + pad, w, ph), text, color, f)
            x -= gap

        if lower is None:
            return
        k = lower.w / 1600
        dw, dh = round(590 * k), round(73 * k)
        self.dock = pygame.Rect(lower.centerx - dw // 2, lower.bottom - dh - round(4 * k), dw, dh)
        panel = pygame.Surface(self.dock.size, pygame.SRCALPHA)
        pygame.draw.rect(panel, (*NIGHT, 215), panel.get_rect(), border_radius=max(3, dh // 6))
        pygame.draw.rect(panel, (*BOARD, 255), panel.get_rect(), max(1, dh // 30), border_radius=max(3, dh // 6))
        s.blit(panel, self.dock.topleft)
        size = round(dh * 0.55)
        step = dw / len(DOCK)
        for i, key in enumerate(DOCK):
            pic = self.icon(key, size)
            cx = round(self.dock.x + step * (i + 0.5))
            if pic:
                s.blit(pic, pic.get_rect(center=(cx, self.dock.y + round(dh * 0.44))))
            if key in OPEN:
                d = max(2, round(dh * 0.07))
                s.fill(MOSS, (cx - d // 2, self.dock.bottom - round(dh * 0.16), d, d))
