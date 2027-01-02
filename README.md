<h1 align="center">PiHarness</h1>
<p align="center"><strong>在 Windows 上运行本地 GGUF 模型，写代码、查文档、为显卡选择合适的上下文。</strong></p>
<p align="center">
  简体中文 · <a href="README.en.md">English</a> &nbsp; | &nbsp;
  <a href="https://github.com/TristinWen/PiHarness/archive/refs/heads/main.zip">下载双语版</a> ·
  <a href="https://github.com/TristinWen/PiHarness/releases">版本记录</a> ·
  <a href="QUICKSTART.txt">快速开始</a> · <a href="ARCHITECTURE.md">架构</a>
</p>

PiHarness 把模型选择、视觉投影、Pi Agent 和 llama.cpp 放在同一个桌面控制中心。你可以在终端或浏览器里用同一份模型，也可以只打开本地知识库，直接搜索文件。**本地推理无需云端 API Key。**

![中文控制中心示例，Bonsai 2.5 27B 设为默认模型，上下文为 64K，可切换到 Bonsai 2 或 Ornith](docs/screenshots/zh/launch.png)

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

已有兼容的 GGUF 可直接使用。首次使用推荐 **Bonsai 2.5 27B Uncensored**。以下社区版本任选一个，保留原文件名放入 `models/source/`。

