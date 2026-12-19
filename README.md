# PiHarness · Local GGUF Agent

面向 Windows + NVIDIA GPU 的本地 GGUF 启动器。启动时选择 Bonsai 2、Ornith 或其他 PrismML llama.cpp 兼容模型，不需要在线 API Key。

## 下载与安装

从 [GitHub Releases](https://github.com/TristinWen/PiHarness/releases/latest) 下载文件名以 windows-x64.zip 结尾的启动器包及其 .sha256 校验文件。使用 PowerShell 的 Get-FileHash 命令核对 ZIP 的 SHA-256。解压后按 [快速开始](QUICKSTART.txt) 准备 Python、PrismML CUDA 运行时和模型。

## 图形化控制中心

安装 Python 3.11（含 Tcl/Tk）后，双击 `control_center.bat` 打开 Windows 桌面控制中心。原有 `start.bat` 继续提供终端菜单。两者共用 [平台模块](ARCHITECTURE.md)。

- **模型启动** 可浏览 GGUF、选择视觉投影、四种会话入口与性能模式，或单独运行测速。控制中心将最近使用的选项保存到 `.local/desktop.json`。会话运行在独立终端中，关闭控制中心不会停止服务。
- **本地知识库** 可一次选取多个文件，更新索引、搜索和移除记录。全文搜索不需要启动模型。使用“基于资料回答”前，请先启动 Pi Agent 或 Llama Web。程序核对 18080 端口归属后，向本机模型发送问题和最多三个相关片段，每个片段最多 650 字符。请对照结果下方的来源核查回答。
- **服务与诊断** 可查看监听状态、打开页面、按端口停止本项目的服务、运行诊断或打开日志目录。侧栏显示显存和内存使用量。
- **性能记录** 展示各模型在纯文本、视觉模式下的测速结果。停止共享模型后才能重新测速。

右上角切换工作区会同时切换知识库和后续启动的 Pi 会话目录，不改变已经运行的会话。控制中心只在本机显示，不新增网络监听端口。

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
[5] 当前模型测速
```

模型选择同时适用于四种运行方式。主列表不显示视觉投影模型；选定语言模型后，启动器会显示视觉功能的“关闭 / 开启”选项，可选择匹配项或手动浏览 mmproj 文件。手动指定时请核实模型兼容性。视觉默认关闭。Pi Agent CLI 和两个 Web 模式使用 `127.0.0.1:18080` 上的本地 `llama-server`；Llama CLI 直接调用 PrismML 的 `llama-cli.exe`。Pi Web 默认使用 `127.0.0.1:30141`。`stop.bat` 可停止本项目启动的服务。

启动器会按需安装项目内的 Node.js、Pi Agent 和 Pi Web；`install_pi.bat`、`install_pi_web.bat` 可手动修复。`deploy.cmd` 用于初始化与检查运行环境；模型和 PrismML 运行时需自行放到上述目录。Pi Agent 需要 Git for Windows Bash。

## 上下文与性能

启动器根据 GGUF 架构、KV 缓存、可用显存、主模型和视觉投影文件大小估算上下文。为计算缓冲区和桌面预留 768 MiB。最低按 4,096 tokens 尝试，最高限制为 262,144 和可识别的模型上限中的较小值。缺少元数据时 Bonsai 2 27B 回退到 49,152，其他模型回退到 24,576。显存紧张时可能需要 CPU 卸载。

服务先尝试全部 GPU 层、单并发、Q4 KV 缓存和 Flash Attention。日志表明内存分配失败时，按 512 MiB、2,560 MiB 余量重试。默认自动模式最后可减半上下文。Pi 使用服务实际确认的窗口。原生 Llama CLI 直接使用自动分层。

在 PowerShell 中设置环境变量后，从同一终端启动。手动设置的 `CTX_SIZE` 优先于性能模式。

```powershell
$env:PIHARNESS_PROFILE = "measured"
.\start.bat --terminal-host
```

| PIHARNESS_PROFILE | 行为 |
| --- | --- |
| balanced（默认） | 采用自动估算 |
| fast | 最多 8,192 |
| low | 4,096 |
| long | 自动值的两倍，受模型上限和 65,536 限制，可能需要 CPU 卸载 |
| measured | 读取本机测速建议并受当前内存估算限制。找不到记录时使用自动值 |

菜单第 5 项需要 18080 空闲。它在至多三个窗口大小下各做一次短文本生成，记录启动、首 token、生成速度和剩余内存快照。选择达到本轮最快速度 90% 的最大测试窗口。结果按模型、投影和运行时文件保存在 `.local/profiles/`。短提示测速无法验证填满上下文时的速度或图片理解正确性。

## Pi 和 Web

- Pi 默认关闭思考。用 `/thinking` 或 Shift+Tab 调整。单次输出上限 1,024–2,048 tokens，默认思考预算随输出上限缩放，最高为一半。Bonsai 的模型 ID 为 `bonsai-2-27b`。
- Pi 压缩预留最多 4,096 tokens。会话检查点包含原始目标、近期请求、已修改文件和失败记录。Llama Web 通过 18081 代理分批摘要，摘要失败时保留有限摘录。过大的单条输入需要缩短或提高上下文。
- Pi CLI 和 Pi Web 默认在项目根目录工作，共用 `.local/pi-data-bonsai/`。设置 `PIHARNESS_WORKSPACE` 为已有目录的绝对路径后，配置和会话按路径隔离到 `.local/workspaces/`。模型服务仍是共享的，切换模型会影响其他界面。
- 启动时合并 Pi 配置。默认模型、PiHarness provider 和上下文预算由启动器管理。变更前保留上一版 JSON 为 `.bak`。已有 AGENTS.md 保留，损坏的 JSON 需先修复。
- 常规启动不清理历史。运行 `py -3.11 scripts/clean_sessions_auto.py` 预览默认会话目录中超过 30 天的文件。加 `--archive` 归档，`--restore` 恢复，遇到重名文件会跳过。为 `example.jsonl` 创建同目录 `example.pin` 可避免归档。`launch_with_cleanup.py` 是主动选择归档的独立入口。

## 诊断、安装与回滚

双击 `diagnose.bat` 检查环境、GGUF、配置和端口归属。持续查看可用内存可运行 `py -3.11 scripts/doctor.py --watch`。运行日志在 `.local/logs/`。

安装脚本校验 Node.js 24.20.0 Windows x64 ZIP 的 SHA-256，固定 Pi Agent 0.85.1 和 Pi Web 0.9.1。Pi Web 依赖该版本的工作目录补丁。安装在独立目录验证后切换，原安装保留在 `.local/`。需要回滚时，先关闭相关服务，使用安装输出中的备份目录，例如 `py -3.11 scripts/runtime_swap.py pi .local/pi.backup-实际编号`。Web 使用 `pi-web` 和对应的备份。

## 本地知识库

仅导入主动选择的文件，索引按工作区隔离。支持 Markdown、文本、CSV、JSON、常用代码和含文字的 PDF。单文件上限 32 MiB，PDF 需要安装 pypdf，扫描件需先做 OCR。检索使用 SQLite FTS5、中文单字与双字切分和 BM25 排序，无需向量模型或联网。优先查找包含全部关键词的片段，无结果时放宽到任意关键词。

在项目目录执行以下命令。移除前先用 list 查看实际编号。

    py -3.11 scripts/knowledge.py add README.md ARCHITECTURE.md
    py -3.11 scripts/knowledge.py search "显存 预算"
    py -3.11 scripts/knowledge.py list
    py -3.11 scripts/knowledge.py refresh
    py -3.11 scripts/knowledge.py remove 1

Pi CLI 和 Pi Web 的新会话可以调用 knowledge_search。例如输入“请用 knowledge_search 检索显存预算，引用来源文件和页码或起始行号”。原生 Llama 界面没有 Pi 工具。索引以明文保存在 Pi 数据目录的 knowledge.sqlite3。刷新失败时保留最近一次成功导入的内容，移除只清除索引中的记录，原文件不变。检索片段会进入当前模型的对话上下文。

## 开发验证

```powershell
py -3.11 -m unittest discover -s tests
node --test tests/extension.mjs
```

Python 测试使用模拟模型。扩展测试使用 Node.js 24 和模拟的 Pi 接口，无需安装 Pi 或下载权重。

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
workspace/              可选工作目录
```

PiHarness 提供本地 `websearch`、`webfetch`、`document_read` 工具以及会话压缩和重复失败命令保护。运行时、模型、日志及会话不提交到仓库。

## 上游项目

- [PrismML llama.cpp](https://github.com/PrismML-Eng/llama.cpp)
- [Pi Agent](https://github.com/earendil-works/pi)
- [Pi Web](https://github.com/agegr/pi-web)

各组件遵循其上游许可证。本仓库不分发模型与二进制运行时。
