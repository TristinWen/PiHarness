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
| project_brief, repo_map | Shared file inventory, Git exclusions, sampled documents and optional Repomix source signatures |
| table_evidence, check_file | Exact decimal comparisons, draft feedback and non-executing file checks |
| unity, unity_index, unity_tests | Assembly diagnostics, incremental symbol lookup and opt-in project tests |
| engines | Loopback streaming adapters for desktop library answers |
| lifecycle, telemetry | Exclusive transitions, rotating events and bounded runtime observations |
| tasks, widgets, view_* | Worker dispatch, Tk components and separate page controllers |
| sessions, maintenance | Session history, portable preferences and optional release checks |
| desktop_runtime, desktop | Process and service actions, verified local question answering, native Tk views |
| api | Shared imports for adapters and the legacy deployment entry point |

Both front ends construct a LaunchPlan. The terminal runs it directly. A desktop launch passes its environment to a separate Python process running `scripts/launch.py --configured` so each interactive session has its own console and process environment. Model selection is resolved again before dispatch. Do not run slow operations in the UI event loop.

Keep installation state, configuration, indexes and logs under the ignored `.local/` tree. The Pi data directory is workspace-specific, while model and Web listeners are machine-wide. Use `services.check_listener` to verify the model PID. Windows text-only checks match the loopback port owner and executable in process. Vision verification and stop requests use `services.service_command` for additional checks. Do not assume that a busy port belongs to PiHarness.

The deployment command remains `restore.py`. The old benchmark and llama chat helper files remain compatibility entry points. To add a run mode, register its label and entry script in `launcher.MODES`, add any installation checks in `ensure_runtime`, and exercise the shared dispatch tests.


## Pi session storage

`scripts/launch_pi.py` sets `PI_CODING_AGENT_SESSION_DIR` and the Pi `sessionDir` setting to `.local/sessions/`. Keep this flat directory separate from `PI_CODING_AGENT_DIR`, which selects workspace and provider settings and credentials. Pi Web receives the same launch environment through `pi_environment()`. The launcher does not create compatibility links or migrate legacy files.

The desktop manager filters listing and deletion by the JSONL header’s `cwd`, not by a directory name. Archives live in `.local/session-archive/`. The standalone cleanup script works across workspaces and skips pinned files when archiving.

## Local agent integration

Pi 1.12 owns MCP, deferred tool discovery, codemode and self-update checks. PiHarness supplies the portable update command. Installation stages the shared `pi-shell-jobs` and `pi-file-diff` packages separately under `.local/agent-tools`. Launch resolves existing local packages and respects custom tool selections and Pi package filters. It does not install packages on a task's first tool call.

The job extension replaces the foreground shell in default sessions. Use PowerShell explicitly for Windows work. A yielded session is still running. A terminal exit code and the resulting files determine success. For nested codemode calls, tool checks consume Pi events and associate child IDs with the finished batch. File review uses edit and write receipts. Shell snapshots are off by default, though the review extension still enumerates filenames.

`/plan` restricts model tools to identified read operations and planning controls, without modifying the session's tool selection. It cannot sandbox the host, stop a previously launched process or police manual terminal commands. For eligible edits, Git checks the literal path and the extension keeps pre-edit bytes in session memory. A restore requires a diff, explicit UI consent and a fresh content and index check. The session never creates a stash or a checkpoint commit.

Pi’s native `tool_search` handles deferred tools. `discovery.ts` offers relevant PiHarness tools for the task, leaving custom tools outside that selection. `fallback.ts` can temporarily omit a failed lookup when another permitted tool exists. It does not replay mutations. The optional browser renderer starts a fresh offline Playwright context. The parent process mediates same-origin GETs for a user-specified page. Serena uses Pi’s native MCP transport for trusted source queries and unregisters its own idle server. See [browser checks](docs/browser-check.md), [semantic queries](docs/semantic-check.md) and [checkpoint limits](docs/checkpoint.md).

`pi-extensions/piharness-tools.ts` registers Pi hooks. Pi owns scheduling, the session tree, the file mutation queue and context projection. On local requests, `tool-loop.ts` counts completed turns and drops redundant large lookup bodies only from the outbound context. `evidence.ts` can convert a complete, focused read into an answer request. `recovery.ts` uses Pi's final settlement boundary after native retries. It shares one continuation budget between length recovery and outstanding verification.

Two MIT-licensed subsets retain their notices in source. `repetition.ts` uses the pure text detectors from [pi-anti-doom-loop 0.0.17](https://github.com/irfndi/pi-anti-doom-loop). `completeness.ts` uses patterns and path filters from [pi-vigilant 0.9.2](https://github.com/brunoj/pi-vigilant). Review both subsets when updating. Loading the full extensions as well can introduce parallel retry policies. PiHarness supplies a single compaction handler, so evaluate any replacement against the active-branch handoff and repeated compaction tests first.

Repomix receives filtered snapshots on stdin. Its Node worker runs outside the target project and never loads that project's Repomix configuration. MarkItDown receives local streams or the already fetched HTML response through named converters. Neither dependency is installed during a read. See the bilingual guides for setup and limits.

### Local task decisions

- `project.ts` reads bounded manifest and test-directory signals from trusted workspaces. It suggests relevant checks without executing scripts. `permissions.ts` uses Pi's `tool_call` and confirmation UI after plan and overwrite checks. Each extension instance serializes approval dialogs and rechecks queued calls after each decision. Session directory grants apply to ordinary writes in Auto only. Always atomically replaces `.local/permission-mode` and switches the requesting session to Full Access. Other running sessions retain their mode. Shell recognition is heuristic, not process isolation.
- `adaptive.ts` applies optional per-request budgets to local Bonsai only. The native thinking selection takes precedence. Short, explicit source lookups can reuse a small tool prefix from the current request. Recovery, explicit tool choices and missing tools retain priority.
- `verification.ts` keeps in-memory file versions and separate test results, including overlapping jobs. `activity.ts` and `recovery.ts` consume the same state. Register `checkpoint.ts` before recovery so its Git findings join the same settlement decision.
- `continuity.ts` projects bounded plan steps, uncertain operations and the latest file checks into compaction and handoff summaries. The current branch can supply a reminder on explicit continuation. Resuming does not replay calls or authorize new operations.

## Release builds

Run `py -3.11 tools/build_release.py v0.1.0 --ref v0.1.0` in a Git checkout to rebuild a tagged launcher. For a new version, use the intended commit in place of the ref. The output under `dist/` includes a Windows ZIP and a SHA-256 sidecar. The builder selects tracked application files from the commit and creates empty runtime and model directories. Check the unpacked control center and run the matching tests before publishing. The release bundle omits developer tests, dependencies, local data, model weights and binaries.
