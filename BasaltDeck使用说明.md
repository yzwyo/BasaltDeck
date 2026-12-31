# BasaltDeck 使用说明

给 Basalt 用的模型启动管理器。双击 `BasaltDeck.exe` 即用，配置/状态都存在本目录（便携）。

- 版本：v1.6.0 · 签名 yzwyo（适配 Basalt 0.8.0 ~ 0.12.0）
- 打包：PyInstaller 单文件，12 MB，无需安装 Python
- 依赖：引擎与 CUDA 13 运行时都能在「部署环境」页**一键下载安装**，不依赖系统里装没装 CUDA
- v1.6.0 更新（适配 Basalt 0.12.0）：
  - **启动速度优化**：网卡探测改为 Windows API 直读（毫秒级，不再启 PowerShell）；接管探测先看 TCP 监听表再发 `/health`；外观模式在建窗前设定；打包改 onedir，`BasaltDeck.exe` 与 `_internal/` 必须放在同一目录（相对路径、便携搬迁不受影响）。GUI 窗口出现从约 9.6 s 降到约 1.1 s（高级参数默认展开时延后 0.7 秒构建，窗口先显示）
  - **参数页按模型族自适应**（Qwen4 / DeepSeek-V4.1-Flash / Hy4 / Hy4.1 / Qwen3.8-Flash-Next / Qwen3.8-27B / Qwen3.6 / Gemma 4 / ERNIE-5.5 / Inkling 2 Mini / Mistral 5 Nano / Muse Glimmer 1.5，认不出的模型按「通用」全部放行）：切换模型时，**KV 量化 / 草稿器 / 投机窗口**的下拉候选按 0.12.0 官方文档裁剪（DeepSeek 只有 `fp8`/`fp16`、Mistral 5 Nano 只有 `fp8`/`int8`、只有 Qwen4 与 Flash-Next 能选草稿器……），族不接受的旧值自动回落到该族默认；不适用的参数在名字后标「（不适用）」、悬停写明原因；`kv-resident` 的占位与规则跟着变（Mistral 只能填 `host`、Muse Glimmer 可填 `host`/`auto`、DeepSeek/Hy4 不支持）；`校验` 按族拦错（KV 取值、草稿器、rope/yarn、kv-resident、专属参数），`显存估算` 的权重按模型查表、KV 字节按族取；API 别名若还是通用默认 `qwen4` 会自动跟随模型族（自己起的别名不动）；不适用的参数不再写进配置
  - 参数表按 0.12.0 配置参考调整（共 149 项）：移除 5 个已删除的 control-vector 参数（`control-vector`、`control-vector-scaled`、`control-vector-layer-range`、`cvec-mode`、`cvec-dir`，0.12.0 起统一改用 `adapter`）；新增 `adapter`（LoRA / 控制向量，填文件/目录路径或 JSON 对象/数组，挂在当前模型条目上常开）、`terse`（Qwen Sharp 精简块，Qwen4 专属开关）、`late-edit-checkpoint`（晚改检查点，Mistral 5 Nano / Muse Glimmer 专用）；`spec`、`suffix-draft` 文案按 0.12.0 更新
  - `kv-disk` 校验与文案更新：0.12.0 起 KV 落盘支持 `kv=int8` 或 `fp16`（仍要求 `kv-resident` 明确填 ≥20480 的数字、单会话）；`kv-resident` 文案注明 `host` 仅 Mistral 5 Nano / Muse Glimmer 1.5 支持（Qwen4 填 host 会被拒绝）
  - 模型仓库与预设新增 Hy4.1-flash：官方 `jesdga/Hy4.1-flash-Basalt`（NVFP4）与社区 `florian862-art/Hy4.1-flash-STQ-Basalt`（STQ 4.000 / 3.500 / 3.000 bpw）
  - 适配 Basalt 0.12.0 引擎：`basalt-v0.12.0-windows-x64`；`.basalt` 格式与配置格式仍为 v2，现有模型包与 profile 无需改动
