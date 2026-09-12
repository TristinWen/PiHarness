# QwenHarness

本仓库使用 `one_click_deploy.bat` 一键还原。BAT 会自动解决 Python 3.11 缺失问题，再调用 `restore.py` 检查、安装、配置并启动全部服务。

目标环境：Windows 10/11、NVIDIA GPU、无 Docker。一个仓库同时提供 llama.cpp 原生 UI、CLI 纯聊天和 OpenCode Agent Web UI，并复用同一个 GPU 模型服务，支持文本与图片输入。

## 交给 AI 的任务

首次部署或修复环境，直接双击 `one_click_deploy.bat`。以后双击 `start.bat`：程序先列出 `models/source` 中的模型供选择，再选择 CLI chat、llama.cpp web UI 或 OpenCode Agent；启动模式直接回车默认进入 OpenCode Web UI。双击 `stop.bat` 一次关闭 OpenCode、llama UI 代理和共享模型服务。所有 BAT 都是仓库固定入口，实际逻辑由 Python 实现。也可在终端直接还原：

```powershell
py -3.11 restore.py
```

仓库预建了模型及离线下载目录。还原程序严格按“已安装文件 → 手动下载/缓存 → 环境变量/PATH → 自动下载”的顺序处理；有效资源会被复用。每次启动都会先打印可放置文件的目录树。网络下载显示 MiB、总大小和百分比，失败时保留 `.part` 文件供下次断点续传。统一启动器会保存本次模型选择；切换模型时会安全重启本项目的共享 llama-server。

如自动还原遇到目标电脑特有问题，在本仓库根目录打开 Codex 或其他具备终端和文件操作能力的 AI，然后发送：

> 先运行并检查 restore.py，再严格按照本 README 的“部署契约”修复本机部署。只安装缺失组件；不得覆盖模型和用户数据，不得扫描或依赖无关项目目录。解决所有安装、端口、配置和启动错误，执行验收测试，并在全部通过后报告实际路径、端口、进程、GPU 加速证据和测试结果。

## 部署契约

AI 必须按以下顺序执行，并根据实际环境调整命令。

### 1. 检查系统和端口

- 使用 `nvidia-smi` 验证 NVIDIA 驱动、GPU 型号和显存。
- 检查 `18080`、`4096` 是否被占用，并识别占用进程，不能只凭端口存在就假定服务正确。
- 不得停止无关服务。Unity MCP 常用 `8080`，本项目不得占用它。
- 优先使用环境变量明确指定或 PATH 中的全局工具；否则将依赖安装到本仓库 `.local`。
- 不递归扫描其他磁盘，不依赖 `D:\Llama` 或其他便携项目。

### 2. 目录布局

所有项目数据使用仓库相对路径：

```text
llama-bin/
.local/
  downloads/
    opencode/       # opencode.exe 或 Windows x64 ZIP
    llama.cpp/      # 官方 Windows CUDA ZIP（可放两个依赖包）
    models/         # 可选 GGUF 暂存区，启动时移入 models/source
    node/           # 官方 Node.js Windows x64 ZIP
  opencode/
  logs/
models/source/
workspace/
```

也兼容把压缩包直接放在 `.local/downloads/`。推荐的手动放置方式：

```text
models/source/*.gguf
.local/downloads/opencode/opencode.exe
# 或 .local/downloads/opencode/opencode-windows-x64.zip
.local/downloads/llama.cpp/*llama*win*cuda*.zip
.local/downloads/node/node-v24.20.0-win-x64.zip
```

复制后重新运行 `one_click_deploy.bat`。程序会先验证 ZIP 和其中的目标文件，再决定是否联网；不会因为文件名略有不同就直接重复下载。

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

### 4. 统一启动和停止

- `start.bat`：唯一日常启动入口；先选择模型，再选择 CLI chat、llama.cpp web UI 或 OpenCode Agent。匹配到视觉投影时自动启用图片输入。
- OpenCode Web UI 使用 `http://127.0.0.1:4096/`，底层复用本仓库的 llama-server；如果端口属于其他程序则拒绝启动或停止，避免误杀。
- `stop.bat`：整体关闭本仓库的 OpenCode、llama UI 代理和 llama-server。
- `one_click_deploy.bat`：只用于首次部署或修复依赖，完成后进入相同的模型与界面选择菜单。

纯聊天不依赖 Agent：`18080` 是 GPU 推理服务，`18081` 是保持原版界面的透明记忆代理。原版 UI 自己保存和切换多个聊天；相关内容继续当前聊天，无关内容新建聊天。单个聊天接近约 16,500 token 时，代理把较早内容压缩成摘要并保留约 6,500 token 近期原文，摘要缓存保存在 `.local/llama-memory.sqlite3`。原生 `context-shift` 仍作为最终安全兜底。

### 5. OpenCode Agent

