# PiHarness platform

The desktop and terminal are adapters. Shared Python code lives in `scripts/piharness/` and can be imported without installing packages, opening windows, starting services or selecting a model.

| Module | Responsibility |
| --- | --- |
| config | Installation paths, ports and workspace identity |
| hardware, gguf | Memory probes and bounded metadata reads |
| models, memory | Model discovery, vision matching, context and offload policy |
| runtime | Portable dependencies, archive checks and process utilities |
| planning | Model signatures, context profiles, batch selection and ordered fallback attempts |
| services, listener | Local server startup, verified ownership, reuse and recovery |
| benchmark | Measurements and per-model profiles |
| launcher | Mode registry, selection validation, child environment and dispatch |
| knowledge, documents, vectors | Named SQLite libraries, incremental migration, offline parsers and vector expansion |
| engines | Loopback streaming adapters for desktop library answers |
| lifecycle, telemetry | Exclusive transitions, rotating events and bounded runtime observations |
| tasks, widgets, view_* | Worker dispatch, Tk components and separate page controllers |
| sessions, maintenance | Session history, portable preferences and optional release checks |
| desktop_runtime, desktop | Process and service actions, verified local question answering, native Tk views |
| api | Shared imports for adapters and the legacy deployment entry point |

Both front ends construct a LaunchPlan. The terminal runs it directly. A desktop launch passes its environment to a separate Python process running `scripts/launch.py --configured` so each interactive session has its own console and process environment. Model selection is resolved again before dispatch. Do not run slow operations in the UI event loop.

Keep installation state, configuration, indexes and logs under the ignored `.local/` tree. The Pi data directory is workspace-specific, while model and Web listeners are machine-wide. Use `services.check_listener` to verify the model PID. Windows text-only checks match the loopback port owner and executable in process. Vision verification and stop requests use `services.service_command` for additional checks. Do not assume that a busy port belongs to PiHarness.

The deployment command remains `restore.py`. The old benchmark and llama chat helper files remain compatibility entry points. To add a run mode, register its label and entry script in `launcher.MODES`, add any installation checks in `ensure_runtime`, and exercise the shared dispatch tests.


## Release builds

Run `py -3.11 tools/build_release.py v0.1.0 --ref v0.1.0` in a Git checkout to rebuild a tagged launcher. For a new version, use the intended commit in place of the ref. The output under `dist/` includes a Windows ZIP and a SHA-256 sidecar. The builder selects tracked application files from the commit and creates empty runtime and model directories. Check the unpacked control center and run the matching tests before publishing. The release bundle omits developer tests, dependencies, local data, model weights and binaries.