- v1.5.0 更新（适配 Basalt 0.11.0）：
  - 参数表补齐 0.11.0 新增 7 项（共 151 项）：`kv-disk`（KV 流式落盘目录，需 kv=int8 + kv-resident≥20480 显式数字 + 单会话，校验会提前提示）、`pool-spread`（无会话请求按负载分流）、`vision-cache-mib`（视觉编码缓存 `MiB`）、`conversation-cache-page-lock`（停放对话锁页）、`conversation-cache-park-mode`（停放写盘方式 auto/stream/image）、`conversation-idle-seconds`（空闲会话过期秒数）、`reasoning-wrap-up`（思考收束句式 model/bare）
  - 文案按 0.11.0 更新：`gpu-mode=tensor` 已支持 Qwen4-35B-A3B 与 Mistral 5 Nano 两张卡（其它模型仍拒绝）；`prompt-cache-every` 默认改为 0（关）；`drafter`、`spec` 默认说明按 0.11.0 配置参考更新
  - 修复 0.10.0+ 更新引擎后 `.venv` 依赖版本滞后导致 `basalt serve` 被 doctor 拦下（如 0.11.0 报 `has pillow 12.3.0 (uv.lock: 13.0.0)`）：安装/更新引擎时按新引擎 `pyproject.toml` 校验 `.venv` 已装包版本，不一致自动用 venv 的 pip 补齐（再回退 `uv sync --locked`）；「部署环境」页新增「**修复依赖**」按钮，依赖不符时状态行黄色提示并可直接一键补齐
- v1.4.0 更新（模型下载页 + 预设补全，按 Basalt v0.10.0 `docs/models` 与各仓库实际文件核对）：
  - **仓库框可自由输入**（任意 HF 仓库 `owner/name`），右侧加「**仓库 ▾**」下拉：STQ 社区量化 / 官方 Qwen4 / 社区去审 SC117（abliterated）/ 社区微调 Swift / 其余 10 个官方模型仓库
  - **下载源自动回退**：当前源没有这个仓库或读取失败时（如 ModelScope 查不到这些仓库）自动按顺序尝试下一源（hf-mirror / Hugging Face 官方），成功后把下载源写回设置
  - **预设补全到 23 项**：STQ v3 五档（4.000/3.000/2.750/2.500/2.000）、Qwen4 官方 NVFP4/MXFP8、Swift NVFP4/MXFP8、**SC117 社区去审 abliterated NVFP4/MXFP8**、以及 Qwen3.8-Flash-Next、DeepSeek-V4.1-Flash-1017、Qwen3.8-27B、Qwen3.6-35B-A3B、Hy4-flash、Inkling 2 Mini、ERNIE-5.5-Flash、Gemma 4（26B-A4B/31B/12B）、Mistral 5 Nano、Muse Glimmer 1.5；每个预设带文件名提示，刷新文件列表后自动选中对应文件
  - 说明：GLM-5.3-Flash 官方没有发布 `.basalt` pack（需用 Unsloth GGUF 自行 convert），所以不在列表里；Gemma 4 / STQ 仓库里的其它量化档仍可在「仓库文件」列表里手动选
- v1.2.0 更新：137 个官方参数全部入表（9 组分类）；每个中文名下方加小字官方参数名；开关类用开关控件；高级参数延迟创建 + 网卡探测改后台，启动更快；新增 `fit-max-tokens`（超限自动压缩输出）；校验/提示逐条对照官方文档复核
- v1.3.0 更新（适配 Basalt 0.8.0）：
  - 参数表扩到 144 项；`kv-pool` 从开关改为「auto/on/full/token 数字」（0.8.0 移除了 off/false）；`kv` 去掉 `q4_0`；`drafter` 加回 `dmtp`；`prefill` 支持 65536；新增 `web-host / web-port / max-loaded-models / max-queue / queue-timeout / thinking-temperature / media-cache`；`script-filter` 加 `ban-latin`
  - 引擎更新改为**按版本装到独立目录**（如 `Basalt\basalt-v0.8.0-windows-x64`），旧版保留可回退；修复旧版把 0.8.0 解压成旧目录子文件夹、实际没切过去的 bug
  - 更新引擎时若新包没有 `.venv`，自动用旧引擎 venv 的依赖新建（或 `uv sync --locked`）；0.8.0 起 `serve` 需要 cuBLAS 两个 DLL（`cublas64_13.dll` / `cublasLt64_13.dll`），cudart 不再必需

---

## 一、路径约定（相对启动器目录）

所有路径都写**相对启动器所在目录**，搬整个文件夹、换盘符都不用改：

| 设置项 | 默认写法 | 解析到 |
|---|---|---|
| 引擎目录 | `engine` | `<启动器目录>\engine\bin\basalt.exe` |
| CUDA DLL 目录 | `cuda` | `<启动器目录>\cuda\*.dll` |
| 模型根目录 | `models` | `<启动器目录>\models\*.basalt` |

