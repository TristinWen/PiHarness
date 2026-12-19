"""Desktop library page."""
from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from . import config, desktop_runtime as backend
from .knowledge import folder_files, excerpts, Library, EXTENSIONS
from .widgets import MUTED, FONT, label, button, row, card, table


class LibraryPage:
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
                return backend.answer(query, hits, self.language, emit, self.cancel.is_set, include_sources=True)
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
