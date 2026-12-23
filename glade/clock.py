"""A little digital clock in the lower screen's bottom-right corner (his ask, 2026-12-23).

His picks: just the digits, glowing softly like the moss and fireflies (no board behind
them), 12-hour time with seconds ("3:45:07 PM"). Desktop only (desktop.Desktop.above).
The picture is made once a second and reused for every frame in between.
"""

import math
import time

import pygame

from main import font_path

INK = (214, 255, 236)    # the digits: pale moss-light
GLOW = (70, 230, 190)    # the halo around them: the glowing moss's teal
SIZE = 22                # Departure Mono is drawn at 11; twice that stays crisp
MARGIN = 10


class Clock:
    def __init__(self):
        path = font_path()
        self.font = pygame.font.Font(path, SIZE) if path else pygame.font.Font(None, SIZE + 8)
        self.shown, self.img = None, None

    def picture(self, text):
        """The digits, and their halo: a blurred teal copy that is added onto the ground as light."""
        core = self.font.render(text, False, INK)
        pad = 8
        size = (core.get_width() + pad * 2, core.get_height() + pad * 2)
        halo = pygame.Surface(size)  # black is no light at all
        halo.blit(self.font.render(text, False, GLOW), (pad, pad))
        for k in (6, 3):  # shrunk and grown back, so it blurs like moss-light
            small = pygame.transform.smoothscale(halo, (max(1, size[0] // k), max(1, size[1] // k)))
            halo.blit(pygame.transform.smoothscale(small, size), (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        return core, halo, pad

    def draw(self, s, view, t):
        text = time.strftime("%I:%M:%S %p").lstrip("0")
        if text != self.shown:
            self.shown, self.img = text, self.picture(text)
        core, halo, pad = self.img
        x, y = view.w - halo.get_width() - MARGIN + pad, view.h - halo.get_height() - MARGIN + pad
        k = int(255 * (0.75 + 0.25 * math.sin(t * 1.3)))  # the halo breathes, slowly
        lit = halo.copy()
        lit.fill((k, k, k), special_flags=pygame.BLEND_RGB_MULT)
        s.blit(lit, (x - pad, y - pad), special_flags=pygame.BLEND_RGB_ADD)
        s.blit(core, (x, y))
