"""Native Windows control center. All Tk calls run on the main thread."""
from pathlib import Path
from queue import Empty, Queue
from threading import Event
import json
import time
import os
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import webbrowser

from . import tasks, maintenance, sessions, config, desktop_runtime as backend, models
from .i18n import translate
from .knowledge import folder_files, excerpts, Library, EXTENSIONS
from .launcher import LaunchPlan, MODES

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


class Center(tk.Tk):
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

    def build_launch(self):
        page = self.pages[0]
        running = tk.Frame(page, bg="#d8f3eb", padx=18, pady=12)
        running.pack(fill="x", pady=(0, 14))
        self.live = label(running, self.tr("●   检查本地服务…"), 10, TEAL, True)
        self.live.pack(side="left")
        btn = label(running, self.tr("管理服务   →"), 10, TEAL, True, cursor="hand2")
        btn.pack(side="right")
        btn.bind("<Button-1>", lambda _: self.show(2))
        main = card(page, fill="x")
        title = row(main, pady=(0, 5))
        label(title, self.tr("模型与视觉"), 13, bold=True).pack(side="left")
        button(title, self.tr("浏览 GGUF"), self.browse).pack(side="right")
        button(title, self.tr("刷新"), self.scan).pack(side="right", padx=7)
        button(title, self.tr("模型详情"), self.model_info).pack(side="right")
        self.model = field(main, self.tr("主模型"), [])
        self.model.bind("<<ComboboxSelected>>", self.projectors)
        line = row(main, pady=(12, 0))
        a = tk.Frame(line, bg=WHITE)
        a.pack(side="left", fill="x", expand=True)
        self.vision = field(a, self.tr("视觉投影"), [])
        button(line, self.tr("指定投影"), lambda: self.browse(True)).pack(side="right", anchor="s", padx=(10, 0))
        opts = card(page, fill="x", pady=(14, 0))
        label(opts, self.tr("运行设置"), 13, bold=True).pack(fill="x")
        options = row(opts, pady=(10, 12))
        columns = []
        for i in range(3):
            col = tk.Frame(options, bg=WHITE)
            col.pack(side="left", fill="x", expand=True, padx=(0, 14 if i < 2 else 0))
            columns.append(col)
        self.mode = field(columns[0], self.tr("运行方式"), [pair[0] for pair in MODES.values()][:4])
        self.profile = field(columns[1], self.tr("性能模式"), [self.tr(name) for name in backend.PROFILES])
        self.ctx = field(columns[2], self.tr("上下文 · 留空自动"))
        self.mode.current(0)
        if self.prefs.get("mode") in self.mode["values"]:
            self.mode.set(self.prefs["mode"])
        previous = self.prefs.get("profile", "balanced")
        # v0.1.0 stored the Chinese label. Persist the stable profile ID going forward.
        selected = backend.PROFILES.get(previous, previous)
        self.profile.current(next((i for i, key in enumerate(backend.PROFILES.values()) if key == selected), 0))
        self.ctx.insert(0, self.prefs.get("context", ""))
        label(opts, self.tr("手动上下文优先于性能模式。切换共享模型会影响正在使用它的会话。"), 9, MUTED).pack(fill="x")
        actions = row(page, pady=17)
        button(actions, self.tr("  启动会话  →  "), lambda: self.launch(False), True).pack(side="right")
        button(actions, self.tr("运行测速"), lambda: self.launch(True)).pack(side="right", padx=10)
        self.weight = label(actions, size=10, color=MUTED)
        self.weight.pack(side="left")
        self.scan()

    def model_info(self):
        model = self.selected_path(self.model, self.models)
        projector = self.selected_path(self.vision, self.projector_paths)
        if model:
            def show(data):
                text = "\n".join(f"{self.tr(k)}    {self.tr(str(v)) if v is not None and v != '' else '—'}" for k, v in data.items())
                messagebox.showinfo(self.tr("模型详情"), text, parent=self)
            self.submit("model", lambda: models.inspect_model(model, projector), show, self.tr("检测中…"))

    def scan(self):
        previous = self.selected_path(self.model, getattr(self, "models", []))
        wanted = str(previous or self.prefs.get("model", ""))
        self.models = models.available_models()
        if wanted and models.valid_gguf(Path(wanted), projector=False) and Path(wanted) not in self.models:
            self.models.append(Path(wanted))
        self.fill_models(wanted)
        if self.prefs.get("vision") and wanted and wanted == self.prefs.get("model"):
            path = Path(self.prefs["vision"])
            if path not in self.projector_paths and models.valid_gguf(path, projector=True):
                self.projector_paths.append(path)
                self.vision.configure(values=[*self.vision["values"], str(path)])
            if path in self.projector_paths:
                self.vision.current(self.projector_paths.index(path))

    @staticmethod
    def selected_path(widget, paths):
        index = widget.current()
        return paths[index] if 0 <= index < len(paths) else None

    def fill_models(self, wanted):
        self.model.configure(values=[str(path) if path.parent != config.MODELS else path.name for path in self.models])
        if self.models:
            self.model.current(next((i for i, path in enumerate(self.models) if str(path) == wanted), 0))
        else:
            self.model.set("")
        self.projectors()

    def projectors(self, event=None):
        model = self.selected_path(self.model, self.models)
        self.projector_paths = [None] + (models.matching_projectors(model) if model else [])
        self.vision.configure(values=[self.tr("关闭 · 纯文本")] + [p.name for p in self.projector_paths[1:]])
        self.vision.current(0)
        if event and model:
            key = str(model)
            self.ctx.delete(0, "end")
            self.ctx.insert(0, self.prefs.get("ctx:" + key, ""))
            profile = self.prefs.get("profile:" + key, "balanced")
            if profile in backend.PROFILES.values():
                self.profile.current(list(backend.PROFILES.values()).index(profile))
        self.weight.configure(text=f"GGUF   /   {model.stat().st_size / 1024**3:.2f} GiB" if model and model.is_file() else self.tr("请先选择一个 GGUF 文件"))

    def browse(self, vision=False):
        value = filedialog.askopenfilename(initialdir=config.MODELS, title=self.tr("指定投影" if vision else "浏览 GGUF"), filetypes=[("GGUF", "*.gguf")])
        if not value:
            return
        path = Path(value).resolve()
        if not models.valid_gguf(path, projector=vision):
            return messagebox.showwarning(self.tr("文件类型不符"), self.tr("投影文件名需要独立的 mmproj 标记，主模型不能包含这个标记。"))
        if vision:
            if path not in self.projector_paths:
                self.projector_paths.append(path)
                self.vision.configure(values=[*self.vision["values"], str(path)])
            self.vision.current(self.projector_paths.index(path))
        else:
            if path not in self.models:
                self.models.append(path)
            self.fill_models(str(path))
            self.projectors(True)

    def profile_id(self):
        return list(backend.PROFILES.values())[self.profile.current()]

    def remember(self):
        history = {k: v for k, v in self.prefs.items() if k.startswith(("ctx:", "profile:"))}
        self.prefs = dict(workspace=str(self.workspace), model=str(self.selected_path(self.model, self.models) or ""),
                          vision=str(self.selected_path(self.vision, self.projector_paths) or ""), mode=self.mode.get(),
                          language=self.language, profile=self.profile_id(), context=self.ctx.get().strip())
        self.prefs.update(auto_refresh=str(int(self.auto_refresh.get())), auto_update=str(int(self.auto_update.get())))
        self.prefs.update(history)
        if self.prefs["model"]:
            self.prefs["ctx:" + self.prefs["model"]] = self.prefs["context"]
            self.prefs["profile:" + self.prefs["model"]] = self.prefs["profile"]
        backend.save(self.prefs)

    def launch(self, benchmark):
        model = self.selected_path(self.model, self.models)
        if not model:
            return messagebox.showwarning(self.tr("模型启动"), self.tr("请先选择主模型"))
        projection = self.selected_path(self.vision, self.projector_paths)
        mode = "5" if benchmark else list(MODES)[self.mode.current()]
        try:
            plan = LaunchPlan(model, projection, mode)
            env = backend.launch_environment(plan, self.workspace, self.profile_id(), self.ctx.get().strip())
            env["PIHARNESS_LIBRARY"] = self.library.name
            if benchmark and backend.runtime.port_open(config.LLAMA_PORT):
                return messagebox.showinfo(self.tr("性能测试"), self.tr("请先到服务与诊断页停止当前模型，避免影响已有会话。"))
            self.remember()
            child = backend.start_console(env)
            self.children_running.append((child, mode))
            self.status.set(self.tr("已打开独立终端，加载进度和错误信息会在终端中显示。"))
        except (ValueError, OSError) as exc:
            messagebox.showerror(self.tr("启动失败"), self.tr(str(exc)))

    def build_library(self):
        page = self.pages[1]
        docs = card(page, fill="x")
        head = row(docs)
        self.count = label(head, self.tr("已导入文档"), 12, bold=True)
        self.count.pack(side="left")
        options = ttk.Menubutton(head, text=self.tr("管理 ▾"))
        options.pack(side="left", padx=6)
        menu = tk.Menu(options, tearoff=False)
        options.configure(menu=menu)
        menu.add_checkbutton(label=self.tr("每分钟检查已导入文件"), variable=self.auto_refresh, command=self.remember)
        for title, action in [("导入目录", self.add_folder), ("切换或新建库", self.choose_library),
                              ("重复文档", self.duplicates), ("取消任务", self.cancel.set)]:
            menu.add_command(label=self.tr(title), command=action)
        button(head, self.tr("＋ 导入文件"), self.add_docs, True).pack(side="right")
        button(head, self.tr("更新索引"), self.refresh_docs).pack(side="right", padx=8)
        button(head, self.tr("移除选中"), self.remove_doc).pack(side="right")
        self.docs = table(docs, {self.tr("文件"): 180, self.tr("片段"): 90, self.tr("来源路径"): 395}, 4)
        label(docs, self.tr("仅索引选中的文件。源文件修改后请更新索引，移除不会删除原件。"), 9, MUTED).pack(fill="x")
        search = card(page, fill="both", expand=True, pady=(12, 0))
        line = row(search, pady=(0, 8))
        label(line, self.tr("全文检索"), 12, bold=True).pack(side="left")
        self.query = ttk.Entry(line, font=(FONT, 11))
        self.query.pack(side="left", fill="x", expand=True, padx=14, ipady=4)
        self.query.bind("<Return>", lambda _: self.search())
        button(line, self.tr("基于资料回答"), lambda: self.search(True), True).pack(side="right")
        button(line, self.tr("搜索"), self.search).pack(side="right", padx=(0, 8))
        self.results = self.text_box(search)
        self.clear_results()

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

    def clear_results(self):
        self.display(self.results, self.tr("输入关键词，查看带来源行号或 PDF 页码的片段。\n基于资料回答需要先启动 Pi 或 Llama Web，最多使用 3 个相关片段。"))

    def load_docs(self):
        generation = self.generation
        def render(rows):
            if generation != self.generation:
                return
            self.docs.delete(*self.docs.get_children())
            self.count.configure(text=self.library.name[:14] + " · " + str(len(rows)))
            for item in rows:
                self.docs.insert("", "end", iid=str(item["id"]),
                                 values=(Path(item["path"]).name, item["parts"], item["path"]))
        self.submit("library", self.library.documents, render)

    def changed(self, rows):
        cancelled = self.cancel.is_set()
        self.load_docs()
        self.clear_results()
        failures = [str(item["path"]) + "   " + self.tr(item["error"]) for item in rows if "error" in item]
        summary = self.tr("文档处理完成   /   成功 {}   ·   失败 {}", len(rows) - len(failures), len(failures))
        self.status.set((self.tr("任务已取消") + "  ·  " if cancelled else "") + summary)
        if failures:
            self.display(self.results, self.tr("以下文件未更新，已有索引仍保留。\n\n") + "\n".join(failures))

    def add_docs(self):
        files = filedialog.askopenfilenames(initialdir=self.workspace, title=self.tr("导入文档"),
                                            filetypes=[(self.tr("本地资料"), " ".join("*" + ext for ext in sorted(EXTENSIONS)))])
        if not files:
            return
        self.import_files(files)

    def add_folder(self):
        folder = filedialog.askdirectory(initialdir=self.workspace)
        if folder and messagebox.askyesno(self.tr("导入目录"), self.tr("递归索引此目录的支持文件？") + "\n" + folder):
            self.import_files(folder_files(Path(folder)))

    def import_files(self, files):
        library = self.library
        def progress(n):
            self.events.put(("progress", lambda v: self.status.set(self.tr("已处理 {} 个文件", v)), n, None))
        self.submit("library", lambda: library.import_files(files, self.cancel.is_set, progress),
                    self.changed, self.tr("正在建立全文索引…"))

    def duplicates(self):
        def show(rows):
            self.display(self.results, "\n".join(r["digest"][:10] + "  " + r["path"] for r in rows) or "0")
        self.submit("library", self.library.duplicates, show)

    def choose_library(self):
        if "library" in self.busy:
            return
        root = config.pi_data_dir(self.workspace)
        names = ["default"] + [p.parent.name[3:] for p in (root / "libraries").glob("kb-*/knowledge.sqlite3")]
        name = simpledialog.askstring(self.tr("切换或新建库"), ", ".join(names), initialvalue=self.library.name)
        if name:
            try:
                self.library = Library(root, name)
            except ValueError as error:
                return messagebox.showerror(self.tr("操作失败"), str(error))
            self.clear_results()
            self.load_docs()

    def refresh_registered(self):
        self.refresh_timer = self.after(60000, self.refresh_registered)
        if not self.auto_refresh.get() or "library" in self.busy or not self.library.path.is_file():
            return
        library = self.library
        def done(rows):
            if any(row.get("status") == "updated" for row in rows):
                self.load_docs()
                self.status.set(self.tr("索引已更新"))
            failures = sum("error" in row for row in rows)
            if failures:
                self.status.set(self.tr("刷新失败的文件数 {}", failures))
        self.submit("library", lambda: library.refresh(cancelled=self.cancel.is_set), done)

    def refresh_docs(self):
        self.submit("library", lambda: self.library.refresh(cancelled=self.cancel.is_set), self.changed, self.tr("正在检查源文件变化…"))

    def remove_doc(self):
        selection = self.docs.selection()
        if not selection:
            return self.status.set(self.tr("请在文档列表中选择一项"))
        name = self.docs.item(selection[0], "values")[0]
        library = self.library
        if messagebox.askyesno(self.tr("移除索引"), self.tr("从当前知识库移除 {}？原件将保留。", name)):
            self.submit("library", lambda: library.remove(int(selection[0])), lambda _: self.changed([{}]), self.tr("正在移除…"))

    def search(self, ask=False):
        query = self.query.get().strip()
        if not query:
            return self.clear_results()
        library = self.library
        first = []
        def append(text):
            self.results.configure(state="normal")
            self.results.insert("end", text)
            self.results.see("end")
            self.results.configure(state="disabled")

        if ask and "library" not in self.busy:
            self.display(self.results, "")

        def retrieve():
            hits = library.search(query, 3 if ask else 10)
            if ask and hits:
                hits = list(excerpts(query, hits))
                def emit(text):
                    if not first:
                        first.append(time.monotonic() - started)
                        self.events.put(("progress", self.status.set, self.tr("首字 {} 秒", round(first[0], 2)), None))
                    self.events.put(("progress", append, text, None))
                started = time.monotonic()
                return hits, backend.answer(query, hits, self.language, emit, self.cancel.is_set)
            return hits, None
        def render(result):
            hits, reply = result
            self.status.set(self.tr("找到 {} 个相关片段", len(hits)) + (self.tr("   ·   回答由本地模型生成，请对照原文核查。") if reply else ""))
            self.display(self.results, "" if hits else self.tr("没有相关片段。请尝试其他关键词。"))
            self.results.configure(state="normal")
            if reply:
                if first:
                    self.results.insert("end", self.tr("首字 {} 秒", round(first[0], 2)) + "   ", "ref")
                self.results.insert("end", self.tr("本地模型回答\n"), "ref")
                self.results.insert("end", reply + "\n\n")
            for n, hit in enumerate(hits, 1):
                pos = self.tr("第 {} 页", hit['page']) if hit["page"] else self.tr("第 {} 行起", hit['line'])
                tag = f"source{n}"
                self.results.tag_configure(tag, underline=True)
                self.results.tag_bind(tag, "<Button-1>", lambda _, h=hit: self.preview(h))
                self.results.insert("end", f"[{n}]  {hit['path']}   ·   {pos}\n", ("ref", tag))
                self.results.insert("end", hit["text"].strip() + "\n\n")
            self.results.configure(state="disabled")
        self.submit("library", retrieve, render, self.tr("正在检索并请求本机模型…") if ask else self.tr("正在检索…"))

    def preview(self, hit):
        from .knowledge import pages, MAX_BYTES
        path = Path(hit["path"])
        def read():
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("Source too large")
            return next(text for page, text in pages(path, path.read_bytes()) if page == hit["page"])
        def show(text):
            window = tk.Toplevel(self)
            window.title(f"{path.name} · {hit['page'] or hit['line']}")
            window.geometry("780x540")
            box = self.text_box(window)
            self.display(box, text)
            start = box.search(hit["text"], f"{hit['line']}.0", stopindex="end", exact=True)
            if start:
                box.tag_add("ref", start, f"{start}+{len(hit['text'])}c")
            box.see(start or f"{hit['line']}.0")
        self.submit("library", read, show)

    def build_services(self):
        page = self.pages[2]
        services = card(page, fill="x")
        label(services, self.tr("本机监听端口"), 12, bold=True).pack(fill="x", pady=(0, 6))
        for port, title in backend.PORTS.items():
            line = row(services, pady=4)
            label(line, title, 11, bold=True, width=15).pack(side="left")
            label(line, f"127.0.0.1:{port}", color=MUTED, width=19).pack(side="left")
            state = label(line, self.tr("检查中…"), color=MUTED)
            state.pack(side="left")
            stop = button(line, self.tr("停止"), lambda p=port: self.manage(p, True))
            stop.pack(side="right")
            open_btn = button(line, self.tr("打开"), lambda p=port: self.manage(p, False))
            open_btn.pack(side="right", padx=8)
            if port == config.LLAMA_PORT:
                button(line, self.tr("重启"), self.restart_model).pack(side="right")
            self.listeners[port] = (state, open_btn, stop)
            for btn in (stop, open_btn):
                btn.configure(state="disabled")
        self.sensors = label(page, "", 10, TEAL, True)
        self.sensors.pack(fill="x", pady=6)
        self.chart = tk.Canvas(page, height=55, bg=WHITE, highlightthickness=0)
        self.chart.pack(fill="x")
        panel = card(page, fill="both", expand=True, pady=(14, 0))
        tools = row(panel, pady=(0, 12))
        label(tools, self.tr("环境诊断"), 12, bold=True).pack(side="left")
        button(tools, self.tr("开始诊断"), self.diagnose, True).pack(side="right")
        button(tools, self.tr("日志目录"), self.logs).pack(side="right", padx=8)
        options = ttk.Menubutton(tools, text=self.tr("维护 ▾"))
        menu = tk.Menu(options, tearoff=False)
        options.configure(menu=menu)
        options.pack(side="right")
        menu.add_checkbutton(label=self.tr("启动时检查 GitHub 更新"), variable=self.auto_update, command=self.remember)
        for title, action in [("导出诊断", self.export_report), ("备份偏好", self.backup),
                              ("恢复偏好", self.restore), ("检查更新", self.check_updates)]:
            menu.add_command(label=self.tr(title), command=action)
        self.output = self.text_box(panel)
        self.display(self.output, self.tr("诊断将检查运行时、显存、模型文件和服务归属。\n打开或停止服务前会校验进程路径。"))

    def export_report(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt")
        if path:
            try:
                with open(path, "x", encoding="utf8") as stream:
                    stream.write(self.output.get("1.0", "end"))
            except OSError as error:
                messagebox.showerror(self.tr("操作失败"), str(error))

    def backup(self):
        path = filedialog.asksaveasfilename(defaultextension=".json")
        if path:
            try:
                self.remember()
                maintenance.backup(Path(path), self.prefs)
            except (OSError, ValueError) as error:
                messagebox.showerror(self.tr("操作失败"), str(error))

    def restore(self):
        if self.busy - {"monitor"}:
            return self.status.set(self.tr("正在处理中，请稍候…"))
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            prefs = maintenance.restore(Path(path), self.prefs)
            backend.save(prefs)
        except (ValueError, OSError) as error:
            return messagebox.showerror(self.tr("操作失败"), str(error))
        self.prefs = prefs
        self.language = prefs.get("language", self.language)
        self.sidebar.destroy()
        self.content.destroy()
        self.build_views(2)

    def notify_update(self, versions):
        current, latest = versions
        if current == "Git":
            self.status.set(self.tr("最新版本 {}", latest))
        elif maintenance.newer(current, latest):
            messagebox.showinfo(self.tr("检查更新"), self.tr("最新版本 {}", latest))

    def check_updates(self):
        def show(versions):
            current, latest = versions
            if messagebox.askyesno(self.tr("检查更新"), self.tr("当前 {} · 最新 {}。打开发布页面？", current, latest)):
                webbrowser.open("https://github.com/TristinWen/PiHarness/releases/latest")
        self.submit("update", maintenance.check_updates, show, self.tr("检测中…"))

    def restart_model(self):
        if messagebox.askyesno(self.tr("重启"), self.tr("重启当前模型会中断正在生成的回答。继续？")):
            self.submit("service", backend.restart_model, lambda _: self.status.set(self.tr("就绪")), self.tr("正在处理中，请稍候…"))

    def logs(self):
        config.LOGS.mkdir(exist_ok=True, parents=True)
        os.startfile(config.LOGS)

    def diagnose(self):
        workspace = self.workspace
        def done(text):
            self.display(self.output, text)
            self.status.set(self.tr("环境诊断已完成"))
        self.submit("diagnose", lambda: backend.diagnose(workspace), done, self.tr("正在诊断…"))

    def manage(self, port, stop):
        if stop and not messagebox.askyesno(self.tr("停止服务"), self.tr("确认停止 {}？使用此服务的会话将被中断。", backend.PORTS[port])):
            return
        def done(number):
            if stop:
                self.status.set(self.tr("已发送停止请求   /   {}", backend.PORTS[number]))
            else:
                webbrowser.open(f"http://127.0.0.1:{number}/")
                self.status.set(self.tr("已交给默认浏览器打开"))
        self.submit("service", lambda: backend.service(port, stop), done, self.tr("正在核对服务归属…"))

    def poll_status(self):
        self.submit("monitor", backend.snapshot, self.update_status)
        for child, mode in list(self.children_running):
            code = child.poll()
            if code is not None:
                self.children_running.remove((child, mode))
                if mode == "5":
                    self.records()
                if code:
                    self.status.set(self.tr("{} 已退出，退出码 {}。请检查运行日志。", MODES[mode][0], code))
        self.monitor_timer = self.after(4500 if self.winfo_viewable() else 20000, self.poll_status)

    def update_status(self, data):
        if data is not self.snapshot:
            self.history = (self.history + [data])[-80:]
        self.snapshot = data
        details = data.get("sensors", [])
        info = "CPU {}%".format(data.get("cpu") if data.get("cpu") is not None else "—")
        if len(details) == 3:
            info += "    GPU {}%    {}°C    {} W".format(*details)
        self.sensors.configure(text=info + "    " + data.get("stats", ""))
        self.chart.delete("all")
        for i, (key, color) in enumerate([("gpu", TEAL), ("ram", "#5563cc")]):
            self.chart.create_text(32, 16 + 22 * i, text=["VRAM", "RAM"][i], fill=color)
            points = []
            for n, sample in enumerate(self.history):
                free, total = sample[key]
                points.extend((72 + n * (max(400, self.chart.winfo_width()) - 80) / 80,
                               50 - 45 * (1 - free / total) if total else 50))
            if len(points) >= 4:
                self.chart.create_line(*points, fill=color, width=2)
        for key, (bar, value) in self.meters.items():
            free, total = data[key]
            bar.delete("all")
            value.configure(text=self.tr("暂无数据"))
            if total:
                used = max(0, total - free)
                bar.create_rectangle(0, 0, 150 * used / total, 6, fill=MINT if free > total * 0.1 else "#ffac6b", width=0)
                value.configure(text=f"{used / 1024:.1f}  /  {total / 1024:.1f} GiB")
        for port, (state, open_btn, stop) in self.listeners.items():
            online = data["ports"][port]
            state.configure(text=self.tr("●  监听中") if online else self.tr("○  空闲"), fg=TEAL if online else MUTED)
            for btn in (open_btn, stop):
                btn.configure(state="normal" if online else "disabled")
        status = self.tr("模型端口已占用") if data["ports"][18080] else self.tr("模型服务未启动")
        if data["model"] and data["active"]:
            vision, context = data["active"]
            status = f"{data['model'].name[:48]}   /   {context:,} tokens   /   " + (self.tr("视觉") if vision else self.tr("文本"))
        state = data.get("status", {})
        if state.get("stage") == "loading":
            status = self.tr("正在加载") + "  " + state["detail"]
        self.live.configure(text="●   " + status)

    def build_records(self):
        panel = card(self.pages[3], fill="both", expand=True)
        heading = row(panel)
        label(heading, self.tr("本机测速档案"), 13, bold=True).pack(side="left")
        button(heading, self.tr("刷新"), self.records).pack(side="right")
        self.profiles = table(panel, {self.tr("模型"): 300, self.tr("输入"): 80, self.tr("建议上下文"): 110, self.tr("最快 tokens/s"): 120}, 5)
        self.profiles.bind("<<TreeviewSelect>>", self.show_record)
        self.detail = label(panel, self.tr("选择上方记录查看负载详情"), 10, TEAL, True)
        self.detail.pack(fill="x", pady=(14, 4))
        self.metrics = table(panel, {self.tr("上下文"): 94, self.tr("启动 s"): 95, self.tr("首字 s"): 90, self.tr("生成 tokens/s"): 120,
                                     self.tr("峰值 MiB"): 88, self.tr("长文 t/s"): 82, self.tr("可用显存 MiB"): 100, self.tr("可用内存 MiB"): 100}, 5)
        label(panel, self.tr("短文本测速只反映当前设备和负载。请在模型服务停止后从启动页运行测速。"), 9, MUTED).pack(fill="x", pady=10)

    def records(self):
        self.profiles.delete(*self.profiles.get_children())
        self.metrics.delete(*self.metrics.get_children())
        self.saved = {}
        for path in sorted((config.LOCAL / "profiles").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text("utf8"))
                best = max(float(m["tokens_s"]) for m in data["measurements"])
                key = self.profiles.insert("", "end", values=(data["model"], self.tr("视觉") if data["vision"] else self.tr("文本"),
                                                              data["recommended"], f"{best:.2f}"))
                self.saved[key] = data
            except (ValueError, KeyError, OSError, TypeError):
                continue
        if self.saved:
            self.profiles.selection_set(next(iter(self.saved)))
        else:
            self.detail.configure(text=self.tr("还没有记录，请到模型启动页运行测速。"))

    def show_record(self, event=None):
        selected = self.profiles.selection()
        if selected and selected[0] in self.saved:
            data = self.saved[selected[0]]
            self.detail.configure(text=self.tr("投影    /    ") + (data["vision"] or self.tr("未启用")))
            self.metrics.delete(*self.metrics.get_children())
            for m in data["measurements"]:
                self.metrics.insert("", "end", values=(m["context"], m["startup_s"], m["first_token_s"],
                                                       round(m["tokens_s"], 2), m.get("peak_vram_mb", "—"),
                                                       round(m["long"]["tokens_s"], 2) if m.get("long") else "—",
                                                       m["free_vram_mb"], m["free_ram_mb"]))