- 也允许 `..\models`、`Basalt\xxx` 这种写法。本机 2026-12-16 升级后的实际写法：`Basalt\basalt-v0.8.0-windows-x64`、`Basalt\cuda13\bin`、`models`（0.7.3 保留在同一层，可回退）。
  **注意**：相对路径是相对**启动器所在目录**，不是相对旧位置——把引擎/models 换到别的层级后，这三条要跟着改（改错不会静默：启动前校验会红字拦住）。
- 填绝对路径仍然可用（跨盘时没法相对，会原样保留）。
- 旧版本存的绝对路径在启动时自动转成相对写法。
- 模型文件若在「模型根目录」下，配置里只存文件名。

---

## 二、打开与启停

**启动**：双击 `BasaltDeck.exe` → 底部"▶ 启动"。启动器会自动：

1. 校验路径与参数（有问题红字提示，不静默失败）；
2. 生成运行配置到 `run\<配置名>.json`（不动你手写的 `basalt_config.json`）；
3. 端口被占自动顺延（8080 → 8081 → …），日志里会写明；
4. 拉起 `basalt.exe serve`，日志实时滚在底部。

**停止**：点"■ 停止"（推荐）—— 先 `POST /v1/unload` 释放显存，再优雅结束进程，最后确认端口已释放。停止完成前「启动」按钮会暂时禁用，避免停启并发。
**强制结束**：进程卡住时用，跳过 unload 直接结束进程树。

**关掉启动器 ≠ 停服务**：关窗口时若服务在跑，会问你「只关界面 / 连服务一起停」。
**接管**：下次打开启动器会自动发现还在跑的服务，状态显示「运行中 · 端口 8080（已接管）」并续读日志。即使 `run\launcher_state.json` 缺失，也会按本机端口与 `/health` 找回服务并重建状态；监控快照按启停代次校验，停止后立刻重启不会被旧状态误判为「进程已退出」。

底部状态栏还会显示 GPU 显存占用，以及最近一次请求的真实吞吐（`/v1/status` 的 `last_timings`，比等日志刷新快）。

---

## 三、五个页签

**1. 模型与地址**
- 引擎目录 / CUDA DLL 目录 / 模型根目录（相对写法，见上）
- 模型 `.basalt`、API 别名（客户端里的 model 名）、API Key（只走命令行，不写进配置）
- 「导入现有配置…」：读一份 `basalt_config.json`（支持 `//` 注释）→ 变成一份配置；未识别的键原样保留
- 「打开控制台」＝浏览器打开 `http://127.0.0.1:<端口>/`

**2. 部署环境**（新增）
- **一键部署**：先取 GitHub 发布列表 → 装引擎 → 装 CUDA 13 运行时，全程进度条 + 日志
- **引擎**：读 `api.github.com/repos/jesdga95/basalt/releases`，选版本（默认最新），下载 `basalt-*-windows-x64.zip`。
  每份发布自带 sha256，装完逐位校验；解压后自动识别单层目录，保证 `<引擎目录>\bin\basalt.exe` 就位。
- **CUDA 13 运行时**：从清华 PyPI 镜像取 `nvidia-cuda-runtime` / `nvidia-cublas` 的 win_amd64 轮子（优先 13.0.x），
  只把 `cudart64_13.dll`、`cublas64_13.dll`、`cublasLt64_13.dll` 抽到 CUDA 目录，不动系统安装、不需要管理员。
- **线路自动择优**：GitHub 资产直连经常「能连上但几乎不动」。启动器会先对直连 / `ghfast.top` / `gh-proxy.com`
  各实测 1 MiB 速度，再用最快的线路多连接下载，失败自动换下一条（实测直连 38 KB/s、ghfast 129 KB/s → 选 ghfast）。
- 路径状态实时显示：`✓ 已安装（0.12.0）`、`✓ 已有 3 个 CUDA 13 DLL`；若 `.venv` 依赖与引擎 `pyproject.toml` 不符会黄色告警，并可用旁边的「**修复依赖**」按钮自动补齐。

