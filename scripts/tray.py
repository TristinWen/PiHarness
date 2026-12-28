"""Event-driven Windows notification icon. No Tk, model client or status polling."""
import ctypes as c
from ctypes import wintypes as w
import os
import subprocess
import sys
from pathlib import Path

from piharness import config, listener


def tray_icon(user):
    """Draw a small white pi on a teal tile without an image dependency."""
    size = 32
    pixels = (c.c_uint32 * (size * size))()
    mask = (c.c_ubyte * (size * size // 8))()
    for y in range(size):
        for x in range(size):
            if min(x, 31-x) + min(y, 31-y) < 5:
                mask[4*y + x//8] |= 128 >> (x % 8)
                continue
            ink = (5 <= x <= 26 and 8 <= y <= 11 or
                   12 <= y <= 24 and (9 <= x <= 12 or 19 <= x <= 22))
            pixels[y*size+x] = 0xffffffff if ink else 0xff08766d
    user.CreateIcon.restype = w.HICON
    return user.CreateIcon(None, size, size, 1, 32, mask, pixels)


class EditorWatch:
    """Arm only after seeing an editor. Ignore brief gaps during reloads."""
    def __init__(self):
        self.seen = False
        self.misses = 0

    def closed(self, visible):
        if visible:
            self.seen = True
        self.misses = self.misses + 1 if self.seen and visible is False else 0
        return self.misses >= 3


def code_visible(user, kernel):
    found = False
    name = c.create_unicode_buffer(128)
    path = c.create_unicode_buffer(32768)

    @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def check(hwnd, _):
        nonlocal found
        window = w.HWND(hwnd)
        if not user.IsWindowVisible(window) or not user.GetWindowTextLengthW(window):
            return True
        user.GetClassNameW(window, name, len(name))
        if not name.value.startswith("Chrome_WidgetWin"):
            return True
        owner = w.DWORD()
        user.GetWindowThreadProcessId(window, c.byref(owner))
        handle = w.HANDLE(kernel.OpenProcess(0x1000, False, owner))
        if not handle.value:
            return True
        try:
            size = w.DWORD(len(path))
            if kernel.QueryFullProcessImageNameW(handle, 0, path, c.byref(size)):
                if Path(path.value).name.lower() in {"code.exe", "code - insiders.exe"}:
                    found = True
                    return False
        finally:
            kernel.CloseHandle(handle)
        return True

    complete = user.EnumWindows(check, 0)
    return found if complete or found else None


def sleeping(pid):
    """Read the native sleep flag only on menu open, without waking the model."""
    import http.client
    import json
    if not listener.verified_model(pid):
        return None
    conn = http.client.HTTPConnection("127.0.0.1", config.LLAMA_PORT, timeout=.6)
    try:
        conn.request("GET", "/props")
        response = conn.getresponse()
        if response.status == 200:
            return json.loads(response.read(2**20)).get("is_sleeping", False)
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def run(pid, model, context, language):
    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    shell = c.WinDLL("shell32", use_last_error=True)
    ptr = c.c_void_p
    result = c.c_ssize_t
    callback = c.WINFUNCTYPE(result, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    for func in (user.CreateWindowExW, user.CreatePopupMenu, user.LoadIconW,
                 kernel.OpenProcess, kernel.CreateMutexW, user.SetWindowLongPtrW):
        func.restype = ptr
    user.CallWindowProcW.restype = result
    user.CallWindowProcW.argtypes = [ptr, w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    title = f"PiHarness.Tray.{pid}"
    mutex = kernel.CreateMutexW(None, False, "Local\\" + title)
    if not mutex or c.get_last_error() == 183:
        return
    process = w.HANDLE(kernel.OpenProcess(0x100000, False, pid))  # SYNCHRONIZE
    if not process.value or not listener.verified_model(pid):
        return
    hwnd = w.HWND(user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, None, None, None, None))
    if not hwnd.value:
        raise c.WinError(c.get_last_error())

    class Icon(c.Structure):
        # NOTIFYICONDATAW v2
        _fields_ = [("size", w.DWORD), ("window", w.HWND), ("id", w.UINT), ("flags", w.UINT),
                    ("message", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 128),
                    ("state", w.DWORD), ("mask", w.DWORD), ("info", w.WCHAR * 256),
                    ("timeout", w.UINT), ("title", w.WCHAR * 64), ("infoFlags", w.DWORD)]

    def tr(zh, en):
        return en if language == "en" else zh

    endpoint = f"http://127.0.0.1:{config.LLAMA_PORT}/v1"
    tip = f"PiHarness · {model} · {context}\n{endpoint}"
    visible = os.getenv("PIHARNESS_MODE") == "7"
    watch = EditorWatch() if os.getenv("PIHARNESS_FOLLOW_CODE") == "1" else None
    custom_icon = tray_icon(user) if visible else None
    icon = Icon(c.sizeof(Icon), hwnd, 1, 7, 0x8001, custom_icon or user.LoadIconW(None, 32512), tip[:126])
    restart = user.RegisterWindowMessageW("TaskbarCreated")

    def center():
        python = Path(sys.executable).with_name("pythonw.exe")
        subprocess.Popen([str(python), str(config.ROOT / "scripts/control_center.py")],
                         cwd=config.ROOT, creationflags=config.CREATE_NO_WINDOW,
                         env=clean_environment())

    def stop():
        if kernel.WaitForSingleObject(process, 0) != 0x102 or not listener.verified_model(pid):
            raise RuntimeError("Model process changed")
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", str(config.ROOT / "scripts/service.ps1"), "-Port", str(config.LLAMA_PORT),
                        "-ExpectedProcess", str(pid), "-Stop"], check=True, timeout=30,
                       creationflags=config.CREATE_NO_WINDOW)

    paused = False
    loading = False
    failure = None

    def load():
        nonlocal failure
        try:
            from piharness.desktop_runtime import start_background
            start_background(os.environ)
        except Exception as error:
            failure = error
        user.PostMessageW(hwnd, 0x8002, 0, 0)

    def popup():
        nonlocal paused, loading, failure
        if loading:
            return
        if paused:
            status = tr("已卸载 · 手动唤醒", "Unloaded · manual wake")
        else:
            status = {True: tr("休眠 · 请求唤醒", "Sleeping · auto wake"),
                      False: tr("运行中", "Running"), None: tr("状态未知", "Unknown")}[sleeping(pid)]
        menu = w.HMENU(user.CreatePopupMenu())
        try:
            user.AppendMenuW(menu, 1, 0, f"{status} · {model} · {context} tokens")
            user.AppendMenuW(menu, 1, 0, endpoint)
            user.AppendMenuW(menu, 0x800, 0, None)
            user.AppendMenuW(menu, 0, 1, tr("打开控制中心", "Open Control Center"))
            user.AppendMenuW(menu, 0, 2, tr("复制 API 地址", "Copy API URL"))
            user.AppendMenuW(menu, 0, 3, tr("复制模型 ID", "Copy model ID"))
            user.AppendMenuW(menu, 0x800, 0, None)
            if paused:
                user.AppendMenuW(menu, 0, 8, tr("唤醒模型", "Wake model"))
                user.AppendMenuW(menu, 0, 4, tr("退出托盘", "Exit tray"))
            else:
                user.AppendMenuW(menu, 0, 6, tr("立即休眠（手动唤醒）", "Sleep now (manual wake)"))
                user.AppendMenuW(menu, 0, 7, tr("重启模型", "Restart model"))
                user.AppendMenuW(menu, 0x800, 0, None)
                user.AppendMenuW(menu, 0, 4, tr("退出托盘和跟随，保留服务", "Exit tray and watcher, keep API")
                                 if watch else tr("退出托盘，保留服务", "Exit tray, keep API"))
                user.AppendMenuW(menu, 0, 5, tr("停止模型并退出", "Stop model and exit"))
            pos = w.POINT()
            user.GetCursorPos(c.byref(pos))
            user.SetForegroundWindow(hwnd)
            choice = user.TrackPopupMenu(menu, 0x102, pos.x, pos.y, 0, hwnd, None)
            user.PostMessageW(hwnd, 0, 0, 0)
        finally:
            user.DestroyMenu(menu)
        if choice == 1:
            center()
        elif choice in (2, 3):
            clip = Path(os.environ["SystemRoot"]) / "System32/clip.exe"
            subprocess.run([str(clip)], input=(endpoint if choice == 2 else model).encode("ascii"),
                           check=True, creationflags=config.CREATE_NO_WINDOW)
        elif choice == 4:
            user.PostQuitMessage(0)
        elif choice in (5, 6, 7):
            if user.MessageBoxW(hwnd, tr("此操作将中断所有模型连接，继续？",
                    "This will interrupt all model connections. Continue?"), "PiHarness", 0x124) != 6:
                return
            stop()
            if choice == 5:
                return
            paused = True
            user.SetWindowTextW(hwnd, "PiHarness.Paused")
            icon.tip = tr("PiHarness · 已卸载，点击唤醒", "PiHarness · Unloaded, click to wake")
            shell.Shell_NotifyIconW(1, c.byref(icon))
        if choice in (7, 8):
            import threading
            loading, failure = True, None
            icon.tip = tr("PiHarness · 正在加载…", "PiHarness · Loading…")
            shell.Shell_NotifyIconW(1, c.byref(icon))
            threading.Thread(target=load).start()

    @callback
    def dispatch(window, message, wp, lp):
        nonlocal loading
        try:
            if message == 0x8003 and paused and not loading:
                user.PostQuitMessage(0)
                return 0
            if message == 0x8002 and loading:
                loading = False
                if failure:
                    icon.tip = tr("PiHarness · 加载失败，点击重试", "PiHarness · Load failed, click to retry")
                    shell.Shell_NotifyIconW(1, c.byref(icon))
                    user.MessageBoxW(hwnd, str(failure), "PiHarness", 0x10)
                else:
                    user.PostQuitMessage(0)
                return 0
            if message == 0x113 and watch and not loading and wp == 1:  # WM_TIMER
                if watch.closed(code_visible(user, kernel)):
                    user.KillTimer(hwnd, 1)
                    if paused:
                        user.PostQuitMessage(0)
                    else:
                        stop()
                return 0
            if visible and message == icon.message and lp in (0x202, 0x205):
                popup()
                return 0
            if visible and message == restart:
                shell.Shell_NotifyIconW(0, c.byref(icon))
                return 0
            if message == 0x10:
                user.PostQuitMessage(0)
                return 0
        except Exception as error:
            user.MessageBoxW(hwnd, str(error), "PiHarness", 0x10)
            return 0
        return user.CallWindowProcW(previous, window, message, wp, lp)

    previous = user.SetWindowLongPtrW(hwnd, -4, dispatch)
    if not previous or (visible and not shell.Shell_NotifyIconW(0, c.byref(icon))):
        raise RuntimeError("Shell_NotifyIcon failed")
    try:
        if watch:
            watch.closed(code_visible(user, kernel))
            if not user.SetTimer(hwnd, 1, 5000, None):
                raise c.WinError(c.get_last_error())
        user.SetPropW(hwnd, "PiHarness.Policy", 4 + visible + 2 * bool(watch))
        user.SetWindowTextW(hwnd, title)
        msg = w.MSG()
        # Wait on the actual server process and the window queue, including while the model sleeps.
        while True:
            count = 0 if paused else 1
            if user.MsgWaitForMultipleObjects(count, c.byref(process), False, -1, 0x4ff) != count:
                break
            while user.PeekMessageW(c.byref(msg), None, 0, 0, 1):
                if msg.message == 0x12:
                    return
                user.TranslateMessage(c.byref(msg))
                user.DispatchMessageW(c.byref(msg))
    finally:
        if visible:
            shell.Shell_NotifyIconW(2, c.byref(icon))
        if custom_icon:
            user.DestroyIcon(w.HICON(custom_icon))
        user.DestroyWindow(hwnd)
        kernel.CloseHandle(process)
        kernel.CloseHandle(ptr(mutex))


def clean_environment():
    return {k: v for k, v in os.environ.items() if k not in {
        "PIHARNESS_FOLLOW_CODE", "PIHARNESS_IDLE_SECONDS", "PIHARNESS_MODE", "PIHARNESS_PROFILE", "PIHARNESS_AUTO_CTX",
        "PIHARNESS_PLANNED_PROFILE", "CTX_SIZE", "LLAMA_ARG_CACHE_RAM", "PIHARNESS_MODEL",
        "PIHARNESS_WORKSPACE", "PIHARNESS_MMPROJ", "PIHARNESS_VISION", "PIHARNESS_MANUAL_PAIR"}}


if __name__ == "__main__":
    run(int(sys.argv[1]), *sys.argv[2:5])
