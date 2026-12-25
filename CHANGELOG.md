# 更新日志 / Changelog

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
