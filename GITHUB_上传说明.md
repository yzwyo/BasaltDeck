# GitHub 上传准备说明

这个文件夹 `E:\test\BasaltDeck` 就是干净的上传工作区：

- 根目录是要推送到 GitHub 仓库的内容（源码、README、LICENSE、使用说明等）
- `release\` 是要传到 GitHub **Releases** 的附件（zip 太大，被 `.gitignore` 忽略，不会进 Git 历史）
- 已执行 `git init -b main` 和首次提交，尚未配置 remote，也没有 push

## 一、仓库简介

**仓库名建议**：`BasaltDeck`

**About 简介（可直接粘贴到 GitHub 仓库右侧 About，约 100 字）**：

> 给 Basalt 本地推理引擎用的 Windows 模型启动管理器：一键部署引擎/CUDA、144 项官方参数可视化、模型下载（多连接/多网卡/续传）、短测与 basalt-bench。便携、无遥测、MIT，不包含模型权重。

**Topics（标签）**：

`basalt`, `llm`, `local-inference`, `windows`, `qwen`, `launcher`, `customtkinter`, `nvidia`, `cuda`

**项目主页 / 介绍文档**：
- `README.md`：仓库首页完整介绍（功能、发布包、快速开始、要求、许可）
- `BasaltDeck使用说明.md`：五个页签逐项说明、参数与故障排查
- `LICENSE`：MIT（启动器）
- `THIRD_PARTY_NOTICES.md`：Basalt 引擎 / CUDA / Python 依赖 / 模型权重说明

## 二、上传仓库

```bash
cd E:\test\BasaltDeck
git remote add origin https://github.com/<你的用户名>/BasaltDeck.git
git push -u origin main
```

说明：
- 当前本地分支 `main`，已有提交 `Initial release: BasaltDeck v1.4.0`（以及上传说明提交）。
- 如本机 `github.com:443` 直连不通，可用 GitHub 网页/Desktop 上传，或走可用的代理/镜像；不要用 `--force` 覆盖远端已有历史。
- 仓库创建时不需要让 GitHub 生成 README/LICENSE（本地已有）。
- 推送后确认仓库体积只有几百 KB；`release\`、`*.exe`、`.venv` 等不会被推送（已写入 `.gitignore`）。

## 三、创建 Release（v1.4.0）

- **Tag**：`v1.4.0`，目标分支 `main`
- **Release title**：`v1.4.0`
- **Release notes**：粘贴 `release\RELEASE_NOTES_v1.4.0.md` 全文（或直接上传该文件）
- **附件（全部在 `release\` 内）**：

| 附件 | 大小 | SHA-256 |
|---|---:|---|
| `BasaltDeck-1.4.0-portable-win64.zip` | 525.0 MiB | `fea722fa0dc079e4a674afe538b97ffc4fd7e8f98e2661d869eeebfaaae62399` |
| `BasaltDeck-1.4.0-launcher-only.zip` | 11.7 MiB | `b0e5246a2156a8d5ce17bcd1f183b5023e7926cfa7dc743b4c27b004108b2e67` |
| `basalt-deck-v1.4.0-source.zip` | 134,415 B | `8d7f48c1cf91dc91282c0dcfe92fa65fc1546bf478c75bd7b65dd0305ba922e6` |
| `SHA256SUMS.txt` | 299 B | 三个 zip 的校验值汇总 |

（如重新生成了某个 zip，请同步重新计算 `SHA256SUMS.txt` 并更新上表。）

## 四、发布前检查清单

- [x] `BasaltDeck.exe --selftest` → `SELFTEST PASS`
- [x] `portable` 包：解压即用，含 Basalt 0.10.0 引擎、CUDA 13 运行时（3 DLL）、Python 3.13 运行时；`.venv` 的 `home = .python` 相对路径
- [x] 解压后的 portable 包内 `basalt.exe doctor` → 通过（cuBLAS 13.0.2、Python 3.13.14 正常）
- [x] 三个 zip `testzip` 无损坏，内无 `.basalt` 模型文件、无本机 `run/` 日志、无个人配置
- [x] 无本机路径/用户名/个人网卡 IP/API Key 出现在文档与配置中
- [x] 便携包初始 `settings.json` 干净：引擎/CUDA 用相对路径，`selected_profile` 为空白默认配置，无 `card_gib`
- [x] `release\` 已加入 `.gitignore`，不会进入 git 仓库

## 五、文件结构

```
E:\test\BasaltDeck\
  .git\                      本地 Git 仓库（main）
  .gitignore
  README.md                  GitHub 首页 / 项目简介
  BasaltDeck使用说明.md
  THIRD_PARTY_NOTICES.md
  LICENSE
  GITHUB_上传说明.md          本文件
  BasaltDeck.spec
  assets\basaltdeck.ico
  basalt_launcher.py
  bd_config.py
  bd_env.py
  bd_download.py
  bd_monitor.py
  bd_bench.py
  release\                   ← GitHub Releases 附件（被 git 忽略）
    RELEASE_NOTES_v1.4.0.md
    SHA256SUMS.txt
    BasaltDeck-1.4.0-portable-win64.zip
    BasaltDeck-1.4.0-launcher-only.zip
    basalt-deck-v1.4.0-source.zip
```

## 六、需要知道的限制

- 模型权重不随包分发：portable 包解压后 `models\` 为空，需在启动器「模型下载」页下载。
- 环境要求：Windows 10/11 x64、NVIDIA Blackwell（RTX 50 系，sm_120）、驱动 R580+，建议 12 GB+ 显存 / 32 GB 内存。
- `launcher-only` 不含引擎与 CUDA：适合已装好运行时的用户，或自行去「部署环境」页安装；全新机器首次用 `launcher-only` 若自动建 `.venv` 失败，按提示在引擎目录执行 `uv sync --locked`。
- 启动器 exe 未签名，SmartScreen 可能提示。
- 仓库内只有启动器源码，Basalt 引擎为第三方 MIT 项目（`jesdga95/basalt`）；`portable` 附件内含其 0.10.0 二进制与自带 Python 运行时，许可证已随包保留。