**3. 运行参数**（常用 13 项 + 高级 136 项，共 149 项，覆盖 Basalt 0.8.0 ~ 0.12.0 官方配置参考；**下拉选项与提示按当前模型族自适应**）
- 常用：显卡编号、上下文长度、KV 量化、KV 常驻层、并发槽位、专家缓存、n-gram 表读取、投机窗口、草稿器、端口、监听地址、API Key、视觉
- 顶部一行显示**当前模型族**及该族的 KV 可选 / 草稿器 / KV 常驻层规则（按模型文件名识别，选不同模型自动切）
- 每个中文名下方的小字是**官方参数名（配置键）**；悬停显示「官方默认：…」与说明；开关类用开关控件；不适用的参数名后标「（不适用）」，悬停写明「仅 XX」或「该模型不支持」
- 右上「高级参数」开关展开 9 组分类（显存与多卡 12 · 上下文与 KV 16 · 专家缓存与内存 16 · 草稿/预填充/投机 11 · 服务接口与开关 32 · 对话缓存 19 · 采样与思考 26 · 视觉与多模态 8 · 实验与模型专用 11）；高级控件延迟到窗口显示后才创建，不拖慢启动
- 0.8.0 语义变化：`KV 池下限 kv-pool` 现在是 auto/on（随对话伸缩，默认不写）/ full（每槽按整个上下文预分配）/ token 数字（如 262144、300k、1M），填 off/false 会启动失败；`kv` 的 Qwen4 选项不含 `q4_0`（0.8.0 已移除）；`草稿器 drafter` 有 auto/dmtp/dflash2/mtp，单卡默认 dflash2（pack 带 dmtp 段时为 dmtp）；0.11.0 新增 `kv-disk`（Qwen4 流式 INT8 K/V 落盘，要求 kv=int8、kv-resident 明确 ≥20480、max-running=1）、`pool-spread`、`vision-cache-mib`、`conversation-cache-page-lock/park-mode`、`conversation-idle-seconds`、`reasoning-wrap-up`；`gpu-mode=tensor` 0.11.0 起支持 Qwen4-35B-A3B / Mistral 5 Nano 两张卡；`prompt-cache-every` 默认 0（关）；0.12.0 移除 5 个 control-vector 参数（改用 `adapter`）、新增 `adapter` / `terse` / `late-edit-checkpoint`，`kv-disk` 起支持 `kv=fp16`，`kv-resident=host` 仅 Mistral 5 Nano / Muse Glimmer 1.5 支持
- 官方文档里的「Flash-Next」指 `qwen4exp` 引擎，同样运行 Qwen4——标「Flash-Next」的参数对 Qwen4 同样适用；仅 DeepSeek / Inkling 的专用项归在「实验与模型专用」
- **留空/`auto` 就不写进配置**，交给引擎按机器自己定；每个输入框的灰字就是官方默认
- 「官方默认」按钮：整份参数回到引擎默认（上下文仍保留当前值，避免掉到 8192；KV 量化取该族默认：Qwen4 仍为 nvfp4、DeepSeek/ERNIE/Mistral 为 fp8、Hy4/Flash-Next 为 fp16）
- 顶部显存估算按模型族粗估：**权重**按模型文件名查表（如 Qwen4 STQ-4.000 = 23.5 GiB、DeepSeek-V4.1 = 242 GiB、Hy4.1 STQ-4.000 = 78.2 GiB），未知模型按文件大小 × 族系数；**KV** 按该族每 token 字节（Qwen4 按本机实测标定，DeepSeek fp8 920 B/位置、Hy4 fp16 14.6 KB…），只是参考值
- 「校验」会提示（按官方文档口径 + 本机实测）：
  - 路径不存在；`0.0.0.0` 监听却没设 API Key；显存/内存估算过满
  - 多卡没填多卡模式 / 单卡却填了多卡模式；`dflash2` 用在 `split`
  - `k8v4` 与「KV 常驻层」冲突（`k8v5` 允许）；KV 常驻层 < 20480（官方最小值）；KV 常驻层非整数
  - 「KV 池」关闭但并发槽位 < 2（官方要求 ≥2）
  - 投机窗口 > 8（官方 Qwen4 默认 8）
  - Windows 上设置 `idle-sleep` 或 `model-cache-mib`（官方仅 Linux）
  - 特殊情况：上下文 `prompt + max_tokens` 超出时的 400，建议在高级参数打开「超限自动压缩输出」（`fit-max-tokens`）