- OpenCode 二进制安装在 `.local/opencode/opencode.exe`，当前启动器使用 `opencode web`，Web UI 监听 `127.0.0.1:4096`。
- `.local/opencode.json` 使用本地 `qwen-local` OpenAI-compatible provider，底层仍是共享的 `llama-server`，不会额外加载第二个模型服务。
- OpenCode 模型默认声明 `text + image` 输入、文本输出和附件能力；启动器会把视觉能力写入生成的 provider 配置，避免 Web UI 把图片过滤掉。
- 启动器根据实际 NVIDIA 显存、系统内存和模型文件大小动态选择上下文，不绑定 GPU 型号；RTX 3070 8GB 与 RTX 4070 Laptop 8GB 在 16GB 系统内存和默认 9B Q4 模型下都会选择经过验证的 24576 tokens。OpenCode 的模型 limit 与 llama-server 始终使用同一值。
- 自动档位为：低配/未知硬件 8192，6GB 显存与 12GB RAM 16384，8GB 显存与 16GB RAM 24576，12GB 显存与 24GB RAM 32768，16GB 显存与 32GB RAM 49152。超过约 6.5GB 的模型在不足 12GB 显存时自动限制到 16384。可用 `CTX_SIZE` 覆盖，最终值限制在 4096–49152。
- llama-server 使用 `--reasoning off`，并通过 OpenCode 指令文件关闭 thinking/reasoning 输出。上下文达到 24576 时单步输出和 compaction 预留为 4096；16384 档为 3072；更低档为 2048。
- OpenCode 默认开启自动 compaction 和旧工具结果裁剪；`reserved` 保留 4096 tokens。QwenHarness 保留针对小模型优化的短格式 continuation checkpoint，避免压缩后重复总结、输出 `Objective/object` 或遗失下一步。
- 压缩检查点使用 `TASK` 而不是 `GOAL` 标签，并明确与 Goal 插件状态解耦：普通任务压缩后即使 `get_goal` 返回空，也必须依据检查点的 `NEXT ACTION` 继续，不能把“没有持久 Goal”误判成“没有正在做的任务”。
- compaction 删除的是对话附件，不是磁盘文件；检查点现在明确要求依据其中的绝对路径、缓存路径和已完成清单重新扫描并继续，不能把 QwenHarness 工作区为空误判成用户项目不存在，也不能要求用户重新上传仍在磁盘上的文件。
- 固定安装 `@prevalentware/opencode-goal-plugin@0.1.48`。只有用户明确创建长期 Goal 时才持续运行；插件负责持久目标、完成证据、空闲续跑、重启恢复、Plan 模式保护以及轮数/时间/Token/无进展刹车。原先简单的全局 autocontinue 已移除，避免两套续跑控制器冲突。
- Goal 参数针对本机串行推理设为最多 32 次自动续跑、4 小时、连续 2 次无进展暂停。默认不再设置累计 token 上限，因为多次 compaction 的长任务会重复计入输入 token；用户显式指定的预算仍然生效。启动时，最近一个因旧版继承 80,000 token 而进入 `budgetLimited` 的未完成 Goal 会保留目标和检查点、自动迁移为无默认 token 上限后继续；更旧的暂停任务不会被同时唤醒。
- Goal 状态工具已显式放行，因此自动续跑不会询问“是否继续”；OpenCode `doom_loop` 则设为 `deny`，插件还会在同一会话第三次执行完全相同的 shell 命令前拦截。这样无需人工确认，也不会用取消安全阀来换取无人值守。
- OpenCode 服务与待处理项目可以位于不同目录；`external_directory` 已显式允许，因此用户指定 `D:\UOL\...` 等外部工作区后，后台 Goal 不会因无交互权限询问而自动拒绝读取。
- 不常驻 Context7 MCP：实测它会让每次请求额外增加约 1555 输入 tokens。改用 `library-docs` Skill 调度现有 `websearch + webfetch` 查询官方文档，只在需要时产生上下文成本。
- 内置通用能力恢复策略：遇到缺工具、格式不支持或本机能力不足时，Agent 必须先盘点现有环境、用免费网络搜索寻找开源方案、在项目或用户范围安装最小依赖、验证并重试原任务。只有免费方案和合理降级方案均失败，或确需凭据/付费许可/管理员权限/用户决策时才允许暂停。
- 大型/二进制资料通过 `document_read` 转为按 SHA-256 缓存的 UTF-8 文本，缓存位于 `.local/content-cache` 并跨 compaction 复用。PDF 的内置 `read` 被路径权限拒绝，防止“附件撑满上下文 -> 压缩 -> 再读附件”的循环；解析器仍按通用能力恢复机制免费按需安装。本地文档内容禁止用网络搜索结果替代。
- 文档采用混合提取：优先读取原生文本层；仅当每页有效字符密度过低时才缓存渲染 PNG，交给本地视觉模型逐页 OCR。每页结果必须先持久化再处理下一页，避免截图上下文和重复 OCR。
- Windows 下拒绝包含 Bash `&&`/`||` 的 shell 调用，并禁止 shell 命令直接处理 PDF；这会把本地 PDF 的处理收敛到缓存式 `document_read`，避免小模型在错误命令之间反复试探。
- 禁用与当前单 GPU 串行方案重复或低收益的内置 `task`、`todowrite`、`lsp`、`question` 工具；独立任务统一走受控的 `isolated_task`。实测完整 Agent 的空请求输入从 11854 降至约 8773 tokens。
- `.opencode/skills` 提供按需加载的库文档、诊断、验证和发布工作流；完整说明只在相关任务中进入上下文。
- `.opencode/plugins/qwenharness.js` 注册 `isolated_task` 工具。主 OpenCode 会把独立任务路由到 `scripts/opencode_task.py`，每次启动全新的 `opencode run --pure` 临时 session，最多顺序执行 3 个子任务，默认超时 15 分钟。临时会话使用 `[QwenHarness isolated]` 标题；成功、失败或超时后都会删除真实 OpenCode session，下一次运行还会清理因断电/崩溃遗留的同前缀会话，避免污染 Web UI。结果摘要和被删除的 session ID 记录在 `.local/logs/opencode-router.jsonl`。
- Goal 插件的自动 continuation 通过原 session ID 发送，不会创建新的 Goal session。不要在新窗口里输入 `/goal resume` 来续旧目标；应回到原 Goal 会话继续。已完成的主 Goal 会话保留为任务记录，不自动删除，防止丢失用户对话和修改证据。
- OpenCode 提供免费的 `websearch`：一键部署会自动安装 Python `ddgs`，本地插件通过它搜索 DuckDuckGo，无需 API Key，并以 UTF-8 管道/ASCII JSON 协议返回中文结果，绕过 Windows PowerShell 的 GBK 乱码；启动器同时启用 OpenCode 官方免密搜索能力作为兼容后备。
- OpenCode 的独立 session 不递归加载插件，避免无限委派和 GPU 并发争抢。

