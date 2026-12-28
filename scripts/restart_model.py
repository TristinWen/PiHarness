"""Restart only the verified model previously launched by this installation."""
import ctypes
import os

from launch_background import attach_tray
from piharness import config, desktop_runtime, models, services
from piharness.launcher import LaunchPlan


def restart():
    pid = config.read_settings(config.LOGS / "listener.json")["pid"]
    user = ctypes.windll.user32
    user.FindWindowW.restype = ctypes.c_void_p
    window = user.FindWindowW(None, f"PiHarness.Tray.{pid}")
    flags = user.GetPropW(ctypes.c_void_p(window), "PiHarness.Policy") if window else 0
    if flags not in (5, 6, 7):
        services.restart(pid)
        return

    mode = "7" if flags & 1 else "6"
    os.environ["PIHARNESS_MODE"] = mode
    new_pid, model, projector, actual, policy = services.restart(pid)
    env = LaunchPlan(model, projector, mode).environment()
    env.update(CTX_SIZE=str(actual), PIHARNESS_FOLLOW_CODE=str(int(bool(flags & 2))),
               PIHARNESS_LANGUAGE=desktop_runtime.settings().get("language", "zh"),
               PIHARNESS_IDLE_SECONDS=str(policy.idle_seconds), PIHARNESS_KV_CACHE=policy.kv,
               PIHARNESS_PLANNED_PROFILE=policy.plan or "", PIHARNESS_SPECULATIVE=policy.speculative,
               PIHARNESS_PROFILE=policy.plan or ("low" if policy.low else "balanced"),
               LLAMA_ARG_UBATCH=policy.ubatch or "", LLAMA_ARG_CACHE_RAM=policy.cache_ram or "0")
    os.environ.update(env)
    attach_tray(new_pid, models.model_id(model), actual)


if __name__ == "__main__":
    restart()
