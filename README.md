# QwenHarness

本仓库使用 `one_click_deploy.bat` 一键还原。BAT 会自动解决 Python 3.11 缺失问题，再调用 `restore.py` 检查、安装、配置并启动全部服务。

目标环境：Windows 10/11、NVIDIA GPU、无 Docker。一个仓库同时提供 llama.cpp 原生 UI、CLI 纯聊天和 DeepSeek Harness Agent，并复用同一个 GPU 模型服务，支持文本与图片输入。

## 交给 AI 的任务

首次部署或修复环境，直接双击 `one_click_deploy.bat`。以后双击 `start.bat`：程序先列出 `models/source` 中的模型供选择，再选择 CLI chat、llama.cpp web UI 或 QwenHarness agent。`stop_harness.bat` 停止 Agent 界面，`stop_llama.bat` 停止共享模型服务。所有 BAT 都是仓库固定入口，实际逻辑由 Python 实现。也可在终端直接还原：

```powershell
py -3.11 restore.py
```

还原程序严格按“仓库中已复制的资源 → 环境变量/PATH → 自动下载”的顺序处理。可直接把已有的 `models/source` 和 `llama-bin` 复制到仓库根目录；有效资源会被复用，只有缺失或不兼容时才下载。统一启动器会保存本次模型选择；切换模型时会安全重启本项目的共享 llama-server。

如自动还原遇到目标电脑特有问题，在本仓库根目录打开 Codex 或其他具备终端和文件操作能力的 AI，然后发送：

> 先运行并检查 restore.py，再严格按照本 README 的“部署契约”修复本机部署。只安装缺失组件；不得覆盖模型和用户数据，不得扫描或依赖无关项目目录。解决所有安装、端口、配置和启动错误，执行验收测试，并在全部通过后报告实际路径、端口、进程、GPU 加速证据和测试结果。

## 部署契约

AI 必须按以下顺序执行，并根据实际环境调整命令。

### 1. 检查系统和端口

- 使用 `nvidia-smi` 验证 NVIDIA 驱动、GPU 型号和显存。
- 检查 `18080`、`3080` 是否被占用，并识别占用进程，不能只凭端口存在就假定服务正确。
- 不得停止无关服务。Unity MCP 常用 `8080`，本项目不得占用它。
- 优先使用环境变量明确指定或 PATH 中的全局工具；否则将依赖安装到本仓库 `.local`。
- 不递归扫描其他磁盘，不依赖 `D:\Llama` 或其他便携项目。

### 2. 目录布局

所有项目数据使用仓库相对路径：

```text
llama-bin/
node-bin/
.local/
  harness/
  harness-home/
  logs/
models/source/
workspace/
```

`.local`、`models` 和 `workspace` 必须保持在 `.gitignore` 中。不得提交模型、运行时、密钥、数据库、日志或聊天记录。

### 3. llama.cpp 与模型

- 使用带 NVIDIA CUDA 后端的 64 位 Windows `llama-server.exe`；同目录必须包含 `ggml-cuda.dll` 及发行包附带 DLL。
- 找不到仓库根目录 `llama-bin`、兼容旧目录或可用全局运行时时，才下载官方 CUDA 12.4 Windows x64 包。
- 默认在以下位置查找模型：

```text
models/source/Qwen3.5-9B-heretic-Q4_K_M.gguf
models/source/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf
```

模型也可存放在任意位置。默认文件不存在时，`restore.py` 会分别要求选择主模型和 `mmproj-` 视觉投影，并持久化选择；也可通过 `LLAMA_MODEL` 与 `LLAMA_MMPROJ` 环境变量无交互指定。优先级为项目默认文件、环境变量、已保存选择。删除 `.local/model-selection.json` 即可重新选择。模型路径可以是绝对路径，但不会写入 Git 仓库。

下载地址：

- [Qwen3.5-9B Heretic Q4_K_M](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/Qwen3.5-9B-heretic-Q4_K_M.gguf?download=true)
- [Qwen3.5-9B Heretic Vision Projector Q8_0](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf?download=true)

SHA-256：

```text
5245e9284f3d07139b0425bd0372e9436044a326c7a7347980bf3ad0aa461a4b  Qwen3.5-9B-heretic-Q4_K_M.gguf
70ddd3ae0ba31ef4260493fa8df507d5f58a90727215a4217c21bce037bd2f67  mmproj-Qwen3.5-9B-heretic-Q8_0.gguf
```

