# 更新日志 / Changelog

## v1.6.0 — 2026-12-31（2027-01-01 启动提速修订重发）

### 启动提速 / Startup speed
- 网卡探测改 `GetAdaptersAddresses` 直读（2.8–3.3 s → 3.5–6.7 ms，不再启 PowerShell）；接管探测先以 `GetTcpTable2` 过滤监听端口再发 `/health`（6.05 s → 9.7 ms）；建窗前设定外观模式省去首次 2.8 s 重绘；PyInstaller 改 onedir 免去每次解包。随后把展开高级参数时的 `_build_adv` 延迟从 60 ms 调到 700 ms，消除首屏 map 前的 2.2 s 阻塞；最终实测 GUI 窗口出现 9.6 s → 1.1 s（无论是否展开高级参数），`--selftest` 6.4 s → 1.5 s。
- 注意：onedir 版 `BasaltDeck.exe` 需与 `_internal/` 同目录（便携包与 launcher-only 已包含）。


适配 Basalt 0.12.0：参数表按 0.12.0 配置参考调整（删除 5 个 control-vector 参数，新增 `adapter` / `terse` / `late-edit-checkpoint`），补齐 Hy4.1-flash 模型预设。

### 按模型族自适应参数页 / Per-model-family parameter page
- 参数页不再是一张静态全量表：按模型文件名识别 **13 个族**（Qwen4 / DeepSeek-V4.1-Flash / Hy4 / Hy4.1 / Qwen3.8-Flash-Next / Qwen3.8-27B / Qwen3.6 / Gemma 4 / ERNIE-5.5 / Inkling 2 Mini / Mistral 5 Nano / Muse Glimmer 1.5 / 通用），切模型时自动切换：
  - **KV 量化 / 草稿器 / 投机窗口**下拉候选按 0.12.0 官方文档裁剪：DeepSeek 只有 `fp8`/`fp16`、Hy4 还有 `f32`、Mistral 5 Nano 只有 `fp8`/`int8`、只有 Qwen4 与 Flash-Next 能选草稿器（dmtp/dflash2/mtp、flash2/mtp）；族不接受的旧值自动回落到该族默认并在日志写明；
  - 41 项按模型限定的参数（`terse`、`rope-*`/`yarn-*`、`vram-elastic`、`prefill`、`ples`、`draft-experts`、`adapter` …）在不适用的模型上标「（不适用）」并悬停说明，且不再写进配置；
  - `校验` 按族拦错：KV 取值不对、草稿器不可设/取值不对、`kv-resident` 规则（数字 N / 仅 `host` / `host`+`auto` / 不支持）、DeepSeek 拒绝 `rope-*`/`yarn-*`、`Qwen3.8-27B` 的 `nvfp4+kv-resident`；`spec` 上限按族（Mistral 4、Muse/Qwen3.8-27B 16、其余 8）；
  - `显存估算` 按族：权重按模型查表（Qwen4 STQ-4.000 23.5 GiB / DeepSeek-V4.1 242 GiB / Hy4.1 STQ-4.000 78.2 GiB…，未知按文件大小 × 族系数），KV 字节按族（DeepSeek fp8 920 B/位置、Hy4 fp16 14.6 KB…）；
  - `API 别名` 若仍是通用默认 `qwen4` 自动跟随模型族（deepseek / hy41 / mistral5…），自定义别名不动；
  - `kv-resident=host` 不再被整数转换静默吞掉；Muse Glimmer 的 `kv-resident=auto` 按字面写入。
- **顺带修复**：下载器 `.part` 缺失时不再误用旧续传进度；sha256 不一致时清掉损坏 `.part` 与进度避免死循环；工作线程异常不再被「下载不完整」盖掉真实原因；引擎包解压前做 zip-slip 越界检查。
- **验证**：配置层单测 67/67、GUI 层 45/45、下载器 9/9；现有三份 Qwen4 profile 生成的运行配置与 `run\*.json` 逐字段一致。

### 新增与调整 / Added & Changed
- 参数表 **151 → 149 项**（9 组；常用 13 + 高级 136）：移除 0.12.0 已删除的 `control-vector`、`control-vector-scaled`、`control-vector-layer-range`、`cvec-mode`、`cvec-dir`；新增 `adapter`（LoRA / 控制向量；填文件/目录路径或 JSON 对象/数组，挂当前模型条目常开；相对路径按启动器目录解析）、`terse`（Qwen Sharp 精简块，Qwen4 专属开关，默认关）、`late-edit-checkpoint`（晚改检查点，Mistral 5 Nano / Muse Glimmer 专用，默认关）。
- `kv-disk` 文案与校验同步 0.12.0：支持 `kv=int8` 或 `fp16`（仍要求 `kv-resident` 明确 ≥20480、单会话）；`kv-resident` 注明 `host` 仅 Mistral 5 Nano / Muse Glimmer 1.5 支持（Qwen4 填 host 报错）；`spec`、`suffix-draft` 文案按 0.12.0 更新。
- 模型仓库与预设新增 Hy4.1-flash：`jesdga/Hy4.1-flash-Basalt`（NVFP4）与 `florian862-art/Hy4.1-flash-STQ-Basalt`（STQ 4.000 / 3.500 / 3.000 bpw）。
- 0.12.0 的 `.basalt` 格式与配置格式仍为 v2，现有模型包与 profile 无需修改；已删除的 5 个旧参数默认不写入配置，不会触发引擎拒绝。