| 主模型直链 | 下载大小 | 建议文本窗口 | 适用场景 |
| --- | ---: | --- | --- |
| [Bonsai 2.5 27B Uncensored · PTQ1_0](https://huggingface.co/MECHANISIS/Ternary-Bonsai-2.5-27B-Uncensored-GGUF/resolve/main/Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf?download=true) | 5.99 GB | 64K | 主力模型，日常开发、多文件修改与离线任务 |
| [Bonsai 2 27B Abliterated · PTQ1_0](https://huggingface.co/BoldingBuilds/Ternary-Bonsai-2-27B-Abliterated-PTQ1_0-GGUF/resolve/main/Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf?download=true) | 5.95 GB | 64K | 备用模型，复现旧版结果 |
| [Ornith 1.5 9B Heretic · Q4_K_M](https://huggingface.co/Thunder13240/Ornith-1.5-9B-heretic-GGUF/resolve/main/Ornith-1.5-9B-heretic-Q4_K_M.gguf?download=true) | 5.63 GB | 64K，长文可试 128K | 快速问答与长文检索 |

以上窗口参考 **RTX 4070 Laptop（8 GB 显存）** 纯文本实测。下载大小不等于显存需求，KV 缓存、计算缓冲区和视觉投影还会占用显存。首次启动建议使用自动估算，显存不足时可降至 32K。两款 Bonsai 都需要 PrismML 运行时。

**官方原版可选。** 如需 [Bonsai 2 27B 官方版](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf)，从下表前两项中任选一个。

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
    └── Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf
```

Bonsai 2 的 PTQ1_0 和 PQ2_0 需要 PrismML 运行时。文件名中带独立 `mmproj` 标记的文件会出现在视觉投影列表。手动指定投影时，请核对它是否与主模型匹配。

### 3. 打开会话

1. 双击 `control_center.bat`。点击侧栏底部的语言按钮切换中英文，下次打开会记住选择。
2. 在 **模型启动** 选择主模型，先保持 **关闭 · 纯文本** 和 **均衡 · 自动估算**，上下文留空。
3. 第一次推荐选 **Llama Web**，点击 **启动会话**。等独立终端显示加载成功、浏览器打开后，发送一句“请用一句话介绍你自己”。

**固定常用模型。** 选择模型，填好上下文后点击 **设为默认**。例如，手动输入 `65536` 即为 64K，请先确认硬件能承载该窗口。以后可以用 **保存默认设置** 更新配置。在 `start.bat` 的模型选择提示处按回车，也可使用默认模型。

**临时换模型。** 点击另一个模型，再点 **启动会话**。控制中心分别记录每个模型的上下文、性能模式和视觉投影，下次打开仍选中默认模型。顶部显示准备启动的配置，底部显示实际服务状态。仅选择模型不会中断服务。

| 想做什么 | 运行方式 | 入口 |
| --- | --- | --- |
| 让 Agent 阅读代码、编辑文件、执行命令 | Pi Agent CLI | 终端 |
| 在浏览器里使用 Pi 和项目工具 | Pi Agent Web | `http://127.0.0.1:30141` |
| 直接运行原生模型，跳过 Pi 依赖 | Llama CLI | `llama-cli.exe` |
| 浏览器聊天、自动压缩历史 | Llama Web | `http://127.0.0.1:18081` |

偏好终端可直接双击 `start.bat`，按数字选择上面四种模式，第 5 项为测速。Pi 两种模式和 Llama Web 共用 `127.0.0.1:18080` 的模型服务。**切换模型会影响其他正在使用该服务的会话。**

### Qwen4 分片模型（可选）

将同一量化版本的全部 GGUF 分片放入同一目录，保留原名，选择 `00001-of-00002.gguf`。对于 `qwen4exp`，PiHarness 使用独立的 `.local/llama-qwen4/`，Bonsai 继续使用 `llama-prism/`。

已验证 [llama.cpp b13917](https://github.com/ggml-org/llama.cpp/releases/tag/b13917) 的 Windows CUDA 12.4 x64 版本。将该版本的程序包和配套 cudart 包解压到上述独立目录，确保 `llama-server.exe` 和 `ggml-cuda.dll` 直接位于其中。若日志出现 `unknown pre-tokenizer type: 'qwen4'`，请检查后端版本。降低上下文无法解决分词器不兼容。

### 在 VS Code 中使用本地模型

在控制中心选择模型和上下文，再选择以下运行模式之一，点击「后台启动」。

- **系统托盘**（菜单 7，控制中心默认）在服务就绪后关闭控制中心，模型常驻。右键图标可以查看状态、复制 API 地址和模型 ID、重启或「停止模型并退出」。仅退出托盘会保留服务并停止跟随 VS Code。
- **后台 API**（菜单 6）不显示托盘。默认只保留模型服务，可在控制中心或用 `stop.bat` 停止。

两种模式都不启动 Pi 会话。控制中心会记住你的选择。「就绪后关闭控制中心」可以取消勾选。

在支持 OpenAI 兼容接口的扩展中，将基础地址设为 `http://127.0.0.1:18080/v1`，模型 ID 填所选模型的名称，例如 `bonsai-2.5-27b`。工具调用由扩展管理。切换模型、上下文或后台策略前，先停止现有服务。

| 选项 | 行为 |
| --- | --- |
| 默认常驻 | 不因空闲或关闭 VS Code 自动停止。 |
| 空闲休眠（可选） | 10、30 或 60 分钟后释放模型显存，API 保持监听，下次请求自动唤醒。 |
| 关闭全部 VS Code 窗口后停止（可选） | 额外启用窗口监测。检测到 VS Code 或 Insiders 后，全部窗口关闭约 10–15 秒即停止共享服务，也会断开其他客户端。最小化不会触发。 |
| 托盘 → 立即休眠 | 立即卸载并停止 API。需要时从托盘手动唤醒。 |

## 用自己的文档提问

第一次就用 [QUICKSTART.txt](QUICKSTART.txt) 试一遍。即使模型尚未下载，也能先做全文检索。

1. 进入 **本地知识库 → 导入文件**，选择 `QUICKSTART.txt`。
2. 输入“桌面控制中心”，点 **搜索** 查看原文片段。
3. 启动 Pi Agent 或 Llama Web 后，输入“哪个文件可以打开桌面控制中心？”，点 **基于资料回答**。对照下方来源，检查回答中是否包含 `control_center.bat`。

![中文知识库实测，模型引用 QUICKSTART.txt 回答启动问题并显示原文](docs/screenshots/zh/knowledge.png)

**检索范围** · 只索引主动导入的文件，支持 Markdown、纯文本、CSV、JSON、常见代码、文字版 PDF、Word (.docx) 和 Excel (.xlsx)，单文件上限 32 MiB。SQLite FTS5 结合中文单字、双字切分和 BM25 排序，无需向量模型。改动源文件后点 **更新索引**。刷新失败会保留旧内容，移除记录会保留原件。

**回答依据** · 桌面问答最多发送 3 个检索片段给本机模型，每段最多 650 字符。来源显示文件路径和片段的起始行号或 PDF 页码。引用由模型生成，重要结论请核对原文。

<details>
<summary>在 Pi 会话或 PowerShell 中检索</summary>

在新 Pi 会话里试试：“请用 `knowledge_search` 检索显存预算，列出来源文件和起始行号。” 原生 Llama 界面不加载 Pi 扩展。

以下命令在项目根目录执行。如果桌面切换过工作区，请先将 `PIHARNESS_WORKSPACE` 设为相同目录。

```powershell
py -3.11 scripts/knowledge.py add README.md ARCHITECTURE.md
py -3.11 scripts/knowledge.py search "显存 预算"
py -3.11 scripts/knowledge.py list
py -3.11 scripts/knowledge.py refresh --verify
py -3.11 scripts/knowledge.py --library research folder D:\Notes
py -3.11 scripts/knowledge.py --library research duplicates
```

移除时先用 `list` 确认文档编号，再执行 `py -3.11 scripts/knowledge.py remove 1`，将 `1` 换成目标编号。

</details>

### 管理资料与本机推理

- **管理 → 导入目录** 会递归读取所选目录中的支持文件，跳过点开头的文件与子目录、符号链接、`node_modules` 和 `__pycache__`。导入前请排除含敏感内容的目录。取消批量导入时，已提交的文档会保留。
- **切换或新建库** 可以在当前工作区建立多个库。新启动的 Pi 会话继承所选库。默认库名为 `default`。**重复文档** 按文件内容分组，保留全部原件。
- **每分钟检查已导入文件** 默认关闭。开启后，仅检查当前库已登记的路径，不会持续扫描目录。刷新依据文件大小与修改时间跳过未变文件。`refresh --verify` 可重新计算全部内容摘要。更新前请关闭旧版程序，备份工作区数据，首次打开时会自动迁移索引。
- 回答会逐段显示。点击带下划线的来源即可预览当前原文。Excel 读取已保存的单元格值，引用的页号对应工作表 XML 编号。复杂排版、公式计算和图片内容不在 Office 文本提取范围内。

| 可选功能 | 用法 |
|---|---|
| 扫描件 | 将 Tesseract 及语言包装到本机并加入 PATH。PNG、JPG 直接使用 OCR。设置 `PIHARNESS_OCR=1` 后对无文本的 PDF 页启用 OCR。中文可设 `PIHARNESS_OCR_LANG=chi_sim+eng`。 |
| 混合检索 | 安装 NumPy，把 `PIHARNESS_VECTORS` 设为本地 word2vec 文本文件路径。首行写词数和维度。全文结果不足时，以相似词补充候选。 |
| 其他本地问答服务 | 设置 `PIHARNESS_CHAT_ENGINE` 为 `ollama`、`lmstudio` 或 `openai-local`。对应端口为 11434、1234、8080，最后一项可通过 `PIHARNESS_CHAT_PORT` 调整。用 `PIHARNESS_CHAT_MODEL` 选择模型。 |

以上变量需在启动控制中心之前设置。默认问答使用经进程校验的 llama-server。外部适配器仅用于桌面知识库问答，须自行启动可信的本机服务。程序会把问题与资料片段发到所选回环端口，无法验证第三方服务或控制其后续联网行为。参见[可选依赖版本](requirements-optional.txt)。

## 显存与实测速度

### 长上下文实测 · PrismML b12397

同一台 RTX 4070 Laptop 8 GB 上，纯文本、单并发、全 GPU、Q4_0 KV、Flash Attention、微批次 256。每格为短提示生成速度（tokens/s）。32K 和 64K 为三次中位数，其余各一次。

| 模型 | 32K | 48K | 64K | 96K | 128K |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bonsai 2 27B Abliterated PTQ1_0 | 36.28 | 34.38 | 36.28 | 34.47 | 19.51 |
| Ornith 1.5 9B Heretic Q4_K_M | 43.08 | 43.19 | 44.38 | 43.05 | 40.32 |

另用重复文本填充窗口，在结尾询问开头的六位数字。Bonsai 64K 输入 65,177 tokens，预填充 101 秒。Ornith 128K 输入 130,713 tokens，预填充 95 秒。两次均回答正确。此项仅检查单次回查能力，复杂任务和多轮速度需另测。Bonsai 128K 短提示后整卡占用约 7,941 MiB，建议优先使用 64K。

复测前先关闭本地模型服务。下例先验证各窗口能否启动并回答，再对一个窗口做长文本回查。可用环境变量 `PIHARNESS_KV_CACHE=q4_0` 固定缓存精度。

```powershell
$model = "models/source/Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf"
py -3.11 scripts/check_context.py $model --windows 32 48 64 96 128
py -3.11 scripts/check_context.py $model --windows 64 --fill
```

### 推理引擎对照

同一台电脑使用相同 GGUF、CUDA 12.4 依赖和上面的全 GPU 参数。关闭思考和提示词复用，温度 0，种子 42。每次输入 35 tokens，生成 64 tokens。下表是三次生成速度的中位数（tokens/s），不包含加载和预填充时间。

| 模型与窗口 | b10685 | b12397 | 变化 |
| --- | ---: | ---: | ---: |
| Bonsai 32K | 29.53 | 36.28 | +22.9% |
| Bonsai 64K | 29.44 | 36.28 | +23.2% |
| Ornith 64K | 40.05 | 44.38 | +10.8% |

已有 CUDA 12 运行时的 Windows x64 用户可下载 [PrismML b12397](https://github.com/PrismML-Eng/llama.cpp/releases/tag/prism-b12397-30256a2) 的 `win-cuda-12.4-x64.zip` 主程序包。关闭所有 llama 进程后运行 `py -3.11 scripts/upgrade_prism.py "压缩包路径"`。脚本验证 SHA-256，沿用原有 CUDA 12 依赖，旧目录保留在 `.local/prism-before-b12397`。恢复时先关闭服务，把当前 `llama-prism` 改名，再将备份移回 `llama-prism`。

### 早期版本测试（含视觉投影）

在一台 **GeForce RTX 4070 Laptop GPU（8 GB 显存，16 GB 内存）** 上，Ornith 9B 在 40,960 tokens 窗口下生成约 39 tokens/s，Bonsai 2 27B 在 16,384 窗口下生成约 30 tokens/s。下表列出每组**推荐窗口对应的速度**。

| 实测模型 | 视觉投影 | 推荐窗口（tokens） | 首 token 延迟 | 生成速度（tokens/s） |
| --- | --- | ---: | ---: | ---: |
| Ornith 1.5 9B Heretic Q4_K_M | 关闭 | 40,960 | 0.20 s | 39.01 |
| Ornith 1.5 9B Heretic Q4_K_M | BF16 | 20,480 | 0.42 s | 40.83 |
| Ternary Bonsai 2 27B Abliterated PTQ1_0 | 关闭 | 16,384 | 0.55 s | 30.30 |
| Ternary Bonsai 2 27B Abliterated PTQ1_0 | Q8_0 | 10,240 | 0.53 s | 30.43 |

每组测试 3 个窗口，每个窗口运行一次短文本生成，最多输出 64 tokens。首 token 延迟从服务就绪后开始计时。视觉组加载了投影，输入仍是文本。结果仅代表上述模型变体和当时负载，无法推断长文档吞吐量或图片理解效果。

**在自己的电脑复测** · 先在 **服务与诊断** 停止模型服务，确保 `18080` 空闲。返回 **模型启动**，选择模型和投影，清空手动上下文后点击 **运行测速**。当前版本先预热，每档跑 3 次短提示和 1 次较长提示，记录首字延迟、整卡显存采样峰值和启动耗时。优先考虑剩余显存至少 256 MiB、内存至少 768 MiB 的档位，没有符合条件的档位时比较全部结果。取短提示速度中位数与长提示速度的较低值，在达到最佳值 90% 的档位中选最大窗口。下次选择 **实测推荐** 使用记录。

<details>
<summary>查看性能记录截图、五种性能模式和显存降级规则</summary>

![中文性能记录，按模型和投影显示建议窗口、峰值速度和每次测速详情](docs/screenshots/zh/benchmarks.png)

| 性能模式 | `PIHARNESS_PROFILE` | 上下文选择 |
| --- | --- | --- |
| 均衡 | `balanced` | 按 GGUF 元数据、权重、投影和可用显存估算，最高 64K |
| 快速 | `fast` | 自动值与 8,192 中取较小值 |
| 低显存 | `low` | 4,096 |
| 长上下文 | `long` | 64K 以内最多尝试估算值的两倍，预算足够时开放 96K 和 128K。自动加载失败会逐档缩短窗口 |
| 实测推荐 | `measured` | 读取对应模型、投影和运行时的推荐窗口，受当前预算限制。缺少记录时回退到自动值 |

桌面手动输入的上下文优先于性能模式。终端可用 `CTX_SIZE` 覆盖，范围为 512–262,144 tokens，并受可识别的模型上限约束。以下示例只影响当前 PowerShell 会话及其子进程。

```powershell
$env:PIHARNESS_PROFILE = "measured"
.\start.bat --terminal-host
```

自动估算为桌面与计算缓冲预留 768 MiB。缺少可用模型元数据时，Bonsai 2 27B 默认 49,152，其他模型默认 24,576。同一模型、投影、运行时和上下文会优先复用曾成功的加载策略。首次加载时，如果权重、投影和估算的 KV 缓存合计超过可用显存，服务会直接使用自动分层。其余情况优先尝试全 GPU。两种策略均启用单并发、自动 KV 精度（能容纳时优先 Q8，否则 Q4）和 Flash Attention。确认内存分配失败后按 512 MiB、2,560 MiB 安全余量重试。自动模式还可逐档缩短窗口。原生 Llama CLI 直接使用自动分层。

</details>

### 运行时调优

- 低显存模式将提示预处理的物理批次设为 128。其他模式按权重和 KV 缓存的估算剩余空间调整。低于 256 MiB 时用 128，低于 768 MiB 时用 256，其他情况沿用运行时默认值。已设置的 `LLAMA_ARG_UBATCH` 优先。更小的批次可以降低临时显存需求，也可能增加长提示的首字等待时间。
- 同一自动模式再次启动时，已加载模型占用的显存可能令重新估算的窗口变小。PiHarness 会核对模型路径、投影、窗口和进程，尽量复用原服务。手动指定窗口时按实际窗口匹配。更改批次参数后须停止原服务再启动。
- 比较测速结果时，使用相同的模型、投影、上下文和输入，并暂停其他 GPU 作业。测速文件记录加载前、运行中最低和结束时的可用显存，以及加载参数。推荐窗口会优先采用采样期间仍有余量的配置。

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

`deploy.cmd` 用于初始化环境，会尝试启动模型和 Web 代理。安装脚本校验 Node.js 24.20.0 x64 压缩包，固定 Pi Agent 1.12.0 和 Pi Web 0.25.0。Pi Web 的工作区补丁依赖该版本。安装成功后，旧运行时保存在 `.local/`。

回滚前先关闭相关服务，使用安装时输出的实际备份路径运行 `py -3.11 scripts/runtime_swap.py pi .local/pi.backup-实际编号`。Pi Web 对应 `pi-web` 和 `.local/pi-web.backup-实际编号`。

</details>

### 控制中心常用操作

- **模型详情** 显示 GGUF 张量参数量、文件名中的量化格式、推荐上下文与显存估算。实际占用随运行时和后台负载变化。
- **服务与诊断** 展示 CPU、GPU、温度、功耗和内存曲线。生成速度与上下文用量取决于服务日志和接口支持。重启会中断当前请求，仅适用于此版本启动且可以核验归属的模型。
- **维护** 可导出当前诊断文本、备份或恢复语言、启动模式、性能模式与上下文偏好。备份不含路径、会话、模型或索引。诊断可能包含本机路径，分享前请检查。启动时检查 GitHub 更新需要主动开启。
- **会话管理** 可搜索当前工作区、收藏置顶、归档、恢复和导出 Markdown 或 JSON。先关闭待移动的会话并取消收藏。JSON 包含完整事件，可能含工具参数。全局压缩记录会展示最近 100 条 Llama Web 摘要，跨工作区共享。

参见[更新记录](CHANGELOG.md)和[贡献指南](CONTRIBUTING.md)。

## 工作区和数据

右上角 **切换目录** 会切换知识库和后续 Pi 会话。终端用 `$env:PIHARNESS_WORKSPACE = "D:\Projects\Demo"` 指向已有目录。Pi 可以编辑文件和执行命令，请先确认工作区。安装依赖、`websearch` 和 `webfetch` 需要联网。本地索引以明文存储，检索结果可以进入对话记录。

| 位置 | 内容 |
| --- | --- |
| `.local/sessions/` | 所有工作区共用的 Pi 会话目录，每个会话一个 JSONL 文件 |
| `.local/session-archive/` | 已归档的 Pi 会话 |
| `.local/pi-data-bonsai/` | 默认工作区的 Pi 配置和 `knowledge.sqlite3` |
| `.local/workspaces/<id>/` | 其他工作区各自的配置和索引 |
| `.local/desktop.json` | 界面语言及最近的启动设置 |
| `.local/profiles/` | 按模型、投影和运行时保存的测速档案 |
| `.local/logs/` | 运行日志 |

**跨端继续会话。** 要在 Pi CLI 接着聊，先关闭 Pi Web 中的会话，再在同一工作区启动 CLI，输入 /resume。Pi 会话保存在 .local/sessions/。 从 CLI 切回 Web 时，先退出 CLI 会话，再从 Web 历史列表选择它。不要两端同时写入。两种模式的模型配置和凭据仍然独立；切换到 OpenAI 继续对话时，历史消息和工具输出可能发送到云端。临时会话和 Llama Web 聊天不在此目录中。

**从旧版升级。** 启动脚本不会自动迁移旧文件。先关闭 Pi 并备份历史，再检查工作区数据目录下的 `sessions/`、`openai/sessions/` 及其子目录。把缺少的 `.jsonl` 和对应的 `.pin` 文件直接复制到 `.local/sessions/`，不要保留子目录。跳过已指向新目录的链接，遇到重名不要覆盖。在原工作区用 `/resume` 确认能恢复后再处理旧文件。

Pi 的 `document_read` 工具可直接读取指定路径的文件，`knowledge_search` 则跨已导入的文档搜索。扩展还会检查重复失败的工具调用，并限制单次编辑大小。

<details>
<summary>Pi 思考预算、历史压缩和会话归档</summary>

Pi CLI 与 Pi Web 共用当前工作区的配置。启动器管理默认模型、`piharness` 提供方和上下文预算，改写前保留上一版 JSON 为 `.bak`。已有 `AGENTS.md` 会保留，遇到损坏的 JSON 请先修复。

Pi 默认关闭思考。用 `/thinking` 或 `Shift+Tab` 调整。本地输出上限为窗口的四分之一，最多 16,384 tokens，默认思考预算最高占一半。Pi 根据输出预算动态预留压缩空间，检查点保留目标、进度、变更文件和失败记录。Llama Web 通过代理分批摘要，单条输入过大时请拆分。

本地 Bonsai 2 和 2.5 的 27B 版本可用 `/adaptive on` 开启本次会话的自适应推理，前提是 Pi 的思考档位为 `off`。普通问答和摘要默认直接回答，常见修改首轮最多 128 tokens，复杂调试或重构首轮最多 384 tokens。后续工具轮次缩减预算，停滞或窗口紧张时停止额外思考。用 `/adaptive status` 查看、`/adaptive off` 关闭。切换 Pi 思考档位会退出自适应模式。若希望启动时启用，可在启动前设置 `PIHARNESS_AUTO_THINKING=1`。

PiHarness 在本地合并当前分支的检查点，优先保留用户要求和后续更正。最近的对话由 Pi 原样保留。摘要有长度上限，早期细节可以按需回查。持久化的本地会话中，明确说“继续”会带上当前分支未完成的计划、上次检查结果和可能中断的操作。恢复提示本身不执行命令。

| 想做的事 | 在 Pi 会话里输入 |
|---|---|
| 压缩时突出数据库相关要求 | `/compact 数据库` |
| 只预览已压缩的旧对话，不发起推理 | `/recall 数据库` |
| 让模型回查后继续工作 | 请用 `session_recall` 查找“数据库”，按我最后一次更正继续。 |

回查按关键词匹配当前分支中已压缩的用户和助手文本，最多返回 3 段，跳过工具输出、思考内容和围栏代码块。常见凭据会被遮盖，仍请避免在对话中粘贴密钥。跨会话用 `/handoff save 下一步` 和 `/handoff resume` 传递任务要点，回查不会跨会话读取原文。

**项目记忆**支持跨会话保留你指定的约定。例如在本地非临时会话输入 `/memory set unity 使用 Unity 2022.3，保持现有公共接口`。用 `/memory show` 查看，`/memory forget unity` 删除这一条，`/memory clear` 清空当前工作区的记录。

每个工作区最多 12 条，每条最多 300 个字符，保存在 `.local/project-memory/`。上下文紧张时会跳过放不下的条目。超过 90 天的记录仍可查看，用同名 `set` 更新后才会再次自动载入。临时会话和云端模型不会加载这些记录。清除聊天历史不会清除项目记忆，请勿保存密钥。

常规启动不会清理历史。控制中心只管理当前工作区，以下脚本则作用于**所有工作区**。默认仅预览 `.local/sessions/` 中超过 30 天未修改且未收藏的会话。

```powershell
py -3.11 scripts/clean_sessions_auto.py
```

加 `--archive` 归档，`--restore` 恢复。重名目标会跳过。为 `example.jsonl` 创建同目录 `example.pin` 可排除归档。`scripts/launch_with_cleanup.py` 会先归档再启动。

</details>

### 通用任务与工具循环

本地模型会在长时间查找后重新评估目标。重复的只读结果和连续错误会触发换方法提示，继续停滞时会暂时收起部分查询工具，最后要求模型交代已核实的内容和阻塞原因。新的结果、成功写入或新的用户指令会重置停滞判断。用 `/progress` 查看本次任务的工具调用、失败、写入和连续无新证据次数。

**目录概览**。例如在课程目录问“只读总结类似 3DNA Midterm 的文件夹是什么内容”。本地 Pi 可调用 `project_brief`，用目录名片段定位唯一子目录，按文件类型抽取报告、README、关键源码和配置。简短概览在样本足够时直接收尾。比较或深入核实请写清范围与依据。输入 `/brief 路径` 可直接查看取样结果。

Git 工作树会批量调用本机 Git 排除已忽略的文件。取样跳过链接、常见依赖目录和敏感文件名，最多扫描 12,000 个条目、采样 12 份文件，PDF 只取前三页。抽样不能证明全部内容，敏感信息过滤也可能漏检。只选你愿意交给模型的目录。需要原文时，用 `document_read` 分段读取 PDF、DOCX、XLSX 或文本，解析结果会缓存在 `.local/content-cache/`。

#### 离线任务

- 提问时可以明确写“完全离线”或“不联网”。本地 Pi 会收起自带的网页查询工具。要禁止运行命令，可再写“不要执行脚本”。这会限制 Shell 和 Codemode，保留直接读写工具。限制按本次请求生效，不能替代系统防火墙或沙箱。
- 查询本机 Pi 版本时，运行中的 SDK 可以提供版本号。确认最新版本需要可靠的发行信息。若有离线发行清单，请在问题中指定文件。
- 查找单份指定名称的文档时，会先检索文件名，未确认目标前最多进行四次查找或列目录调用（并行批次可能超出）。没找到时可以补充所在目录或准确名称。
- 比较项目实现与需求时，建议给出规范和配置的位置。保存 Python 文件时，检查器还会提示可能因函数名重新绑定而无限递归的简单包装函数。静态检查不能保证程序行为正确。

#### 修改与验证

- 明确要求只读分析代码结构时，Pi 先取代码地图。扫描完整后，下一步只需定向读取源码。跨文件引用查询保留一小组可复用的工具定义。查询出错、扫描不完整或达到调用上限时恢复可用工具。设置 `PIHARNESS_STABLE_READS=0` 可关闭这项优化。
- 发给本地模型的历史消息按连续只读区间去重。同一工具返回完全相同的长文本时，只保留最后一份全文，其余用引用提示代替。不跨用户指令、写入或命令合并，不改会话文件。启动前设置 `PIHARNESS_COMPACT_HISTORY=0` 可恢复仅对最近区间去重。
- 可信项目会根据清单和测试目录提示可用的验证方式，覆盖 Unity、.NET、Node、Python、Rust、CMake 和文档。识别过程不会运行项目脚本。用 `/progress` 查看各文件及常见独立测试命令的状态。测试后又改动了代码时，应重新验证。后台命令需取回最终结果，复合命令请核对原始输出。
- 收尾时会检查可信 Git 工作区内本任务改动的合格文本，提示冲突标记、意外清空和空白问题。检查和截断恢复共用一次额外回复机会。设置 `PIHARNESS_REVIEW=0` 可关闭自动 Git 检查。[范围和限制](docs/checkpoint.md)。
- **权限模式**：控制中心设置新会话默认值；聊天中输入 `/permissions` 或 `/permissions readonly|auto|full` 切换当前会话。只读模式下执行命令和非检查类工具前需确认。自动模式（默认）在工作区外写入、识别到高风险命令时询问。Yes 仅允许一次，Session 在本次会话允许向显示的目录及子目录普通写入，No 拒绝。
- **Always 会开启全局完全信任**，包括所有目录写入和高风险命令免审批，立即用于当前会话，并作为所有工作区新会话的默认值。其他已打开的会话不变。输入 `/permissions auto` 并确认重置默认值即可撤销。需要审批但界面无法确认时会拦截。这不是沙箱：Shell 检测仅覆盖常见写法，以当前账户运行的脚本和扩展仍能修改文件，包括 `.local/permission-mode`。

#### 在 Pi 终端里控制任务

| 目标 | 用法 |
| --- | --- |
| 先看方案 | 输入 `/plan on`，再描述任务。允许本地检索和提问，拦截写入、命令、网络、MCP 和脚本调用。输入 `/plan off` 退出。只限制 Agent 工具，不能代替系统沙箱。 |
| 查看进展 | `/progress` 显示本次任务的步骤、文件、检查结果和上下文用量。模型可用 `update_plan` 更新步骤，遇到关键选择可用 `request_user_input` 提问。 |
| 管理长命令 | [pi-shell-jobs](https://github.com/wuchangming/pi-shell-jobs) 提供 `exec_command`、`write_stdin` 和 `/shell-jobs-sessions`。Windows 命令指定 `shell: "powershell"`。默认可能是 Git Bash。采用管道模式，未安装可选 PTY，启动时可能有提示。 |
| 审阅改动 | [pi-file-diff](https://github.com/wrc093/pi-file-diff) 的 `/file-diff` 展示本次会话的编辑和写入。默认关闭 shell 内容快照，命令产生的改动请用 `git diff` 核对。 |
| 预览或撤销 | 直接说“预览刚才对 config.json 的修改”。如需撤销，指明文件，在 Pi 中确认差异后才会恢复。 |

#### 直接描述任务

日常使用无需输入扩展命令。PiHarness 会按任务提供相关工具，模型也能通过 Pi 1.12 原生 `tool_search` 查找其他工具，用 `codemode` 批量读取和筛选结果。自动加载的工具会在切换任务时收起。用户配置的 MCP 服务仍由 `/mcp` 管理。

| 可以这样说 | 工具如何工作 |
| --- | --- |
| “找出 Wallet.cs 里 Spend 的跨文件引用。” | [Serena](docs/semantic-check.md) 在可信代码项目中按需启动，默认空闲 120 秒后断开。已配置的服务保留原设置。语义服务不可用时，模型可改用搜索和源码核对。 |
| “查看这个网页，告诉我加载后的状态。” | 附上完整网址。普通页面优先读取静态正文，必要时离线渲染内联脚本。[Playwright](docs/browser-check.md) 可以用临时浏览器检查指定页面和同源 GET 请求，填写和点击会先要求确认。需要登录、跨域资源或提交表单的页面可能无法完整验证。 |
| “改好配置后让我看看改动。” | [自动检查点](docs/checkpoint.md) 在修改前保存 Git 已跟踪的小型文本文件，保留原有未提交内容。会话内最多 16 个文件，每个最多 512 KiB。优先用 Pi 编辑工具。新文件、删除、重命名、后台任务和任意脚本无法保证恢复。 |

新安装会共享一份任务和审阅插件。已有 1.12 环境可在 PiHarness 目录运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/install_agent_tools.ps1`，然后重新启动 PiHarness。插件缺失时仍可使用 Pi 原生命令。用 `pi.cmd config` 管理扩展。

在 PiHarness 启动的 Pi 终端里用 `!pi.cmd --version` 查看版本。需要升级时才运行 `!pi.cmd update --self`，由 Pi 原生检查版本并调用便携安装器，重启后生效。已有的 `selfUpdateCommand` 和 `PI_SELF_UPDATE_COMMAND` 自定义项优先。

**文件核验**。本地 Pi 会核对工作区内的小文件写入，并在编辑后检查 JSON、TOML、XML 和 Python 语法。完整读取同一目录下的两份 CSV 或 TSV 时，可以按唯一公共键比对记录及数值列合计。遇到重复键或多个候选键时不自动对齐。每张表限制为 2 MiB、2 万行、64 列和 20 万个单元格。核对列名、单位和统计口径后再使用结果。启动前设置 `PIHARNESS_FILE_CHECKS=0` 可关闭这些附加检查。

### 查源码、读文档与复核结果

| 需求 | 实际用法 | 范围 |
| --- | --- | --- |
| 定位实现 | 只读分析当前项目代码结构，找出收费逻辑并核实费率 | `repo_map` 通过 [Repomix](https://repomix.com/guide/code-compress) 提取源码结构，再按需读取实现。一次最多 48 份源码，共 1 MiB。未安装解析器时返回路径。 |
| 阅读演示文稿 | 只读总结 review.pptx，包含演讲者备注 | `document_read` 通过 [MarkItDown](https://github.com/microsoft/markitdown) 读取 PPTX、EPUB、IPYNB。不会执行笔记本代码。 |
| 阅读大文件 | 从 PDF 第 26 页开始，核对第 26 至 30 页 | PDF 文件上限 64 MiB，每批最多 4 页。先按 `nextOffset` 续读当前范围，再按 `nextPage` 翻页并把偏移量归零。文本及 Office 文件上限 16 MiB。 |
| 核对数据 | 核对两份 CSV，写入 result.md，指出缺失项和差额 | 对已读取且未变化的同目录表格，保存小型 Markdown 或文本报告时会再次核算。提示可能漏报或误报，需复核单位和业务含义。 |

首次从源码安装时，可在 PiHarness 根目录按需执行下面的命令。读取文件不会自动安装解析器。PDF 文本读取需要 `pypdf`，渲染低文字密度页面另需 `pypdfium2` 和 `Pillow`，版本见 [可选依赖](requirements-optional.txt)。

```powershell
py -3.11 -B scripts/install_repo_tools.py
py -3.11 -m pip install --only-binary=:all: --target .local/markitdown "markitdown[pptx]==0.1.10"
```

本地会话使用 Pi 原生接口处理截断与复核。每次用户请求最多自动追加一次回答或检查。设置 `PIHARNESS_RECOVERY=0` 可关闭。重复的大段只读结果在发送给模型时合并，会话历史保留原文。保存后的检查结论可随压缩和项目接力保留，历史检查通过不代表当前文件仍然有效。

自动写入保护适用于 Pi 自带的 `write`。已有内容请用 `edit` 局部修改。Shell 命令和其他扩展仍有自己的文件访问能力。不要把“只读”提示当作系统级权限隔离。

### 离线诊断与 Unity MCP

直接说“检查当前目录下资料文件夹被什么进程占用，列出文件名和 PID”。Pi 可以用 `host_probe` 查本机工具和近似路径，用 `windows_status` 查句柄、进程或 TCP 监听端口。打开句柄不一定代表独占锁。扫描有时间和数量上限，`partial: true` 表示未查全。不会关闭进程。

本地模型会收到英文任务理解提示，原文仍保留。持久、受信会话可从当前分支最近 100 条记录复用成功的工具选择，设置 `PIHARNESS_EXPERIENCE=0` 可关闭。工具连续三次遇到可识别的同类命令或连接错误时，先补充证据再试。

`local_mcp` 可发现 Pi、Codex、Cursor、Claude 和 VS Code 的部分配置。在受信项目确认后仅接入无认证的本机 HTTP 端点，不复制密钥或启动配置中的命令。已有 Pi 服务通过 `/mcp` 管理。

**可选 Unity 集成**。项目需装有 [MCP for Unity](https://github.com/CoplayDev/unity-mcp/tree/v10.1.0)，Unity Hub 需有效授权。可复用运行中的服务。如需 Pi 按需启动本地服务，在仓库根目录联网准备一次，之后可离线使用。

```powershell
uv venv --python 3.11 .local/unity-mcp/env
uv pip install --python .local/unity-mcp/env/Scripts/python.exe mcpforunityserver==10.1.0
```

在受信工作区说“打开当前 Unity 项目并连接 MCP”。确认编辑器和地址后，Pi 读取实例列表。默认地址为 `http://127.0.0.1:8080/mcp`。没有匹配实例时检查编辑器中的 Start Session。同名项目需核对实例 ID。不会自动安装项目插件。

**手动离线回归**。在控制中心选定 Bonsai 2.5 27B、64K 并先停止模型服务。运行 `py -3.11 -B scripts/evaluate_agent.py --seed 73`。测试会启动独立模型，在临时工作区验证句柄、文件名纠错、配置编辑和求和。结果写入 `.local/agent-eval.json`，不含回答正文。更换种子可改变数据。

### Unity 脚本检查

把含有 `Assets` 和 `ProjectSettings` 的 Unity 项目设为工作区。本地 Pi 使用 `edit` 或 `write` 保存 `Assets` 内的 C# 脚本后，会把当前程序集的快速编译结果和首批错误送回模型。也可以手动输入 `/unity-check Assets/Shop.cs`。不指定路径时检查默认运行时程序集。启动前设置 `PIHARNESS_UNITY_CHECK=0` 可关闭自动检查。

使用 Unity Hub 注册的对应版本，或将 `PIHARNESS_UNITY_EDITOR` 设为受信任的 `Unity.exe` 绝对路径。已在 Windows Unity 2022.3 上验证。快速检查调用编辑器自带的 Roslyn，依赖其他程序集已有的编译产物，不执行项目生成器和分析器。首次导入、程序集引用变更、使用 asmref 或依赖生成代码时，请在 Unity 里复核。

**行为测试**会启动 Unity 并执行项目代码。仅在可信项目中使用，先关闭该项目的编辑器并安装 Unity Test Framework。输入 `/unity-tests run` 运行一次已有 EditMode 测试。输入 `/unity-tests on` 后，本次本地会话每次保存脚本且快速检查通过时，模型会收到测试结果和失败断言。用 `/unity-tests off` 关闭。未发现测试、跳过、超时或项目被占用均不会报告通过。

**脚本定位**可用 `/unity-index` 查看概览，或输入 `/unity-index Shop` 搜索文件、类、方法、GUID 及引用脚本的场景或预制件。模型可调用 `unity_index`。索引按项目缓存在 `.local/unity-index/`，文件变动后在下次查询时刷新。只分析文本和常见声明，不能替代完整的 C# 语义分析。看到 pending 时可重复查询以继续索引。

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
