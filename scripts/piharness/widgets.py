"""Shared layout primitives for the native control center."""
import tkinter as tk
from tkinter import ttk

INK, MUTED, BG, WHITE = "#142639", "#55697b", "#f1f5f8", "#ffffff"
NAV, ACTIVE, TEAL, MINT = "#102333", "#244052", "#007969", "#72e3c4"
FONT = "Microsoft YaHei UI"


def label(parent, text="", size=10, color=INK, bold=False, **kw):
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                    font=(FONT, size, "bold" if bold else "normal"), anchor="w", **kw)


def button(parent, title, action, primary=False):
    return tk.Button(parent, text=title, command=action, font=(FONT, 10, "bold"),
                     relief="flat", bd=0, bg=TEAL if primary else "#e7eef3", fg=WHITE if primary else INK,
                     activebackground="#bde9df", activeforeground=INK, cursor="hand2", padx=15, pady=7)


def row(parent, **pack):
    frame = tk.Frame(parent, bg=parent["bg"])
    frame.pack(fill="x", **pack)
    return frame


def card(parent, **pack):
    frame = tk.Frame(parent, bg=WHITE, padx=22, pady=17, highlightthickness=1, highlightbackground="#dce5eb")
    frame.pack(**pack)
    return frame


def field(parent, title, values=None):
    label(parent, title, 10, MUTED).pack(fill="x", pady=(0, 5))
    if values is None:
        widget = ttk.Entry(parent, font=(FONT, 11))
    else:
        widget = ttk.Combobox(parent, values=list(values), state="readonly", font=(FONT, 11))
    widget.pack(fill="x", ipady=5)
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
