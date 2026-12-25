# 第三方组件与许可

本仓库（源码仓）只包含 BasaltDeck 启动器源码、图标与文档。

Release 的 `portable-win64` 附件额外包含下列运行时；`launcher-only` 与源码包**不含**引擎、CUDA DLL 与 Python 运行时。

| 组件 | 许可 | 说明 |
|---|---|---|
| Basalt 引擎 0.10.0 | MIT（© 2026 Jesús Gulfo） | https://github.com/jesdga95/basalt ，随包位于 `Basalt\basalt-v0.10.0-windows-x64\`，保留上游 `LICENSE`、`README.md`、`THIRD_PARTY_LICENSES` |
| Python 3.13（引擎 `.venv` 使用） | PSF License | 便携包 `Basalt\basalt-v0.10.0-windows-x64\.python\`，保留 `LICENSE.txt` |
| NumPy 2.5.3 | BSD-3-Clause | 引擎 `.venv` 依赖 |
| Jinja2 3.1.6 / MarkupSafe 3.0.3 | BSD-3-Clause | 引擎 `.venv` 依赖 |
| Pillow 12.3.0 | HPND | 引擎 `.venv` 依赖 |
| PyYAML 6.0.3 | MIT | 引擎 `.venv` 依赖 |
| pypdf 7.0.1 | BSD-3-Clause | 引擎 `.venv` 依赖 |
| psutil 7.2.2 | BSD-3-Clause | 引擎 `.venv` 依赖 |
| regex | Apache-2.0 | 引擎 `.venv` 依赖 |
| tqdm 4.70.1 | MPL-2.0 / MIT | 引擎 `.venv` 依赖 |
| colorama 0.4.6 | BSD-3-Clause | 引擎 `.venv` 依赖 |
| CustomTkinter 5.2.2 | MIT（© 2023 Tom Schimansky） | 启动器 GUI |
| darkdetect 0.8.0 | BSD-3-Clause（© 2019 Alberto Sottile） | CustomTkinter 依赖 |
| packaging | Apache-2.0 / BSD-2-Clause | 版本解析 |
| PyInstaller 6.22.3 | GPL-2.0-with-exception | 打包工具；例外允许分发打包产物 |

> 上述组件、Basalt 引擎与 Python 的许可全文见 [`licenses/`](licenses/)。
> `portable-win64` 附件已包含 `licenses/` 目录；`launcher-only` / 源码包同样包含。

## NVIDIA CUDA 运行库

`cublas64_13.dll`、`cublasLt64_13.dll`、`cudart64_13.dll` 由 NVIDIA 提供，不适用开源许可，
再分发受 **NVIDIA CUDA Toolkit EULA** 约束。

- 源码仓与 `launcher-only` **不含**这些文件
- `portable-win64` 附件包含它们，方便离线/个人使用；如不接受该许可，请使用 `launcher-only`
  并在启动器「部署环境」页按官方流程从 PyPI 镜像获取，或自行安装 CUDA 13 运行时

## 模型权重

- 所有模型权重（Qwen4-35B-A3B 等 `.basalt` 文件）**不随任何附件分发**，由用户在启动器「模型下载」页
  从 Hugging Face / hf-mirror / ModelScope 自行下载，遵循各模型/量化仓库的许可。
- 本项目的下载器只搬运用户指定的公开仓库文件，不修改模型内容（下载后校验仓库 sha256）。
