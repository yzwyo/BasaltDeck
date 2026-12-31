<p align="center">
  <img src="docs/logo.png" width="112" alt="BasaltDeck">
</p>

<h1 align="center">BasaltDeck</h1>

<p align="center">把 Basalt 本地推理从命令行里救出来 · 引擎部署 / 参数配置 / 模型下载 / 测速</p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6?style=flat-square" alt="platform">
  <img src="https://img.shields.io/badge/version-1.6.0-2DD4BF?style=flat-square" alt="version">
  <img src="https://img.shields.io/badge/engine-Basalt%200.8.0%20~%200.12.0-76B900?style=flat-square" alt="engine">
  <img src="https://img.shields.io/badge/license-MIT-3DA639?style=flat-square" alt="license">
  <img src="https://img.shields.io/badge/main%20model-not%20included-lightgrey?style=flat-square" alt="main model">
  <img src="https://img.shields.io/badge/telemetry-none-brightgreen?style=flat-square" alt="telemetry">
</p>

<p align="center"><b>中文</b> | <a href="#english">English</a></p>

---

把 [Basalt](https://github.com/jesdga95/basalt)（MIT）本地推理引擎从命令行搬进图形界面：
**引擎/CUDA 部署、149 项官方参数、模型下载、短测与官方 `basalt-bench`**，全在一个便携窗口里完成。

Basalt 推理很快，但原生用起来要自己拼：下载引擎、配齐 CUDA 13 的 cuBLAS DLL、准备 Python `.venv`、记住上百个参数、
到 Hugging Face 挑模型并处理几十 GB 的断线续传。**BasaltDeck 把这些麻烦做成一条可视化流程**：
即使第一次用 Basalt，也能按「部署环境 → 模型下载 → 运行参数 → 启动 → 测速」一路点下来，少踩坑、可复现、整套目录能搬走。

| 原生命令行的麻烦 | BasaltDeck 的做法 |
|---|---|
| 引擎、CUDA DLL、`.venv` 分开装，缺一样就 `0xC0000135` 或 `No module named ...` | **部署环境**：一键下载/校验/安装 Basalt 引擎与 CUDA 13 运行时；引擎按版本独立目录、旧版保留可回退；缺 `.venv` 自动重建（旧依赖或 `uv sync --locked`）；GitHub 慢速线路先测速再择优 |
| 144 个英文 flag 记不住，改错一个就起不来 | **运行参数**：149 项官方参数分 9 组，中文名 + 小字官方键名 + 官方默认 + 悬停说明；开关用开关控件；`auto`/留空不写配置交给引擎；路径/冲突/显存内存实时校验（含 `fit-max-tokens` 等新版参数） |
| 下 26–35 GB 模型怕断、怕下错文件 | **模型下载**：任意 Hugging Face 仓库、17 个常用仓库下拉、28 个预设；hf-mirror / HF / ModelScope 自动回退；多连接 + 多网卡分流；暂停/续传；下载完自动 sha256 校验 |
| 想知道真实 tok/s 还得自己写脚本翻日志 | **测速**：短测直接读引擎 `timings`（decode / prefill / 草稿接受率）；也能一键跑官方 `basalt-bench` |
| 换盘符/换电脑后绝对路径全失效 | **整目录便携**：所有路径相对启动器目录（引擎、CUDA、`models`、`run`）；配置、日志、许可都在同一文件夹，拷走即用 |
| 启动报错只能猜；端口冲突、显存没释放更要手工处理 | 启动前校验；实时日志与显存读数；端口占用自动顺延；停止先 `/v1/unload` 释放显存再结束进程树 |

- **启动速度优化（v1.6.0 修订）**：网卡探测改用 Windows API 直读（毫秒级）、接管先查 TCP 监听表再探活、建窗前定外观、改 onedir 打包；GUI 窗口出现从约 9.6 s 降到约 3.6 s（`BasaltDeck.exe` 需与 `_internal/` 同目录）
- **参数页按模型族自适应**：切到 DeepSeek-V4.1 / Hy4 / Hy4.1 / Mistral 5 Nano / Muse Glimmer / Qwen3.8 / Gemma 4 / ERNIE / Inkling 2 等模型时，KV 量化、草稿器、投机窗口的下拉选项、参数适用性标注、校验规则与显存估算都按 0.12.0 官方文档自动切换，别名默认跟随模型族
- **v1.6.0 新变化**：适配 Basalt 0.12.0（149 项官方参数：新增 `adapter` LoRA/控制向量、`terse` Qwen4 精简块、`late-edit-checkpoint`，移除 5 个 control-vector 旧参数；`kv-disk` 支持 `kv=fp16`；`kv-resident=host` 仅 Mistral 5 Nano / Muse Glimmer 1.5；模型预设新增 Hy4.1-flash 官方与 STQ 三档）
- **v1.5.0 新变化**：适配 Basalt 0.11.0（151 项官方参数，含 `kv-disk`、`pool-spread`、`vision-cache-mib`、`conversation-cache-page-lock/park-mode`、`conversation-idle-seconds`、`reasoning-wrap-up`）；引擎 `.venv` 依赖按 `pyproject.toml`/`uv.lock` 校验并自动补齐，不再因旧 `pillow 12.3.0` 被 0.11.0 拦下；「部署环境」页新增「修复依赖」按钮；修复失败启动后残留状态导致的误「接管」
- 单文件 `BasaltDeck.exe`（约 12 MB，PyInstaller onefile，无需安装 Python；Windows 10/11 x64）
- 适配 Basalt 0.8.0 ~ 0.12.0；目标显卡 NVIDIA Blackwell（RTX 50 系，sm_120）
- 无遥测、无账号；只有部署/下载/检查更新时访问你选择的源
- **不包含任何模型权重**；模型在「模型下载」页保存到本地 `models\`，可保存多套参数配置切换

## 界面截图

> 深色主题默认界面（截图为开发机示例配置，模型与量化可在界面中自由切换）。

**1. 模型与地址** — 选择 `.basalt` 模型、设置 API 别名 / API Key，引擎/CUDA/模型目录都用相对路径

![模型与地址](docs/screenshots/01-model-settings.png)

**2. 部署环境** — 一键部署/更新 Basalt 引擎与 CUDA 13 运行时，自动识别已安装版本与 DLL

![部署环境](docs/screenshots/02-environment.png)

**3. 运行参数** — 149 项官方参数分 9 组；中文名下方小字是官方配置键，留空/auto 交给引擎默认，实时校验冲突

![运行参数](docs/screenshots/03-parameters.png)

**4. 模型下载** — 任意 HF 仓库或 17 个常用仓库下拉、28 个预设、自动换源、多连接/多网卡/续传/校验

![模型下载](docs/screenshots/04-model-download.png)

**5. 测速** — 短测读取引擎 `timings`（tok/s、预填充、草稿接受率），以及官方 `basalt-bench`

![测速](docs/screenshots/05-benchmark.png)

## 功能

**1. 模型与地址**
- 模型 `.basalt`、API 别名、API Key
- 引擎目录 / CUDA DLL 目录 / 模型根目录（相对路径，见下）
- 导入现有 `basalt_config.json`；打开引擎控制台

**2. 部署环境**
- 一键安装/更新 **Basalt 引擎**（GitHub Releases，校验 sha256，多线路实测择优）
- 一键安装 **CUDA 13 运行时**（清华 PyPI 镜像取 `nvidia-cuda-runtime` / `nvidia-cublas`，只抽 DLL，不动系统安装）
- 引擎按版本安装到独立目录（旧版保留可回退）；缺少 `.venv` 时自动复用旧 venv 依赖或 `uv sync --locked`

**3. 运行参数**
- **149 个 Basalt 官方参数**，分 9 组；常用 13 项之外收在「高级参数」里按需展开
- 中文参数名下方小字显示官方配置键（如 `max-context`、`kv-resident`、`fit-max-tokens`）
- 开关类用开关控件；留空/`auto` 不写进配置，交给引擎按机器决定；输入框灰字是官方默认值
- 实时校验：路径失效、`k8v4` 与 KV 常驻冲突、`kv-pool` 关闭但并发<2、Windows 不支持的项、显存/内存估算过满等

**4. 模型下载**
- 仓库框可输入任意 Hugging Face 仓库 `owner/name`，也可用常用仓库下拉
- 28 个预设：Qwen4 官方 NVFP4/MXFP8、STQ v3 五档、Swift、SC117 去审、以及 Qwen3.8 / DeepSeek-V4.1 等官方模型默认包
- 下载源：`hf-mirror.com`（推荐）/ `huggingface.co` / `ModelScope`，当前源没有该仓库时自动换源并写回
- 多连接、多网卡分流、暂停/继续、断点续传、sha256 校验

**5. 测速**
- 短测：同一题跑 N 次，读取 `/v1/chat/completions` 返回里的 `timings`（decode/prefill 速度、草稿接受率）
- 官方 `basalt-bench`：自定义 `-p` 预填充深度与 `-t` 夹具，原始输出直接显示

## 发布包

| 附件 | 大小 | 说明 |
|---|---|---|
| `BasaltDeck-1.6.0-portable-win64.zip` | 解压约 0.9 GB · zip 约 513 MB | **推荐**。解压即用：启动器（`BasaltDeck.exe` + `_internal/`）+ Basalt 0.12.0 引擎 + CUDA 13 运行时（3 个 DLL）+ 自带 Python 3.13 便携运行时（`.venv` 锁定 pillow 13.0.0，`home = .python`）。参数页按模型族自适应、启动提速。**不含模型**，首次使用到「模型下载」页下载需要的 `.basalt` |
| `BasaltDeck-1.6.0-launcher-only.zip` | 约 12 MB | 启动器（`BasaltDeck.exe` + `_internal/`）和文档，不含引擎/CUDA。适合已经装好引擎/CUDA 的用户，或自行在「部署环境」页一键安装 |
| `basalt-deck-v1.6.0-source.zip` | 约 0.46 MB | 启动器源码、spec、图标、文档、许可（不含引擎/CUDA/模型） |

以上附件来自 [v1.6.0 Release](https://github.com/yzwyo/BasaltDeck/releases/tag/v1.6.0)，校验和见 `SHA256SUMS.txt`。

便携包的模型权重**不在包内**（Qwen4-35B-A3B 单模型约 26–35 GB），请在启动器里选择预设下载。
下载与校验完成后会自动设为当前模型并生成配置。

## 快速开始

1. 解压 `BasaltDeck-1.6.0-portable-win64.zip` 到任意目录。
2. 双击 `BasaltDeck.exe`。
3. 打开「模型下载」→ 选预设（如 `Qwen4-35B-A3B-STQ-3.000bpw-16GB` 或官方 NVFP4）→ 刷新文件列表 → 选文件 → 开始下载。
4. 下载完成后回到「运行参数」检查参数（默认已按 12 GB 显存场景给了一套保守值，可自行调整），点底部「启动」。
5. 在客户端使用 `http://127.0.0.1:8080/v1`（被占用会自动顺延端口，日志里会写明），API 别名默认 `qwen4`。
6. 停止请点「停止」（会先 `/v1/unload` 释放显存再结束进程树）。

更详细的页面说明、故障排查见 [`BasaltDeck使用说明.md`](BasaltDeck使用说明.md)。

### 环境要求

- Windows 10 1903+ / 11 x64
- NVIDIA Blackwell GPU（RTX 50 系，sm_120），驱动 R580 或更新（CUDA 13）
- 建议 12 GB+ 显存、32 GB 内存（35B-A3B 模型）；每模型预留 30 GB+ 磁盘
- 便携包已带 CUDA 13 的 cuBLAS/cudart DLL；不需要系统安装 CUDA Toolkit

### 便携包内的路径

```
<启动器目录>\
  BasaltDeck.exe
  README.md / LICENSE / THIRD_PARTY_NOTICES.md / BasaltDeck使用说明.md
  basalt_launcher.py / bd_*.py / BasaltDeck.spec / assets\
  licenses\              # 第三方许可全文
  settings.json          # 干净初始设置：引擎/CUDA/模型目录指向下面三个相对路径
  profiles.json          # 仅一个空白的「默认配置」
  models\                # 空目录：模型下载到这里（不含任何模型权重）
  Basalt\
    basalt-v0.10.0-windows-x64\   # 引擎 + .venv + 自带 .python（venv 用相对 home）
    cuda13\bin\                   # cublas64_13.dll / cublasLt64_13.dll / cudart64_13.dll
```

所有路径按**启动器所在目录**解析；整目录搬到别的盘/机器不用改设置。

## 源码构建

```powershell
py -3.11 -m pip install customtkinter==5.2.2 pyinstaller==6.22.3
py -3.11 -m PyInstaller --noconfirm BasaltDeck.spec
```

产物在 `dist\BasaltDeck.exe`；自检 `BasaltDeck.exe --selftest` 应输出 `SELFTEST PASS`。
运行依赖：Windows + Python 3.11；`Pillow` 仅开发时用于截图验证，不是运行时依赖。

## 已知限制

- exe 未做代码签名，首次运行 Windows SmartScreen 可能提示「仍要运行」。
- 只有 Windows x64；路径与参数按 Basalt 0.8.0 ~ 0.12.0 的配置结构适配（0.7.3 旧版参数有差异）。
- 「短测」走 OpenAI 兼容接口，需要先启动模型；「basalt-bench」会自己拉起引擎，**不要**在服务已占用同一端口/显存时同时跑大模型。
- 模型文件很大，下载速度取决于网络与源；`ModelScope` 不托管社区量化仓库时会自动切到 hf-mirror。
- 视觉默认关闭（12 GB 显存紧张）；需要图片输入在「运行参数 → 视觉」选 `dynamic`。

## 致谢

BasaltDeck 只是外壳，真正跑起模型的是下面这些开源项目与社区工作，特此致谢：

- **[Basalt](https://github.com/jesdga95/basalt)**（© 2026 Jesús Gulfo，MIT）及其贡献者 —— 核心推理引擎、官方 `basalt-bench`、配置参考与文档；没有这个引擎就没有这个启动器。
- **模型与量化/打包作者**：Qwen 团队（Qwen4-35B-A3B 基座），以及 RadixArk、`jesdga`、`florian862-art`（Qwen4-35B-A3B-STQ-Basalt）、SC117（abliterated 去审版）、Swift 等官方与社区模型/量化/打包作者；还有 Unsloth 等 GGUF 社区工具链。
- **模型托管与镜像**：Hugging Face、`hf-mirror.com`、ModelScope 提供的下载与镜像服务。
- **[CustomTkinter](https://github.com/TomSchimansky/CustomTkinter)**（© 2023 Tom Schimansky，MIT）与 `darkdetect` —— 启动器界面；**[PyInstaller](https://pyinstaller.org/)** —— 单文件打包；**Python** 及其标准库。
- **引擎侧依赖**（随 `portable` 分发的 `.venv`）：NumPy、Jinja2 / MarkupSafe、Pillow、PyYAML、pypdf、psutil、regex、tqdm、colorama、packaging 等开源项目。
- **NVIDIA CUDA 13** 提供的 cuBLAS 运行库。
- 以及所有给 BasaltDeck 提过建议、反馈过问题、帮忙测试过的朋友。

> 以上仅作致谢，不代表这些项目/作者为 BasaltDeck 背书或参与其开发。
> 第三方组件的许可与版权声明详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) 与 [`licenses/`](licenses/)。

## 许可

- **BasaltDeck 启动器**：MIT，见 [`LICENSE`](LICENSE)
- **Basalt 引擎**（只随 `portable` 附件分发）：MIT © 2026 Jesús Gulfo，https://github.com/jesdga95/basalt
- **NVIDIA CUDA 运行库**（只随 `portable` 附件分发）：受 NVIDIA CUDA EULA 约束
- **模型权重**：不随任何附件分发，遵循各自模型/量化仓库的许可

详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

---

<a id="english"></a>

# English

<p align="center"><a href="#basaltdeck">中文</a> | <b>English</b></p>

A Windows desktop launcher that takes the [Basalt](https://github.com/jesdga95/basalt) local inference engine out of the command line:
**engine/CUDA setup, 149 official settings, model downloads, quick tests and the official `basalt-bench`** — all in one portable window.

Basalt is fast, but the raw workflow makes you assemble everything yourself: fetch the engine, place the CUDA 13 cuBLAS DLLs,
prepare a Python `.venv`, memorise dozens of flags, then pick a model on Hugging Face and babysit a 26–35 GB download.
**BasaltDeck turns that into one guided flow** — set up the environment, download a model, review parameters, start, benchmark —
so first-time users can get Qwen4-35B-A3B running without tripping over flags, paths or missing DLLs, and the whole folder can be moved anywhere.

| Pain with the raw CLI | What BasaltDeck does |
|---|---|
| Engine, CUDA DLLs and `.venv` installed separately; one missing piece gives `0xC0000135` or `No module named ...` | **Environment**: one-click download/verify/install for the Basalt engine and the CUDA 13 runtime; each engine version has its own folder (rollback keeps the old one); missing `.venv` is rebuilt from the old engine or with `uv sync --locked`; slow GitHub mirrors are speed-tested before downloading |
| 144 English flags to remember; one typo and it will not start | **Runtime parameters**: 149 official settings in 9 groups with Chinese labels, the original config key underneath, official defaults and hover help; real toggle switches; `auto`/empty is omitted so the engine decides; instant validation of paths, conflicts and VRAM/RAM estimates (including newer options such as `fit-max-tokens`) |
| A 26–35 GB download that breaks easily or may be the wrong file | **Model download**: any Hugging Face repo, a dropdown of 17 common repos and 28 presets; automatic fallback across hf-mirror / HF / ModelScope; multi-connection and multi-NIC transfers; pause/resume; SHA-256 verification after download |
| Measuring real tok/s means writing scripts and reading logs | **Benchmark**: a quick test reads engine `timings` (decode / prefill / draft acceptance); the official `basalt-bench` is one click away |
| Absolute paths break after moving to another drive or machine | **Fully portable folder**: every path is relative to the launcher folder (engine, CUDA, `models`, `run`); configs, logs and licences travel together — copy the folder and run |
| Startup errors are opaque; busy ports and unreleased VRAM need manual cleanup | Pre-flight validation, live logs and VRAM readout, automatic port fallback, and Stop calls `/v1/unload` before terminating the process tree |

- **Faster startup (v1.6.0 rebuild)**: native Windows API NIC enumeration (milliseconds), TCP listen-table filter before port health checks, appearance mode set before window creation, and onedir packaging; GUI window in ~3.6 s instead of ~9.6 s (keep `BasaltDeck.exe` together with `_internal/`)
- **Per-model-family parameter page**: selecting DeepSeek-V4.1 / Hy4 / Hy4.1 / Mistral 5 Nano / Muse Glimmer / Qwen3.8 / Gemma 4 / ERNIE / Inkling 2 automatically adapts the KV / drafter / spec choices, marks inapplicable settings, family-aware validation and VRAM estimate, and follows the family for the default API alias
- **New in v1.6.0**: Basalt 0.12.0 support (149 official settings: `adapter` for LoRA / control vectors, `terse` for Qwen4, `late-edit-checkpoint`; five control-vector keys removed; `kv-disk` accepts `kv=fp16`; `kv-resident=host` for Mistral 5 Nano / Muse Glimmer 1.5 only; Hy4.1-flash presets added)
- **New in v1.5.0**: Basalt 0.11.0 support (151 official settings, including `kv-disk`, `pool-spread`, `vision-cache-mib`, `conversation-cache-page-lock/park-mode`, `conversation-idle-seconds`, `reasoning-wrap-up`); the engine `.venv` is checked against `pyproject.toml`/`uv.lock` and repaired automatically (no more startup blocks from stale `pillow 12.3.0`); a **Repair dependencies** button in the Environment tab; stale state files no longer cause false "attached" status
- Single executable `BasaltDeck.exe` (~12 MB, PyInstaller onefile, no Python installation required; Windows 10/11 x64)
- Supports Basalt 0.8.0 – 0.12.0; target GPU: NVIDIA Blackwell (RTX 50 series, sm_120)
- No telemetry, no account; network access happens only when you deploy, download models or check for updates
- **No model weights are bundled** — models are saved under `models\` from the Download tab, and multiple parameter profiles can be kept

## Screenshots

> Default dark theme; the screenshots use a sample configuration from a development machine.

**1. Model & paths** — pick a `.basalt` model, set the API alias / key; engine, CUDA and model directories are relative paths

![Model and paths](docs/screenshots/01-model-settings.png)

**2. Environment** — one-click setup/update for the Basalt engine and the CUDA 13 runtime, with installed version and DLL detection

![Environment](docs/screenshots/02-environment.png)

**3. Runtime parameters** — 149 official settings in 9 groups, Chinese labels with the original config key underneath, empty/`auto` left to the engine, inline validation

![Runtime parameters](docs/screenshots/03-parameters.png)

**4. Model download** — any Hugging Face repo or 14 preset repos, 23 model presets, automatic source fallback, multi-connection / multi-NIC / resume / checksum

![Model download](docs/screenshots/04-model-download.png)

**5. Benchmark** — quick test using the engine's `timings` (tok/s, prefill, draft acceptance) and the official `basalt-bench`

![Benchmark](docs/screenshots/05-benchmark.png)

## Features

**1. Model & paths**
- `.basalt` model file, API alias, API key
- Engine / CUDA DLL / model root directories (relative paths)
- Import an existing `basalt_config.json`; open the engine web console

**2. Environment**
- One-click install/update of the **Basalt engine** (GitHub Releases, SHA-256 verification, speed-tested mirrors, multi-connection download)
- One-click install of the **CUDA 13 runtime** (cuBLAS/cudart DLLs extracted from NVIDIA wheels via the Tsinghua PyPI mirror; no system-wide CUDA install)
- Each engine version is installed in its own folder (previous versions are kept for rollback); if `.venv` is missing it is recreated from an older engine or with `uv sync --locked`

**3. Runtime parameters**
- **149 official Basalt settings** in 9 groups; the 13 common ones are visible and the rest live under Advanced
- Chinese labels with the official config key underneath (`max-context`, `kv-resident`, `fit-max-tokens`, ...)
- Switches are real toggles; empty/`auto` is omitted from the generated config so the engine picks its default
- Validation for missing paths, `k8v4` + KV-resident conflicts, `kv-pool` disabled with a single slot, Windows-only limitations, VRAM/RAM over-commit, etc.

**4. Model download**
- Free-form Hugging Face repo (`owner/name`) or a dropdown of commonly used repos
- 28 presets: Qwen4 official NVFP4/MXFP8, STQ v3 (5 levels), Swift, SC117 uncensored, and default packs for Qwen3.8 / DeepSeek-V4.1 and other official models
- Sources: `hf-mirror.com` (recommended), `huggingface.co`, `ModelScope`; falls back automatically and remembers the working source
- Multiple connections, multiple network interfaces, pause/resume, HTTP range resume and SHA-256 verification

**5. Benchmark**
- Quick test: run the same prompt N times and read `timings` from `/v1/chat/completions` (decode/prefill tok/s, draft acceptance)
- Official `basalt-bench`: custom `-p` prefill depths and `-t` fixtures, raw output shown in the window

## Release packages

| Asset | Size | Description |
|---|---|---|
| `BasaltDeck-1.6.0-portable-win64.zip` | ~0.9 GB extracted, ~513 MB zip | **Recommended.** Ready to run: launcher (`BasaltDeck.exe` + `_internal/`) + Basalt 0.12.0 engine + CUDA 13 runtime (3 DLLs) + bundled portable Python 3.13 runtime for `.venv` (`home = .python`, locked `pillow 13.0.0`). Parameter page adapts per model family. **No models included** — download a `.basalt` pack in the app |
| `BasaltDeck-1.6.0-launcher-only.zip` | ~12 MB | Launcher (`BasaltDeck.exe` + `_internal/`) and docs only. For users who already have an engine/CUDA runtime, or who install them from the Environment tab |
| `basalt-deck-v1.6.0-source.zip` | ~0.46 MB | Launcher source, PyInstaller spec, icon, docs and licenses (no engine/CUDA/models) |

Assets are from the [v1.6.0 Release](https://github.com/yzwyo/BasaltDeck/releases/tag/v1.6.0); checksums are in `SHA256SUMS.txt`.

Model weights are **not** bundled (a Qwen4-35B-A3B pack is roughly 26–35 GB). Pick a preset in the Download tab;
after the download and checksum pass, the launcher selects it and generates a ready-to-run profile.

## Quick start

1. Extract `BasaltDeck-1.6.0-portable-win64.zip` anywhere.
2. Run `BasaltDeck.exe`.
3. Open **Model download** → choose a preset (e.g. `Qwen4-35B-A3B-STQ-3.000bpw-16GB` or the official NVFP4) → Refresh file list → select the file → Start.
4. Check **Runtime parameters** (sensible conservative defaults for a 12 GB card are provided) and click **Start** at the bottom.
5. Point your client at `http://127.0.0.1:8080/v1` (the port advances automatically if busy; see the log). Default API alias: `qwen4`.
6. Click **Stop** to stop: the launcher calls `/v1/unload` to release VRAM, then terminates the process tree.

See [`BasaltDeck使用说明.md`](BasaltDeck使用说明.md) for detailed page-by-page docs and troubleshooting (Chinese).

### Requirements

- Windows 10 1903+ / Windows 11 x64
- NVIDIA Blackwell GPU (RTX 50 series, sm_120), driver R580 or newer (CUDA 13)
- 12 GB+ VRAM and 32 GB RAM recommended for 35B-A3B; reserve 30 GB+ disk per model
- cuBLAS/cudart DLLs are included in the portable package; a system CUDA Toolkit install is not required

### Layout of the portable package

```
<launcher folder>\
  BasaltDeck.exe
  README.md / LICENSE / THIRD_PARTY_NOTICES.md / BasaltDeck使用说明.md
  basalt_launcher.py / bd_*.py / BasaltDeck.spec / assets\
  licenses\              # full third-party license texts
  settings.json          # clean defaults: relative engine/CUDA/models paths
  profiles.json          # one empty "默认配置" profile
  models\                # empty; models are downloaded here
  Basalt\
    basalt-v0.10.0-windows-x64\   # engine + .venv + bundled .python (venv with relative home)
    cuda13\bin\                   # cublas64_13.dll / cublasLt64_13.dll / cudart64_13.dll
```

All relative paths are resolved against the launcher folder; moving the whole folder needs no setting changes.

## Build from source

```powershell
py -3.11 -m pip install customtkinter==5.2.2 pyinstaller==6.22.3
py -3.11 -m PyInstaller --noconfirm BasaltDeck.spec
```

Output: `dist\BasaltDeck.exe`. Self-test: `BasaltDeck.exe --selftest` should print `SELFTEST PASS`.
Runtime target: Windows x64 with Python 3.11. `Pillow` is only used during development for screenshots.

## Known limitations

- The exe is not code-signed; Windows SmartScreen may warn on first launch.
- Windows x64 only; parameter definitions target Basalt 0.8.0 – 0.12.0 (0.7.3 had different options).
- The quick test uses the OpenAI-compatible API and requires a running model; `basalt-bench` starts its own engine — do not run it while a model is already occupying the same GPU/port.
- Model downloads depend on your network and the chosen source; community repos on ModelScope fall back to the hf-mirror automatically.
- Vision is off by default (tight for 12 GB cards); set **Runtime parameters → Vision** to `dynamic` if you need image input.

## Acknowledgements

BasaltDeck is only a shell. The real work is done by these open-source projects and communities; many thanks to them:

- **[Basalt](https://github.com/jesdga95/basalt)** (© 2026 Jesús Gulfo, MIT) and its contributors — the core inference engine, official `basalt-bench`, configuration reference and documentation.
- **Model authors, quantizers and packagers**: the Qwen team (Qwen4-35B-A3B base), and RadixArk, `jesdga`, `florian862-art` (Qwen4-35B-A3B-STQ-Basalt), SC117 (abliterated uncensored pack), Swift and other official/community model, quantization and packaging authors; plus community tooling such as Unsloth.
- **Model hosting and mirrors**: Hugging Face, `hf-mirror.com` and ModelScope.
- **[CustomTkinter](https://github.com/TomSchimansky/CustomTkinter)** (© 2023 Tom Schimansky, MIT) and `darkdetect` for the UI; **[PyInstaller](https://pyinstaller.org/)** for the single-file build; **Python** and its standard library.
- **Engine-side dependencies** (bundled in the `portable` `.venv`): NumPy, Jinja2 / MarkupSafe, Pillow, PyYAML, pypdf, psutil, regex, tqdm, colorama, packaging and friends.
- **NVIDIA CUDA 13** cuBLAS runtime libraries.
- Everyone who gave feedback, reported issues or helped test BasaltDeck.

> These acknowledgements do not imply endorsement or involvement in BasaltDeck by the projects or authors listed above.
> Full third-party notices and license texts are in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`licenses/`](licenses/).

## License

- **BasaltDeck launcher**: MIT, see [`LICENSE`](LICENSE)
- **Basalt engine** (distributed only in the `portable` asset): MIT © 2026 Jesús Gulfo, https://github.com/jesdga95/basalt
- **NVIDIA CUDA runtime libraries** (only in the `portable` asset): subject to the NVIDIA CUDA EULA
- **Model weights**: not distributed with any asset; governed by the license of each model/quantization repository

See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for details.

<p align="center"><a href="#basaltdeck">Back to top / 返回顶部</a></p>
