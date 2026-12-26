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
from .widgets import INK, MUTED, BG, WHITE, NAV, ACTIVE, TEAL, MINT, FONT, label, button, row, TextViews


class Center(LaunchPage, LibraryPage, ServicesPage, RecordsPage, TextViews, tk.Tk):
    def __init__(self, monitor=True):
        super().__init__()
        self.geometry(f"1120x{max(720, min(770, self.winfo_screenheight() - 80))}")
        self.minsize(990, 720)
        self.configure(bg=BG)
        self.option_add("*TCombobox*Listbox.font", (FONT, 10))
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Treeview", font=(FONT, 10), rowheight=30, foreground=INK, borderwidth=0)
        style.configure("Treeview.Heading", font=(FONT, 9, "bold"), background=BG, foreground=MUTED, relief="flat")
        style.map("Treeview", background=[("selected", "#d3f3eb")], foreground=[("selected", INK)])
        style.configure("TCombobox", padding=3, arrowsize=16, bordercolor="#cbd8e1")
        style.map("TCombobox", fieldbackground=[("readonly", WHITE)], foreground=[("readonly", INK)])
        style.configure("TEntry", padding=4, bordercolor="#cbd8e1")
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
        self.sidebar = side = tk.Frame(self, bg=NAV, width=194)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = row(side, pady=(32, 4), padx=20)
        icon = tk.Canvas(brand, width=32, height=35, highlightthickness=0, bg=NAV)
        icon.pack(side="left")
        for x, h in [(2, 12), (9, 23), (16, 30), (23, 17)]:
            icon.create_line(x, 18-h/2, x, 18+h/2, fill=MINT, width=4, capstyle="round")
        label(brand, "PiHarness", 16, WHITE, True).pack(side="left", padx=4)
        label(side, "LOCAL   /   AI  STUDIO", 9, "#91afbe", True).pack(fill="x", padx=24, pady=(0, 32))
        self.content = body = tk.Frame(self, bg=BG, padx=30, pady=22)
        body.pack(fill="both", expand=True)
        top = row(body, pady=(0, 18))
        self.heading = label(top, size=19, bold=True)
        self.heading.pack(side="left")
        button(top, self.tr("切换目录"), self.switch).pack(side="right")
        button(top, self.tr("会话管理"), lambda: sessions.open_manager(self)).pack(side="right", padx=6)
        self.location = label(top, size=10, color=MUTED)
        self.location.pack(side="right", padx=12)
        self.location.configure(text=self.short_path())
        label(body, textvariable=self.status, size=10, color=TEAL).pack(side="bottom", fill="x", pady=(12, 0))
        self.names = [self.tr("模型启动"), self.tr("本地知识库"), self.tr("服务与诊断"), self.tr("性能记录")]
        for n, name in enumerate(self.names):
            btn = tk.Button(side, text=f"  0{n+1}     {name}", font=(FONT, 11, "bold"), cursor="hand2",
                            anchor="w", bd=0, relief="flat", pady=12, activebackground=ACTIVE,
                            activeforeground=MINT, command=lambda index=n: self.show(index))
            btn.pack(fill="x", padx=12, pady=3)
            self.nav.append(btn)
            self.pages.append(tk.Frame(body, bg=BG))
        switch = tk.Button(side, text="Language   EN → ZH" if self.language == "en" else "English",
                           font=(FONT, 10, "bold"), bg=ACTIVE, fg=MINT, bd=0, pady=8,
                           activebackground=MINT, activeforeground=NAV, cursor="hand2", command=self.toggle_language)
        switch.pack(fill="x", padx=22, pady=(20, 0))
        stats = tk.Frame(side, bg=NAV)
        stats.pack(side="bottom", fill="x", padx=21, pady=28)
        label(stats, self.tr("系统资源   /   已用"), 9, "#91afbe", True).pack(fill="x")
        for key, title in [("gpu", self.tr("GPU 显存")), ("ram", self.tr("系统内存"))]:
            label(stats, title, 10, WHITE, True).pack(fill="x", pady=(16, 6))
            bar = tk.Canvas(stats, height=5, width=150, highlightthickness=0, bg=ACTIVE)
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
            self.nav[n].configure(bg=ACTIVE if n == index else NAV, fg=MINT if n == index else "#c2d1da")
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
