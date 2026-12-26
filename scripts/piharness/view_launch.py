"""Desktop launch page."""
import os
import subprocess
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
from . import config, desktop_runtime as backend, gguf, models, openai_login
from .launcher import LaunchPlan, MODES
from .widgets import MUTED, WHITE, TEAL, label, button, row, card, field


class LaunchPage:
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
        self.pin = button(title, self.tr("设为默认"), self.pin_model)
        self.pin.pack(side="left", padx=12)
        button(title, self.tr("浏览 GGUF"), self.browse).pack(side="right")
        button(title, self.tr("刷新"), self.scan).pack(side="right", padx=7)
        button(title, self.tr("模型详情"), self.model_info).pack(side="right")
        button(title, "OpenAI API", self.openai_dialog, True).pack(side="right", padx=7)
        self.model = field(main, self.tr("主模型"), [])
        self.model.bind("<<ComboboxSelected>>", self.projectors)
        line = row(main, pady=(12, 0))
        a = tk.Frame(line, bg=WHITE)
        a.pack(side="left", fill="x", expand=True)
        self.vision = field(a, self.tr("视觉投影"), [])
        button(line, self.tr("指定投影"), lambda: self.browse(True)).pack(side="right", anchor="s", padx=(10, 0))
        opts = card(page, fill="x", pady=(14, 0))
        heading = row(opts)
        label(heading, self.tr("运行设置"), 13, bold=True).pack(side="left")
        if not hasattr(self, "temporary_session"):
            self.temporary_session = tk.BooleanVar(self)
        temporary = tk.Checkbutton(heading, text=self.tr("临时会话（仅 Pi CLI，不保存历史）"),
                                   variable=self.temporary_session, bg=WHITE)
        temporary.pack(side="right")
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

        def update_session_option(event=None):
            cli = self.mode.current() == 0
            if not cli:
                self.temporary_session.set(False)
            temporary.configure(state="normal" if cli else "disabled")

        self.mode.bind("<<ComboboxSelected>>", update_session_option)
        update_session_option()
        self.profile.current(0)
        label(opts, self.tr("手动上下文优先于性能模式。切换共享模型会影响正在使用它的会话。"), 9, MUTED).pack(fill="x")
        actions = row(page, pady=17)
        button(actions, self.tr("  启动会话  →  "), lambda: self.launch(False), True).pack(side="right")
        button(actions, self.tr("运行测速"), lambda: self.launch(True)).pack(side="right", padx=10)
        self.weight = label(actions, size=10, color=MUTED)
        self.weight.pack(side="left")
        self.current_model = None
        self.scan()

    def openai_dialog(self):
        dialog = tk.Toplevel(self)
        dialog.title("OpenAI API · Pi Agent CLI")
        dialog.transient(self)
        dialog.grab_set()
        body = card(dialog)
        label(body, f"OpenAI  /  {openai_login.MODEL}", 13, bold=True).pack(anchor="w")
        label(body, self.tr("对话和工具结果将发送给 OpenAI，按 API 用量计费。"), 10, MUTED).pack(pady=10)
        saved = openai_login.location().is_file()
        available = bool(os.environ.get("OPENAI_API_KEY", "").strip())
        use_env = tk.BooleanVar(dialog, value=available and not saved)

        def toggle():
            entry.configure(state="disabled" if use_env.get() else "normal")
            launch.configure(text=self.tr("直接启动" if use_env.get() else "保存并启动"))
            hint.configure(text=self.tr("仅读取环境变量，不保存密钥。" if use_env.get() else
                                        "由当前 Windows 用户加密保存，所有工作区共用。"))

        tk.Checkbutton(body, text=self.tr("使用环境变量 OPENAI_API_KEY"), variable=use_env,
                       command=toggle, bg=WHITE).pack(anchor="w", pady=(0, 8))
        entry = field(body, self.tr("已保存 · 留空沿用，输入新 Key 可替换") if saved else "OpenAI API Key")
        entry.configure(show="*", exportselection=False, width=46)
        hint = label(body, size=9, color=MUTED)
        hint.pack(anchor="w", pady=8)
        temporary = tk.BooleanVar(dialog, value=self.temporary_session.get())
        tk.Checkbutton(body, text=self.tr("临时会话（仅 Pi CLI，不保存历史）"),
                       variable=temporary, bg=WHITE).pack(anchor="w", pady=(0, 8))
        actions = row(body)

        def clear():
            try:
                openai_login.location().unlink(missing_ok=True)
                dialog.destroy()
            except OSError as exc:
                messagebox.showerror("OpenAI", str(exc), parent=dialog)

        def start(event=None):
            try:
                env = dict(os.environ, **config.launch_options(self.workspace, "balanced", ""),
                           PIHARNESS_MODE="openai", PIHARNESS_LIBRARY=self.library.name)
                env["PIHARNESS_OPENAI_ENV"] = "1" if use_env.get() else "0"
                env["PIHARNESS_TEMP_SESSION"] = "1" if temporary.get() else "0"
                if use_env.get():
                    if not env.get("OPENAI_API_KEY", "").strip():
                        raise ValueError("未检测到 OPENAI_API_KEY，请设置后重启控制中心。")
                else:
                    env.pop("OPENAI_API_KEY", None)
                    key = entry.get().strip()
                    if key or not openai_login.location().is_file():
                        openai_login.save(key)
                entry.delete(0, "end")
                child = backend.start_console(env)
                self.children_running.append((child, "1"))
                self.status.set(self.tr("已打开独立终端，加载进度和错误信息会在终端中显示。"))
                dialog.destroy()
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                messagebox.showerror(self.tr("启动失败"), self.tr(str(exc)), parent=dialog)

        if saved:
            button(actions, self.tr("清除密钥"), clear).pack(side="left")
        launch = button(actions, "", start, True)
        launch.pack(side="right")
        toggle()
        dialog.bind("<Return>", start)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        (launch if use_env.get() else entry).focus_set()

    def model_info(self):
        model = self.selected_path(self.model, self.models)
        projector = self.selected_path(self.vision, self.projector_paths)
        if model:
            def show(data):
                text = "\n".join(f"{self.tr(k)}    {self.tr(str(v)) if v is not None and v != '' else '—'}" for k, v in data.items())
                messagebox.showinfo(self.tr("模型详情"), text, parent=self)
            self.submit("model", lambda: models.inspect_model(model, projector), show, self.tr("检测中…"))

    def scan(self):
        previous = self.current_model
        self.store_options()
        pinned = self.prefs.get("default_model", "")
        last = self.prefs.get("model", "")
        self.current_model = None
        self.models = models.available_models()
        for item in (previous, pinned, last):
            if item and Path(item) not in self.models and models.valid_gguf(Path(item), projector=False):
                self.models.append(Path(item))
        # Keep the in-progress selection on refresh or a language change. Only
        # use the pin on startup, never as a reason to replace a running model.
        selected = getattr(self, "rebuild_model", None)
        self.rebuild_model = None
        wanted = next((Path(p) for p in (previous, selected, pinned, last) if p and Path(p) in self.models), None)
        self.fill_models(str(wanted or ""))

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

    def store_options(self):
        if self.current_model:
            key = str(self.current_model)
            self.prefs["ctx:" + key] = self.ctx.get().strip()
            self.prefs["profile:" + key] = self.profile_id()
            self.prefs["vision:" + key] = str(self.selected_path(self.vision, self.projector_paths) or "")

    def projectors(self, event=None):
        self.store_options()
        model = self.selected_path(self.model, self.models)
        self.current_model = model
        self.projector_paths = [None] + (models.matching_projectors(model) if model else [])
        vision = None
        if model:
            key = str(model)
            same = key == self.prefs.get("model")
            source = self.prefs if same or not self.prefs.get("model") else {}
            context = self.prefs.get("ctx:" + key, source.get("context", ""))
            profile = self.prefs.get("profile:" + key, source.get("profile", "balanced"))
            # Older releases stored the translated profile label.
            profile = backend.PROFILES.get(profile, profile)
            self.ctx.delete(0, "end")
            self.ctx.insert(0, context)
            self.profile.current(next((i for i, v in enumerate(backend.PROFILES.values()) if v == profile), 0))
            saved = self.prefs.get("vision:" + key, self.prefs.get("vision", "") if same else "")
            if saved and models.valid_gguf(Path(saved), projector=True):
                path = Path(saved)
                if not models.cross_generation(model, path):
                    vision = path
                    if path not in self.projector_paths:
                        self.projector_paths.append(path)
        self.vision.configure(values=[self.tr("关闭 · 纯文本")] + [p.name if p.parent == config.MODELS else str(p)
                                                               for p in self.projector_paths[1:]])
        self.vision.current(self.projector_paths.index(vision))
        self.pin.configure(state="normal" if model else "disabled")
        try:
            size = gguf.weight_bytes(model)
        except (OSError, ValueError):
            size = None
        self.weight.configure(text=f"GGUF   /   {size / 1024**3:.2f} GiB"
                              if model and size is not None else self.tr("请先选择一个 GGUF 文件"))

    def browse(self, vision=False):
        value = filedialog.askopenfilename(initialdir=config.MODELS, title=self.tr("指定投影" if vision else "浏览 GGUF"), filetypes=[("GGUF", "*.gguf")])
        if not value:
            return
        path = Path(value).resolve()
        if not models.valid_gguf(path, projector=vision):
            return messagebox.showwarning(self.tr("文件类型不符"), self.tr("投影文件名需要独立的 mmproj 标记，主模型不能包含这个标记。"))
        if vision:
            if self.current_model and models.cross_generation(self.current_model, path):
                return messagebox.showwarning(self.tr("文件类型不符"), self.tr("请选择与当前 Bonsai 版本匹配的视觉投影。"))
            if path not in self.projector_paths:
                self.projector_paths.append(path)
                self.vision.configure(values=[*self.vision["values"], str(path)])
            self.vision.current(self.projector_paths.index(path))
        else:
            if path not in self.models:
                self.models.append(path)
            self.fill_models(str(path))

    def pin_model(self):
        if not self.current_model:
            return
        try:
            config.launch_options(self.workspace, self.profile_id(), self.ctx.get().strip())
            self.remember(pin=True)
        except (OSError, ValueError) as exc:
            return messagebox.showerror(self.tr("操作失败"), self.tr(str(exc)), parent=self)
        self.status.set(self.tr("已保存默认模型，下次打开控制中心时生效。"))

    def profile_id(self):
        return list(backend.PROFILES.values())[self.profile.current()]

    def remember(self, *, pin=False):
        self.store_options()
        settings = dict(self.prefs, workspace=str(self.workspace), model=str(self.current_model or ""),
                        vision=str(self.selected_path(self.vision, self.projector_paths) or ""), mode=self.mode.get(),
                        language=self.language, profile=self.profile_id(), context=self.ctx.get().strip())
        settings.update(auto_refresh=str(int(self.auto_refresh.get())), auto_update=str(int(self.auto_update.get())))
        if pin:
            settings["default_model"] = settings["model"]
        backend.save(settings)
        self.prefs = settings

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
            env["PIHARNESS_TEMP_SESSION"] = "1" if mode == "1" and self.temporary_session.get() else "0"
            if benchmark and backend.runtime.port_open(config.LLAMA_PORT):
                return messagebox.showinfo(self.tr("性能测试"), self.tr("请先到服务与诊断页停止当前模型，避免影响已有会话。"))
            self.remember()
            child = backend.start_console(env)
            self.children_running.append((child, mode))
            self.status.set(self.tr("已打开独立终端，加载进度和错误信息会在终端中显示。"))
        except (ValueError, OSError) as exc:
            messagebox.showerror(self.tr("启动失败"), self.tr(str(exc)))
