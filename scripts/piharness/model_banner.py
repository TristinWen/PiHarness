"""Selected model summary. Draw the backdrop only when the window is resized."""
from math import pi, sin
import tkinter as tk
from tkinter import font

from . import models
from .widgets import FONT, MINT, WHITE


def display_name(path):
    if models.is_bonsai_25_27b(path):
        return "Bonsai 2.5 27B"
    if models.is_bonsai_2_27b(path):
        return "Bonsai 2 27B"
    if models.model_family(path) == "ornith159b":
        return "Ornith 1.5 9B"
    return path.stem


class ModelBanner(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, height=138, width=1, bg="#102d3b", highlightthickness=0)
        self.heading = font.Font(self, family=FONT, size=22, weight="bold")
        self.small = font.Font(self, family=FONT, size=10)
        self.caption = self.create_text(25, 25, anchor="w", fill=MINT, font=(FONT, 10, "bold"))
        self.title = self.create_text(24, 66, anchor="w", fill=WHITE, font=self.heading)
        self.detail = self.create_text(25, 108, anchor="w", fill="#c5e0e5", font=self.small)
        self.name = self.details = ""
        self.bind("<Configure>", self._draw)

    def update_model(self, caption, name, detail):
        self.name, self.details = name, detail
        self.itemconfigure(self.caption, text=caption)
        self._fit_title()

    def _fit_title(self):
        limit = max(300, self.winfo_width() * .54)
        for item, style, full in ((self.title, self.heading, self.name), (self.detail, self.small, self.details)):
            text = full
            if style.measure(text) > limit:
                left, right = 0, len(full) // 2
                while left < right:
                    n = (left + right + 1) // 2
                    if style.measure(full[:n] + "…" + full[-n:]) <= limit:
                        left = n
                    else:
                        right = n - 1
                text = full[:left] + "…" + full[-left:]
            self.itemconfigure(item, text=text)

    def _draw(self, event):
        self._fit_title()
        width, height = event.width, event.height
        self.delete("wave")
        # A static fan of contour lines continues the waveform in the app mark.
        for i in range(32):
            t = i / 31
            points = []
            for j in range(47):
                x = j / 46
                y = .55 + .52*t + .37*sin(x*2.8*pi + t*3.1 + 1.3) - .35*x + .8*(1-x)**5
                points.extend((width * (.52 + .5*x), height*y))
            c = int(58 + 164 * (1 - t))
            self.create_line(*points, smooth=True, fill=f"#{c//3:02x}{c:02x}{int(38+c*.76):02x}", tags="wave")
        self.tag_lower("wave")
