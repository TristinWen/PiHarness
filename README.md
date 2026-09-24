# PiHarness · Local GGUF Agent

面向 Windows + NVIDIA GPU 的本地 GGUF 启动器。默认使用 Bonsai 2，也可在启动时选择 Ornith 或其他 PrismML llama.cpp 兼容模型，不需要在线 API Key。

## 准备

将完整的 PrismML Windows CUDA 运行时（包括 `llama-server.exe`、`llama-cli.exe` 与 DLL）解压到 `llama-prism/`。将任意 GGUF 主模型和对应的视觉投影 GGUF 放入 `models/source/`。启动器按文件名列出所有主语言模型，不设置默认 GGUF；名称中带独立 `mmproj` 标记的视觉投影模型不会出现在主模型列表中。

## Bonsai 2 官方下载

官方模型仓库：[Prism ML · Ternary Bonsai 2 27B GGUF](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf)

- [PTQ1_0 主模型，约 5.95 GB（推荐）](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-PTQ1_0.gguf?download=true)：下载后放到 `models/source/Ternary-Bonsai-2-27B-PTQ1_0.gguf`。
- [Q8_0 视觉投影模型，约 0.63 GB（可选）](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf?download=true)：需要图片输入时下载并放到 `models/source/`。
- [PQ2_0 主模型，约 7.21 GB](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-PQ2_0.gguf?download=true)：文件更大，提示词处理更快，显存紧张时优先使用 PTQ1_0。

Bonsai 2 的 PTQ1_0/PQ2_0 需要 PrismML 版 llama.cpp，不能用普通的上游 llama.cpp 运行。

双击 `start.bat`。启动器依次选择模型、该模型匹配的视觉投影文件和运行方式：

```text
[1] Pi Agent CLI（默认）
[2] Pi Agent Web
[3] Llama CLI
[4] Llama Web
```

模型选择同时适用于四种运行方式。主列表不显示视觉投影模型；选定语言模型后，启动器会显示视觉功能的“关闭 / 开启”选项，开启时自动加载名称匹配的视觉投影 GGUF，默认关闭。Pi Agent CLI 和两个 Web 模式使用 `127.0.0.1:18080` 上的本地 `llama-server`；Llama CLI 直接调用 PrismML 的 `llama-cli.exe`。Pi Web 默认使用 `127.0.0.1:30141`。`stop.bat` 可停止本项目启动的服务。

启动器会按需安装项目内的 Node.js、Pi Agent 和 Pi Web；`install_pi.bat`、`install_pi_web.bat` 可手动修复。`deploy.cmd` 用于初始化与检查运行环境；模型和 PrismML 运行时需自行放到上述目录。Pi Agent 需要 Git for Windows Bash。

## Bonsai 参数

- 默认上下文：49,152 tokens。启动前可设置 `CTX_SIZE` 覆盖，范围为 4,096–49,152；显存不足时可调低。
- 非 Bonsai 模型默认使用 24,576 tokens；仍可用 `CTX_SIZE` 覆盖。
- 单次回复上限：2,048 tokens。采样参数：temperature 1.0、top-p 0.95、top-k 20、min-p 0。
- Pi Agent 支持模型推理，默认关闭；进入 Pi 后用 `/thinking` 选择等级，或用 `Shift+Tab` 循环切换。Pi Agent 使用 llama.cpp 的 `chat_template_kwargs.enable_thinking` 开关和 `thinking_budget_tokens` 请求字段，而不是 OpenAI 的 `reasoning_effort` 字段。`minimal`、`low`、`medium`、`high` 分别限制为 128、256、512、1,024 个思考 token；启用后思考块会显示在界面中。
- 其他模式关闭思考。服务使用单并发、Q4 KV cache 与 Flash Attention。启动器首先尝试将所有模型层放在 GPU，避免部分 CPU offload 导致融合内核失效；只有当完整 GPU 加载真正失败时，才会先后使用 512 MiB 和 2.5 GiB 安全余量自动降级。
- Pi Agent 在剩余约 4,096 tokens 时进行上下文压缩；49,152 上下文对应约 45,056 已用 tokens。压缩保留最近 4,096 tokens。
- Pi Agent 的 provider 模型 ID 为 `bonsai-2-27b`；启用视觉时声明图片输入，关闭时仅声明文本输入。

Pi Agent 配置与会话保存在 `.local/pi-data-bonsai/`。启动器不会自动删除历史会话。Pi CLI 默认使用 regular TUI，Windows Terminal 负责鼠标选择与滚动。Pi Web 与 Pi CLI 共用配置和会话。

## 目录

```text
models/source/          GGUF 主模型与对应的 mmproj
llama-prism/            PrismML CUDA 运行时
node-bin/               便携 Node.js
.local/pi/              Pi Agent 安装
.local/pi-web/          Pi Web 安装
.local/pi-data-bonsai/  Pi 配置和 sessions
.local/logs/            服务日志
pi-extensions/          PiHarness 工具扩展
workspace/              默认工作目录
```

PiHarness 提供本地 `websearch`、`webfetch`、`document_read` 工具以及会话压缩和重复失败命令保护。运行时、模型、日志及会话不提交到仓库。

## 上游项目

- [PrismML llama.cpp](https://github.com/PrismML-Eng/llama.cpp)
- [Pi Agent](https://github.com/earendil-works/pi)
- [Pi Web](https://github.com/agegr/pi-web)

各组件遵循其上游许可证。本仓库不分发模型与二进制运行时。
