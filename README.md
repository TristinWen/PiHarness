# PiHarness

面向 Windows + NVIDIA GPU 的本地 Agent 启动器。llama.cpp 只加载一份 GGUF 模型，Pi Agent、Pi Web 和 llama.cpp Chat 共用 `http://127.0.0.1:18080`，不需要在线 API Key。

## 快速使用

首次部署或修复 llama.cpp：双击 `deploy.cmd`。

安装/更新 Pi Agent：双击 `install_pi.bat`。安装器使用项目内 Node.js，优先 `registry.npmmirror.com`，失败自动回退 npm 官方源，显示下载进度且不修改全局 PATH。

安装 Pi Web（可选）：先安装 Pi，再双击 `install_pi_web.bat`。Pi Web 使用官方 [`@agegr/pi-web`](https://github.com/agegr/pi-web) 的 latest 版本，项目内安装到 `.local/pi-web`，默认监听 `127.0.0.1:30141`。

日常双击 `start.bat`，依次选择模型和界面：

如果所选模型存在匹配的视觉投影，启动器会先显示英文开关：`Enable vision` 加载 mmproj，`Disable vision` 跳过 mmproj、缩短加载时间并释放显存。

启动器默认会先清理 Pi Agent 旧 sessions，仅保留最新的 1 个 session；清理失败只会显示警告，不会阻止模型启动。

```text
[1] Pi Agent CLI（默认）
[2] Pi Agent Web
[3] Llama CLI
[4] Llama Web
```

`stop.bat` 关闭 Pi Web、聊天代理和本项目的 llama-server；不会停止占用相同端口的无关程序。

## 目录

```text
models/source/                GGUF 主模型与 mmproj 视觉投影
llama-bin/                    llama.cpp CUDA 运行时
node-bin/                     便携 Node.js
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

可在启动前设置 `CTX_SIZE` 覆盖，最终范围为 4,096–49,152。llama.cpp 使用单并发、全 GPU offload、Q4 KV cache、Flash Attention、context shift，并关闭模型原生 thinking。

## Pi Agent 能力

每次启动根据所选模型生成 `.local/pi-data/models.json` 和 `settings.json`：

- `Ornith-1.5-9B-*.gguf` 会自动匹配 `mmproj-Ornith-1.5-9B-*.gguf`，使用 24K 级自动上下文、Q4 KV cache、原生视觉分辨率、reasoning 解析和官方编码采样参数。
- Ornith 的 Pi Agent 单次输出上限提高到 8192 tokens；其他模型保留原有保守配置。

- Provider 指向本地 llama.cpp。
- 默认关闭 thinking，最大输出 4,096 tokens。
- 自动 compaction 开启并预留最多 4,096 tokens。
- sessions 固定保存在 `.local/pi-data/sessions`。
- Windows shell 使用 Git for Windows Bash。
- Agent 规则明确宿主始终是 Windows；Git Bash 仅是兼容层。Windows 文件、进程、服务和权限操作优先使用 PowerShell，并要求操作后验证准确的 Windows 路径。
- 默认启用 `read`/`write`/`edit`/`powershell`/`grep`/`find`/`ls`，不向模型暴露 Bash 工具。单次模型输出上限为 2,048 tokens，单次 `write`/`edit` 不得超过 12,000 字符。大型开发任务要求先写入最小可用骨架，再分段编辑和验证；压缩前写入 `.piharness-progress.md` 检查点，压缩后从现有文件继续。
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
- [Qwen3.5-9B Heretic GGUF](https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF)

各组件遵循其上游许可证。本仓库不提交或分发模型与二进制运行时。
