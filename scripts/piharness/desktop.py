"""Native Windows control center. All Tk calls run on the main thread."""
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import json
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from . import config, desktop_runtime as backend, models
from .knowledge import Library, EXTENSIONS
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
        self.title("PiHarness  ·  本地 AI 控制中心")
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
        self.events = Queue()
        self.busy = set()
        self.workspace = Path(os.getenv("PIHARNESS_WORKSPACE") or self.prefs.get("workspace") or config.ROOT)
        if not self.workspace.is_dir():
            self.workspace = config.ROOT
        self.library = Library(config.pi_data_dir(self.workspace))
        self.generation = 0
        self.status = tk.StringVar(value="就绪")
        self.pages, self.nav, self.meters, self.listeners = [], [], {}, {}
        self.children_running = []
        side = tk.Frame(self, bg=NAV, width=194)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = row(side, pady=(32, 4), padx=20)
        icon = tk.Canvas(brand, width=32, height=35, highlightthickness=0, bg=NAV)
        icon.pack(side="left")
        for x, h in [(2, 12), (9, 23), (16, 30), (23, 17)]:
            icon.create_line(x, 18-h/2, x, 18+h/2, fill=MINT, width=4, capstyle="round")
        label(brand, "PiHarness", 16, WHITE, True).pack(side="left", padx=4)
        label(side, "LOCAL   /   AI  STUDIO", 9, "#91afbe", True).pack(fill="x", padx=24, pady=(0, 32))
        body = tk.Frame(self, bg=BG, padx=30, pady=22)
        body.pack(fill="both", expand=True)
        top = row(body, pady=(0, 18))
        self.heading = label(top, size=19, bold=True)
        self.heading.pack(side="left")
        button(top, "切换目录", self.switch).pack(side="right")
        self.location = label(top, size=10, color=MUTED)
        self.location.pack(side="right", padx=12)
        self.location.configure(text=self.short_path())
        label(body, textvariable=self.status, size=10, color=TEAL).pack(side="bottom", fill="x", pady=(12, 0))
        self.names = ["模型启动", "本地知识库", "服务与诊断", "性能记录"]
        for n, name in enumerate(self.names):
            btn = tk.Button(side, text=f"  0{n+1}     {name}", font=(FONT, 11, "bold"), cursor="hand2",
                            anchor="w", bd=0, relief="flat", pady=12, activebackground=ACTIVE,
                            activeforeground=MINT, command=lambda index=n: self.show(index))
            btn.pack(fill="x", padx=12, pady=3)
            self.nav.append(btn)
            self.pages.append(tk.Frame(body, bg=BG))
        stats = tk.Frame(side, bg=NAV)
        stats.pack(side="bottom", fill="x", padx=21, pady=28)
        label(stats, "系统资源   /   已用", 9, "#91afbe", True).pack(fill="x")
        for key, title in [("gpu", "GPU 显存"), ("ram", "系统内存")]:
            label(stats, title, 10, WHITE, True).pack(fill="x", pady=(16, 6))
            bar = tk.Canvas(stats, height=5, width=150, highlightthickness=0, bg=ACTIVE)
            bar.pack(fill="x")
            value = label(stats, "检测中…", 9, "#b6cedb")
            value.pack(fill="x", pady=4)
            self.meters[key] = (bar, value)
        self.build_launch()
        self.build_library()
        self.build_services()
        self.build_records()
        self.show(0)
        self.after(80, self.drain)
        if monitor:
            self.after(50, self.poll_status)

    def close_center(self):
        if "library" in self.busy:
            self.status.set("知识库操作完成后即可关闭窗口")
            return
        self.destroy()

    def short_path(self):
        path = str(self.workspace)
        return "工作区    " + (path if len(path) <= 43 else "…" + path[-42:])

    def switch(self):
        if "library" in self.busy:
            return self.status.set("请等待当前文档操作完成")
        path = filedialog.askdirectory(initialdir=self.workspace, mustexist=True)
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
        self.status.set("已切换工作区。新启动的 Pi 会话将使用此目录。")

    def show(self, index):
        self.status.set("就绪")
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
                self.status.set("正在处理中，请稍候…")
            return
        self.busy.add(key)
        if notice:
            self.status.set(notice)
        def worker():
            try:
                value = work()
                self.events.put((key, done, value, None))
            except Exception as exc:
                self.events.put((key, done, None, exc))
        Thread(target=worker, daemon=True).start()

    def drain(self):
        try:
            while True:
                key, done, value, error = self.events.get_nowait()
                self.busy.discard(key)
                if error:
                    self.status.set(str(error)[:90])
                    if key != "monitor":
                        messagebox.showerror("操作失败", str(error), parent=self)
                else:
                    done(value)
        except Empty:
            pass
        finally:
            self.after(80, self.drain)

    def build_launch(self):
        page = self.pages[0]
        running = tk.Frame(page, bg="#d8f3eb", padx=18, pady=12)
        running.pack(fill="x", pady=(0, 14))
        self.live = label(running, "●   检查本地服务…", 10, TEAL, True)
        self.live.pack(side="left")
        btn = label(running, "管理服务   →", 10, TEAL, True, cursor="hand2")
        btn.pack(side="right")
        btn.bind("<Button-1>", lambda _: self.show(2))
        main = card(page, fill="x")
        title = row(main, pady=(0, 5))
        label(title, "模型与视觉", 13, bold=True).pack(side="left")
        button(title, "浏览 GGUF", self.browse).pack(side="right")
        button(title, "刷新", self.scan).pack(side="right", padx=7)
        self.model = field(main, "主模型", [])
        self.model.bind("<<ComboboxSelected>>", self.projectors)
        line = row(main, pady=(12, 0))
        a = tk.Frame(line, bg=WHITE)
        a.pack(side="left", fill="x", expand=True)
        self.vision = field(a, "视觉投影", [])
        button(line, "指定投影", lambda: self.browse(True)).pack(side="right", anchor="s", padx=(10, 0))
        opts = card(page, fill="x", pady=(14, 0))
        label(opts, "运行设置", 13, bold=True).pack(fill="x")
        options = row(opts, pady=(10, 12))
        columns = []
        for i in range(3):
            col = tk.Frame(options, bg=WHITE)
            col.pack(side="left", fill="x", expand=True, padx=(0, 14 if i < 2 else 0))
            columns.append(col)
        self.mode = field(columns[0], "运行方式", [pair[0] for pair in MODES.values()][:4])
        self.profile = field(columns[1], "性能模式", backend.PROFILES)
        self.ctx = field(columns[2], "上下文 · 留空自动")
        for key, box in (("mode", self.mode), ("profile", self.profile)):
            box.current(0)
            if self.prefs.get(key) in box["values"]:
                box.set(self.prefs[key])
        self.ctx.insert(0, self.prefs.get("context", ""))
        label(opts, "手动上下文优先于性能模式。切换共享模型会影响正在使用它的会话。", 9, MUTED).pack(fill="x")
        actions = row(page, pady=17)
        button(actions, "  启动会话  →  ", lambda: self.launch(False), True).pack(side="right")
        button(actions, "运行测速", lambda: self.launch(True)).pack(side="right", padx=10)
        self.weight = label(actions, size=10, color=MUTED)
        self.weight.pack(side="left")
        self.scan()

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
        self.vision.configure(values=["关闭 · 纯文本"] + [p.name for p in self.projector_paths[1:]])
        self.vision.current(0)
        self.weight.configure(text=f"GGUF   /   {model.stat().st_size / 1024**3:.2f} GiB" if model and model.is_file() else "请先选择一个 GGUF 文件")

    def browse(self, vision=False):
        value = filedialog.askopenfilename(initialdir=config.MODELS, filetypes=[("GGUF", "*.gguf")])
        if not value:
            return
        path = Path(value).resolve()
        if not models.valid_gguf(path, projector=vision):
            return messagebox.showwarning("文件类型不符", "投影文件名需要独立的 mmproj 标记，主模型不能包含这个标记。")
        if vision:
            if path not in self.projector_paths:
                self.projector_paths.append(path)
                self.vision.configure(values=[*self.vision["values"], str(path)])
            self.vision.current(self.projector_paths.index(path))
        else:
            if path not in self.models:
                self.models.append(path)
            self.fill_models(str(path))

    def remember(self):
        self.prefs = dict(workspace=str(self.workspace), model=str(self.selected_path(self.model, self.models) or ""),
                          vision=str(self.selected_path(self.vision, self.projector_paths) or ""), mode=self.mode.get(),
                          profile=self.profile.get(), context=self.ctx.get().strip())
        backend.save(self.prefs)

    def launch(self, benchmark):
        model = self.selected_path(self.model, self.models)
        if not model:
            return messagebox.showwarning("模型启动", "请先选择主模型")
        projection = self.selected_path(self.vision, self.projector_paths)
        mode = "5" if benchmark else list(MODES)[self.mode.current()]
        try:
            plan = LaunchPlan(model, projection, mode)
            env = backend.launch_environment(plan, self.workspace, self.profile.get(), self.ctx.get().strip())
            if benchmark and backend.runtime.port_open(config.LLAMA_PORT):
                return messagebox.showinfo("性能测试", "请先到服务与诊断页停止当前模型，避免影响已有会话。")
            self.remember()
            child = backend.start_console(env)
            self.children_running.append((child, mode))
            self.status.set("已打开独立终端，加载进度和错误信息会在终端中显示。")
        except (ValueError, OSError) as exc:
            messagebox.showerror("启动失败", str(exc))

    def build_library(self):
        page = self.pages[1]
        docs = card(page, fill="x")
        head = row(docs)
        self.count = label(head, "已导入文档", 12, bold=True)
        self.count.pack(side="left")
        button(head, "＋ 导入文件", self.add_docs, True).pack(side="right")
        button(head, "更新索引", self.refresh_docs).pack(side="right", padx=8)
        button(head, "移除选中", self.remove_doc).pack(side="right")
        self.docs = table(docs, {"文件": 180, "片段": 58, "来源路径": 435}, 4)
        label(docs, "仅索引选中的文件。源文件修改后请更新索引，移除不会删除原件。", 9, MUTED).pack(fill="x")
        search = card(page, fill="both", expand=True, pady=(12, 0))
        line = row(search, pady=(0, 8))
        label(line, "全文检索", 12, bold=True).pack(side="left")
        self.query = ttk.Entry(line, font=(FONT, 11))
        self.query.pack(side="left", fill="x", expand=True, padx=14, ipady=4)
        self.query.bind("<Return>", lambda _: self.search())
        button(line, "基于资料回答", lambda: self.search(True), True).pack(side="right")
        button(line, "搜索", self.search).pack(side="right", padx=(0, 8))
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
        self.display(self.results, "输入关键词，查看带来源行号或 PDF 页码的片段。\n基于资料回答需要先启动 Pi 或 Llama Web，最多使用 3 个相关片段。")

    def load_docs(self):
        generation = self.generation
        def render(rows):
            if generation != self.generation:
                return
            self.docs.delete(*self.docs.get_children())
            self.count.configure(text=f"已导入   {len(rows)} 份文档")
            for item in rows:
                self.docs.insert("", "end", iid=str(item["id"]),
                                 values=(Path(item["path"]).name, item["parts"], item["path"]))
        self.submit("library", self.library.documents, render)

    def changed(self, rows):
        self.load_docs()
        self.clear_results()
        failures = [str(item["path"]) + "   " + item["error"] for item in rows if "error" in item]
        self.status.set(f"文档处理完成   /   成功 {len(rows) - len(failures)}   ·   失败 {len(failures)}")
        if failures:
            self.display(self.results, "以下文件未更新，已有索引仍保留。\n\n" + "\n".join(failures))

    def add_docs(self):
        files = filedialog.askopenfilenames(initialdir=self.workspace, title="导入文档",
                                            filetypes=[("本地资料", " ".join("*" + ext for ext in sorted(EXTENSIONS)))])
        if not files:
            return
        library = self.library
        def add():
            items = []
            for filename in files:
                try:
                    items.append(library.add(Path(filename)))
                except Exception as exc:
                    items.append({"error": str(exc), "path": filename})
            return items
        self.submit("library", add, self.changed, "正在建立全文索引…")

    def refresh_docs(self):
        self.submit("library", self.library.refresh, self.changed, "正在检查源文件变化…")

    def remove_doc(self):
        selection = self.docs.selection()
        if not selection:
            return self.status.set("请在文档列表中选择一项")
        name = self.docs.item(selection[0], "values")[0]
        library = self.library
        if messagebox.askyesno("移除索引", f"从当前知识库移除 {name}？原件将保留。"):
            self.submit("library", lambda: library.remove(int(selection[0])), lambda _: self.changed([{}]), "正在移除…")

    def search(self, ask=False):
        query = self.query.get().strip()
        if not query:
            return self.clear_results()
        library = self.library
        def retrieve():
            hits = library.search(query, 3 if ask else 10)
            if ask and hits:
                return hits, backend.answer(query, hits)
            return hits, None
        def render(result):
            hits, reply = result
            self.status.set(f"找到 {len(hits)} 个相关片段" + ("   ·   回答由本地模型生成，请对照原文核查。" if reply else ""))
            self.display(self.results, "" if hits else "没有相关片段。请尝试其他关键词。")
            self.results.configure(state="normal")
            if reply:
                self.results.insert("end", "本地模型回答\n", "ref")
                self.results.insert("end", reply + "\n\n")
            for n, hit in enumerate(hits, 1):
                pos = f"第 {hit['page']} 页" if hit["page"] else f"第 {hit['line']} 行起"
                self.results.insert("end", f"[{n}]  {hit['path']}   ·   {pos}\n", "ref")
                self.results.insert("end", hit["text"].strip() + "\n\n")
            self.results.configure(state="disabled")
        self.submit("library", retrieve, render, "正在检索并请求本机模型…" if ask else "正在检索…")

    def build_services(self):
        page = self.pages[2]
        services = card(page, fill="x")
        label(services, "本机监听端口", 12, bold=True).pack(fill="x", pady=(0, 6))
        for port, title in backend.PORTS.items():
            line = row(services, pady=4)
            label(line, title, 11, bold=True, width=15).pack(side="left")
            label(line, f"127.0.0.1:{port}", color=MUTED, width=19).pack(side="left")
            state = label(line, "检查中…", color=MUTED)
            state.pack(side="left")
            stop = button(line, "停止", lambda p=port: self.manage(p, True))
            stop.pack(side="right")
            open_btn = button(line, "打开", lambda p=port: self.manage(p, False))
            open_btn.pack(side="right", padx=8)
            self.listeners[port] = (state, open_btn, stop)
            for btn in (stop, open_btn):
                btn.configure(state="disabled")
        panel = card(page, fill="both", expand=True, pady=(14, 0))
        tools = row(panel, pady=(0, 12))
        label(tools, "环境诊断", 12, bold=True).pack(side="left")
        button(tools, "开始诊断", self.diagnose, True).pack(side="right")
        button(tools, "日志目录", self.logs).pack(side="right", padx=8)
        self.output = self.text_box(panel)
        self.display(self.output, "诊断将检查运行时、显存、模型文件和服务归属。\n打开或停止服务前会校验进程路径。")

    def logs(self):
        config.LOGS.mkdir(exist_ok=True, parents=True)
        os.startfile(config.LOGS)

    def diagnose(self):
        workspace = self.workspace
        def done(text):
            self.display(self.output, text)
            self.status.set("环境诊断已完成")
        self.submit("diagnose", lambda: backend.diagnose(workspace), done, "正在诊断…")

    def manage(self, port, stop):
        if stop and not messagebox.askyesno("停止服务", f"确认停止 {backend.PORTS[port]}？使用此服务的会话将被中断。"):
            return
        def done(number):
            if stop:
                self.status.set(f"已发送停止请求   /   {backend.PORTS[number]}")
            else:
                webbrowser.open(f"http://127.0.0.1:{number}/")
                self.status.set("已交给默认浏览器打开")
        self.submit("service", lambda: backend.service(port, stop), done, "正在核对服务归属…")

    def poll_status(self):
        self.submit("monitor", backend.snapshot, self.update_status)
        for child, mode in list(self.children_running):
            code = child.poll()
            if code is not None:
                self.children_running.remove((child, mode))
                if mode == "5":
                    self.records()
                if code:
                    self.status.set(f"{MODES[mode][0]} 已退出，退出码 {code}。请检查运行日志。")
        self.after(4500, self.poll_status)

    def update_status(self, data):
        for key, (bar, value) in self.meters.items():
            free, total = data[key]
            bar.delete("all")
            value.configure(text="暂无数据")
            if total:
                used = max(0, total - free)
                bar.create_rectangle(0, 0, 150 * used / total, 6, fill=MINT if free > total * 0.1 else "#ffac6b", width=0)
                value.configure(text=f"{used / 1024:.1f}  /  {total / 1024:.1f} GiB")
        for port, (state, open_btn, stop) in self.listeners.items():
            online = data["ports"][port]
            state.configure(text="●  监听中" if online else "○  空闲", fg=TEAL if online else MUTED)
            for btn in (open_btn, stop):
                btn.configure(state="normal" if online else "disabled")
        status = "模型端口已占用" if data["ports"][18080] else "模型服务未启动"
        if data["model"] and data["active"]:
            vision, context = data["active"]
            status = f"{data['model'].name[:48]}   /   {context:,} tokens   /   " + ("视觉" if vision else "文本")
        self.live.configure(text="●   " + status)

    def build_records(self):
        panel = card(self.pages[3], fill="both", expand=True)
        heading = row(panel)
        label(heading, "本机测速档案", 13, bold=True).pack(side="left")
        button(heading, "刷新", self.records).pack(side="right")
        self.profiles = table(panel, {"模型": 300, "输入": 80, "建议上下文": 110, "最快 tokens/s": 120}, 5)
        self.profiles.bind("<<TreeviewSelect>>", self.show_record)
        self.detail = label(panel, "选择上方记录查看负载详情", 10, TEAL, True)
        self.detail.pack(fill="x", pady=(14, 4))
        self.metrics = table(panel, {"上下文": 94, "启动 s": 95, "首字 s": 90, "生成 tokens/s": 120,
                                     "可用显存 MiB": 120, "可用内存 MiB": 120}, 5)
        label(panel, "短文本测速只反映当前设备和负载。请在模型服务停止后从启动页运行测速。", 9, MUTED).pack(fill="x", pady=10)

    def records(self):
        self.profiles.delete(*self.profiles.get_children())
        self.metrics.delete(*self.metrics.get_children())
        self.saved = {}
        for path in sorted((config.LOCAL / "profiles").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text("utf8"))
                best = max(float(m["tokens_s"]) for m in data["measurements"])
                key = self.profiles.insert("", "end", values=(data["model"], "视觉" if data["vision"] else "文本",
                                                              data["recommended"], f"{best:.2f}"))
                self.saved[key] = data
            except (ValueError, KeyError, OSError, TypeError):
                continue
        if self.saved:
            self.profiles.selection_set(next(iter(self.saved)))
        else:
            self.detail.configure(text="还没有记录，请到模型启动页运行测速。")

    def show_record(self, event=None):
        selected = self.profiles.selection()
        if selected and selected[0] in self.saved:
            data = self.saved[selected[0]]
            self.detail.configure(text="投影    /    " + (data["vision"] or "未启用"))
            self.metrics.delete(*self.metrics.get_children())
            for m in data["measurements"]:
                self.metrics.insert("", "end", values=(m["context"], m["startup_s"], m["first_token_s"],
                                                       round(m["tokens_s"], 2), m["free_vram_mb"], m["free_ram_mb"]))
