<p align="center">
  <img src="assets/basaltdeck.ico" width="96" alt="BasaltDeck">
</p>

<h1 align="center">BasaltDeck</h1>

<p align="center">给 Basalt 本地推理用的 Windows 模型启动管理器 · 引擎部署 / 参数配置 / 模型下载 / 测速</p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6?style=flat-square" alt="platform">
  <img src="https://img.shields.io/badge/version-1.4.0-2DD4BF?style=flat-square" alt="version">
  <img src="https://img.shields.io/badge/engine-Basalt%200.8.0%20~%200.10.0-76B900?style=flat-square" alt="engine">
  <img src="https://img.shields.io/badge/license-MIT-3DA639?style=flat-square" alt="license">
  <img src="https://img.shields.io/badge/main%20model-not%20included-lightgrey?style=flat-square" alt="main model">
  <img src="https://img.shields.io/badge/telemetry-none-brightgreen?style=flat-square" alt="telemetry">
</p>

把 [Basalt](https://github.com/jesdga95/basalt)（MIT）本地推理引擎的常用操作做成可视化桌面工具：
**部署引擎/CUDA、144 个官方运行参数、模型下载、短测与官方 basalt-bench** 都在一个便携窗口里完成。
配置与路径全部相对启动器目录存放，整个文件夹可以搬走或换盘符。

- 单文件 `BasaltDeck.exe`（约 12 MB，PyInstaller onefile，无需安装 Python）
- 无遥测、无联网账号；只有部署/下载/检查更新时访问你选择的源
- 不包含任何模型权重；模型在「模型下载」页选择并下载到本地 `models\`

---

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
- **144 个 Basalt 官方参数**，分 9 组；常用 13 项外，其余收在「高级参数」里按需展开
- 中文参数名下方小字显示官方配置键（如 `max-context`、`kv-resident`、`fit-max-tokens`）
- 开关类用开关控件；留空/`auto` 不写进配置，交给引擎按机器决定；输入框灰字是官方默认值
- 实时校验：路径失效、`k8v4` 与 KV 常驻冲突、`kv-pool` 关闭但并发<2、Windows 不支持的项、显存/内存估算过满等

**4. 模型下载**
- 仓库框可输入任意 Hugging Face 仓库 `owner/name`，也可用常用仓库下拉
- 23 个预设：Qwen4 官方 NVFP4/MXFP8、STQ v3 五档、Swift、SC117 去审、以及 Qwen3.8 / DeepSeek-V4.1 等官方模型默认包
- 下载源：`hf-mirror.com`（推荐）/ `huggingface.co` / `ModelScope`，当前源没有该仓库时自动换源并写回
- 多连接、多网卡分流、暂停/继续、断点续传、sha256 校验

**5. 测速**
- 短测：同一题跑 N 次，读取 `/v1/chat/completions` 返回里的 `timings`（decode/prefill 速度、草稿接受率）
- 官方 `basalt-bench`：自定义 `-p` 预填充深度与 `-t` 夹具，原始输出直接显示

---

## 发布包

| 附件 | 大小 | 说明 |
|---|---|---|
| `BasaltDeck-1.4.0-portable-win64.zip` | 解压约 0.9 GB · zip 约 550 MB | **推荐**。解压即用：启动器 + Basalt 0.10.0 引擎 + CUDA 13 运行时（3 个 DLL）+ 自带 Python 运行时。**不含模型**，首次使用到「模型下载」页下载需要的 `.basalt` |
| `BasaltDeck-1.4.0-launcher-only.zip` | 约 12 MB | 只有启动器和文档。适合已经装好引擎/CUDA 的用户，或自行在「部署环境」页一键安装 |
| `basalt-deck-v1.4.0-source.zip` | 约 0.1 MB | 启动器源码、spec、图标、文档（不含引擎/CUDA/模型） |

便携包的模型权重**不在包内**（Qwen4-35B-A3B 单模型约 26–35 GB），请在启动器里选择预设下载。
下载与校验完成后会自动设为当前模型并生成配置。

---

## 快速开始

1. 解压 `BasaltDeck-1.4.0-portable-win64.zip` 到任意目录（路径建议不要有中文/空格以外的特殊符号）。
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
  settings.json          # 干净初始设置：引擎/CUDA/模型目录指向下面三个相对路径
  profiles.json          # 仅一个空白的「默认配置」
  models\                # 空目录：模型下载到这里（不含任何模型权重）
  Basalt\
    basalt-v0.10.0-windows-x64\   # 引擎 + .venv + 自带 .python（venv 用相对 home）
    cuda13\bin\                   # cublas64_13.dll / cublasLt64_13.dll / cudart64_13.dll
```

所有路径按**启动器所在目录**解析；整目录搬到别的盘/机器不用改设置。

---

## 源码构建

```powershell
py -3.11 -m pip install customtkinter==5.2.2 pyinstaller==6.22.3
py -3.11 -m PyInstaller --noconfirm BasaltDeck.spec
```

产物在 `dist\BasaltDeck.exe`；自检 `BasaltDeck.exe --selftest` 应输出 `SELFTEST PASS`。
运行依赖：Windows + Python 3.11；`Pillow` 仅开发时用于截图验证，不是运行时依赖。

---

## 已知限制

- exe 未做代码签名，首次运行 Windows SmartScreen 可能提示「仍要运行」。
- 只有 Windows x64；路径与参数按 Basalt 0.8.0 ~ 0.10.0 的配置结构适配（0.7.3 旧版参数有差异）。
- 「短测」走 OpenAI 兼容接口，需要先启动模型；「basalt-bench」会自己拉起引擎，**不要**在服务已占用同一端口/显存时同时跑大模型。
- 模型文件很大，下载速度取决于网络与源；`ModelScope` 不托管社区量化仓库时会自动切到 hf-mirror。
- 视觉默认关闭（12 GB 显存紧张）；需要图片输入在「运行参数 → 视觉」选 `dynamic`。

---

## 许可

- **BasaltDeck 启动器**：MIT，见 [`LICENSE`](LICENSE)
- **Basalt 引擎**（只随 `portable` 附件分发）：MIT © 2026 Jesús Gulfo，https://github.com/jesdga95/basalt
- **NVIDIA CUDA 运行库**（只随 `portable` 附件分发）：受 NVIDIA CUDA EULA 约束
- **模型权重**：不随任何附件分发，遵循各自模型/量化仓库的许可

详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

---

## 相关链接

- Basalt 引擎：https://github.com/jesdga95/basalt
- 模型仓库示例：Qwen4 官方、`florian862-art/Qwen4-35B-A3B-STQ-Basalt`、`SC117/Qwen4-35B-A3B-abliterated-Basalt`
- 问题反馈：请附上 `run\logs\basalt-<port>.console.log` 与「部署环境」页截图（不要贴 API Key）
