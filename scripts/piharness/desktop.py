"""Native Windows control center. All Tk calls run on the main thread."""
from pathlib import Path
from queue import Empty, Queue
from threading import Event
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from . import tasks, maintenance, sessions, config, desktop_runtime as backend
from .i18n import translate
from .knowledge import Library
from .view_launch import LaunchPage
from .view_library import LibraryPage
from .view_services import ServicesPage
from .view_records import RecordsPage
from .widgets import INK, MUTED, BG, WHITE, NAV, ACTIVE, TEAL, MINT, FONT, LINE, label, button, row, TextViews


class Center(LaunchPage, LibraryPage, ServicesPage, RecordsPage, TextViews, tk.Tk):
    def __init__(self, monitor=True):
        super().__init__()
        self.geometry(f"1160x{max(720, min(760, self.winfo_screenheight() - 80))}")
        self.minsize(990, 720)
        self.configure(bg=BG)
        self.option_add("*TCombobox*Listbox.font", (FONT, 10))
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Treeview", font=(FONT, 10), rowheight=30, foreground=INK, borderwidth=0)
        style.configure("Treeview.Heading", font=(FONT, 9, "bold"), background=BG, foreground=MUTED, relief="flat")
        style.map("Treeview", background=[("selected", "#d3f3eb")], foreground=[("selected", INK)])
        for kind in ("TCombobox", "TEntry"):
            style.configure(kind, padding=(9, 4), arrowsize=16, bordercolor=LINE, lightcolor=WHITE,
                            darkcolor=WHITE, background=WHITE, arrowcolor=MUTED, foreground=INK)
            style.map(kind, bordercolor=[("focus", TEAL), ("active", "#8ab6b1")])
        style.map("TCombobox", fieldbackground=[("readonly", WHITE)], foreground=[("readonly", INK)],
                  selectbackground=[("readonly", WHITE)], selectforeground=[("readonly", INK)])
        style.configure("TCheckbutton", font=(FONT, 10), foreground=MUTED, background=WHITE)
        style.configure("TMenubutton", font=(FONT, 10), padding=(10, 6), background=BG, relief="flat")
        self.prefs = backend.settings()
        self.protocol("WM_DELETE_WINDOW", self.close_center)
        self.cancel = Event()
        self.events = Queue()
        self.busy = set()
        self.workspace = Path(os.getenv("PIHARNESS_WORKSPACE") or self.prefs.get("workspace") or config.ROOT)
        if not self.workspace.is_dir():
            self.workspace = config.ROOT
        self.library = Library(config.pi_data_dir(self.workspace))
        self.generation = 0
        self.children_running = []
        self.language = "en" if self.prefs.get("language") == "en" else "zh"
        self.history = []
        self.snapshot = None
        self.status = tk.StringVar()
        self.auto_refresh = tk.BooleanVar(value=self.prefs.get("auto_refresh") == "1")
        self.auto_update = tk.BooleanVar(value=self.prefs.get("auto_update") == "1")
        self.build_views(0)
        if monitor and self.auto_update.get():
            self.submit("update", maintenance.check_updates, self.notify_update)
        self.drain_timer = self.after(80, self.drain)
        self.monitor_timer = self.after(50, self.poll_status) if monitor else None
        self.refresh_timer = self.after(60000, self.refresh_registered) if monitor else None

    def destroy(self):
        for timer in (self.drain_timer, self.monitor_timer, self.refresh_timer):
            if timer:
                self.after_cancel(timer)
        super().destroy()

    def tr(self, message, *args):
        return translate(self.language, message, *args)

    def toggle_language(self):
        if self.busy - {"monitor"}:
            self.status.set(self.tr("正在处理中，请稍候…"))
            return
        query = self.query.get()
        old = self.language
        self.language = "zh" if old == "en" else "en"
        try:
            self.remember()
        except OSError as exc:
            self.language = old
            messagebox.showerror(self.tr("操作失败"), str(exc), parent=self)
            return
        self.rebuild_model = self.current_model
        for widget in (self.sidebar, self.content):
            widget.destroy()
        self.build_views(self.current)
        self.query.insert(0, query)

    def build_views(self, page_index):
        self.title(self.tr("PiHarness  ·  本地 AI 控制中心"))
        self.pages, self.nav, self.meters, self.listeners = [], [], {}, {}
        self.sidebar = side = tk.Frame(self, bg=NAV, width=206)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = row(side, pady=(25, 4), padx=22)
        icon = tk.Canvas(brand, width=32, height=35, highlightthickness=0, bg=NAV)
        icon.pack(side="left")
        for x, h in [(3, 10), (10, 22), (17, 29), (24, 15)]:
            icon.create_line(x, 18-h/2, x, 18+h/2, fill=MINT, width=4, capstyle="round")
        label(brand, "PiHarness", 16, WHITE, True).pack(side="left", padx=4)
        label(side, "CONTROL CENTER", 9, "#8aa4bc", True).pack(fill="x", padx=26, pady=(0, 32))
        self.content = body = tk.Frame(self, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)
        top = row(body, pady=(0, 14))
        self.heading = label(top, size=18, bold=True)
        self.heading.pack(side="left")
        button(top, self.tr("切换目录"), self.switch).pack(side="right")
        button(top, self.tr("会话管理"), lambda: sessions.open_manager(self)).pack(side="right", padx=6)
        self.location = label(top, size=10, color=MUTED)
        self.location.pack(side="right", padx=12)
        self.location.configure(text=self.short_path())
        label(body, textvariable=self.status, size=9, color=TEAL).pack(side="bottom", fill="x", pady=(5, 0))
        self.names = [self.tr("模型启动"), self.tr("本地知识库"), self.tr("服务与诊断"), self.tr("性能记录")]
        for n, (name, symbol) in enumerate(zip(self.names, ("\ue768", "\ue8f1", "\ue713", "\ue9d2"))):
            item = row(side, padx=13, pady=3)
            glyph = tk.Label(item, text=symbol, font=("Segoe MDL2 Assets", 13), cursor="hand2", padx=13)
            glyph.pack(side="left", fill="y")
            btn = tk.Button(item, text=name, font=(FONT, 11, "bold"), cursor="hand2",
                            anchor="w", bd=0, relief="flat", pady=11, activebackground=ACTIVE,
                            activeforeground=MINT, command=lambda index=n: self.show(index))
            btn.pack(fill="x", expand=True)
            glyph.bind("<Button-1>", lambda _, control=btn: control.invoke())
            self.nav.append((glyph, btn))
            self.pages.append(tk.Frame(body, bg=BG))
        modes = ("只读", "自动", "完全信任") if self.language == "zh" else ("Read Only", "Auto", "Full Access")
        self.permission = ttk.Combobox(side, values=modes, state="readonly", width=15)
        self.permission.pack(fill="x", padx=22, pady=(12, 0))
        self.permission.bind("<<ComboboxSelected>>", self.change_permission)
        self.sync_permission()
        label(side, "新会话权限" if self.language == "zh" else "New session access",
              9, "#cee1ee").pack(fill="x", padx=24, pady=(3, 0))
        switch = tk.Button(side, text="English  /  ZH" if self.language == "en" else "中文  /  English",
                           font=(FONT, 10), bg=ACTIVE, fg="#cee1ee", bd=0, pady=8,
                           activebackground=MINT, activeforeground=NAV, cursor="hand2", command=self.toggle_language)
        switch.pack(side="bottom", fill="x", padx=22, pady=(0, 22))
        stats = tk.Frame(side, bg=NAV)
        stats.pack(side="bottom", fill="x", padx=24, pady=20)
        tk.Frame(stats, height=1, bg=ACTIVE).pack(fill="x", pady=(0, 20))
        label(stats, self.tr("系统资源   /   已用"), 9, "#91afbe", True).pack(fill="x")
        for key, title in [("gpu", self.tr("GPU 显存")), ("ram", self.tr("系统内存"))]:
            label(stats, title, 10, WHITE, True).pack(fill="x", pady=(16, 6))
            bar = tk.Canvas(stats, height=5, width=158, highlightthickness=0, bg=ACTIVE)
            bar.pack(fill="x")
            value = label(stats, self.tr("检测中…"), 9, "#b6cedb")
            value.pack(fill="x", pady=4)
            self.meters[key] = (bar, value)
        self.build_launch()
        self.build_library()
        self.build_services()
        self.build_records()
        self.show(page_index)
        if self.snapshot:
            self.update_status(self.snapshot)

    def close_center(self):
        if "library" in self.busy:
            self.status.set(self.tr("知识库操作完成后即可关闭窗口"))
            return
        self.destroy()

    def short_path(self):
        path = str(self.workspace)
        return self.tr("工作区    ") + (path if len(path) <= 26 else "…" + path[-25:])

    def switch(self):
        if "library" in self.busy:
            return self.status.set(self.tr("请等待当前文档操作完成"))
        path = filedialog.askdirectory(initialdir=self.workspace, title=self.tr("切换目录"), mustexist=True)
        if not path:
            return
        self.workspace = Path(path).resolve()
        self.library = Library(config.pi_data_dir(self.workspace))
        self.generation += 1
        self.location.configure(text=self.short_path())
        self.query.delete(0, "end")
        self.clear_results()
        self.docs.delete(*self.docs.get_children())
        self.remember()
        self.show(self.current)
        self.status.set(self.tr("已切换工作区。新启动的 Pi 会话将使用此目录。"))

    def show(self, index):
        self.status.set(self.tr("就绪"))
        self.current = index
        for n, page in enumerate(self.pages):
            page.pack_forget()
            for item in self.nav[n]:
                item.configure(bg=ACTIVE if n == index else NAV, fg=MINT if n == index else "#c2d1da")
        self.heading.configure(text=self.names[index])
        self.pages[index].pack(fill="both", expand=True)
        if index == 1:
            self.load_docs()
        elif index == 3:
            self.records()

    def submit(self, key, work, done, notice=""):
        if key in self.busy:
            if notice:
                self.status.set(self.tr("正在处理中，请稍候…"))
            return
        if key == "library":
            self.cancel.clear()
        self.busy.add(key)
        if notice:
            self.status.set(notice)
        tasks.start(self.events, key, work, done, retries=int(key in {"monitor", "update", "diagnose"}))

    permission_modes = ("readonly", "auto", "full")

    def sync_permission(self):
        try:
            mode = (config.LOCAL / "permission-mode").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            mode = "auto"
        index = self.permission_modes.index(mode) if mode in self.permission_modes else 1
        if self.permission.current() != index:
            self.permission.current(index)

    def change_permission(self, _event):
        mode = self.permission_modes[self.permission.current()]
        if mode == "full" and not messagebox.askyesno(
                "Full Access",
                "所有新会话将允许所有目录写入及高风险命令，不再审批。继续？" if self.language == "zh"
                else "Allow writes anywhere and high-risk commands without approval in all new sessions?",
                parent=self):
            self.sync_permission()
            return
        try:
            config.atomic_write(config.LOCAL / "permission-mode", (mode + "\n").encode())
        except OSError as exc:
            messagebox.showerror(self.tr("操作失败"), str(exc), parent=self)
        self.sync_permission()

    def drain(self):
        try:
            while True:
                key, done, value, error = self.events.get_nowait()
                if key == "progress":
                    done(value)
                    continue
                self.busy.discard(key)
                if isinstance(error, InterruptedError):
                    self.status.set(self.tr("任务已取消"))
                    continue
                if error:
                    self.status.set(self.tr(str(error))[:90])
                    if key != "monitor":
                        messagebox.showerror(self.tr("操作失败"), self.tr(str(error)), parent=self)
                else:
                    done(value)
        except Empty:
            pass
        finally:
            self.drain_timer = self.after(80, self.drain)