**4. 模型下载**
- **仓库**：可直接输入任意 HF 仓库（`owner/name`），也可点右侧「仓库 ▾」下拉选常用仓库（STQ 社区 / Qwen4 官方 / SC117 社区去审 / Swift 社区微调 / Qwen3.8-Flash-Next / DeepSeek-V4.1-Flash / Qwen3.8-27B / Qwen3.6-35B-A3B / Hy4-flash / Inkling 2 Mini / ERNIE-5.5-Flash / Gemma 4 / Mistral 5 Nano / Muse Glimmer 1.5）
- **预设**（23 项）：STQ v3 五档（4.000bpw-24GB / 3.000bpw-16GB / 2.750bpw-12GB / 2.500bpw-8GB / 2.000bpw-6GB-8GB）、Qwen4 官方 NVFP4 / MXFP8、Swift NVFP4 / MXFP8、SC117 社区去审 abliterated NVFP4 / MXFP8、以及其余官方模型默认包（含 Gemma 4 三档）；选中预设会带文件名提示，刷新后自动选中该文件，仓库里其它文件仍可手动选
- 源：`hf-mirror.com`（推荐）/ `huggingface.co` / `ModelScope（备用）`；**当前源没有该仓库或读取失败时自动切换下一个源**（例如 ModelScope 查不到 STQ 仓库时会自动落到 hf-mirror 并写回设置）
- 「刷新文件列表」→ 选中文件 → 「开始下载」；连接数默认 24
- **网卡可多选**（按连接轮流绑定源地址，两条链路同时出带宽）
- 支持暂停/继续、取消；断网/关界面都能续传（`.part` + `.bdstate.json`）
- 完成后自动校验 sha256（仓库 `.sha256` 或 LFS oid），并直接设为当前模型

**5. 测速**
- 短测：同题跑 N 次，读引擎自报 `timings`，给 tok/s、预填充速度、草稿接受率
- 官方 `basalt-bench`：填 `-p` 预填充深度 / `-t` 夹具，原始输出直接显示

---

## 四、实测记录（本机 RTX 5070 Ti Laptop 12 GB / 31.2 GB 内存）

| 项目 | 结果 |
|---|---|
| 一键部署引擎 | 77.9 MB，160 s（ghfast 线路，sha256 与发布摘要一致） |
| 一键部署 CUDA 13 | 2.8 MB + 383 MB 轮子，33 s，抽出 3 个 DLL |
| 启动到就绪（131072 上下文） | 加载 13.2 GiB / 15.8 s（cuda0 8.2 + ram 5.0） |
| 服务健康 | `/health` `loaded: true`，`max_context: 131072`，`images: true` |
| 短答吞吐 | 22 tok @ 72.5 tok/s，草稿接受 32%，专家缓存命中 76.8% |
| 停止 | `POST /v1/unload` → `200`，显存释放，端口确认释放 |
| 相对路径 | `settings.json` 存 `Basalt\basalt-v0.7.3-windows-x64`（现为 `basalt-v0.8.0-windows-x64`）等，实际启动、生成配置、`/health` 全部正常 |
| 下载器 | 78 MB：分块取消 → 续传 → sha256 一致；HF LFS sha256 校验通过 |

---

## 五、已知限制

1. **视觉默认 off**：12 GB 显存紧张。要图片输入就去「运行参数 → 视觉」选 `dynamic`；导入旧配置会沿用原来的 `dynamic`。
2. **视频**需要 FFmpeg 6–9 运行库，缺了引擎会自己关掉视频（日志有说明）。
3. **下载只面向 Basalt 模型文件**（单文件 `.basalt`），不处理 Strata 那种多文件 pack。
4. exe 未做代码签名，首次运行 Windows SmartScreen 可能提示"仍要运行"。
5. 启动器与引擎是**两个进程**：任务管理器里 `BasaltDeck.exe` + `basalt.exe` 都在是正常的。

---

## 六、故障排查

