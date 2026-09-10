# Qwen3.5 Heretic Vision + DeepSeek Harness for Windows

This repository provides a one-click Windows deployment script powered by **Qwen3.5-9B Heretic**, **GPU-accelerated llama.cpp**, **DeepSeek Harness**, and **Open WebUI without Docker**.

The default configuration is tuned for a laptop with an NVIDIA RTX 4070 8 GB GPU and 16 GB of system memory. It supports text and image input, local PowerShell tool execution, automatic context compaction, and an 8,192-token context window.

## What the script installs

- Qwen3.5-9B Heretic Q4_K_M language model
- Q8_0 vision projector for image input
- llama.cpp CUDA 12.4 Windows runtime
- Open WebUI in a local Python environment (Docker is not used)
- Portable Node.js and DeepSeek Harness when a suitable local installation is unavailable

The cloned repository is the deployment root. All generated paths are relative:

```text
qwen-deepseek-harness-deploy\
  .local\          detected/downloaded runtimes, WebUI data and logs
  models\source\   model files
  workspace\       local workspace
```

Before downloading anything, the script checks explicit environment-variable overrides, globally installed commands on PATH, and then this repository's `.local` directory. Set `LLAMA_SERVER_EXE` or `OPEN_WEBUI_PYTHON` only when you intentionally want to select a specific installation. It never recursively scans adjacent folders or other drives, so unrelated portable projects are not coupled accidentally. Missing components are installed under `.local`. Models, runtimes and user data are ignored by Git.

The BAT launcher explicitly prefers `.local\llama.cpp\llama-server.exe` and `.local\open-webui-venv\Scripts\python.exe`. Existing portable resources can therefore be copied into those locations before launch; downloads occur only when the required local and global resources are unavailable.

An existing portable llama.cpp folder may be copied directly below `.local\llama.cpp`; both `.local\llama.cpp\llama-server.exe` and a nested layout such as `.local\llama.cpp\llama-bin\llama-server.exe` are detected.

## Requirements

- Windows 10 or Windows 11, 64-bit
- NVIDIA GPU with a recent driver
- Recommended: 8 GB VRAM and 16 GB RAM or more
- Approximately 10 GB of free disk space
- Internet access during automatic installation
- `curl.exe` and PowerShell, included with current Windows versions

## Installation

Download or clone this repository, then run:

```text
Deploy-Qwen3.5-DeepSeek-Harness.bat
```

At the model download prompt, choose:

- `1` or press Enter: automatically download both recommended model files. Interrupted downloads resume automatically.
- `2`: skip model downloads and use files you downloaded manually.

The script detects or installs the runtimes, starts llama.cpp on port `18080`, Open WebUI at `http://127.0.0.1:3000`, and DeepSeek Harness on port `3080`. Port `18080` avoids the common `8080` conflict with Unity MCP.

## Manual model download

When choosing option `2`, download **both** files:

1. [Qwen3.5-9B-heretic-Q4_K_M.gguf (5,629,109,088 bytes)](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/Qwen3.5-9B-heretic-Q4_K_M.gguf?download=true)
2. [mmproj-Qwen3.5-9B-heretic-Q8_0.gguf (624,229,696 bytes)](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf?download=true)

Place them, without renaming, in:

```text
models\source
```

SHA-256 checksums:

```text
Qwen3.5-9B-heretic-Q4_K_M.gguf
5245e9284f3d07139b0425bd0372e9436044a326c7a7347980bf3ad0aa461a4b

mmproj-Qwen3.5-9B-heretic-Q8_0.gguf
70ddd3ae0ba31ef4260493fa8df507d5f58a90727215a4217c21bce037bd2f67
```

The main GGUF handles language generation. The separate `mmproj` file is required for image understanding.

## Optimized runtime settings

| Setting | Value |
| --- | --- |
| Context window | 24,576 tokens |
| Parallel slots | 1 |
| GPU layers | 99 / full offload when memory permits |
| KV cache | Q4_0 for keys and values to fit the larger context in 8 GB VRAM |
| Flash Attention | Enabled |
| Minimum image tokens | 1,024 |
| Thinking mode | Disabled to prevent reasoning from exhausting the response limit |
| Temperature | 0.6 |
| Top-p | 0.95 |
| Top-k | 20 |
| Model API | `http://127.0.0.1:18080/v1` |
| Open WebUI | `http://127.0.0.1:3000` |
| Harness UI | `http://127.0.0.1:3080` |

The configuration prioritizes agent reliability while fitting within an 8 GB GPU. Actual speed and memory use depend on the GPU power limit, driver, prompt length, and image size.

Thinking mode is intentionally disabled through llama.cpp chat-template parameters. In testing, the default thinking mode could consume the complete response budget before producing a final answer, causing repeated `continue` prompts to hit the limit again.

Open WebUI is configured as a lightweight text-and-image chat frontend. Local RAG embedding-model initialization and automatic embedding downloads are disabled, so startup does not fetch unrelated sentence-transformer assets.

DeepSeek Harness uses a repository-local `Local Efficient Mode` preset. It prunes oversized tool output aggressively and instructs the agent to use format-aware readers for binary documents such as ODS/XLSX instead of sending raw binary content into the model context.

## Files and logs

```text
models\source              Model files
workspace                  Workspace
.local\logs                Runtime logs
.local\open-webui-data     Open WebUI data
.local\harness-home        Harness configuration
```

If startup fails, inspect:

```text
.local\logs\llama-server-error.log
.local\logs\open-webui-error.log
.local\logs\deepseek-harness-error.log
```

## Important notes

- `Heretic` means the model was modified to reduce refusal behavior. It does not bypass Windows permissions, Harness sandboxing, approval policies, or network restrictions.
- The model is community-maintained. Its uncensored and quality claims are not independently guaranteed by this repository.
- Local 9B models remain less reliable than large hosted models on long, multi-step agent tasks.
- Review commands and file changes before granting elevated privileges.
- Model licensing and acceptable use remain the user's responsibility. See the [model repository](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF) for details.

## Upstream projects

- [Qwen3.5-9B Heretic GGUF](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [DeepSeek Harness](https://github.com/deepseek-ai/DeepSeek-Harness)

## License

This repository contains deployment and configuration code only. Qwen, model derivatives, llama.cpp, Node.js, and DeepSeek Harness retain their respective licenses.
