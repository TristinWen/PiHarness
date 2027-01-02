<h1 align="center">PiHarness</h1>
<p align="center"><strong>Run GGUF models on Windows, work with code, and ask questions about your files.</strong></p>
<p align="center">
  English · <a href="README.md">简体中文</a> &nbsp; | &nbsp;
  <a href="https://github.com/TristinWen/PiHarness/archive/refs/heads/main.zip">Download bilingual ZIP</a> ·
  <a href="https://github.com/TristinWen/PiHarness/releases">Releases</a> ·
  <a href="QUICKSTART.en.txt">Quick start</a> · <a href="ARCHITECTURE.md">Architecture</a>
</p>

PiHarness brings model selection, vision projectors, Pi Agent and llama.cpp into one desktop control center. Use the same model in a terminal or browser, or search your documents without loading a model. **Local inference needs no cloud API key.**

![Control Center with Bonsai 2.5 27B selected as the 64K default and shortcuts to Bonsai 2 and Ornith](docs/screenshots/en/launch.png)

[First launch](#first-launch) · [Ask your library](#ask-your-library) · [Benchmarks](#benchmarks) · [Troubleshooting](#troubleshooting) · [Workspaces and data](#workspaces-and-data)

## First launch

[Download the main branch ZIP](https://github.com/TristinWen/PiHarness/archive/refs/heads/main.zip) or clone the repository. Extract the entire archive to a writable folder. **Use the main branch for English controls.** The v0.1.0 desktop shipped in Chinese only. Model weights and third-party runtimes are separate downloads.

### 1. Prepare your environment

| What you want to do | What you need |
| --- | --- |
| Open the desktop app and search text files | Windows x64 and [Python 3.11](https://www.python.org/downloads/windows/) with Python Launcher and Tcl/Tk |
| Run a model | An NVIDIA GPU and driver, the [PrismML llama.cpp Windows CUDA x64 runtime](https://github.com/PrismML-Eng/llama.cpp/releases), and a compatible GGUF model |
| Use Pi Agent | [Git for Windows](https://gitforwindows.org/) with Git Bash. The launcher downloads Node.js, Pi and other dependencies as needed |
| Index PDFs with a text layer | Run `py -3.11 -m pip install pypdf` in PowerShell. Scanned pages need OCR first |

Choose a `win-cuda-…-x64` build compatible with your driver. If PrismML ships the CUDA libraries separately, extract the matching `cudart` archive into the same folder. The executables should sit directly inside `llama-prism`.

### 2. Add a model

Already have a compatible GGUF? Use it directly. For a first run, try **Bonsai 2.5 27B Uncensored**. Choose one community build below and keep its original filename under `models/source/`.

| Direct model download | File size | Suggested text window | Use case |
| --- | ---: | --- | --- |
| [Bonsai 2.5 27B Uncensored · PTQ1_0](https://huggingface.co/MECHANISIS/Ternary-Bonsai-2.5-27B-Uncensored-GGUF/resolve/main/Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf?download=true) | 5.99 GB | 64K | Primary model for coding, multi-file edits and offline tasks |
| [Bonsai 2 27B Abliterated · PTQ1_0](https://huggingface.co/BoldingBuilds/Ternary-Bonsai-2-27B-Abliterated-PTQ1_0-GGUF/resolve/main/Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf?download=true) | 5.95 GB | 64K | Fallback and reproducing earlier results |
| [Ornith 1.5 9B Heretic · Q4_K_M](https://huggingface.co/Thunder13240/Ornith-1.5-9B-heretic-GGUF/resolve/main/Ornith-1.5-9B-heretic-Q4_K_M.gguf?download=true) | 5.63 GB | 64K, try 128K for long documents | Quick answers and long-document retrieval |

These windows reflect text-only runs on an **RTX 4070 Laptop GPU with 8 GB VRAM**. Allow extra VRAM for the KV cache, compute buffers and optional vision projector. Start with automatic estimation or try 32K if memory is tight. Both Bonsai builds require the PrismML runtime.

**Optional official builds.** For [original Bonsai 2 27B](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf), choose one of the first two files below.

| File | Download | When to use it |
| --- | ---: | --- |
| [PTQ1_0 model][ptq] | 5.95 GB | Smaller of the two models. A good starting point for text |
| [PQ2_0 model][pq] | 7.21 GB | Alternative quantization with a larger footprint |
| [Q8_0 vision projector][vision] | 0.63 GB | Optional image input for this model family |

```text
PiHarness/
├── control_center.bat
├── start.bat
├── llama-prism/
│   ├── llama-server.exe
│   ├── llama-cli.exe
│   └── ggml-cuda.dll       …and the remaining runtime DLLs
└── models/source/
    └── Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf
```

Bonsai 2 PTQ1_0 and PQ2_0 require the PrismML runtime. Files with a separate `mmproj` marker in their names appear in the vision projector list. If you browse for a projector manually, confirm it matches your model.

### 3. Start a session

1. Double-click `control_center.bat`. The language button at the bottom of the sidebar switches between English and Chinese. PiHarness remembers your choice.
2. On **Launch**, pick the main model. Start with **Off · Text only** and **Balanced · Auto**. Leave the context field blank.
3. For a first chat, choose **Llama Web** and click **Start session**. Watch the terminal for loading progress. When the browser opens, try “Introduce yourself in one sentence.”

**Set a default.** Select your model, enter a context size and click **Set default**. For a 64K window, enter `65536` if your hardware supports it. Use **Save defaults** to update the settings later. In `start.bat`, press Enter at the model prompt to pick the default.

**Switch for one session.** Select another model and click **Start session**. Control Center remembers the context, profile and vision projector for each model and opens with the default next time. The banner shows your selection. The status below the settings shows the running server. Selecting a model alone leaves the server untouched.

| Task | Interface | Where it runs |
| --- | --- | --- |
| Read code, edit files and run commands with an agent | Pi Agent CLI | Terminal |
| Use Pi and project tools in a browser | Pi Agent Web | `http://127.0.0.1:30141` |
| Run the model directly without Pi dependencies | Llama CLI | `llama-cli.exe` |
| Chat in a browser with automatic history summaries | Llama Web | `http://127.0.0.1:18081` |

Prefer a terminal menu? Run `start.bat`. Choices 1–4 follow the table above, and choice 5 runs a benchmark. Both Pi interfaces and Llama Web share the model server at `127.0.0.1:18080`. **Switching models affects other sessions using that server.**

### Optional split Qwen4 models

Keep all GGUF shards of one quantization together with their original names and select `00001-of-00002.gguf`. PiHarness uses `.local/llama-qwen4/` for the `qwen4exp` architecture and keeps Bonsai on `llama-prism/`.

The tested Windows build is [llama.cpp b13917](https://github.com/ggml-org/llama.cpp/releases/tag/b13917). Extract the Windows CUDA 12.4 x64 binaries and matching cudart archive into the Qwen4 directory so it directly contains `llama-server.exe` and `ggml-cuda.dll`. If the log reports `unknown pre-tokenizer type: 'qwen4'`, check the runtime version. Reducing context cannot fix tokenizer incompatibility.

### Use a local model in VS Code

Select a model and context in Control Center, choose a mode below, then click **Start in background**.

- **System tray** (menu 7, Control Center default) closes Control Center once the server is ready and keeps the model loaded. Right-click the icon to check status, copy connection details, restart, or **Stop model and exit**. Exiting the tray alone keeps the API running and ends VS Code monitoring.
- **Background API** (menu 6) runs without an icon. By default only the server stays running. Stop it from Control Center or with `stop.bat`.

Neither mode opens a Pi session. Control Center remembers your selection. Uncheck **Close when ready** to keep it open.

In your OpenAI-compatible extension, set the base URL to `http://127.0.0.1:18080/v1` and enter the selected model ID, for example `bonsai-2.5-27b`. The extension manages tool calls. Stop the existing service before changing models, context sizes or background policies.

| Option | Behavior |
| --- | --- |
| Always loaded (default) | Idle time and closing VS Code leave the server running. |
| Idle sleep (optional) | Releases model VRAM after 10, 30 or 60 idle minutes. The API keeps listening and the next request wakes the model. |
| Stop when all VS Code windows close (optional) | Enables a window watcher. After it sees VS Code or Insiders, closing all editor windows stops the shared API after about 10–15 seconds, disconnecting other clients too. Minimizing is fine. |
| Tray → Sleep now | Unloads the model and stops the API. Choose **Wake model** in the tray to start it again. |

## Ask your library

Try the included [QUICKSTART.en.txt](QUICKSTART.en.txt) first. Full-text search works even before you download a model.

1. Open **Knowledge → Import files** and select `QUICKSTART.en.txt`.
2. Enter “desktop control center” and click **Search** to see matching passages.
3. With Pi Agent or Llama Web running, enter “Which file opens the desktop control center?” and click **Ask library**. Check the source below the answer for `control_center.bat`.

![The English Knowledge page answers a question about startup and cites QUICKSTART.en.txt with the original passage](docs/screenshots/en/knowledge.png)

**What gets indexed.** Only the files you import. Supported formats include Markdown, plain text, CSV, JSON, common source files, text PDFs, Word (.docx) and Excel (.xlsx), up to 32 MiB each. SQLite FTS5 ranks results with BM25 and indexes Chinese characters and adjacent pairs. No embedding model is required. Click **Refresh index** after editing a file. Failed updates preserve the last indexed copy. Removing an entry leaves the original file intact.

**What the model sees.** The desktop sends your question and up to three excerpts of 650 characters each to the local model. Results show a source path and a starting line or PDF page. Check important claims against the passages, since the model generates its own citations.

<details>
<summary>Search from Pi or PowerShell</summary>

In a new Pi session, try “Use `knowledge_search` to look up the VRAM budget. Cite each file and starting line.” The standalone Llama interfaces do not load Pi extensions.

Run these commands from the project root. If you switched folders on the desktop, set `PIHARNESS_WORKSPACE` to the same folder first.

```powershell
py -3.11 scripts/knowledge.py add README.en.md ARCHITECTURE.md
py -3.11 scripts/knowledge.py search "VRAM budget"
py -3.11 scripts/knowledge.py list
py -3.11 scripts/knowledge.py refresh --verify
py -3.11 scripts/knowledge.py --library research folder D:\Notes
py -3.11 scripts/knowledge.py --library research duplicates
```

Before removing a document, check its ID with `list`. In `py -3.11 scripts/knowledge.py remove 1`, replace `1` with that ID.

</details>

### Manage collections and local inference

- **Manage → Import folder** recursively indexes supported files. It skips dot-prefixed items, symlinks, `node_modules` and `__pycache__`. Exclude private material before importing. Cancelling a batch keeps completed documents.
- **Switch or create library** creates independent collections within the workspace. New Pi sessions inherit the selected library. The initial collection is `default`. **Duplicates** groups identical files by digest and keeps the originals.
- **Check indexed files every minute** is opt-in. It checks registered paths in the current collection. New files require another import. Refresh skips unchanged sizes and modification times. Run `refresh --verify` for a full digest check. Close older clients and back up workspace data before the automatic index migration.
- Answers stream into the results panel. Click an underlined citation to preview the current source. Excel references use the worksheet XML number. Office extraction reads stored text and cached cell values, excluding embedded images, layout and formula evaluation.

| Optional feature | Setup |
|---|---|
| OCR | Install Tesseract and language data on PATH. PNG and JPEG imports use OCR. Set `PIHARNESS_OCR=1` to process PDF pages without text. Select languages with `PIHARNESS_OCR_LANG`, for example `chi_sim+eng`. |
| Hybrid retrieval | Install NumPy and point `PIHARNESS_VECTORS` at a local word2vec text file with a word count and dimension header. Similar terms supplement sparse full-text results. |
| Other local chat servers | Set `PIHARNESS_CHAT_ENGINE` to `ollama`, `lmstudio` or `openai-local` on ports 11434, 1234 or 8080 respectively. Override the last port with `PIHARNESS_CHAT_PORT`. Select a model with `PIHARNESS_CHAT_MODEL`. |

Set variables before launching the desktop. Default answers use a verified llama-server process. Other adapters apply only to desktop library answers. Start a trusted local server first. It receives the question and excerpts on loopback. PiHarness cannot verify third-party processes or constrain their outbound connections. See the [tested optional dependencies](requirements-optional.txt).

## Benchmarks

### Long contexts on PrismML b12397

RTX 4070 Laptop 8 GB, text only, one slot, full GPU offload, Q4_0 KV, Flash Attention, microbatch 256. Short-prompt generation speeds in tokens/s are medians of three trials at 32K and 64K and single samples elsewhere.

| Model | 32K | 48K | 64K | 96K | 128K |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bonsai 2 27B Abliterated PTQ1_0 | 36.28 | 34.38 | 36.28 | 34.47 | 19.51 |
| Ornith 1.5 9B Heretic Q4_K_M | 43.08 | 43.19 | 44.38 | 43.05 | 40.32 |

Both models retrieved a six-digit number placed before repeated padding. Bonsai at 64K processed 65,177 prompt tokens in 101 seconds. Ornith at 128K processed 130,713 in 95 seconds. Complex tasks and multi-turn sessions need separate evaluation. Bonsai at 128K used about 7,941 MiB across the GPU after a short prompt. Start with 64K.

Stop the model service first. Check each window with a short prompt, then fill one window for retrieval. Set `PIHARNESS_KV_CACHE=q4_0` to force Q4 precision.

```powershell
$model = "models/source/Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf"
py -3.11 scripts/check_context.py $model --windows 32 48 64 96 128
py -3.11 scripts/check_context.py $model --windows 64 --fill
```

### Runtime comparison

Both builds used the same GGUF files, CUDA 12.4 dependencies and full GPU settings above. Thinking and prompt reuse were disabled, with temperature 0 and seed 42. Each trial used 35 input tokens and generated 64 tokens. Median generation rates over three runs exclude startup and prefill.

| Model and window | b10685 | b12397 | Change |
| --- | ---: | ---: | ---: |
| Bonsai 32K | 29.53 | 36.28 | +22.9% |
| Bonsai 64K | 29.44 | 36.28 | +23.2% |
| Ornith 64K | 40.05 | 44.38 | +10.8% |

On Windows x64 with an existing CUDA 12 installation in `llama-prism`, download the main `win-cuda-12.4-x64.zip` archive from [PrismML b12397](https://github.com/PrismML-Eng/llama.cpp/releases/tag/prism-b12397-30256a2). Close all llama processes and run `py -3.11 scripts/upgrade_prism.py "path-to-zip"`. The script verifies SHA-256, reuses the existing CUDA 12 DLLs and preserves the original directory at `.local/prism-before-b12397`. To roll back, stop the services, rename the active `llama-prism` directory and move the backup back to `llama-prism`.

### Earlier measurements including vision projectors

On a **GeForce RTX 4070 Laptop GPU with 8 GB VRAM and 16 GB system RAM**, Ornith 9B generated about 39 tokens/s at a 40,960-token window. Bonsai 2 27B generated about 30 tokens/s at 16,384. The table shows **throughput at the suggested context size** for each configuration.

| Model tested | Projector | Suggested context (tokens) | Time to first token | Tokens/s |
| --- | --- | ---: | ---: | ---: |
| Ornith 1.5 9B Heretic Q4_K_M | Off | 40,960 | 0.20 s | 39.01 |
| Ornith 1.5 9B Heretic Q4_K_M | BF16 | 20,480 | 0.42 s | 40.83 |
| Ternary Bonsai 2 27B Abliterated PTQ1_0 | Off | 16,384 | 0.55 s | 30.30 |
| Ternary Bonsai 2 27B Abliterated PTQ1_0 | Q8_0 | 10,240 | 0.53 s | 30.43 |

Each configuration ran one short prompt at each of three window sizes, generating up to 64 tokens. Timing started after server startup. Vision runs loaded the projector but used text input. These measurements describe the listed variants under one machine’s load. They do not measure long-document throughput or image comprehension.

**Benchmark your machine.** Stop the model server under **Services** to free port `18080`. On **Launch**, select a model and projector, clear the context field and click **Benchmark**. Current builds warm up each window, run three short prompts and one longer prompt, and sample whole-GPU peak memory. Windows with at least 256 MiB of free VRAM and 768 MiB of free RAM take priority. If none qualify, all successful runs count. Each score is the lower of median short throughput and long throughput. The largest window within 90% of the best score wins. Choose **Measured** to reuse the result.

<details>
<summary>View recorded runs, performance profiles and memory fallback rules</summary>

![Benchmarks by model and projector, including peak speed and per-run memory readings](docs/screenshots/en/benchmarks.png)

| Profile | `PIHARNESS_PROFILE` | Context selection |
| --- | --- | --- |
| Balanced | `balanced` | Estimate from GGUF metadata, weights, projector and available VRAM, capped at 64K |
| Fast | `fast` | Cap the estimate at 8,192 |
| Low VRAM | `low` | Use 4,096 |
| Long | `long` | Try up to twice the estimate through 64K. Allow 96K and 128K when budgeted. Step down on automatic load failures |
| Measured | `measured` | Use the matching model, projector and runtime record within the current budget. Fall back to automatic sizing if missing |

A manual desktop context overrides the profile. In a terminal, `CTX_SIZE` overrides the profile within 512–262,144 tokens and the detected model limit. This example affects only the current PowerShell session and its child processes.

```powershell
$env:PIHARNESS_PROFILE = "measured"
.\start.bat --terminal-host
```

The VRAM budget reserves 768 MiB for the desktop and compute buffers. Without usable model metadata, the fallback is 49,152 tokens for Bonsai 2 27B and 24,576 for other models. PiHarness reuses successful fitting strategies for the same model, projector, runtime and context. When weights, projector and estimated KV memory exceed available VRAM, the server starts with automatic layer fitting. Otherwise it tries full GPU offload first. Both paths use one slot, automatic KV precision (Q8 when it fits, otherwise Q4) and Flash Attention. After a memory allocation failure, it retries with 512 MiB and then 2,560 MiB of headroom. Automatic profiles can also step down the window. Native Llama CLI uses automatic layer fitting directly.

</details>

### Runtime tuning

- Low VRAM mode uses a physical prompt batch of 128. Other profiles use 128 below 256 MiB of estimated headroom after weights and KV, 256 below 768 MiB, and the runtime default otherwise. An explicit `LLAMA_ARG_UBATCH` takes precedence. Smaller batches can reduce temporary memory use at the cost of slower long-prompt processing.
- A running model can lower the estimated window on the next launch. When the automatic profile matches, PiHarness checks the model, projector, actual context and process before reusing the server. A manual window requires the matching actual size. Stop the old server before changing batch settings.
- Compare runs with the same model, projector, context and inputs. Pause competing GPU workloads. Benchmark records include initial, minimum sampled and final free VRAM along with launch parameters. The recommendation favors windows that retain headroom throughout sampling.

## Troubleshooting

Run `diagnose.bat` or choose **Services → Run checks**. Logs live in `.local/logs/`. For live memory readings, run `py -3.11 scripts/doctor.py --watch`.

| Symptom | First check |
| --- | --- |
| The desktop will not open | Run `py -3.11 -m tkinter`. If no test window appears, check Python Launcher and Tcl/Tk |
| The model list is empty | Check `models/source/`, click **Refresh** or use **Browse GGUF** |
| A CUDA DLL is missing or the model fails to load | Check for a nested runtime folder and mismatched CUDA libraries, then read `llama-server.log` |
| Out of memory or unexpectedly slow output | Disable vision, clear the manual context and select Low VRAM. Check for other models on the GPU |
| A port is busy | Verify the listener and its owner. Closing the desktop leaves independent sessions running. Use `stop.bat` to stop this installation’s services |
| Pi fails to start | Check Git Bash, then run `install_pi.bat` or `install_pi_web.bat` as needed |
| Search returns no documents | Check the workspace, refresh the index and try shorter terms. Scanned PDFs need OCR |

<details>
<summary>View services, verify downloads and roll back an installation</summary>

![Services page showing local listeners, log access and diagnostic controls](docs/screenshots/en/services.png)

For a release ZIP, download the matching `.sha256` file. In the download folder, substitute your version in the example and compare the two hashes.

```powershell
$zip = "PiHarness-v0.1.0-windows-x64.zip"
(Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash
Get-Content -LiteralPath "$zip.sha256"
```

`deploy.cmd` initializes the environment and attempts to start the model and Web proxy. The installers verify the Node.js 24.20.0 x64 ZIP and pin Pi Agent 1.12.0 and Pi Web 0.25.0. The Pi Web workspace patch depends on that version. Successful upgrades retain the previous runtime under `.local/`.

Stop related services first. Run `py -3.11 scripts/runtime_swap.py pi .local/pi.backup-ID` with the actual backup path printed by the installer. For Pi Web, use `pi-web` and `.local/pi-web.backup-ID`.

</details>

### Control center tools

- **Model details** shows the GGUF tensor parameter count, quantization from the filename, suggested window and estimated VRAM. Runtime overhead and other applications affect actual usage.
- **Services** charts RAM and VRAM alongside CPU load, GPU activity, temperature and power. Generation speed and context occupancy depend on available logs and server endpoints. Restart interrupts generation and requires a model launched and verified by this version.
- **Tools** exports the displayed diagnostics and backs up or restores language, launch mode, performance profile and context preferences. Paths, sessions, models and libraries stay local. Check diagnostic paths before sharing. Startup checks for GitHub releases are opt-in.
- **Sessions** searches the current workspace, pins favorites and exports Markdown or full JSON events. Close and unpin a session before archiving or restoring it. JSON can include tool arguments. **Global summaries** shows the latest 100 Llama Web summaries across workspaces.

See the [changelog](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md).

## Workspaces and data

**Switch folder** changes the library and the working directory for future Pi sessions. In PowerShell, point `$env:PIHARNESS_WORKSPACE = "D:\Projects\Demo"` to an existing folder. Pi can edit files and run commands, so check the selected workspace first. Dependency downloads, `websearch` and `webfetch` use the network. Indexes are stored as plain text, and retrieved excerpts can become part of conversation history.

| Location | Contents |
| --- | --- |
| `.local/sessions/` | Active Pi sessions, one JSONL file per conversation, across workspaces |
| `.local/session-archive/` | Archived Pi sessions |
| `.local/pi-data-bonsai/` | Default workspace settings and `knowledge.sqlite3` |
| `.local/workspaces/<id>/` | Settings and index for each other workspace |
| `.local/desktop.json` | Interface language and recent launch settings |
| `.local/profiles/` | Benchmarks by model, projector and runtime |
| `.local/logs/` | Runtime logs |

**Resume a Pi conversation.** To continue a Pi Web chat in Pi CLI, close the chat in Web, open the same workspace and enter /resume. PiHarness stores Pi chats in .local/sessions/. To switch back, close the CLI session and select it in Pi Web. Avoid writing to one session from two clients. Local and OpenAI modes keep separate credentials and model settings. Continuing with OpenAI can send earlier messages and tool output to the cloud. Temporary sessions and Llama Web chats are not part of this store.

**Upgrading an existing installation.** The launcher does not migrate old files automatically. Close Pi and back up your history. Check the workspace data directory’s `sessions/` and `openai/sessions/` subfolders, including nested directories. Copy missing `.jsonl` files and matching `.pin` markers directly into `.local/sessions/`, not into subfolders. Skip links to the new store and never overwrite a name conflict. Verify with `/resume` in the original workspace before removing any originals.

Use Pi’s `document_read` tool for a file at a known path and `knowledge_search` to find passages across imported documents. The extension also checks for repeated tool failures and limits the size of individual edits.

<details>
<summary>Pi thinking budgets, history compression and session archives</summary>

Pi CLI and Pi Web share settings in the selected workspace. The launcher manages the default model, the `piharness` provider and context budgets. It keeps the previous JSON as a `.bak` file and preserves existing `AGENTS.md` files. Repair malformed JSON before launching.

Thinking starts off. Use `/thinking` or `Shift+Tab` to adjust it. Local output is capped at one quarter of the window up to 16,384 tokens, with up to half reserved for thinking by default. Pi scales the compaction reserve with the output budget and keeps checkpoints with goals, progress, changed files and failed steps. Llama Web summarizes history in batches. Split individual messages that exceed the available window.

With Pi thinking set to `off`, use `/adaptive on` for the current local Bonsai 2 or 2.5 27B session. Ordinary questions and summaries normally get direct answers. Common edits can use up to 128 reasoning tokens on the first turn, complex debugging and refactoring up to 384. Later tool turns get smaller budgets. Stalls and tight windows suppress extra thinking. Use `/adaptive status` or `/adaptive off`. Changing Pi’s thinking level exits adaptive mode. To opt in at startup, set `PIHARNESS_AUTO_THINKING=1` before launching.

PiHarness merges checkpoints locally on the active branch and prioritizes user constraints and corrections. Pi keeps recent turns verbatim. When older details no longer fit the summary, you can look them up. In a persistent local session, an explicit “continue” request brings forward open steps, file checks and possibly interrupted actions from this branch. The reminder itself runs no commands.

| Goal | In a Pi session |
|---|---|
| Focus compaction on database requirements | `/compact database` |
| Preview older excerpts without starting inference | `/recall database` |
| Ask the model to recover missing details | Use `session_recall` to look up “database” and follow my latest correction. |

Recall matches a literal keyword in compacted user and assistant text on this branch. It returns up to three excerpts and skips tool results, reasoning and fenced code blocks. It masks common credential formats, but keep secrets out of chat. Use `/handoff save next step` and `/handoff resume` to transfer task notes between sessions. Recall stays within the current session.

**Project memory** carries selected decisions into later sessions. In a saved local session, try `/memory set unity Use Unity 2022.3 and preserve public APIs`. Use `/memory show` to review, `/memory forget unity` to remove one note or `/memory clear` to clear this workspace.

Each workspace can store 12 notes of up to 300 characters in `.local/project-memory/`. Notes that do not fit the remaining context are skipped. Notes older than 90 days stay visible but need a new `set` before automatic reuse. Temporary sessions and cloud models skip project memory. Clearing chat history leaves notes intact. Keep credentials out of notes.

Regular startup leaves history intact. Unlike the workspace-scoped desktop manager, this script operates **across all workspaces**. By default it only previews unpinned sessions in `.local/sessions/` last modified more than 30 days ago.

```powershell
py -3.11 scripts/clean_sessions_auto.py
```

Add `--archive` to archive or `--restore` to restore. Existing destinations are skipped. Place `example.pin` beside `example.jsonl` to exclude it from archiving. The optional `scripts/launch_with_cleanup.py` entry archives old sessions before startup.

</details>

### Task progress and tool loops

Local sessions revisit the goal during extended lookups. Repeated read-only results and consecutive errors prompt a change of approach. If progress stalls, PiHarness temporarily withholds stalled lookups and eventually requests a final account of verified results and blockers. Fresh evidence, successful edits and new user requests reset stagnation tracking. Use `/progress` to check calls, failures, edits and consecutive turns without new evidence.

**Folder overview.** Ask for a brief overview of a project by name. Local Pi can use `project_brief` to select a unique child directory by partial name and sample reports, README files, source and configuration. Short overviews can finish directly from enough evidence. Specify the scope for deeper verification or comparisons. Use `/brief path` to preview the sample.

Git worktrees use a single local Git call to exclude ignored files. Sampling skips links, common dependency folders and sensitive filenames. It scans up to 12,000 entries and samples up to 12 files, using the first three pages of PDFs. Sampling and secret detection can miss information. Choose only directories you are willing to share with the model. Use `document_read` for resumable PDF, DOCX, XLSX and text excerpts cached in `.local/content-cache/`.

#### Offline tasks

- Use “fully offline” or “no network access” to suppress the bundled web tools on a local request. Add “do not execute scripts” to restrict shell tools and Codemode while retaining direct file tools. These per-request controls cannot replace a firewall or sandbox.
- The running Pi SDK supplies its installed version. Verifying the latest version requires a trusted release source. Name your local release manifest if available.
- A search for one named document starts with filenames. After four unsuccessful find or list calls, Pi requests a summary of the search. A parallel batch can exceed the limit. Supply a narrower directory or correct the filename if needed.
- When checking an implementation against requirements, include the specification and configuration paths. The Python save check can flag simple wrappers that call themselves through a rebound name. Static checks cannot guarantee correct runtime behavior.

#### Edits and verification

- For explicit read-only code structure questions, Pi starts with a source map and follows complete inventories with targeted reads. Reference queries reuse a small set of tool definitions. Errors, incomplete maps and call limits release these restrictions. Set `PIHARNESS_STABLE_READS=0` to opt out.
- For local model requests, each uninterrupted read-only segment retains the last full copy of identical long text results from the same tool. Earlier copies become references, never across user turns, writes or commands. Session files stay unchanged. Set `PIHARNESS_COMPACT_HISTORY=0` before launch to deduplicate only the latest segment.
- In trusted projects, manifests and test directories help suggest checks for Unity, .NET, Node, Python, Rust, CMake and documents. Detection runs no project scripts. Use `/progress` for per-file checks and recognized standalone test runs. Recheck code changed after testing. Collect final results from background jobs and inspect compound command output directly.
- Before finishing, PiHarness checks eligible text changes in trusted Git workspaces for conflict markers, emptied files and whitespace issues. Review shares a single extra response with truncation recovery. Set `PIHARNESS_REVIEW=0` to skip the automatic Git check. See [scope and limits](docs/checkpoint.md).
- **Permissions**: Control Center sets the default for new sessions. Use `/permissions readonly|auto|full` or `/permissions` in chat to change the current session. Read Only asks before commands and non-inspection tools. Auto (default) asks before outside writes and recognized high-risk commands. Select Yes once, Session for ordinary writes under the displayed directory, or No to deny.
- **Always enables Full Access globally**, including high-risk commands and writes anywhere, immediately for this session and by default for new sessions across workspaces. Other running sessions keep their settings. Use `/permissions auto` and confirm resetting the default to revoke it. Approval requires compatible interactive UI; unavailable prompts fail closed. These checks are not a sandbox: shell detection is heuristic and scripts or extensions running as your user can change files, including `.local/permission-mode`.

#### Controlling a task in the Pi terminal

| Goal | How to use it |
| --- | --- |
| Plan first | Enter `/plan on` before asking for a plan. Local inspection and questions remain available. This blocks agent writes, commands, network calls, MCP and scripts. Enter `/plan off` to exit. The restriction applies to agent tools only and provides no OS sandbox. |
| Track progress | `/progress` shows steps, files, verification and context usage. The model can call `update_plan` to revise steps and `request_user_input` for decisions. |
| Manage long commands | [pi-shell-jobs](https://github.com/wuchangming/pi-shell-jobs) provides `exec_command`, `write_stdin` and `/shell-jobs-sessions`. Specify `shell: "powershell"` for Windows commands. Git Bash may be the default. The lightweight install uses pipes and may display a notice about the missing optional PTY. |
| Review changes | [pi-file-diff](https://github.com/wrc093/pi-file-diff) shows edits and writes from this session in `/file-diff`. Shell content snapshots are off by default. Use `git diff` for command-generated changes. |
| Preview or undo | Ask “Show what changed in config.json.” To restore, name the file and approve the diff in Pi. |

#### Describe the task in plain language

Normal tasks need no extension commands. PiHarness offers relevant tools for the current request. The model can use Pi 1.12’s native `tool_search` for additional capabilities and `codemode` for batched reads and filtering. Automatically selected tools leave the model’s list when the next task no longer needs them. Manage manually configured MCP servers with `/mcp`.

| Try asking | What happens |
| --- | --- |
| “Find cross-file references to Spend in Wallet.cs.” | [Serena](docs/semantic-check.md) starts on demand in trusted source trees and disconnects after 120 idle seconds by default. Existing server settings take precedence. If unavailable, the model can use local search and verify matches in source. |
| “Read this page and tell me the status after loading.” | Include the full URL. Public pages use static extraction first, with offline inline script rendering when needed. [Playwright](docs/browser-check.md) can inspect the specified page and same-origin GETs in a disposable browser. Fills and clicks require confirmation. Authentication, cross-origin assets and form submissions can limit verification. |
| “Fix the configuration and show what changed.” | [Automatic checkpoints](docs/checkpoint.md) save tracked text files before edits, including pre-existing uncommitted changes. Each session remembers up to 16 files of up to 512 KiB each. Prefer Pi editing tools. New files, deletions, renames, background jobs and arbitrary scripts may have no recoverable checkpoint. |

Fresh installs share one copy of the job and review extensions across workspaces. For existing Pi 1.12 installations, run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/install_agent_tools.ps1` in PiHarness and relaunch. Native Pi commands remain usable without the optional install. Manage extensions with `pi.cmd config`.

In the Pi terminal launched by PiHarness, use `!pi.cmd --version` to check the running installation. Run `!pi.cmd update --self` only when you want to upgrade. Pi checks for a release and invokes the portable installer. Restart to switch versions. Existing `selfUpdateCommand` and `PI_SELF_UPDATE_COMMAND` overrides take precedence.

**File verification.** Local Pi checks small writes in the workspace and validates JSON, TOML, XML and Python syntax after edits. Full reads of two CSV or TSV files in one directory can compare rows and numeric totals by a unique shared key. Duplicate or ambiguous keys prevent automatic alignment. Each table is limited to 2 MiB, 20,000 rows, 64 columns and 200,000 cells. Verify column meanings, units and scope before relying on the totals. Set `PIHARNESS_FILE_CHECKS=0` before launch to disable these extra checks.

### Source navigation, documents and verification

| Goal | Example request | Scope |
| --- | --- | --- |
| Locate an implementation | Review this codebase architecture in read-only mode and verify the surcharge rate | `repo_map` uses [Repomix](https://repomix.com/guide/code-compress) to extract signatures before focused reads. It samples up to 48 sources and 1 MiB per call. Without the parser it lists paths. |
| Read a slide deck | Give a read-only summary of review.pptx including speaker notes | `document_read` uses [MarkItDown](https://github.com/microsoft/markitdown) for PPTX, EPUB and IPYNB. Notebook cells are never executed. |
| Check a large file | Review pages 26 through 30 of this PDF | PDFs have a 64 MiB limit and a four-page window. Follow `nextOffset` within the same range first. Then resume at `nextPage` with offset zero. Text and Office files have a 16 MiB limit. |
| Reconcile data | Compare both CSVs and write missing IDs and differences to result.md | Saving a short Markdown or text report can recheck two unchanged tables in the same directory. Hints can miss issues or flag valid calculations. Verify units and business meaning. |

For a fresh checkout, install the optional tools you need from the PiHarness root. Reading a file never installs a parser. PDF text requires `pypdf`. Rendering low-text pages also needs `pypdfium2` and `Pillow`. See the [tested versions](requirements-optional.txt).

```powershell
py -3.11 -B scripts/install_repo_tools.py
py -3.11 -m pip install --only-binary=:all: --target .local/markitdown "markitdown[pptx]==0.1.10"
```

Local sessions use Pi's native settlement hook for truncated answers and unresolved checks. They share a limit of one extra continuation per request. Set `PIHARNESS_RECOVERY=0` to disable it. Large duplicate reads collapse in the outgoing model context while the original session retains each result. Compaction and handoffs can carry historical check outcomes. Recheck the current files before relying on them.

Write protection applies to Pi's stock `write` tool. Use `edit` for focused changes to existing content. Shell commands and third-party extensions have separate file access. A read-only prompt does not enforce operating system permissions.

### Offline diagnostics and Unity MCP

Ask “Which processes have files open under the current folder? Include filenames and PIDs.” Pi can use `host_probe` for installed tools and nearby paths, and `windows_status` for handles, processes or listening TCP ports. Open handles need not be exclusive. Time and item limits apply. A `partial: true` result is incomplete. No processes are terminated by the scan.

Local models get guidance to interpret intent in English while retaining the original request. Trusted persistent sessions can reuse successful tool choices from the last 100 entries of the current branch. Set `PIHARNESS_EXPERIENCE=0` to opt out. Three recognized shell or connection failures of the same kind require new evidence before retrying.

`local_mcp` discovers selected Pi, Codex, Cursor, Claude and VS Code settings. In trusted projects it can connect to unauthenticated loopback HTTP endpoints with confirmation. It never imports credentials or executes configuration commands. Manage existing Pi servers with `/mcp`.

**Optional Unity support** requires an activated Editor and [MCP for Unity](https://github.com/CoplayDev/unity-mcp/tree/v10.1.0) in the project. Reuse an existing service or prepare the local server once online from the repository root for on-demand offline startup.

```powershell
uv venv --python 3.11 .local/unity-mcp/env
uv pip install --python .local/unity-mcp/env/Scripts/python.exe mcpforunityserver==10.1.0
```

Ask “Open the current Unity project and connect via MCP” in a trusted workspace. Confirm the editor and endpoint. Pi checks the instance list, defaulting to `http://127.0.0.1:8080/mcp`. If no project matches, check Start Session in the Editor. Verify instance IDs for duplicate names. No project packages are installed automatically.

**Manual offline regression**. Select Bonsai 2.5 27B at 64K in Control Center and stop the model service first. Run `py -3.11 -B scripts/evaluate_agent.py --seed 73`. A dedicated server runs handle lookup, filename recovery, config editing and addition in disposable workspaces. The summary in `.local/agent-eval.json` excludes response bodies. Change the seed to vary the data.

### Unity script checks

Choose a Unity project with `Assets` and `ProjectSettings` as the workspace. When local Pi saves a C# script in `Assets` using `edit` or `write`, the tool result includes a quick compile of the affected assembly and the first diagnostics. Run `/unity-check Assets/Shop.cs` manually or omit the path to check the default runtime assembly. Set `PIHARNESS_UNITY_CHECK=0` before launch to disable automatic checks.

Use the matching editor registered with Unity Hub or set `PIHARNESS_UNITY_EDITOR` to a trusted absolute `Unity.exe` path. Tested on Windows with Unity 2022.3. The check uses Unity's bundled Roslyn with existing compiled dependencies and skips project generators and analyzers. Verify in Unity after initial import, after assembly reference changes or when using asmref or generated code.

**Behavior tests** launch Unity and execute project code. Use trusted projects only. Close the project in the editor and install Unity Test Framework first. Run existing EditMode tests once with `/unity-tests run`. Use `/unity-tests on` to send test results and failing assertions to the model after each script edit that passes the quick check in this local session. Disable with `/unity-tests off`. Missing tests, skipped tests, timeouts and busy projects never count as a pass.

**Script navigation** is available through `/unity-index` for an overview and `/unity-index Shop` for files, types, methods, GUIDs and referencing scenes or prefabs. The model can use `unity_index`. Each project has a local cache in `.local/unity-index/` refreshed on the next query. Results use text and declaration patterns and may miss semantic references. Repeat a query marked pending to continue indexing.

## Development and upstream projects

Run these checks from a source checkout. Python tests use model fixtures. Extension tests use Node.js 24 and a mock Pi interface. See [Architecture](ARCHITECTURE.md) for the module layout and release process.

```powershell
py -3.11 -m unittest discover -s tests
node --test tests/extension.mjs
```

[PrismML llama.cpp](https://github.com/PrismML-Eng/llama.cpp) · [Pi Agent](https://github.com/earendil-works/pi) · [Pi Web](https://github.com/agegr/pi-web)

Each component and model retains its own license. PiHarness packages exclude model weights and third-party binaries.

[ptq]: https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-PTQ1_0.gguf?download=true
[pq]: https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-PQ2_0.gguf?download=true
[vision]: https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf?download=true
