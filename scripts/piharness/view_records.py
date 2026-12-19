"""Desktop records page."""
import json
from . import config
from .widgets import MUTED, TEAL, label, button, row, card, table


class RecordsPage:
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
