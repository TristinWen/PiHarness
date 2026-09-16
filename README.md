# PiHarness

面向 Windows + NVIDIA GPU 的本地 Agent 启动器。llama.cpp 只加载一份 GGUF 模型，Pi Agent、Pi Web 和 llama.cpp Chat 共用 `http://127.0.0.1:18080`，不需要在线 API Key。

## 快速使用

首次部署或修复 llama.cpp：双击 `deploy.cmd`。

日常只需双击 `start.bat`。启动器会自动检查并下载缺少的便携 Node.js、Pi Agent 或 Pi Web。若默认 Ornith 模型缺失，启动器会先询问你是自动下载约 5.8 GB 模型，还是自己下载后放入 `models/source`；默认选择手动放置。视觉投影不会自动下载。不需要手动执行安装 BAT。

`install_pi.bat` 和 `install_pi_web.bat` 仍保留为手动修复/更新入口。安装器使用项目内 Node.js，优先 `registry.npmmirror.com`，失败自动回退 npm 官方源，显示下载进度且不修改全局 PATH。

安装 Pi Web（可选）：先安装 Pi，再双击 `install_pi_web.bat`。Pi Web 使用官方 [`@agegr/pi-web`](https://github.com/agegr/pi-web) 的 latest 版本，项目内安装到 `.local/pi-web`，默认监听 `127.0.0.1:30141`。

日常双击 `start.bat`，默认模型为官方 `Ornith 1.5 9B Q4_K_M`。直接按 Enter 使用默认模型，然后选择界面：

如果所选模型存在匹配的视觉投影，启动器会先显示英文开关：`Enable vision` 加载 mmproj，`Disable vision` 跳过 mmproj、缩短加载时间并释放显存。

启动器默认会先清理 Pi Agent 旧 sessions，仅保留最新的 1 个 session；清理失败只会显示警告，不会阻止模型启动。

```text
[1] Pi Agent CLI（默认）
[2] Pi Agent Web
[3] Llama CLI
[4] Llama Web
```

`Llama CLI` directly starts the official `llama-cli.exe` and loads the selected GGUF without a server or HTTP proxy. It asks whether reasoning should be Off (default), Low, or Medium. The other three modes continue to use the shared `llama-server.exe` backend.

`stop.bat` 关闭 Pi Web、聊天代理和本项目的 llama-server；不会停止占用相同端口的无关程序。

## 目录

```text
models/source/                GGUF 主模型与 mmproj 视觉投影
llama-bin/                    llama.cpp CUDA 运行时
node-bin/                     便携 Node.js
powershell-bin/               Pi 专用便携 PowerShell 7（缺失时自动安装）
.local/pi/                    Pi Agent 安装
.local/pi-web/                @agegr/pi-web 项目内安装
.local/pi-data/               Pi 配置、扩展状态和 sessions
.local/content-cache/         文档哈希缓存和低文本密度 PDF 页面
.local/downloads/node/        Node.js 离线包
.local/downloads/pi/          npm 持久缓存
.local/downloads/llama.cpp/   llama.cpp 离线包
.local/downloads/models/      手动模型暂存区
pi-extensions/                PiHarness 的 Pi 工具扩展
workspace/                    默认工作目录
```

这些运行时、模型、日志和会话均被 `.gitignore` 排除。

## 动态硬件配置

启动器按显存、内存和模型大小决定上下文，而不是写死 GPU 型号：

- 8GB 显存 + 16GB RAM、9B Q4：24,576 tokens。
- 6GB 显存 + 12GB RAM：16,384 tokens。
- 12GB 显存 + 24GB RAM：32,768 tokens。
- 16GB 显存 + 32GB RAM：49,152 tokens。
- 大于约 6.5GB 的模型在不足 12GB 显存时限制到 16,384。

可在启动前设置 `CTX_SIZE` 覆盖，最终范围为 4,096–49,152。llama.cpp 使用单并发、全 GPU offload、Q4 KV cache 和 Flash Attention。Ornith 使用原生 reasoning 格式；由于当前 llama.cpp 不支持此架构的 context shift，因此启动器不会为 Ornith 启用该选项。

## Pi Agent 能力

每次启动根据所选模型生成 `.local/pi-data/models.json` 和 `settings.json`：

- `Ornith-1.5-9B-*.gguf` 会自动匹配 `mmproj-Ornith-1.5-9B-*.gguf`，使用 24K 级自动上下文、Q4 KV cache、原生视觉分辨率、reasoning 解析和官方编码采样参数。
- Provider 模型 ID 固定为 `ornith-1.5-9b`，不会再把 Ornith 错误标识为其他模型。
- Ornith 单次输出上限为 6,144 tokens，默认思考强度为 medium。
- 自动 compaction 在 24,576 上下文下提前预留 10,240 tokens，并仅保留最近约 4,096 tokens。
- 压缩摘要由 PiHarness 扩展确定性生成，不再要求 Ornith 自己总结自己。摘要保留最近请求、已报告进度、工具与文件状态，并强制从现有文件继续。
- 每个用户请求最多允许 120 次工具调用；超过上限会终止当前循环并保留磁盘成果。重复失败命令仍会更早被阻止，避免压缩后无限重复编辑。
- sessions 固定保存在 `.local/pi-data/sessions`。
- CLI 默认使用 fullscreen TUI，避免 Windows conhost/ConPTY 在流式中文自动换行后光标位置漂移，造成重复文本和残影；退出时只打印恢复提示，不会再次重放整段聊天记录。Windows 10 检测到 Windows Terminal 时，`start.bat` 会自动在其中打开 PiHarness，避免旧 conhost 错报视口高度后让 `Working` 状态挤掉输入框。
- Windows shell 使用 Git for Windows Bash。
- Agent 规则明确宿主始终是 Windows；Git Bash 仅是兼容层。Windows 文件、进程、服务和权限操作优先使用 PowerShell，并要求操作后验证准确的 Windows 路径。
- 默认启用 `read`/`write`/`edit`/`powershell`/`grep`/`find`/`ls`，不向模型暴露 Bash 工具。单次 `write`/`edit` 不得超过 12,000 字符。大型开发任务要求先写入最小可用骨架，再分段编辑和验证；每个里程碑更新 `.piharness-progress.md`，压缩后从现有文件继续。
- 已有非空文件禁止使用 `write` 整体覆盖，必须先读取后用小范围 `edit`。
- 视觉投影匹配时声明文本和图片输入，否则只声明文本。

Pi 只加载一个小型本地扩展 `pi-extensions/piharness-tools.ts`：

- `websearch`：DuckDuckGo 免费搜索，无 API Key；默认 3 条、最多 5 条短结果。
- `webfetch`：提取单个网页正文，默认最多 16,000 字符。
- `document_read`：PDF/文本写入 SHA-256 命名的持久缓存，支持 `startPage`/`endPage` 按页读取，以及用返回的 `nextOffset` 继续同一页段。PDF 优先文本层，文本不足才渲染逐页图片供视觉/OCR。
- 循环保护：同一 Bash/PowerShell 命令连续失败两次后，第三次被阻止，要求更换命令、工具、参数或假设。

Agent 规则还要求保留用户给出的绝对路径、压缩后直接继续下一步、限制工具输出，并在缺能力时优先安装免费/开源的最小依赖后重试原任务。

## Pi Web 性能

Pi Web 是独立浏览器前端，通过 `PI_CODING_AGENT_DIR` 与 Pi CLI 共享模型、设置和 sessions，不会加载第二份模型。默认仅绑定 `127.0.0.1:30141`。

## 上游项目

- [Pi Agent](https://github.com/earendil-works/pi)
- [Pi Web](https://github.com/agegr/pi-web)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [Ornith 1.5 9B GGUF](https://huggingface.co/ornith-ai/Ornith-1.5-9B-GGUF)

各组件遵循其上游许可证。本仓库不提交或分发模型与二进制运行时。
