"""Shared layout primitives for the native control center."""
import tkinter as tk
from tkinter import ttk

INK, MUTED, BG, WHITE = "#142738", "#506579", "#f3f6f9", "#ffffff"
NAV, ACTIVE, TEAL, MINT = "#101f2e", "#1d3946", "#007868", "#6ee8cf"
LINE = "#dae3eb"
FONT = "Microsoft YaHei UI"


def label(parent, text="", size=10, color=INK, bold=False, **kw):
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                    font=(FONT, size, "bold" if bold else "normal"), anchor="w", **kw)


def button(parent, title, action, primary=False):
    normal = TEAL if primary else "#eaf0f5"
    hover = "#006353" if primary else "#dce8f0"
    btn = tk.Button(parent, text=title, command=action, font=(FONT, 10, "bold" if primary else "normal"),
                    relief="flat", bd=0, bg=normal, fg=WHITE if primary else INK, disabledforeground=MUTED,
                    activebackground=hover, activeforeground=WHITE if primary else INK,
                    cursor="hand2", padx=14, pady=6)
    btn.bind("<Enter>", lambda _: btn.configure(bg=hover if btn["state"] == "normal" else normal))
    btn.bind("<Leave>", lambda _: btn.configure(bg=normal))
    return btn


def row(parent, **pack):
    frame = tk.Frame(parent, bg=parent["bg"])
    frame.pack(fill="x", **pack)
    return frame


def card(parent, **pack):
    frame = tk.Frame(parent, bg=WHITE, padx=20, pady=14, highlightthickness=1, highlightbackground=LINE)
    frame.pack(**pack)
    return frame


def field(parent, title, values=None):
    label(parent, title, 10, MUTED).pack(fill="x", pady=(0, 5))
    if values is None:
        widget = ttk.Entry(parent, font=(FONT, 10))
    else:
        widget = ttk.Combobox(parent, values=list(values), state="readonly", font=(FONT, 10))
    widget.pack(fill="x", ipady=4)
    return widget


def table(parent, columns, height):
    holder = row(parent, pady=(8, 4))
    view = ttk.Treeview(holder, columns=list(columns), show="headings", height=height, selectmode="browse")
    bar = ttk.Scrollbar(holder, command=view.yview)
    view.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    view.pack(fill="x", expand=True)
    for title, width in columns.items():
        view.heading(title, text=title, anchor="w")
        view.column(title, width=width, minwidth=50, anchor="w")
    return view


class TextViews:
    def text_box(self, parent):
        box = tk.Frame(parent, bg=BG)
        box.pack(fill="both", expand=True)
        text = tk.Text(box, height=3, font=(FONT, 10), wrap="word", bg=BG, fg=INK,
                       padx=13, pady=10, relief="flat", bd=0, spacing2=3, state="disabled")
        bar = ttk.Scrollbar(box, command=text.yview)
        bar.pack(side="right", fill="y")
        text.configure(yscrollcommand=bar.set)
        text.tag_configure("ref", font=(FONT, 10, "bold"), foreground=TEAL, spacing3=7)
        text.pack(fill="both", expand=True)
        return text

    @staticmethod
    def display(widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.configure(state="disabled")
