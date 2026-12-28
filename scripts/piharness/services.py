from __future__ import annotations

import http.client
import json
import logging
import os
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path

from . import api as platform, hardware, lifecycle, listener, memory, models, planning, runtime
from .config import ROOT, read_settings, write_settings, write_json

SERVER_URL = f"http://127.0.0.1:{platform.LLAMA_PORT}"
API_URL = SERVER_URL + "/v1/chat/completions"
server_process: subprocess.Popen[bytes] | None = None
server_log = None


def selected_models() -> tuple[Path, Path | None]:
    return platform.resolve_models()


def _probe(path):
    # Keep refusal latency short on Windows without shortening the response deadline.
    with closing(http.client.HTTPConnection("127.0.0.1", platform.LLAMA_PORT, timeout=.12)) as conn:
        conn.connect()
        conn.sock.settimeout(2)
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status != 200:
            return None
        return json.load(response) if path == "/props" else True


def healthy() -> bool:
    try:
        return _probe("/health") is True
    except (OSError, http.client.HTTPException):
        return False


def active_state():
    try:
        props = _probe("/props")
        value = props.get("model_path")
        vision = bool(props.get("modalities", {}).get("vision"))
        context = int(props.get("default_generation_settings", {}).get("n_ctx", 0))
        return Path(value).resolve() if value else None, (vision, context)
    except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError):
        return None, None


def active_model():
    return active_state()[0]


def active_configuration():
    return active_state()[1]


def service_command(port: int = platform.LLAMA_PORT) -> list[str]:
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(ROOT / "scripts" / "service.ps1"), "-Port", str(port)]


def check_listener(pid: int, projector: Path | None) -> bool:
    if not projector:
        verified = listener.verified_model(pid)
        if verified is not None:
            return verified
    args = service_command() + ["-ExpectedProcess", str(pid)]
    if projector:
        args += ["-Projector", str(projector)]
    return subprocess.run(args).returncode == 0


def ensure_proxy() -> subprocess.Popen | None:
    process = None
    try:
        if not platform.port_open(18081):
            platform.LOGS.mkdir(parents=True, exist_ok=True)
            with (platform.LOGS / "llama-ui-proxy.log").open("a", encoding="utf8") as log:
                process = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "llama_ui_proxy.py")],
                                           cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                           creationflags=platform.CREATE_NO_WINDOW)
        platform.wait_http("http://127.0.0.1:18081/proxy-health", seconds=10)
        args = service_command(18081)
        if process:
            args.extend(["-ExpectedProcess", str(process.pid)])
        subprocess.run(args, check=True)
        return process
    except BaseException:
        if process and process.poll() is None:
            process.terminate()
            process.wait()
        raise


def stop_owned_server() -> None:
    result = subprocess.run(service_command() + ["-Stop"])
    if result.returncode:
        raise RuntimeError(f"Port {platform.LLAMA_PORT} belongs to another program; refusing to stop it.")
    _wait_for_stop()


def _wait_for_stop():
    for _ in range(30):
        if not platform.port_open(platform.LLAMA_PORT):
            return
        time.sleep(0.2)
    raise RuntimeError("The previous llama-server did not stop.")


def _load(model, projector, benchmark_context=None, *, resume=None, trial=None):
    global server_process
    server_process = None
    try:
        ctx = _start(model, projector, benchmark_context, resume, trial)
        lifecycle.event(platform.LOGS, "ready", str(ctx))
        return ctx
    except BaseException as error:
        cleanup()
        lifecycle.event(platform.LOGS, "failed", type(error).__name__, logging.ERROR)
        raise


def start_selected_server(model: Path, projector: Path | None, *, benchmark_context: int | None = None) -> int:
    with lifecycle.transition(platform.LOGS):
        return _load(model, projector, benchmark_context)


@contextmanager
def benchmark_server(model: Path, projector: Path | None, context: int, *, trial=None):
    """Hold ownership from launch through the last sample and process shutdown."""
    if context <= 0:
        raise ValueError("Benchmark context must be positive")
    with lifecycle.transition(platform.LOGS):
        actual = _load(model, projector, context, trial=trial)
        process = server_process
        try:
            if process is None:
                raise RuntimeError("Benchmark requires a dedicated model process")
            yield actual, process
            if process.poll() is not None or not check_listener(process.pid, None):
                raise RuntimeError("Benchmark listener changed during measurement")
        finally:
            cleanup()


def _preflight(model, projector, policy):
    """Check every required file before stopping a verified running server."""
    models.validate_weights(model, projector)
    llama = platform.cuda_llama(model)
    return llama, runtime.speculative_args(llama, policy.speculative)


