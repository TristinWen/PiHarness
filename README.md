<h1 align="center">PiHarness</h1>
<p align="center"><strong>在 Windows 上运行本地 GGUF 模型，写代码、查文档、为显卡选择合适的上下文。</strong></p>
<p align="center">
  简体中文 · <a href="README.en.md">English</a> &nbsp; | &nbsp;
  <a href="https://github.com/TristinWen/PiHarness/archive/refs/heads/main.zip">下载双语版</a> ·
  <a href="https://github.com/TristinWen/PiHarness/releases">版本记录</a> ·
  <a href="QUICKSTART.txt">快速开始</a> · <a href="ARCHITECTURE.md">架构</a>
</p>

PiHarness 把模型选择、视觉投影、Pi Agent 和 llama.cpp 放在同一个桌面控制中心。你可以在终端或浏览器里用同一份模型，也可以只打开本地知识库，直接搜索文件。**本地推理无需云端 API Key。**

![PiHarness 中文控制中心，Ornith 正在以 8192 tokens 上下文运行，左侧显示显存和内存用量](docs/screenshots/zh/launch.png)

**首次使用** · [启动模型](#启动第一个模型) · [试用知识库](#用自己的文档提问) · [查看实测](#显存与实测速度) · [解决问题](#排查问题) · [管理数据](#工作区和数据)

## 启动第一个模型

[下载 main 分支 ZIP](https://github.com/TristinWen/PiHarness/archive/refs/heads/main.zip) 或克隆仓库，完整解压到可写目录。`v0.1.0` 发布时控制中心仅支持中文。**要使用语言切换，请选择双语版。** 模型和第三方运行时需单独准备。

### 1. 准备环境

| 用途 | 需要准备 |
| --- | --- |
| 打开控制中心、搜索文本 | Windows x64、[Python 3.11](https://www.python.org/downloads/windows/)（勾选 Python Launcher 和 Tcl/Tk） |
| 运行模型 | NVIDIA 显卡及驱动、[PrismML llama.cpp 的 Windows CUDA x64 运行时](https://github.com/PrismML-Eng/llama.cpp/releases)、兼容的 GGUF 主模型 |
| 使用 Pi Agent | [Git for Windows](https://gitforwindows.org/)（保留 Git Bash）。首次启动会按需下载 Node.js、Pi 和相关依赖 |
| 索引文字版 PDF | 在 PowerShell 运行 `py -3.11 -m pip install pypdf`。扫描件需先做 OCR |

在 PrismML 发布页选择与驱动兼容的 `win-cuda-…-x64` 构建。若 CUDA 依赖单独提供，一并解压匹配版本的 `cudart` 包。确认可执行文件直接位于 `llama-prism` 下，避免多套一层目录。

### 2. 放入模型

已有兼容的 GGUF 可以直接使用。初次尝试 [Bonsai 2 27B](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf) 时，从下表前两项中**任选一个主模型**即可。文件大小仅供下载参考，运行时还需要缓存和计算空间。

| 文件 | 下载大小 | 用途 |
| --- | ---: | --- |
| [PTQ1_0 主模型][ptq] | 5.95 GB | 两个主模型中较小，适合先试纯文本 |
| [PQ2_0 主模型][pq] | 7.21 GB | 另一种量化格式，需更多空间 |
| [Q8_0 视觉投影][vision] | 0.63 GB | 可选，配合该系列主模型读取图片 |

```text
PiHarness/
├── control_center.bat
├── start.bat
├── llama-prism/
│   ├── llama-server.exe
│   ├── llama-cli.exe
│   └── ggml-cuda.dll       …以及其余运行时 DLL
└── models/source/
    ├── Ternary-Bonsai-2-27B-PTQ1_0.gguf
    └── Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf
```

Bonsai 2 的 PTQ1_0 和 PQ2_0 需要 PrismML 运行时。文件名中带独立 `mmproj` 标记的文件会出现在视觉投影列表。手动指定投影时，请核对它是否与主模型匹配。

### 3. 打开会话

1. 双击 `control_center.bat`。侧栏 **English** 切换到英文，**Language EN → ZH** 切回中文。下次打开会记住语言和最近使用的启动选项。
2. 在 **模型启动** 选择主模型，先保持 **关闭 · 纯文本** 和 **均衡 · 自动估算**，上下文留空。
3. 第一次推荐选 **Llama Web**，点击 **启动会话**。等独立终端显示加载成功、浏览器打开后，发送一句“请用一句话介绍你自己”。

| 想做什么 | 运行方式 | 入口 |
| --- | --- | --- |
| 让 Agent 阅读代码、编辑文件、执行命令 | Pi Agent CLI | 终端 |
| 在浏览器里使用 Pi 和项目工具 | Pi Agent Web | `http://127.0.0.1:30141` |
| 直接运行原生模型，跳过 Pi 依赖 | Llama CLI | `llama-cli.exe` |
| 浏览器聊天、自动压缩历史 | Llama Web | `http://127.0.0.1:18081` |

偏好终端可直接双击 `start.bat`，按数字选择上面四种模式，第 5 项为测速。Pi 两种模式和 Llama Web 共用 `127.0.0.1:18080` 的模型服务。**切换模型会影响其他正在使用该服务的会话。**

## 用自己的文档提问

第一次就用 [QUICKSTART.txt](QUICKSTART.txt) 试一遍。即使模型尚未下载，也能先做全文检索。

1. 进入 **本地知识库 → 导入文件**，选择 `QUICKSTART.txt`。
2. 输入“桌面控制中心”，点 **搜索** 查看原文片段。
3. 启动 Pi Agent 或 Llama Web 后，输入“哪个文件可以打开桌面控制中心？”，点 **基于资料回答**。对照下方来源，检查回答中是否包含 `control_center.bat`。

![中文知识库实测，模型引用 QUICKSTART.txt 回答启动问题并显示原文](docs/screenshots/zh/knowledge.png)

**检索范围** · 只索引主动导入的文件，支持 Markdown、纯文本、CSV、JSON、常见代码和文字版 PDF，单文件上限 32 MiB。SQLite FTS5 结合中文单字、双字切分和 BM25 排序，无需向量模型。改动源文件后点 **更新索引**。刷新失败会保留旧内容，移除记录会保留原件。

**回答依据** · 桌面问答最多发送 3 个检索片段给本机模型，每段最多 650 字符。来源显示文件路径和片段的起始行号或 PDF 页码。引用由模型生成，重要结论请核对原文。

<details>
<summary>在 Pi 会话或 PowerShell 中检索</summary>

在新 Pi 会话里试试：“请用 `knowledge_search` 检索显存预算，列出来源文件和起始行号。” 原生 Llama 界面不加载 Pi 扩展。

以下命令在项目根目录执行。如果桌面切换过工作区，请先将 `PIHARNESS_WORKSPACE` 设为相同目录。

```powershell
py -3.11 scripts/knowledge.py add README.md ARCHITECTURE.md
py -3.11 scripts/knowledge.py search "显存 预算"
py -3.11 scripts/knowledge.py list
py -3.11 scripts/knowledge.py refresh
```

移除时先用 `list` 确认文档编号，再执行 `py -3.11 scripts/knowledge.py remove 1`，将 `1` 换成目标编号。

</details>

## 显存与实测速度

在一台 **GeForce RTX 4070 Laptop GPU（8 GB 显存，16 GB 内存）** 上，Ornith 9B 在 40,960 tokens 窗口下生成约 39 tokens/s，Bonsai 2 27B 在 16,384 窗口下生成约 30 tokens/s。下表列出每组**推荐窗口对应的速度**。

| 实测模型 | 视觉投影 | 推荐窗口（tokens） | 首 token 延迟 | 生成速度（tokens/s） |
| --- | --- | ---: | ---: | ---: |
| Ornith 1.5 9B Heretic Q4_K_M | 关闭 | 40,960 | 0.20 s | 39.01 |
| Ornith 1.5 9B Heretic Q4_K_M | BF16 | 20,480 | 0.42 s | 40.83 |
| Ternary Bonsai 2 27B Abliterated PTQ1_0 | 关闭 | 16,384 | 0.55 s | 30.30 |
| Ternary Bonsai 2 27B Abliterated PTQ1_0 | Q8_0 | 10,240 | 0.53 s | 30.43 |

每组测试 3 个窗口，每个窗口运行一次短文本生成，最多输出 64 tokens。首 token 延迟从服务就绪后开始计时。视觉组加载了投影，输入仍是文本。结果仅代表上述模型变体和当时负载，无法推断长文档吞吐量或图片理解效果。

**在自己的电脑复测** · 先在 **服务与诊断** 停止模型服务，确保 `18080` 空闲。返回 **模型启动**，选择模型和投影，清空手动上下文后点击 **运行测速**。程序在达到本轮峰值速度 90% 的窗口中选择最大的一个。下次选择 **实测推荐** 使用记录。

<details>
<summary>查看性能记录截图、五种性能模式和显存降级规则</summary>

![中文性能记录，按模型和投影显示建议窗口、峰值速度和每次测速详情](docs/screenshots/zh/benchmarks.png)

| 性能模式 | `PIHARNESS_PROFILE` | 上下文选择 |
| --- | --- | --- |
| 均衡 | `balanced` | 按 GGUF 元数据、权重、投影和可用显存估算 |
| 快速 | `fast` | 自动值与 8,192 中取较小值 |
| 低显存 | `low` | 4,096 |
| 长上下文 | `long` | 有模型上限信息时尝试自动值的两倍，最高 65,536，可能卸载到 CPU |
| 实测推荐 | `measured` | 读取对应模型、投影和运行时的推荐窗口，受当前预算限制。缺少记录时回退到自动值 |

桌面手动输入的上下文优先于性能模式。终端可用 `CTX_SIZE` 覆盖，范围为 4,096–262,144 tokens，并受可识别的模型上限约束。以下示例只影响当前 PowerShell 会话及其子进程。

```powershell
$env:PIHARNESS_PROFILE = "measured"
.\start.bat --terminal-host
```

自动估算为桌面与计算缓冲预留 768 MiB。缺少可用模型元数据时，Bonsai 2 27B 默认 49,152，其他模型默认 24,576。服务先尝试全部层放在 GPU，启用单并发、Q4 KV 缓存和 Flash Attention。确认内存分配失败后按 512 MiB、2,560 MiB 安全余量重试。默认均衡模式还可将窗口减半。原生 Llama CLI 直接使用自动分层。

</details>

## 排查问题

先双击 `diagnose.bat` 或打开 **服务与诊断 → 开始诊断**。日志位于 `.local/logs/`。需要持续观察可用内存时运行 `py -3.11 scripts/doctor.py --watch`。

| 现象 | 先检查 |
| --- | --- |
| 控制中心打不开 | 运行 `py -3.11 -m tkinter`。若没有测试窗口，检查 Python Launcher 和 Tcl/Tk |
| 模型列表为空 | 确认主模型位于 `models/source/`，点 **刷新** 或 **浏览 GGUF** |
| 缺少 CUDA DLL 或加载失败 | 检查运行时是否多嵌套了一层目录、CUDA 依赖是否匹配，再查看 `llama-server.log` |
| 显存不足或生成明显变慢 | 关闭视觉、清空手动上下文、选择低显存，再检查是否有其他模型占用 GPU |
| 服务端口被占用 | 核对端口和进程归属。关闭控制中心会保留独立会话，需要时用 `stop.bat` 停止本项目服务 |
| Pi 无法启动 | 确认已安装 Git Bash，再按需运行 `install_pi.bat` 或 `install_pi_web.bat` |
| 搜不到文档 | 核对工作区，更新索引，尝试更短的关键词。扫描版 PDF 需要 OCR |

<details>
<summary>查看服务界面、校验下载与回滚安装</summary>

![中文服务与诊断页面，显示本机监听端口及日志和诊断入口](docs/screenshots/zh/services.png)

下载发行包时，同时下载同名 `.sha256` 文件。在下载目录运行以下命令，对照两行摘要。将示例文件名换成本次下载的版本。

```powershell
$zip = "PiHarness-v0.1.0-windows-x64.zip"
(Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash
Get-Content -LiteralPath "$zip.sha256"
```

`deploy.cmd` 用于初始化环境，会尝试启动模型和 Web 代理。安装脚本校验 Node.js 24.20.0 x64 压缩包，固定 Pi Agent 0.85.1 和 Pi Web 0.9.1。Pi Web 的工作区补丁依赖该版本。安装成功后，旧运行时保存在 `.local/`。

回滚前先关闭相关服务，使用安装时输出的实际备份路径运行 `py -3.11 scripts/runtime_swap.py pi .local/pi.backup-实际编号`。Pi Web 对应 `pi-web` 和 `.local/pi-web.backup-实际编号`。

</details>

## 工作区和数据

右上角 **切换目录** 会切换知识库和后续 Pi 会话。终端用 `$env:PIHARNESS_WORKSPACE = "D:\Projects\Demo"` 指向已有目录。Pi 可以编辑文件和执行命令，请先确认工作区。安装依赖、`websearch` 和 `webfetch` 需要联网。本地索引以明文存储，检索结果可以进入对话记录。

| 位置 | 内容 |
| --- | --- |
| `.local/pi-data-bonsai/` | 默认工作区的 Pi 配置、会话和 `knowledge.sqlite3` |
| `.local/workspaces/<id>/` | 按工作区路径隔离的 Pi 数据和索引 |
| `.local/desktop.json` | 界面语言及最近的启动设置 |
| `.local/profiles/` | 按模型、投影和运行时保存的测速档案 |
| `.local/logs/` | 运行日志 |

Pi 的 `document_read` 工具可直接读取指定路径的文件，`knowledge_search` 则跨已导入的文档搜索。扩展还会检查重复失败的工具调用，并限制单次编辑大小。

<details>
<summary>Pi 思考预算、历史压缩和会话归档</summary>

Pi CLI 与 Pi Web 共用当前工作区的配置。启动器管理默认模型、`piharness` 提供方和上下文预算，改写前保留上一版 JSON 为 `.bak`。已有 `AGENTS.md` 会保留，遇到损坏的 JSON 请先修复。

Pi 默认关闭思考。用 `/thinking` 或 `Shift+Tab` 调整。输出上限为 1,024–2,048 tokens，默认思考预算最高占一半。Pi 为压缩预留最多 4,096 tokens，检查点保留目标、进度、变更文件和失败记录。Llama Web 通过代理分批摘要，单条输入过大时请拆分。

常规启动不会清理历史。以下命令只预览默认会话目录中超过 30 天的文件。

```powershell
py -3.11 scripts/clean_sessions_auto.py
```

加 `--archive` 归档，`--restore` 恢复。重名目标会跳过。为 `example.jsonl` 创建同目录 `example.pin` 可排除归档。`scripts/launch_with_cleanup.py` 会先归档再启动。

</details>

## 开发与上游项目

从源码目录执行测试。Python 测试使用模拟模型，扩展测试使用 Node.js 24 和模拟的 Pi 接口。模块边界和打包方式见 [架构说明](ARCHITECTURE.md)。

```powershell
py -3.11 -m unittest discover -s tests
node --test tests/extension.mjs
```

[PrismML llama.cpp](https://github.com/PrismML-Eng/llama.cpp) · [Pi Agent](https://github.com/earendil-works/pi) · [Pi Web](https://github.com/agegr/pi-web)

各组件和模型遵循各自的许可证。PiHarness 发行包不含模型权重和第三方二进制运行时。

[ptq]: https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-PTQ1_0.gguf?download=true
[pq]: https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-PQ2_0.gguf?download=true
[vision]: https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf?download=true