### 验证 / Verified
- Basalt `0.12.0`：`basalt doctor` / `basalt config check` 对现有三份配置与含 `adapter`/`terse`/`late-edit-checkpoint` 的测试配置通过。
- `BasaltDeck.exe` 重打包 v1.6.0，`--selftest PASS`；用 0.12.0 实启 `Qwen4-STQ-3.000-16G` 成功并完成停止 / 立刻重启 / 重开接管 / 删 state 兜底接管测试。
- 旧版备份：`E:\test\备份\BasaltDeck_v1.5.0_before_v012_adapt_20261231_2326\`。

---

## v1.5.0 — 2026-12-25（修订包 / 2026-12-25 17:20 重发）

适配 Basalt 0.11.0，修复引擎 `.venv` 依赖版本与接管状态问题，补齐 0.11.0 官方新增参数。

### 修订包修复 / Fixed in rebuilt v1.5.0
- **停止后立刻启动被误判为「进程已退出」**：后台监控每 2 秒采样一次 `alive`，旧快照在重新启动后被 UI 消费，会把已经起来的服务判死并删掉唯一的 `run\launcher_state.json`，导致自愈接管失效。现在监控快照带启停代次、启动/接管后清空遗留旧快照，退出判定增加当场复核与连续 4 秒掉线确认；端口上仍有 Basalt 服务时 `clear_state()` 拒绝删除状态文件。
- **状态文件丢失后无法接管**：`running_service()` 与 `adopt()` 在状态缺失/失效时按候选端口 + `/health` 兜底找回运行中的服务，并回写 `launcher_state.json`；`_readopt()` 接管成功后同步落盘状态。
- **停启并发**：停止过程中禁用「启动」按钮，避免停止未完成时另起一套模型。

### 修复 / Fixed
- **0.11.0 启动被 doctor 拦下**：0.10.0+ 的 `basalt serve` 启动前按 `pyproject.toml`/`uv.lock` 校验 `.venv` 包版本；旧启动器复制旧引擎依赖时不核对版本，会把 `pillow 12.3.0` 带进需要 `pillow 13.0.0` 的 0.11.0，报 `has pillow 12.3.0 (uv.lock: 13.0.0): run uv sync` 并停止服务。现在安装/更新引擎时按新引擎锁定版本校验并自动用 venv 自带 pip 补齐（清华源 → pypi.org → `uv sync --locked`）；「部署环境」页状态行会黄色提示依赖不一致并提供「**修复依赖**」按钮。
- **失败启动后误「接管」**：进程退出时清掉状态文件；`adopt` 校验 PID 确为 basalt 进程且 `/health` 确属 Basalt，避免旧 PID 被系统复用后误显示「已接管 / 服务仍在运行」。

### 新增 / Added
- 参数表 144 → **151 项**（9 组），补齐 0.11.0 新增：`kv-disk`（KV 流式落盘目录，需 `kv=int8` + `kv-resident≥20480` 显式数字 + 单会话）、`pool-spread`、`vision-cache-mib`、`conversation-cache-page-lock`、`conversation-cache-park-mode`、`conversation-idle-seconds`、`reasoning-wrap-up`。
- `kv-disk` 前置校验：不满足 `kv=int8` / `kv-resident≥20480` / `max-running=1` 时提前提示，避免启动才被引擎拒绝。

### 更新 / Changed
- 按 0.11.0 官方文档修正文案：`gpu-mode=tensor` 已支持 Qwen4-35B-A3B 与 Mistral 5 Nano 两张卡（其它模型仍拒绝）；`prompt-cache-every` 默认改为 `0（关）`；`drafter` 与 `spec` 默认说明按 0.11.0 更新。
- 现有三份配置生成的运行配置与 v1.4.0 逐字节一致，无需改已有参数。

### 验证 / Verified
- `basalt doctor` = `no problems found`（rc 0）；`basalt config check` 对现有配置与含全部 7 个新参数的测试配置均 rc 0。
- 临时副本模拟 `pillow 12.3.0` → 自动补齐至 `13.0.0` 成功；`BasaltDeck.exe --selftest PASS`。
- 旧版备份：`E:\test\备份\BasaltDeck_v1.4.0_before_v150_0.11.0_adapt_20261225_1414\`。

---

## v1.4.0 — 2026-12-21

模型下载页仓库框可自由输入 + 14 仓库下拉、下载源自动回退（ModelScope 无仓库→自动换源）、23 个模型预设（STQ v3 五档 / 官方 / Swift / SC117 去审等）。旧版备份：`E:\test\备份\BasaltDeck_v1.3.0_before_download_presets_20261221\`。

## v1.3.0 — 2026-12-16

适配 Basalt 0.8.0：`kv-pool` 改 `auto/on/full/<token>`、去掉 `q4_0`、恢复 `dmtp`、引擎按版本独立目录安装修复嵌套 bug、新引擎 `.venv` 自动复用旧依赖创建、CUDA 检查改为 cuBLAS 两个 DLL、参数表扩到 144 项。

## v1.2.0 — 2026-12-16

137 项官方参数入表（9 组分类），中文名下小字官方键名，开关样式，高级参数延迟创建，网卡探测后台化，新增 `fit-max-tokens`。