def restart(expected_pid=None):
    with lifecycle.transition(platform.LOGS):
        state = json.loads((platform.LOGS / "listener.json").read_text("utf8"))
        if expected_pid is not None and state["pid"] != expected_pid:
            raise RuntimeError("Model process changed before restart")
        model, active = active_state()
        projector = Path(state["projector"]) if state.get("projector") else None
        if (not model or str(model) != state.get("model") or not model.is_file()
                or active != (bool(projector), state["actual"]) or (projector and not projector.is_file())
                or not check_listener(int(state["pid"]), projector)):
            raise RuntimeError("Could not verify the current model configuration")
        resume = (planning.InferencePolicy.saved(state), int(state["actual"]), int(state["requested"]))
        _preflight(model, projector, resume[0])
        subprocess.run(service_command() + ["-ExpectedProcess", str(state["pid"]), "-Stop"], check=True)
        _wait_for_stop()
        actual = _load(model, projector, resume=resume)
        return server_process.pid, model, projector, actual, resume[0]


def _start(model: Path, projector: Path | None, benchmark_context: int | None, resume=None, trial=None) -> int:
    global server_process, server_log
    if resume:
        policy, ctx, requested = resume
        automatic = False
    else:
        policy = planning.InferencePolicy.current()
        ctx = benchmark_context or platform.context_size(model, projector)
        automatic = not benchmark_context and (os.getenv("PIHARNESS_AUTO_CTX") == "1" or not os.getenv("CTX_SIZE"))
    mode = policy.plan
    state = platform.LOGS / "listener.json"
    llama, decode_args = _preflight(model, projector, policy)
    identity = planning.runtime_identity(model, projector, Path(llama), policy=policy) if Path(llama).is_file() else None
    if healthy():
        if benchmark_context or resume:
            raise RuntimeError("Model port already in use")
        try:
            saved = json.loads(state.read_text("utf8"))
            owner = int(saved["pid"])
            previous = planning.InferencePolicy.saved(saved)
            previous_request = int(saved["requested"])
            actual = int(saved["actual"])
        except (OSError, ValueError, TypeError, KeyError):
            owner = 0
        current, settings = active_state() if owner else (None, None)
        if (owner and current == model and settings == (bool(projector), actual)
                and previous == policy and saved.get("identity") == identity
                and (ctx == actual or ((automatic or mode) and ctx <= previous_request))
                and check_listener(owner, projector)):
            print(f"[OK] Reusing llama-server with {model.name}")
            return actual
        if os.getenv("PIHARNESS_MODE") in {"6", "7"}:
            raise RuntimeError("Another configuration is running. Stop it in Services before switching.")
        stop_owned_server()
        if mode:
            ctx = planning.automatic_context(model, projector)
        elif automatic:
            ctx = platform.recommended_context_size(model, projector)
    elif platform.port_open(platform.LLAMA_PORT):
        raise RuntimeError("Model port is busy or still loading. Wait for readiness before retrying.")

    platform.LOGS.mkdir(parents=True, exist_ok=True)
    gpu = hardware.gpu_memory() if policy.kv == "auto" else None
    precision = memory.select_kv(model, projector, ctx, policy.kv, gpu=gpu)
    headroom = planning.pressure(model, projector, ctx, gpu=gpu, precision=precision)

    def batch_for_window(window, remaining):
        return policy.server_batch_args(model, projector, window, remaining, identity=identity,
                                        precision=precision, benchmark=bool(benchmark_context), trial=trial)

    batch_window = ctx
    batch_args = batch_for_window(ctx, headroom)
    environment = policy.environment()
    ubatch = batch_args[-1] if batch_args else policy.ubatch
    cache = preferred = None
    record = {}
    if not benchmark_context and identity:
        try:
            cache = planning.fit_cache(identity, ctx, precision)
            record = read_settings(cache)
            preferred = planning.preferred_fit(record, headroom, ubatch)
        except (OSError, ValueError):
            cache = None
    if not resume:
        requested = ctx
    profiles = planning.load_attempts(ctx, automatic, headroom, preferred)
    if policy.kv == "auto" and precision == "q8_0" and profiles[0][1] is None:
        # Try a smaller cache before moving any model layers to the CPU.
        profiles.insert(1, ("compact KV", None, ctx))
        if preferred == "compact KV":
            profiles = profiles[1:]
    if automatic and preferred == "smaller context":
        # Only reuse a window in the current fallback sequence. Never treat a
        # cached value as a new command-line argument or shrink an explicit size.
        for index, (label, _, window) in enumerate(profiles):
            if label == preferred and window == record.get("context"):
                profiles = profiles[index:]
                break
    log_path = platform.LOGS / ("benchmark.log" if benchmark_context else "llama-server.log")
    for attempt, (label, fit_target, ctx) in enumerate(profiles, 1):
        compact = policy.kv == "auto" and precision == "q8_0" and label != "full GPU"
        if compact or ctx != batch_window:
            # Keep the original headroom and batch as the lookup key for a
            # repeat launch, but do not apply their tuning to a smaller window.
            batch_window = ctx
            if compact:
                precision = "q4_0"
            batch_args = batch_for_window(ctx, planning.pressure(model, projector, ctx, precision=precision))
        memory_args = (platform.llama_full_gpu_args(precision=precision) if fit_target is None else
                       platform.llama_memory_args(fit_target, precision=precision))
        lifecycle.event(platform.LOGS, "loading", f"{attempt}/{len(profiles)} · {label} · {ctx}")
        command = [
            str(llama), "--model", str(model), "--alias", platform.model_id(model),
            "--host", "127.0.0.1", "--port", str(platform.LLAMA_PORT),
            "--ctx-size", str(ctx), "--parallel", "1",
            *memory_args, *batch_args, *decode_args, "--jinja", "--ui",
            *platform.llama_model_args(model),
        ]
        if policy.idle_seconds:
            command.extend(["--sleep-idle-seconds", str(policy.idle_seconds)])
        if projector:
            command[3:3] = ["--mmproj", str(projector)]
        if server_log:
            server_log.close()
        server_log = log_path.open("w" if attempt == 1 else "a", encoding="utf-8", errors="replace")
        if attempt > 1:
            server_log.write(f"\n--- Retrying with {label} ---\n")
        elif "LLAMA_ARG_CACHE_RAM" in environment:
            server_log.write(f"LLAMA_ARG_CACHE_RAM={environment['LLAMA_ARG_CACHE_RAM']}\n")
        launch_env = (planning.full_gpu_environment(environment, model, projector)
                      if fit_target is None else environment)
        if launch_env.get("LLAMA_ARG_LOAD_MODE") == "none":
            server_log.write("LLAMA_ARG_LOAD_MODE=none\n")
        server_log.flush()
        offset = log_path.stat().st_size
        server_process = subprocess.Popen(command, cwd=ROOT, env=launch_env,
                                          stdout=server_log, stderr=subprocess.STDOUT,
                                          creationflags=platform.CREATE_NO_WINDOW if os.getenv("PIHARNESS_MODE") in {"6", "7"} else 0)
        print(f"Loading the selected model on GPU ({label})", end="", flush=True)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline and server_process.poll() is None:
            if healthy():
                current, configuration = active_state()
                expected = (projector is not None, ctx)
                if configuration != expected or current != model:
                    raise RuntimeError(
                        "llama-server started with unexpected model capabilities: "
                        f"expected vision={expected[0]}, context={expected[1]}; "
                        f"reported {configuration}. Check the selected GGUF/mmproj pair "
                        f"and see {log_path}."
                    )
                detail = "all model layers on GPU" if fit_target is None else f"{fit_target} MiB safety margin"
                print(f"\n[OK] llama-server: {SERVER_URL} ({detail}, {ctx} tokens, KV {precision})")
                if not check_listener(server_process.pid, projector):
                    raise RuntimeError("Unexpected llama-server process or vision projector.")
                if not benchmark_context:
                    changed = label != preferred or ctx != record.get("context")
                    if cache and not resume and headroom is not None and changed:
                        try:
                            # The cache key and headroom refer to the original request.
                            write_settings(cache, {"profile": label, "requested": requested, "context": ctx,
                                                   "ubatch": ubatch, "headroom_mb": round(headroom)})
                        except OSError:
                            print("[WARN] Could not save load profile")
                    write_json(state, {"pid": server_process.pid, "identity": identity,
                                       **asdict(policy), "requested": requested, "active_kv": precision,
                                       "actual": ctx, "model": str(model),
                                       "projector": str(projector) if projector else None})
                server_log.close()
                return ctx
            if server_process.poll() is not None:
                print()
                break
            print(".", end="", flush=True)
            time.sleep(.25)
        if server_process.poll() is None:
            raise TimeoutError("Model loading exceeded five minutes.")
        with log_path.open("rb") as stream:
            stream.seek(offset)
            error = stream.read().decode(errors="replace").lower()
        if not any(msg in error for msg in ("out of memory", "failed to allocate", "cudamalloc", "cannot allocate memory", "not enough memory")):
            raise RuntimeError(f"Model load failed (exit {server_process.returncode}). Check GGUF, projector and runtime in {log_path}")
        if attempt < len(profiles):
            print(f"GPU allocation failed; retrying with {profiles[attempt][0]}.")
            time.sleep(1)
    raise RuntimeError(f"Memory allocation failed after {len(profiles)} attempts. Reduce CTX_SIZE. See {log_path}")


def cleanup() -> None:
    global server_process, server_log
    if server_process and server_process.poll() is None:
        server_process.terminate()
        try:
            server_process.wait(10)
        except subprocess.TimeoutExpired:
            server_process.kill()
            server_process.wait()
    if server_log:
        server_log.close()
        server_log = None