| 现象 | 原因 / 处理 |
|---|---|
| 启动后进程立刻消失，没有任何输出 | 缺 CUDA 13 DLL（0xC0000135）。到「部署环境」点「只装 CUDA」，或检查「CUDA DLL 目录」 |
| 引擎报 `--resident-budget-gib needs a finite number` | 这个键**不能**写字符串 `auto`，只能不写或用数字；启动器选 `auto` 时不会写进配置（v1.1.0 已修正） |
| 0.8.0 启动报 `--kv q4_0` 或 `kv-pool: false / --no-kv-pool` 被拒绝 | 0.8.0 已移除；`kv` 改 nvfp4/int8/fp16/k8v4/k8v5，`KV 池下限` 改 auto/on/full/token 数字（v1.3.0 界面已同步） |
| 0.8.0 serve 报 `No module named 'jinja2'` | 新引擎目录缺 `.venv`；运行 `uv sync --locked`，或让启动器更新引擎（v1.3.0 会自动复用旧 venv 依赖创建） |
| 0.11.0 serve 报 `the Python environment of …\.venv\Scripts\python.exe has pillow 12.3.0 (uv.lock: 13.0.0): run uv sync` 或 `basalt doctor: error ... a problem above stops basalt serve` | 更新引擎时沿用了旧 `.venv` 的包版本，与 0.11.0 `pyproject.toml`/`uv.lock` 锁定的版本不符，被 0.11.0 启动前自检拦下（不是参数问题）。v1.5.0 起：到「部署环境」点「**修复依赖**」（或重新装引擎会自动补齐）；也可在该引擎目录执行 `uv sync --locked`，或用 `.venv\Scripts\python.exe -m pip install -U pillow==13.0.0` |
| 0.8.0 报 cuBLAS 加载失败 | 需要 `cublas64_13.dll` 与 `cublasLt64_13.dll` 在 PATH 目录（`Basalt\cuda13\bin`）；cudart 不再必需 |
| 请求返回 400 `exceeds the context window … requests are never truncated` | 这是 `prompt + max_tokens > 上下文`：Basalt 默认直接拒绝、不截断历史。到「运行参数 → 高级 → 服务接口与开关」打开「超限自动压缩输出」（`fit-max-tokens`），并尽量压缩/新开会话 |
| 设置 `k8v5` 时提示与 KV 常驻冲突 | 已按官方修正：只有 `k8v4` 不能和 `kv-resident` 同用，`k8v5` 可以（每格固定单卡） |
| 「刷新文件列表」报 429 | 镜像限流：等 1 分钟或换 `huggingface.co` 源 |
| 「刷新文件列表」在 ModelScope 下一直失败 | ModelScope 没有这些仓库（返回网页/无记录）；v1.4.0 已自动换源到 hf-mirror 并在日志里写明，若全部源都失败会逐条列出原因 |
| 预设里找不到 4.000bpw-24GB / 去审包 | v1.4.0 已补全；旧版请升级 exe，或直接把仓库填 `florian862-art/Qwen4-35B-A3B-STQ-Basalt` / `SC117/Qwen4-35B-A3B-abliterated-Basalt` 后刷新文件列表 |
| 部署引擎很慢 | 正常：国内到 GitHub 资产单连接只有几十 KB/s。启动器已自动选最快线路并多连接；仍慢可换时段 |
| 端口被占 | 启动器自动顺延；要固定端口就先停占用方 |
| 显存不够、速度垮 | 上下文降到 32768、或 `kv` 用 nvfp4、或 `vision` 关掉；看「校验」的估算 |
| 改了模型文件位置 | 重新选模型路径并保存；相对写法按「模型根目录」解析，失效会被校验拦住 |

---

## 七、文件与源码

```
D:\BasaltDeck\        （2026-12-15 由 E: 迁到 D:，目录结构不变）
  BasaltDeck.exe      打包好的单文件程序（双击）
  basalt_launcher.py  界面与装配
  bd_config.py        参数表 / 配置生成 / 校验 / 相对路径（单一数据源）
  bd_env.py           引擎与 CUDA 13 运行时的下载安装、线路择优
  bd_download.py      多连接 + 双网卡 + 续传 + sha256
  bd_monitor.py       进程 / 端口 / 日志 / 显存 / /v1/status
  bd_bench.py         短测 + basalt-bench
  BasaltDeck.spec     PyInstaller 配置
  assets\basaltdeck.ico
  profiles.json       你的配置（模型、参数）
  settings.json       路径（相对写法）与界面设置
  run\                运行配置、日志、接管状态
  models\             模型根目录（*.basalt + *.state.json）
  Basalt\             引擎与运行时
    basalt-v0.8.0-windows-x64\   bin\basalt.exe 等（当前使用，含 .venv）
    basalt-v0.7.3-windows-x64\   上一版，保留可回退
    cuda13\bin\                  CUDA 13 运行时 DLL（cuBLAS 必需）
    basalt_config.json           命令行直跑用的配置（相对写法）
    start_basalt.bat             命令行直跑脚本（%~dp0，整目录可搬）
```

整目录搬走后无需改任何路径：`settings.json` 里的三条相对写法 + `start_basalt.bat` 的 `%~dp0` 都跟着走。

重新打包：`python -m PyInstaller --noconfirm BasaltDeck.spec`（Python 3.11 + customtkinter 5.2.2 + PyInstaller 6.22.3）。
自检：`python basalt_launcher.py --selftest`。