服务监听 `127.0.0.1:18080`，核心参数如下：

```text
--ctx-size 24576
--parallel 1
--n-gpu-layers 99
--cache-type-k q4_0
--cache-type-v q4_0
--flash-attn on
--image-min-tokens 1024
--jinja
--reasoning off
--ui
--context-shift
```

API 使用稳定别名 `qwen3.5-9b-heretic-vision` 以兼容现有会话，实际加载模型以启动菜单选择为准。不得开启 thinking/reasoning。

### 4. 三种运行入口

- `start.bat`：推荐的统一入口；先选择模型，再选择下面三种运行方式。Qwen3.5 会自动匹配视觉投影，当前 Qwen3.8 没有匹配投影，因此按纯文本模式运行。
- `start_harness.bat`：启动 llama-server 与 DeepSeek Harness，适合 Agent、工具调用和自动上下文压缩。
- `start_llama_ui_chat.bat`：选择模型后打开 `http://127.0.0.1:18081/`。页面仍是原版 llama.cpp UI，透明 Python 代理仅在后台关闭 thinking 并压缩过长历史。
- `start_llama_cli_chat.bat`：选择同一目录中的模型，在终端流式聊天；支持 `/image "路径" 问题`、`/clear` 和 `/quit`。
- `stop_llama.bat`：只停止本仓库在 `127.0.0.1:18080` 上运行的 llama-server；不会停止 Harness，也不会终止占用该端口的其他程序。

纯聊天不依赖 Harness：`18080` 是 GPU 推理服务，`18081` 是保持原版界面的透明记忆代理。原版 UI 自己保存和切换多个聊天；相关内容继续当前聊天，无关内容新建聊天。单个聊天接近约 16,500 token 时，代理把较早内容压缩成摘要并保留约 6,500 token 近期原文，摘要缓存保存在 `.local/llama-memory.sqlite3`。原生 `context-shift` 仍作为最终安全兜底。

### 5. DeepSeek Harness

- 使用系统 Node.js 20 或更高版本；缺失或缺少 npm 时安装便携 Node.js 到仓库根目录 `node-bin`。
- 安装 `@deepseek-ai/dsh@latest` 到 `.local/harness`。
- Harness Home 使用 `.local/harness-home`，工作目录使用 `workspace`，监听 `127.0.0.1:3080`。
- 模型 Provider 使用 `openai-completions`，Base URL 为 `http://127.0.0.1:18080/v1`。
- 模型能力根据是否存在匹配的 `mmproj` 自动声明为 `[text, image]` 或 `[text]`；9B 默认上下文 24576，超过 6.5 GB 的模型默认使用 8192 以适配本机 8 GB 显存，`maxTokens: 2048`。

主会话通过专用 `isolated_task` 工具把无需历史上下文的一次性任务交给 `scripts/sdk_task.py` 和独立的 `sdk-minimal` session。Windows 没有官方 Python runtime wheel，因此本脚本使用官方公开的换行 JSON-RPC SDK 协议驱动仓库已安装的 DSH Node runtime；它不安装第二套 Harness。默认每次生成新的 session ID，结果经工具返回主 Agent，避免把独立任务的中间过程塞进主聊天上下文。Git 查询、文件统计、ffprobe 检测和独立格式转换会优先路由；需要历史、用户偏好或当前决策链的任务必须留在主会话。路由执行记录保存在 `.local/logs/sdk-router.jsonl`，不记录 prompt 正文，只记录哈希、长度、session ID、耗时和结果状态。

独立任务默认允许运行 15 分钟，外层工具在 15 分 30 秒时兜底终止其 Windows 子进程树；用户仍可从界面随时停止。普通前台 Shell 继续使用较短超时，二者互不影响。

宽任务可由一次 `isolated_task` 调用拆成最多 3 个互不依赖的一级子任务。每个子任务使用全新 session，并在单张 GPU 上顺序执行；主会话只接收截断后的短结果。子 session 不再递归拆分，以避免无限委派、总 token 膨胀和 GPU 并发争抢。

手动测试：

```powershell
py scripts/sdk_task.py "Reply only: SDK_OK"
```

创建仓库本地 `Local Efficient Mode` Agent Preset，以官方 `minimal` preset 为基础，并确保：

