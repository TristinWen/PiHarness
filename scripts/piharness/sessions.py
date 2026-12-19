"""Workspace session operations. Never execute Markdown or tool events."""
import json
from pathlib import Path
import sqlite3
from contextlib import closing

from . import config


def checked(root, path):
    if path.suffix != ".jsonl" or path.resolve() != path or not path.is_relative_to(root):
        raise ValueError("Invalid session path")
    return path


def find(root, query=""):
    for folder in ("sessions", "session-archive"):
        for path in (root / folder).rglob("*.jsonl"):
            try:
                checked(root, path)
                if query and query.casefold() not in str(path).casefold():
                    with path.open(encoding="utf8", errors="replace") as stream:
                        if not any(query.casefold() in line.casefold() for line in stream):
                            continue
                yield path, path.stat().st_size, path.with_suffix(".pin").exists()
            except (OSError, ValueError):
                continue


def move(root, path):
    rel = checked(root, path).relative_to(root)
    folder = {"sessions": "session-archive", "session-archive": "sessions"}[rel.parts[0]]
    dest = checked(root, root / folder / Path(*rel.parts[1:]))
    if path.with_suffix(".pin").exists():
        raise ValueError("Unpin before moving")
    if dest.exists() or dest.with_suffix(".pin").exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    path.rename(dest)


def pin(root, path):
    marker = checked(root, path).with_suffix(".pin")
    if marker.exists():
        if marker.is_symlink() or marker.stat().st_size:
            raise ValueError("Existing nonempty or linked marker preserved")
        marker.unlink()
    else:
        marker.touch(exist_ok=False)


def render(path, markdown):
    events = [json.loads(line) for line in path.read_text("utf-8-sig").splitlines() if line.strip()]
    if not markdown:
        return json.dumps(events, ensure_ascii=False, indent=2)
    sections = []
    for event in events:
        message = event.get("message", {})
        body = message.get("content", event.get("summary", ""))
        if isinstance(body, list):
            body = "\n".join(b.get("text", "") for b in body if isinstance(b, dict))
        if body:
            sections.append(f"## {message.get('role', event.get('type'))}\n\n{body}")
    return "\n\n".join(sections)


def summaries():
    db = config.LOCAL / "llama-memory.sqlite3"
    if not db.is_file():
        return ""
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as connection:
        return "\n\n".join(f"{date}\n{body}" for date, body in connection.execute(
            "SELECT created,value FROM summaries ORDER BY rowid DESC LIMIT 100"))


def open_manager(app):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    tr = app.tr
    root = config.pi_data_dir(app.workspace)
    win = tk.Toplevel(app)
    win.title(tr("会话管理") + " · " + str(app.workspace))
    win.geometry("920x600")
    bar = ttk.Frame(win, padding=10)
    bar.pack(fill="x")
    query = ttk.Entry(bar)
    query.pack(side="left", expand=True, fill="x")
    status = ttk.Label(win)
    status.pack(side="bottom")
    items = tk.Listbox(win, height=10, exportselection=False)
    items.pack(fill="x", padx=10)
    preview = app.text_box(win)
    paths = []

    def refresh():
        term = query.get()
        def update(rows):
            if not win.winfo_exists():
                return
            items.delete(0, "end")
            paths.clear()
            for path, size, pinned in sorted(rows, key=lambda row: not row[2]):
                paths.append(path)
                items.insert("end", f"{'★' if pinned else '   '}  {size/1024:.1f} KiB    {path.relative_to(root)}")
            status.configure(text=f"{len(paths)}   /   {sum(r[1] for r in rows)/1024**2:.2f} MiB")
            app.display(preview, "")
        app.submit("sessions", lambda: list(find(root, term)), update)

    def display(value):
        if win.winfo_exists():
            app.display(preview, value)

    def action(kind):
        if not items.curselection():
            return
        path = checked(root, paths[items.curselection()[0]])
        try:
            if kind == "preview":
                return app.submit("preview", lambda: render(path, True), display)
            if kind in ("md", "json"):
                target = filedialog.asksaveasfilename(parent=win, defaultextension="." + kind)
                if target:
                    data = render(path, kind == "md")
                    with open(target, "x", encoding="utf8") as stream:
                        stream.write(data)
                return
            if kind == "pin":
                pin(root, path)
            elif messagebox.askyesno(tr("归档或恢复"), tr("请先关闭此会话。继续移动？") + "\n" + path.name, parent=win):
                move(root, path)
            refresh()
        except (ValueError, OSError) as error:
            messagebox.showerror(tr("操作失败"), str(error), parent=win)

    items.bind("<<ListboxSelect>>", lambda _: action("preview"))
    query.bind("<Return>", lambda _: refresh())
    for title, command in [("搜索", refresh), ("收藏", lambda: action("pin")),
                           ("归档或恢复", lambda: action("move")), ("Markdown", lambda: action("md")),
                           ("JSON", lambda: action("json")), ("全局压缩记录", lambda: app.submit("preview", summaries, display))]:
        ttk.Button(bar, text=tr(title), command=command).pack(side="left", padx=2)
    refresh()
