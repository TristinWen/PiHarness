"""Start the loopback API without an interactive client or resident launcher."""
import os
import subprocess
import sys
import time

from piharness import config, models, planning, services


def attach_tray(pid, name, context):
    import ctypes
    find = ctypes.windll.user32.FindWindowW
    find.restype = ctypes.c_void_p
    title = f"PiHarness.Tray.{pid}"
    paused = find(None, "PiHarness.Paused")
    if paused:
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(paused), 0x8003, 0, 0)
    existing = find(None, title)
    visible = os.environ["PIHARNESS_MODE"] == "7"
    follow = os.getenv("PIHARNESS_FOLLOW_CODE") == "1"
    if existing:
        flags = ctypes.windll.user32.GetPropW(ctypes.c_void_p(existing), "PiHarness.Policy")
        if flags != 4 + visible + 2 * follow:
            raise RuntimeError("Stop the current service before changing tray or VS Code settings.")
        return
    if not visible and not follow:
        return
    child = subprocess.Popen([sys.executable, "-S", str(config.ROOT / "scripts/tray.py"),
                              str(pid), name, str(context), os.getenv("PIHARNESS_LANGUAGE", "zh")],
                             cwd=config.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=config.CREATE_NO_WINDOW)
    for _ in range(100):
        if find(None, title):
            return
        if child.poll() is not None:
            break
        time.sleep(.05)
    raise RuntimeError("API is running but tray startup failed. Manage the service from Control Center.")


def main():
    model, projector = models.resolve_models()
    if not os.getenv("CTX_SIZE"):
        os.environ["CTX_SIZE"] = str(planning.planned_context(model, projector))
        profile = os.getenv("PIHARNESS_PROFILE", "balanced").lower()
        os.environ.update(PIHARNESS_PLANNED_PROFILE=profile,
                          PIHARNESS_AUTO_CTX="1" if profile == "balanced" else "0")
    os.environ.setdefault("PIHARNESS_IDLE_SECONDS", "0")
    os.environ.setdefault("LLAMA_ARG_CACHE_RAM", "0")
    actual = services.start_selected_server(model, projector)
    state = config.read_settings(config.LOGS / "listener.json")
    pid = state.get("pid")
    if not pid or not services.check_listener(pid, projector) or state.get("model") != str(model):
        raise RuntimeError("Service changed during startup. Refresh Control Center.")
    name = models.model_id(model)
    attach_tray(pid, name, actual)
    print(f"{services.SERVER_URL}/v1  |  {name}  |  {actual} tokens")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