手动测试：

```powershell
py scripts/opencode_task.py "Reply only: OPENCODE_OK"
```

## 验收标准

AI 只有在以下项目全部通过后才能宣告完成：

1. `GET http://127.0.0.1:18080/health` 返回 200。
2. `GET http://127.0.0.1:18080/v1/models` 包含 `qwen3.5-9b-heretic-vision`，并声明 multimodal 能力。
3. 文本聊天测试准确返回指定短文本，响应中不出现 thinking 内容。
4. 使用一张测试图片完成视觉输入请求。
5. `nvidia-smi` 能看到本仓库的 `llama-server.exe` 计算进程；启动日志确认模型与 mmproj 已加载。
6. `GET http://127.0.0.1:18080/` 在声明 gzip 支持时返回原生 HTML UI。
7. CLI 文本请求能够流式输出并正常退出。
8. `4096` 由本仓库的 OpenCode Web UI 监听，页面可正常打开并使用本地模型。
9. 使用超过 8192 tokens、低于 24576 tokens 的测试请求，确认自动 compaction 生效且不出现 `exceed_context_size_error`。
10. 用 OpenCode 的 `isolated_task` 读取一个 ODS 文件，只返回指定单元格或摘要，不得把压缩包内容作为 CSV 输出。

## 长时间对话与自动压缩

OpenCode 会在上下文接近 24576 上限时自动压缩历史，并提前裁剪过大的工具结果，因此可以持续进行很长的多轮任务，而不需要每到 8192 tokens 就新建会话。

OpenCode 只在新建会话时读取默认模型和配置。完成还原或修改配置后，请在 Web UI 中新建会话以获得 `qwen3.5-9b-heretic-vision` 和本地 OpenCode Agent 配置。

它不是无限且完全无损的记忆：压缩会把旧对话转换成摘要，细节可能逐步丢失。对于长期任务，AI 应把关键需求、文件路径、已完成事项、未解决问题和验证结果写入 `workspace` 中的项目记录；后续压缩后重新读取该记录，才能稳定持续数小时或更久。

## 已验证基线

本规范支持按实际硬件动态配置，并已在 NVIDIA RTX 4070 Laptop 8GB、16GB RAM、i7-13650HX 上验证；另一台 RTX 3070 8GB 设备会按其实际系统内存与模型大小选择同一套档位。8GB/16GB 默认档使用 24,576 token、单并发、全 GPU offload、Q4 KV cache 和 Flash Attention；关闭模型原生 thinking，把有限输出预算用于工具选择、证据验证和多轮 Goal 执行。

## 上游项目

- [Qwen3.5-9B Heretic GGUF](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [OpenCode](https://github.com/anomalyco/opencode)

模型、llama.cpp 和 OpenCode 分别遵循其上游许可证。本仓库不存储或分发这些二进制资源。
