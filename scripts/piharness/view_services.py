"""Desktop services page."""
from pathlib import Path
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser
from . import maintenance, config, desktop_runtime as backend
from .launcher import MODES
from .model_banner import display_name
from .widgets import MUTED, WHITE, TEAL, MINT, label, button, row, card


class ServicesPage:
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
            prefs = maintenance.restore(Path(path), dict(self.prefs, profile=self.profile_id(),
                                                         context=self.ctx.get().strip(), mode=MODES[self.launch_modes[self.mode.current()]][0]))
            if self.current_model:
                prefs["model"] = str(self.current_model)
                prefs["vision"] = str(self.selected_path(self.vision, self.projector_paths) or "")
                for key, field in (("ctx:", "context"), ("profile:", "profile")):
                    prefs[key + str(self.current_model)] = prefs[field]
                self.rebuild_model = self.current_model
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
        self.sync_permission()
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
                width = bar.winfo_width() if bar.winfo_width() > 1 else int(bar["width"])
                bar.create_rectangle(0, 0, width * used / total, 6, fill=MINT if free > total * 0.1 else "#ffac6b", width=0)
                value.configure(text=f"{used / 1024:.1f}  /  {total / 1024:.1f} GiB")
        for port, (state, open_btn, stop) in self.listeners.items():
            online = data["ports"][port]
            state.configure(text=self.tr("●  监听中") if online else self.tr("○  空闲"), fg=TEAL if online else MUTED)
            for btn in (open_btn, stop):
                btn.configure(state="normal" if online else "disabled")
        status = self.tr("模型端口已占用") if data["ports"][18080] else self.tr("模型服务未启动")
        if data["model"] and data["active"]:
            vision, context = data["active"]
            status = self.tr("运行中") + f"   {display_name(data['model'])[:18]}  ·  {context:,}  ·  " + (self.tr("视觉") if vision else self.tr("文本"))
        state = data.get("status", {})
        if state.get("stage") == "loading":
            status = self.tr("正在加载") + "  " + state["detail"]
        self.live.configure(text="●   " + status, fg=TEAL if data["model"] else MUTED)