- 启用 `compaction-basic`、`command-compact` 和 `compaction-tool-result-pruner`。
- 上下文达到约 72% 时自动压缩，保留最近 4096 tokens；压缩摘要最多 1024 tokens，避免压缩本身生成过长内容。
- 启用官方 `repeat-tool-reminder`；完全相同的工具调用连续出现第 2、3 次时提醒模型检查已有结果并结束循环。
- 前台 Shell 超时为 180 秒；安装、编译、服务等真正长任务应在后台运行，避免隐藏交互长期占用会话。
- 工具结果裁剪参数为 `thresholdChars: 4096`、`headChars: 2048`、`tailChars: 512`。
- Persona 设置 `complete: true`、`includeRuntimeContext: false`，阻止其他 system prompt 和运行时上下文继续注入。
- 唯一 Persona 负责关闭 reasoning、限制工具输出、安全文件读取，并要求压缩前把需求、决策、进度、下一步和验证结果写入 workspace checkpoint。
- 只提供持久 PowerShell 与字符串编辑工具；编辑器最大输出限制为 4096 字符，避免工具 schema 和中间结果挤占上下文。
- 当前 Qwen 9B 不默认使用 PTC：实测简单文件元数据任务失败一次、超时一次。PTC 对更强模型可能节省工具往返，但其 SDK 提示和 TypeScript 规划成本在本机模型上得不偿失。
- 禁止用 `Import-Csv`、`Get-Content` 等文本命令读取 ODS、XLSX、DOCX、PDF、图片、可执行文件等二进制格式。
- 二进制文档必须使用格式感知解析器，并只返回用户请求的字段或摘要。
- 不得把完整二进制、超长日志或无关目录列表送入模型上下文。

## 验收标准

AI 只有在以下项目全部通过后才能宣告完成：

1. `GET http://127.0.0.1:18080/health` 返回 200。
2. `GET http://127.0.0.1:18080/v1/models` 包含 `qwen3.5-9b-heretic-vision`，并声明 multimodal 能力。
3. 文本聊天测试准确返回指定短文本，响应中不出现 thinking 内容。
4. 使用一张测试图片完成视觉输入请求。
5. `nvidia-smi` 能看到本仓库的 `llama-server.exe` 计算进程；启动日志确认模型与 mmproj 已加载。
6. `GET http://127.0.0.1:18080/` 在声明 gzip 支持时返回原生 HTML UI。
7. CLI 文本请求能够流式输出并正常退出。
8. `3080` 由本仓库的 DeepSeek Harness 监听；HTTP 401 鉴权响应可视为服务正常，但必须提供可访问的带 token 地址。
9. 使用超过 8192 tokens、低于 24576 tokens 的测试请求，确认不再出现 `exceed_context_size_error`。
10. 用 Harness 读取一个 ODS 文件，只返回指定单元格或摘要，不得把压缩包内容作为 CSV 输出。

## 长时间对话与自动压缩

`Local Efficient Mode` 会在上下文接近上限时自动压缩历史，并提前裁剪过大的工具结果，因此可以持续进行很长的多轮任务，而不需要每到 8192 tokens 就新建会话。

Harness 只在创建新会话时读取默认模型和默认 preset。已有消息或工具调用的旧会话会保留创建时的模型与模式，这是 Harness 为保证工具历史一致性而采取的固定行为。完成还原或修改配置后，请新建会话以获得 `qwen3.5-9b-heretic-vision` 和 `Local Efficient Mode`；无需删除旧会话。

它不是无限且完全无损的记忆：压缩会把旧对话转换成摘要，细节可能逐步丢失。对于长期任务，AI 应把关键需求、文件路径、已完成事项、未解决问题和验证结果写入 `workspace` 中的项目记录；后续压缩后重新读取该记录，才能稳定持续数小时或更久。

## 已验证基线

本规范曾在 NVIDIA RTX 3060 8 GB、Windows 10、Qwen3.5-9B Heretic Q4_K_M 上验证：24,576 token 上下文可启动，文本请求成功，llama.cpp 使用 GPU并提供原生 UI，DeepSeek Harness 正常监听并启用鉴权。

## 上游项目

- [Qwen3.5-9B Heretic GGUF](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [DeepSeek Harness](https://github.com/deepseek-ai/DeepSeek-Harness)

模型、llama.cpp、Node.js 和 DeepSeek Harness 分别遵循其上游许可证。本仓库不存储或分发这些二进制资源。
