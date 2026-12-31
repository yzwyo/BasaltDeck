# -*- coding: utf-8 -*-
"""BasaltDeck · 配置单一数据源 v1.6.0（对照 Basalt 0.12.0 配置参考）

PARAMS 一张表同时驱动：界面控件、帮助文字、官方默认提示、basalt_config.json 生成、校验规则。
加一个参数只改这一处。

三条约定：
  * `adv=True` 的参数默认折叠在「高级」里（常用只有十来个，避免一屏 30 项）
  * `official` 是官方默认值（写进悬停提示与输入框占位提示，界面不留空白）
  * combo 里的 "auto"：
        auto="literal" → 引擎本身接受 "auto"，原样写进配置
        auto="omit"    → 不指定，交给引擎按机器自动选（写配置时跳过该键）

Basalt 配置形态（0.8.0 ~ 0.12.0，version 2）：
    { "version": 2,
      "models": [ { "model": "x.basalt", "alias": "qwen4", "kv": "nvfp4", ... } ],
      "server": { "host": "127.0.0.1", "port": 8080 } }
engine 类 flag 写在 model entry 里，server 类写 server 块，api-key 只能走命令行。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

APP_NAME = "BasaltDeck"
VERSION = "1.6.0"
SIGNATURE = "yzwyo"
REPO_URL = "https://github.com/yzwyo/BasaltDeck"

# ---------------------------------------------------------------- 路径默认值
# 一律相对启动器所在目录：移动整个文件夹就能跑，不写死盘符
DEFAULT_ENGINE_DIR = "engine"        # <启动器目录>/engine/bin/basalt.exe
DEFAULT_CUDA_DIR = "cuda"            # <启动器目录>/cuda/*.dll
DEFAULT_MODELS_DIR = "models"        # <启动器目录>/models/*.basalt

# KV 每 token 显存：以本机实测 nvfp4 / 131072 = 1.0 GiB 为基准（8 KiB/token），其余按比例外推
KV_BYTES_PER_TOKEN = {
    "nvfp4": 8192, "q4_0": 8192, "int8": 16384, "fp16": 32768,
    "k8v4": 6144, "k8v5": 7168,
}
# 权重常驻量（本机 STQ-2.750bpw-12GB 实测 13.2 GiB，按 entry 里 expert-cache 微调）
WEIGHTS_GIB_DEFAULT = 13.2

GROUPS = {
    "gpu": "显存与多卡",
    "ctx": "上下文与 KV",
    "expert": "专家缓存与内存",
    "draft": "草稿、预填充与投机",
    "srv": "服务、接口与开关",
    "conv": "对话缓存",
    "smp": "采样与思考",
    "vis": "视觉与多模态",
    "misc": "实验与模型专用",
}


def _p(key, label, group, kind="str", where="entry", adv=True, default="auto",
       official="官方默认", help="", **kw):
    """一条参数的简写构造。非开关默认 auto = 不写进配置，交给引擎默认。"""
    d = dict(key=key, label=label, group=group, kind=kind, where=where, adv=adv,
             default=default, official=official, help=help)
    d.update(kw)
    return d


# 字段定义：key / label / group / kind / choices / where / default / official / help / adv
# kind: int | float | str | combo | switch | list
# where: entry（model entry，engine 类 flag 也写这里）| server | cmdline
PARAMS = [
    # ================= 显存与多卡 =================
    _p("gpu", "显卡编号", "gpu", kind="combo", adv=False, choices=["0", "1", "all", "0,1"],
       default="0", official="0",
       help="按 nvidia-smi 编号。单卡填 0；all = 全部可见卡；多卡逗号分隔（如 0,1）并填「多卡模式」"),
    _p("gpu-mode", "多卡模式", "gpu", kind="combo", auto="omit",
       choices=["auto", "peer", "split", "tensor", "pool"], default="auto", official="不指定（单卡）",
       help="两张卡以上必须填：peer 对等 / split 分层 / pool 每卡一引擎（仅 server）/ tensor 逐层拆。"
            "单卡填了会报错；0.8.0 起 tensor 所有模型都拒绝，0.11.0 已支持 Qwen4-35B-A3B 与 Mistral 5 Nano 两张卡，其它模型仍拒绝"),
    _p("gpu-share", "多卡分配比例", "gpu", kind="str",
       official="按多卡模式", help="各卡相对份额，如 3,1（按 gpu 顺序，每卡一个正数）"),
    _p("peer-reserve-mib", "对等卡预留 MiB", "gpu", kind="int", official="600",
       help="第二张卡给专家和 prompt 缓冲后保留的空闲显存 MiB；启动提示放不下时调大"),
    _p("vram-reserve-mib", "显存预留 MiB", "gpu", kind="int",
       official="模型自带（Qwen4 544，Windows/WSL2 700；槽太少时降到 300；设了至少抬到 256）",
       help="给别的程序留的显存（图、缓冲、head）。留空/auto 用模型自己的值；小数不允许。"
            "填小会多给专家缓存槽，但别的程序一占显存就可能卡顿"),
    _p("min-free-vram-mib", "加载最低空闲显存 MiB", "gpu", kind="int", official="不设",
       help="多模型路由：只有空闲显存达到此值才加载未加载的模型，否则返回 503"),
    _p("ram-reserve-mib", "预留内存 MiB", "gpu", kind="int", official="2048",
       help="专家进内存时给系统留的空闲内存；0 = 关掉内存守卫"),
    _p("vram-elastic", "弹性显存分段", "gpu", kind="switch", default="off", official="off",
       help="专家缓存分段持有，POST /v1/vram 可在请求之间借出/收回显存（qwen4exp 引擎：Flash-Next 系与 Qwen4 通用）"),
    _p("vram-segment-mib", "弹性分段大小 MiB", "gpu", kind="int", official="512（至少 64）",
       help="vram-elastic 的分段大小 MiB"),
    _p("peer-exclusive", "对等卡独占", "gpu", kind="switch", default="off",
       official="自动（不写时引擎判断：有对等卡且整组专家放不进空闲内存才开启）",
       help="对等卡只放主卡没有的专家，不复制主卡的专家（qwen4exp 通用，与 peer 模式配合）；不写时引擎自动判断"),
    _p("pool-workers", "CPU 专家池线程", "gpu", kind="int",
       official="自动（物理核数减一；混合核按 P 核与半个 E 核算）",
       help="CPU 专家池的线程数（--pool-workers）；一般不用改"),
    _p("pool-affinity", "CPU 池选核策略", "gpu", kind="str", auto="omit", official="auto",
       help="选择 CPU 专家池按哪些核定大小，通常保持 auto"),

    # ================= 上下文与 KV =================
    _p("max-context", "上下文长度", "ctx", kind="combo", adv=False,
       choices=["8192", "32768", "65536", "131072", "262144", "524288", "1048576"],
       default="131072", official="8192",
       help="官方默认 8192，最大 1,048,576。官方 Qwen4 示例：16GB 卡 + nvfp4 用 262144；12GB 卡用 131072；越大 KV 越占显存"),
    _p("kv", "KV 量化", "ctx", kind="combo", adv=False,
       choices=["auto", "int8", "nvfp4", "fp16", "fp8", "k8v4", "k8v5", "f32"], default="auto",
       official="模型自带（Qwen4 为 fp16、官方推荐 int8；DeepSeek/ERNIE/Mistral 默认 fp8；Hy4/Flash-Next 默认 fp16）",
       help="KV 存储精度。各模型只接受自己的取值，填别的会被引擎拒绝（界面会按模型族裁剪下拉选项）；auto = 不写，交给模型自带。"
            "Qwen4：nvfp4 约 7.0 KB/token 最省、int8 约 11.8 KB/token 约为 fp16 一半（官方推荐）、fp16 最高；k8v4/k8v5 在 Qwen4 上官方未测；"
            "DeepSeek 只接受 fp8（默认，920 B/位置）/ fp16（3,200 B/位置）；Hy4 还有 f32；0.8.0 起 Qwen4 移除了 q4_0"),
    _p("kv-resident", "KV 常驻层", "ctx", kind="int", adv=False,
       official="0（全部 KV 常驻显存，最快）",
       help="常驻显存的 KV 单元数（cells），其余放锁页内存、解码时经 PCIe 流式读取；"
            "Qwen4 最小 20480（实测填更小会被引擎钳到 20480）；0/auto = 全部驻显存（最快）；"
            "0.12.0 的 host 仅 Mistral 5 Nano / Muse Glimmer 1.5 支持（Qwen4 填 host 会报错）；"
            "官方实测：nvfp4 流式 32K 结构化约 −2%，128K/500K 比全驻显存慢 7–9%；k8v4 不支持流式，k8v5 每格固定单卡"),
    _p("max-running", "并发槽位", "ctx", kind="int", adv=False, default="1", official="1",
       help="同时处理的请求数 1–64。越多 batch 窗口越大、越吃显存"),
    _p("kv-pool", "KV 池下限", "ctx", kind="combo",
       choices=["auto", "on", "full", "131072", "262144", "300k", "1M"], default="on",
       official="on（true：随对话伸缩）",
       help="0.8.0 起是 KV 池下限：on/auto = 随对话伸缩（默认，不写进配置）；full = 每个并发槽预分配整个 max-context、不回收；"
            "数字 = 从启动就保留这么多 token 的 KV（可写 300000、300k、1M），超出后仍随对话伸缩。"
            "0.8.0 已移除 off/false/--no-kv-pool，填 off/false 会被引擎拒绝"),
    _p("kv-disk", "KV 落盘目录", "ctx", kind="str", auto="omit",
       official="关（留空/auto = 不落盘）",
       help="0.11.0 起：Qwen4 与 Flash-Next 把流式 K/V 块写到该目录（无缓冲 DirectFile I/O），"
            "显存只留常驻槽和小暂存环；0.12.0 起 KV 量化支持 int8 或 fp16；"
            "要求 KV 常驻层填明确的 ≥20480 数字、单个活动对话；"
            "官方实测 macOS/RTX 5070 Ti：长上下文省锁页内存，但超出常驻槽部分 decode 会慢 6–11%"),
    _p("stall-seconds", "卡死超时 秒", "ctx", kind="int", official="60（0 = 永不）",
       help="请求心跳（token/预填充块/verify 窗口）停这么久就结束引擎让服务重启；"
            "prompt 层从 SSD 读专家的慢盘可调大"),
    _p("rope-scaling", "RoPE 扩展方式", "ctx", kind="combo",
       choices=["auto", "none", "linear", "yarn"], default="auto", official="none（模型自带）",
       help="Flash-Next 系（含 Qwen4）/ Qwen3.8-27B：把上下文扩到训练长度之外；会改变所有位置的旋转（短 prompt 也变）"),
    _p("rope-scale", "RoPE 扩展倍率", "ctx", kind="float", official="模型自带，否则 1",
       help="linear / yarn 的倍率"),
    _p("rope-freq-base", "RoPE 频率基数", "ctx", kind="float", official="0（模型自带）",
       help="原始 RoPE 值，不懂别改"),
    _p("rope-freq-scale", "RoPE 频率缩放", "ctx", kind="float", official="0（模型自带）",
       help="原始 RoPE 值，不懂别改"),
    _p("yarn-orig-ctx", "YaRN 原始上下文", "ctx", kind="int", official="0（模型自带 262144）",
       help="YaRN 的原始上下文长度"),
    _p("yarn-ext-factor", "YaRN 扩展系数", "ctx", kind="float", official="auto",
       help="YaRN 的扩展系数"),
    _p("yarn-attn-factor", "YaRN 注意力系数", "ctx", kind="float", official="1",
       help="YaRN 的 attention 系数"),
    _p("yarn-beta-fast", "YaRN beta-fast", "ctx", kind="float", official="32",
       help="YaRN 的 beta_fast 参数"),
    _p("yarn-beta-slow", "YaRN beta-slow", "ctx", kind="float", official="1",
       help="YaRN 的 beta_slow 参数"),

    # ================= 专家缓存与内存 =================
    _p("expert-cache", "专家缓存", "expert", kind="combo", adv=False, auto="literal",
       choices=["auto", "0", "8", "16", "24", "32", "48", "64"], default="auto", official="auto",
       help="显存里放几块专家。auto = 权重与预留之后能放多少放多少；填数字则严格按数加载，放不下会拒绝启动"),
    _p("ple-io", "n-gram 表读取", "expert", kind="combo", adv=False,
       choices=["direct", "ram"], default="direct", official="direct",
       help="direct = 按需从 SSD 读 4 KiB 行（不占内存）；ram = 整表锁进内存（读得快、吃内存，机械盘必须 ram）"),
    _p("resident-experts", "专家常驻内存", "expert", kind="switch", default="on",
       official="on（有专家档位时）",
       help="把 GPU 放不下的专家锁在锁页内存里；RAM 不足时自动退回文件映射"),
    _p("resident-budget-gib", "内存专家上限 GiB", "expert", kind="combo", auto="omit",
       choices=["auto", "8", "16", "24", "32"], default="auto", official="auto",
       help="最多多少 GiB 专家放内存，热的优先"),
    _p("mmap-experts", "专家用文件映射", "expert", kind="switch", default="off", official="off",
       help="用文件映射代替内存拷贝：省内存，但重启后前几轮要等页错误"),
    _p("resident-cpu-experts", "CPU 专家用普通内存", "expert", kind="switch", default="off",
       official="off（随「专家常驻内存」隐含）",
       help="与「专家用文件映射」同用：驻留内存的专家改用普通内存（qwen4exp 通用）"),
    _p("shared-expert-arena", "共享专家区文件", "expert", kind="str", official="关",
       help="多进程共享常驻专家区的共享文件路径（放在 /dev/shm）；qwen4exp 通用"),
    _p("expert-profile", "专家放置档案", "expert", kind="str",
       official="data/profiles/<架构>-<层>x<专家>.prof",
       help="专家放置档案：决定哪些专家一开始就放在显存里；不写时用内置 data/profiles/<架构>-<层>x<专家>.prof"),
    _p("expert-profile-save", "保存专家放置文件", "expert", kind="str", official="关",
       help="退出及定期把学到的专家放置写入该文件；需要自适应专家层（qwen4exp 引擎，Flash-Next 系与 Qwen4 通用）"),
    _p("expert-profile-save-every", "保存间隔 分钟", "expert", kind="int",
       official="10（0 = 仅退出时）", help="expert-profile-save 的保存周期（分钟）"),
    _p("adapt-every", "自适应间隔 窗口", "expert", kind="int",
       official="1（split 下 4；0 = 关）", help="每 N 个窗口做一轮自适应专家换入"),
    _p("adapt-swaps", "每轮换入数", "expert", kind="int", official="96（0 = 关）",
       help="一轮最多换入主卡多少个专家"),
    _p("peer-adapt-swaps", "对等卡换入数", "expert", kind="int", official="同 adapt-swaps",
       help="一轮最多换入对等卡多少个专家"),
    _p("adapt-decay", "路由衰减系数", "expert", kind="float", official="0.85（split 下 0.7）",
       help="每轮后路由计数乘的衰减系数；越低越跟手"),
    _p("ple-row-cache", "n-gram 行缓存", "expert", kind="int",
       official="1048576（0 = 关）", help="缓存多少行（每行 90 字节）"),
    _p("ple-inflight", "SSD 并发读", "expert", kind="int", official="256",
       help="同时在飞的 n-gram 表读请求数"),

    # ================= 草稿、预填充与投机 =================
    _p("spec", "投机窗口", "draft", kind="combo", adv=False, auto="omit",
       choices=["auto", "0", "2", "3", "4", "5", "6", "8", "16", "32"], default="auto",
       official="8（MTP/Qwen4；Mistral 5 Nano 4；DeepSeek/Hy4 6–8；Qwen3.8-27B/Muse 16；无草稿器 0）",
       help="一次验证最多几个 token，0/1 = 关闭投机。官方 0.12.0：Qwen4 默认 8（DFlash2/MTP 都是）；"
            "Mistral 5 Nano 4；DeepSeek DSpark / Hy4 DFly2 8（--suffix-draft 0 时 6）；Qwen3.8-27B、Muse Glimmer 1.5 30B 16"
            "（Qwen3.8-27B 配 UBTree 草稿器可到 32）；无草稿器 0。下拉选项按模型族裁剪"),
    _p("drafter", "草稿器", "draft", kind="combo", adv=False, auto="omit",
       choices=["auto", "dmtp", "dflash2", "mtp"], default="auto",
       official="单卡/peer 有 dmtp 段时 dmtp，否则 dflash2；分层多卡 mtp（仅 Qwen4-35B-A3B 与 Flash-Next 有这个选项）",
       help="仅 Qwen4-35B-A3B（dmtp/dflash2/mtp）与 Qwen3.8-Flash-Next（dflash2/mtp）有 --drafter；"
            "其它模型的草稿器由引擎按 pack 自动选（DeepSeek/ERNIE = DSpark、Hy4 = DFly2/DFly2.1、Gemma 4 = assistant、"
            "Mistral 5 Nano = MTP、Muse Glimmer = DFlash 2）。dmtp = MTP 起草首 token + DFlash2 块起草其余；"
            "dflash2 = 块草稿器（单卡快，不支持分层多卡）；mtp = 多 token 预测；auto = 引擎按卡数与 pack 选（官方默认）"),
    _p("mtp-window", "MTP 窗口", "draft", kind="int",
       official="32768（0 = 全部）", help="MTP 草稿器只看最后 N 个单元；0 = 全部。用 dflash2 时无效"),
    _p("mtp-max-t", "MTP 窗口上限", "draft", kind="int", official="0（= spec）",
       help="只限制 MTP 草稿器自己的窗口（qwen4exp 通用）"),
    _p("prefill", "预填充块", "draft", kind="combo", auto="literal",
       choices=["auto", "auto:8192", "auto:16384", "auto:32768", "auto:65536", "8192", "16384", "32768", "65536"],
       default="auto", official="auto",
       help="prompt 分块大小（qwen4exp 通用：Flash-Next 系与 Qwen4）。auto 由引擎按卡决定；0.8.0 支持的 N 为 8192/16384/32768/65536，其他值向下取整"),
    _p("prefill-cpu-share", "预填充 CPU 份额", "draft", kind="float", official="0.6",
       help="流式预填充里由 CPU 计算的专家比例（0–1）；固定值，输出可复现"),
    _p("short-read", "短读窗口 token", "draft", kind="int", official="64（0 = 关）",
       help="新的 prompt 片段至多这么多 token 时走解码窗口读（qwen4exp 通用）"),
    _p("suffix-draft", "后缀查找投机", "draft", kind="int",
       official="3（0 = 只用草稿器）",
       help="从之前重复过的 ≥N token 片段填草稿窗口（0.12.0：除 GLM、Mistral 5 Nano、Muse Glimmer 1.5 外所有模型）；索引吃主机内存（262144 上下文每槽约 64 MiB）"),
    _p("relaxed-drafting", "宽松草稿采样", "draft", kind="str",
       official="关（可填 true 或 0–1 阈值）",
       help="会改变输出：采样时保留模型概率 ≥P 的草稿；贪心/logit_bias/JSON/工具调用仍精确（qwen4exp 通用）"),
    _p("route-tail-skip", "路由尾部跳过", "draft", kind="str",
       official="关（可填 true 或 1–9）",
       help="会改变输出：跳过每个窗口排名 R 之后、GPU 没持有的专家；需要设备端 MoE tail（qwen4exp 通用）"),
    _p("route-prior", "路由先验偏置", "draft", kind="str",
       official="关（可填 true 或 0–16）",
       help="会改变输出：给已持有专家的路由 logits 加 λ；需要设备端 MoE tail（qwen4exp 通用）"),

    # ================= 服务、接口与开关 =================
    _p("port", "端口", "srv", kind="int", adv=False, where="server", default="8080", official="8080",
       help="监听端口。被占用时启动器自动顺延到下一个空闲端口"),
    _p("host", "监听地址", "srv", kind="combo", adv=False, where="server",
       choices=["127.0.0.1", "0.0.0.0"], default="127.0.0.1", official="127.0.0.1",
       help="0.0.0.0 对外提供服务，务必同时设 api-key"),
    _p("web-host", "页面监听地址", "srv", kind="str", where="server", auto="omit", default="auto",
       official="127.0.0.1（仅在设了 web-port 时用）",
       help="0.8.0：网页控制台的独立监听地址（需同时设 web-port）；设了以后页面/模型控制走 web-host:web-port，"
            "/v1/* 走 host:port，/health 两边都答，api-key 同时保护两边；不设则一个端口全包"),
    _p("web-port", "页面独立端口", "srv", kind="int", where="server", official="不设（与 port 共用端口）",
       help="0.8.0：网页控制台的独立端口（不能与 port 相同；需同时设 web-host）。一般不用设"),
    _p("max-loaded-models", "同时加载模型数", "srv", kind="int", where="server", official="1",
       help="0.8.0：同时最多加载几个模型（≥1）；两模型不会共用一张卡。单模型/单卡保持 1"),
    _p("max-queue", "排队上限", "srv", kind="int", where="server", official="不设（不限制）",
       help="0.8.0：等待同模型轮次的请求上限，超出返回 429 + Retry-After"),
    _p("queue-timeout", "排队超时 秒", "srv", kind="int", where="server", official="不设（不限制）",
       help="0.8.0：请求排队最长等待秒数，超时返回 503 + Retry-After"),
    _p("pool-spread", "请求按负载分流", "srv", kind="switch", where="server", default="off", official="off",
       help="0.11.0：请求池里没有 session ID 的请求优先按负载路由（有空位且未在读 prompt 的副本优先），"
            "prompt 前缀匹配只做平手裁决"),
    _p("api-key", "API Key", "srv", kind="str", adv=False, where="cmdline", default="",
       official="不设（本机直连免密钥）",
       help="对外服务时的访问密钥，只走命令行，不写进配置文件"),
    _p("fit-max-tokens", "超限自动压缩输出", "srv", kind="switch", default="off", official="off",
       help="prompt + max_tokens 超出上下文时，自动把 max_tokens 压到剩余空间，而不是返回 400；"
            "长会话客户端估算偏差大时建议开"),
    _p("open", "启动后开网页", "srv", kind="switch", where="server", default="off", official="off",
       help="服务就绪后自动打开控制台页面"),
    _p("lazy", "延迟加载", "srv", kind="switch", where="server", default="off", official="off",
       help="启动时先不加载模型，第一个请求到来再加载（会丢弃侧车视觉编码器）"),
    _p("model-cache-mib", "停放模型上限 MiB", "srv", kind="int", where="server", official="off（不设）",
       help="多模型路由切换时，把离开的模型停在内存里（释放显存、保留进程与对话，切回只需内存拷贝），"
            "上限为所有停放模型合计 MiB、最久未用先出；官方：仅多模型且仅 Linux，Windows 启动时会拒绝该设置"),
    _p("idle-unload", "闲置卸载 秒", "srv", kind="int", official="off（不设，不卸载）",
       help="闲置 N 秒后结束引擎进程释放显存；留空/auto = 关闭"),
    _p("idle-sleep", "闲置睡眠 秒", "srv", kind="int", official="off（不设；仅 Linux）",
       help="闲置 N 秒后睡眠：释放显存但保留内存与进程，下次请求秒醒；仅 Linux，Windows 上启动只告警、不会生效"),
    _p("grammar", "语法约束", "srv", kind="switch", default="on", official="on",
       help="引擎内把工具调用与 JSON 输出约束到 schema；关掉后其它 JSON 格式请求会被 400"),
    _p("script-filter", "跨语种过滤", "srv", kind="combo",
       choices=["auto", "off", "ban-cjk", "ban-latin"], default="auto", official="off",
       help="抑制跨语种文字泄漏：auto 对系统提示/最后用户回合里没有的语种降 -10 logit，ban-cjk 禁 CJK/韩文，ban-latin 保留代码块里的拉丁文；请求可用 script_filter 覆盖"),
    _p("allowed-host", "允许的 Host", "srv", kind="list", where="server", official="不设",
       help="除监听地址外额外允许的 Host 名（逗号分隔）；填 * 关闭 Host 检查"),
    _p("cors-origin", "跨域来源", "srv", kind="list", where="server", official="不设",
       help="允许网页跨域调用 /v1/* 的来源（逗号分隔）"),
    _p("max-payload-mib", "请求体上限 MiB", "srv", kind="int", where="server", official="256",
       help="服务端最多读的请求体大小，超出返回 413"),
    _p("health-loading", "加载中健康检查", "srv", kind="combo", where="server",
       choices=["auto", "200", "503"], default="auto", official="200",
       help="模型加载期间 GET /health 返回 200（loaded:false）还是 503（给前面代理当未就绪）"),
    _p("debug", "调试日志", "srv", kind="switch", where="server", default="off", official="off",
       help="每个请求打一行日志，并打印模型原始文本"),
    _p("request-lines", "请求摘要回显", "srv", kind="switch", where="server", default="off", official="off",
       help="在 stdout 回显每个请求的摘要"),
    _p("gbnf-grammar", "请求自带语法", "srv", kind="switch", where="server", default="off", official="off", as_str=True,
       help="允许请求用自己的 GBNF / JSON schema 约束输出；关掉则此类请求 400"),
    _p("more-samplers", "扩展采样器", "srv", kind="switch", where="server", default="off", official="off", as_str=True,
       help="允许请求使用 tfs/typical/top_a/xtc_*/dynatemp_*/smoothing_*；关掉则此类请求 400（需 top_k 1–64）"),
    _p("force-call-on-reopen", "重开思考强调用", "srv", kind="switch", where="server", default="off",
       official="off",
       help="思考模型在工具调用时又开第二个思考块：强制收束并发出工具调用（等同 tool_choice required）"),
    _p("session-headers", "会话请求头名", "srv", kind="str", where="server",
       official="不设（内置 x-session-id 等）",
       help="优先读取的会话 ID 请求头名（逗号分隔）；请求体里的 session_id 最后才看"),
    _p("totals-file", "累计统计文件", "srv", kind="str", where="server",
       official="<配置名>.totals.json",
       help="跨重启累计请求/token 的文件；填 none/off 不保留"),
    _p("cost-in", "输入价格 美元/M", "srv", kind="float", where="server", official="0",
       help="输入 token 每百万美元价，用于累计里的金额估算"),
    _p("cost-out", "输出价格 美元/M", "srv", kind="float", where="server", official="0",
       help="输出 token 每百万美元价"),
    _p("cost-cache-write", "写缓存价格 美元/M", "srv", kind="float", where="server", official="同输入价",
       help="新写入缓存部分的输入 token 价格"),
    _p("cost-cache-hit", "命中缓存价格 美元/M", "srv", kind="float", where="server", official="同输入价",
       help="复用缓存命中的输入 token 价格"),

    # ================= 对话缓存 =================
    _p("prompt-cache", "对话检查点数", "conv", kind="int", official="6",
       help="每段对话保留的检查点个数（官方数据：Flash-Next 每份约 118 MB RAM）；0 = 每次都从头读 prompt"),
    _p("checkpoint-pool-mib", "检查点锁页池 MiB", "conv", kind="int", official="4096",
       help="所有槽的检查点共享的锁页内存 MiB，启动即占；超出后最久未用的离开"),
    _p("prompt-cache-every", "定期检查点 token", "conv", kind="int", official="0（关；0.11.0 起默认关）",
       help="每读入 N 个新 token 的整数倍打一个检查点（仅 RAM，qwen4exp 通用）；"
            "0.11.0 把默认从 16384 改成 0（旧的 16384 实际不生效），设了才会生效"),
    _p("prompt-cache-root", "系统提示检查点 token", "conv", kind="int", official="2048（0 = 不检查点）",
       help="系统提示达到这么多 token 时，在末尾打检查点"),
    _p("turn-token", "回合起始 token id", "conv", kind="int", official="模型 pack 自带",
       help="开启新对话回合的 token id；检查点放在最后一个回合起始 token 处"),
    _p("tail-role-token", "末尾短回合 token", "conv", kind="int", official="-1（关）",
       help="以该 token 开头的末尾短回合，保留它前面的检查点"),
    _p("conversation-cache-mib", "对话停放内存 MiB", "conv", kind="int", official="0（关）",
       help="停放对话的 RAM 预算 MiB（锁页）；不含空闲槽自己的那份"),
    _p("conversation-cache-prefault-mib", "对话停放预取 MiB", "conv", kind="int", official="0（关）",
       help="可选：Qwen4 对话停放时后台预热主机缓冲（MiB）；开启后 ready/in-flight 缓冲与 RAM 缓存预算共用"),
    _p("conversation-cache-slots", "停放对话数", "conv", kind="int", official="4",
       help="最多停放多少段对话（不含空闲槽自己的）"),
    _p("conversation-cache-min-free-mib", "停放最低空闲内存 MiB", "conv", kind="int", official="2560",
       help="停放对话时保留的物理内存 MiB"),
    _p("conversation-cache-min-tokens", "停放最少 token", "conv", kind="int", official="0",
       help="只停放至少这么多 token 的对话"),
    _p("conversation-cache-eviction", "停放淘汰策略", "conv", kind="combo",
       choices=["auto", "lru", "value"], default="auto", official="lru",
       help="内存吃紧时先淘汰哪个：lru 最旧 / value 每 MiB 复用省得最少"),
    _p("conversation-cache-disk-mib", "对话存盘预算 MiB", "conv", kind="int", official="0（关）",
       help="停放对话的磁盘预算 MiB；重启/换模型后磁盘上的对话保留"),
    _p("conversation-cache-disk-queue-mib", "写盘队列内存 MiB", "conv", kind="int", official="4096",
       help="正在写盘的对话最多同时占多少 RAM MiB；更大的对话不存盘"),
    _p("conversation-cache-disk-min-tokens", "存盘最少 token", "conv", kind="int",
       official="模型下限（多数为 8192）", help="只把至少这么多 token 的对话存盘（RAM 停放不受影响）"),
    _p("conversation-cache-dir", "对话存盘目录", "conv", kind="str", official="模型缓存目录",
       help="换一个存放磁盘对话的目录"),
    _p("conversation-cache-page-lock", "停放对话锁页", "conv", kind="switch", default="on", official="on",
       as_str=True,
       help="0.11.0：停放的对话内存层是否锁页（字符串 on/off）；off 仍可用，但系统可以把它的页换出到磁盘"),
    _p("conversation-cache-park-mode", "停放会话写盘方式", "conv", kind="combo",
       choices=["auto", "stream", "image"], default="auto", official="auto",
       help="0.11.0：停放会话怎么进磁盘层。auto = RAM 层装不下或收不下时直接从会话写盘，否则整图写；"
            "stream = 能流就流式写盘（RAM 只留流式装不下的）；image = 总是先整图放进 RAM 再写盘"),
    _p("conversation-idle-seconds", "空闲会话过期 秒", "conv", kind="int", default="auto",
       official="0（永不）",
       help="0.11.0：会话闲置这么久后离开显存（有 RAM/磁盘层就去那里，否则丢弃），把单元格还给 KV 池与专家缓存；"
            "有请求需要空间时过期会话也会被清出"),

    # ================= 采样与思考 =================
    _p("reasoning-effort", "推理强度", "smp", kind="combo", auto="omit",
       choices=["auto", "none", "low", "medium", "high", "xhigh", "max"], default="auto",
       official="不设（跟模型模板）",
       help="请求没指定 reasoning_effort 时的默认思考强度；auto = 不写，由模板决定"),
    _p("reasoning-budget-tokens", "思考预算 token", "smp", kind="int",
       official="0（不设预算）", help="请求没指定时的思考 token 预算；请求自己的值优先"),
    _p("reasoning-wrap-up", "思考收束句式", "smp", kind="combo",
       choices=["auto", "model", "bare"], default="auto", official="model",
       help="0.11.0：思考预算到点时怎么收尾。model = 若模型带收束句且放得下就加上（默认）；"
            "bare = 只写结束标记，不加模型收束句"),
    _p("thinking-loop-tokens", "思考重复收束 token", "smp", kind="int",
       official="256（0 = 关）", help="同一 token 在思考里连续重复 N 次，就收束思考开始作答"),
    _p("thinking-max-codeblocks", "思考代码块收束数", "smp", kind="int",
       official="0（关；可试 6–8）", help="思考里写完 N 个围栏代码块就收束，防草稿改写循环"),
    _p("answer-room", "作答预留 token", "smp", kind="str", auto="omit",
       official="auto（自动：上限的 1/4，夹在 512 与一半之间）",
       help="思考结束时留给收尾和作答的输出 token：auto、固定整数，0 = 不预留"),
    _p("thinking-temperature", "思考块温度", "smp", kind="float", where="server",
       official="模型自带（不设=关）",
       help="0.8.0：思考阶段（思考块）的默认温度；temperature 从作答开始生效。需满足数值 >= 0"),
    _p("temperature", "温度 temperature", "smp", kind="float", official="模型自带",
       help="默认采样温度；0 = 贪心"),
    _p("top-p", "top-p 核采样", "smp", kind="float", official="模型自带",
       help="保留概率和达到该值的最小集合；1 = 关"),
    _p("top-k", "top-k", "smp", kind="int", official="模型自带",
       help="只保留概率最高的 K 个 token；0 或 -1 = 关"),
    _p("min-p", "min-p", "smp", kind="float", official="模型自带",
       help="丢弃概率低于最高 token 概率 min_p 倍的 token"),
    _p("presence-penalty", "存在惩罚", "smp", kind="float", official="模型自带/0",
       help="扁平惩罚，对出现过的 token 降概率；0 = 关"),
    _p("frequency-penalty", "频率惩罚", "smp", kind="float", official="模型自带/0",
       help="按出现次数惩罚；0 = 关"),
    _p("repetition-penalty", "重复惩罚", "smp", kind="float", official="模型自带/1",
       help="乘性重复惩罚；1 = 关"),
    _p("penalty-last-n", "惩罚窗口 token", "smp", kind="int", official="模型自带/64",
       help="惩罚作用的窗口长度（0–4096）"),
    _p("seed", "随机种子", "smp", kind="int", official="不设",
       help="固定采样随机种子；官方：Flash-Next 系下同一会话历史、同序单发请求可复现"),
    _p("tfs", "tfs 采样", "smp", kind="float", where="server", official="不设（模型自带，否则关：0 或 1）",
       help="Tail-free 采样；需 top_k 1–64 且服务端开「更多采样器」"),
    _p("typical", "typical 采样", "smp", kind="float", where="server", official="不设（模型自带，否则关：0 或 1）",
       help="Locally typical 采样；需 top_k 1–64 且开「更多采样器」"),
    _p("top-a", "top-a 采样", "smp", kind="float", where="server", official="不设（模型自带，否则关：0）",
       help="top-a 采样；需 top_k 1–64 且开「更多采样器」"),
    _p("xtc-probability", "XTC 概率", "smp", kind="float", where="server", official="不设（模型自带，否则关：0）",
       help="XTC 触发概率；需 top_k 1–64 且开「更多采样器」"),
    _p("xtc-threshold", "XTC 阈值", "smp", kind="float", where="server", official="不设（模型自带，否则 0）",
       help="XTC 阈值（0–0.5）；需 top_k 1–64 且开「更多采样器」"),
    _p("dynatemp-min", "动态温度下限", "smp", kind="float", where="server", official="关（min = max）",
       help="动态温度下限；需 top_k 1–64 且开「扩展采样器」"),
    _p("dynatemp-max", "动态温度上限", "smp", kind="float", where="server", official="关（min = max）",
       help="动态温度上限"),
    _p("dynatemp-exponent", "动态温度指数", "smp", kind="float", where="server", official="不设（模型自带）",
       help="动态温度指数；需 top_k 1–64 且开「更多采样器」"),
    _p("smoothing-factor", "平滑因子", "smp", kind="float", where="server", official="0（关）",
       help="KoboldCpp 平滑因子；需 top_k 1–64 且开「扩展采样器」"),
    _p("smoothing-curve", "平滑曲线", "smp", kind="float", where="server", official="1（开启平滑后的默认曲线）",
       help="KoboldCpp 平滑曲线（1 = 默认线性-三次）；需 top_k 1–64 且开「更多采样器」"),
    _p("terse", "Qwen Sharp 精简块", "smp", kind="switch", default="off", official="off",
       help="0.12.0：仅 Qwen4。给没有自己设置 chat_template_kwargs.terse 的请求追加 Qwen Sharp terse block，"
            "回答更简短直接（请求自带的 terse 值优先）；会改变输出风格，按需开启"),

    # ================= 视觉与多模态 =================
    _p("vision", "视觉", "vis", kind="combo", adv=False,
       choices=["off", "dynamic", "cpu", "0", "1"], default="off", official="off",
       help="图片输入。dynamic = 引擎内借用专家缓存槽（不常驻显存）；cpu 很慢；数字 = 指定卡做侧车"),
    _p("media-cache", "媒体缓存", "vis", kind="switch", default="off", official="off",
       help="0.8.0：vision=dynamic 时，看过的图片如果引擎还持有其嵌入就直接复用，不再重新编码"),
    _p("vision-exe", "视觉侧车程序", "vis", kind="str",
       official="引擎旁 basalt-vision.exe",
       help="vision=cpu 或显卡号时的侧车编码器可执行文件路径"),
    _p("vision-cache-mib", "视觉编码缓存 MiB", "vis", kind="int",
       official="1024（0 = 用完即丢）",
       help="0.11.0：每个编码器缓存已编码图片/视频的服务器内存预算 MiB；"
            "大于嵌入总和可复用长视频，活跃请求可暂时超出；开「媒体缓存」时校验过的字节也占 RAM"),
    _p("video-max-tokens", "视频 token 上限", "vis", kind="int",
       official="模型自带视频预算，否则 8192",
       help="单个视频所有帧合计的图片 token 上限（64–262144）。视频需要视觉开启且本机有 FFmpeg 6–9"),
    _p("image-url-host", "允许远程图片主机", "vis", kind="list", where="server", official="不设",
       help="允许远程 http(s) 图片 URL 的主机（HOST 或 HOST:PORT，逗号分隔）"),
    _p("image-dir", "允许远程图片目录", "vis", kind="list", where="server", official="不设",
       help="允许远程请求读取图片文件的目录（逗号分隔）"),
    _p("image-remote-only", "本机请求也算远程", "vis", kind="switch", where="server", default="off",
       official="off", help="把本机发出的请求也按远程处理（统一走图片主机/目录白名单）"),

    # ================= 实验与模型专用 =================
    _p("adapter", "适配器（LoRA / 控制向量）", "misc", kind="str", official="关（不加载适配器）",
       help="0.12.0：Qwen4 等 5 个模型支持把 LoRA 或控制向量挂在底座旁（不用第二份模型副本）。"
            "填文件/目录路径（PEFT 目录、LoRA GGUF、控制向量 GGUF；相对路径按启动器目录解析），"
            "或填 JSON 对象/数组（如 {\"file\": \"x.gguf\", \"scale\": 0.8, \"mode\": \"project\", "
            "\"layers\": [12, 29], \"decode-only\": true}）。该配置条目会常开此适配器（单一模型名）；"
            "要底座与多个适配器各自独立模型名并行，需直接编辑运行配置。"
            "注意：STQ/EXL3 模型拒绝修改 routed experts 的 LoRA 因子；带适配器请求通常慢 5–15%"),
    _p("late-edit-checkpoint", "晚改检查点", "misc", kind="switch", default="off", official="off",
       help="0.12.0：为长文本读入末尾附近的修改保存一个更早的边界（仅 Mistral 5 Nano / Muse Glimmer，需单槽，"
            "且要求有备用检查点、未启用 RAM/磁盘对话层）"),
    _p("draft-vocab", "草稿词表文件", "misc", kind="str",
       official="内置 data/draft-vocab/inkling2-dflash2.txt",
       help="仅 Inkling 2 Mini：DFlash2 草稿器打分的词表；none = 全词表"),
    _p("draft-experts", "草稿专家数", "misc", kind="combo",
       choices=["auto", "32", "64", "96", "128", "0"], default="auto", official="32",
       help="仅 DeepSeek：每个草稿级保留的专家数（0 = 全部 128）"),
    _p("no-prompt-skip", "禁止跳过 prompt 行", "misc", kind="switch", default="off", official="off",
       help="仅 DeepSeek：每层对每一行都算（更慢，数学一致）"),
    _p("mock-engine", "模拟引擎", "misc", kind="switch", where="server", default="off", official="off",
       help="测试用：用脚本引擎代替真模型（不需要 model）"),
    _p("script", "模拟回答脚本", "misc", kind="list", where="server", official="内置一段问候语",
       help="mock 引擎依次返回的句子（逗号分隔），最后一句重复"),
    _p("tokenizer", "模拟分词器目录", "misc", kind="str", where="server",
       official="pack/full/tokenizer", help="mock 引擎的词表目录（缺省用字节词表）"),
]

PARAM_BY_KEY = {p["key"]: p for p in PARAMS}

# 输入框占位提示：留空时显示，直接告诉用户「不填就是官方默认」
PARAM_PLACEHOLDER = {
    "vram-reserve-mib": "auto（模型自带约 700）",
    "ram-reserve-mib": "auto（2048）",
    "kv-resident": "auto（0 = 全在显存；Qwen4 最小 20480）",
    "mtp-window": "auto（32768）",
    "ple-row-cache": "auto（1048576，0 = 关）",
    "ple-inflight": "auto（256）",
    "idle-unload": "auto（0 = 不卸载）",
    "video-max-tokens": "auto",
    "temperature": "auto（模型自带）",
    "top-p": "auto（模型自带）",
    "top-k": "auto（模型自带）",
    "min-p": "auto（模型自带）",
    "api-key": "不填 = 本机免密钥",
}

# 这些 combo 字段引擎按数字读，界面里是字符串，写配置前必须转成 int/float
NUMERIC_COMBO = {"max-context", "spec", "kv-resident", "max-running", "expert-cache",
                 "mtp-window", "ple-row-cache", "ple-inflight", "idle-unload",
                 "video-max-tokens", "prefill", "resident-budget-gib", "health-loading",
                 "draft-experts", "answer-room"}

# ================================================================ 模型族（Basalt 0.12.0 逐模型差异）
# 依据 0.12.0 的 docs/configuration/basalt_config.schema.json 与 docs/models/*.md：
#   * kv          —— 每个模型只接受自己的取值（schema 原文：A model refuses another model's values）
#   * drafter     —— 只有 Qwen4-35B-A3B（dmtp/dflash2/mtp）与 Qwen3.8-Flash-Next（dflash2/mtp）有 --drafter；
#                    其它模型的草稿器由引擎按 pack 自动选（DeepSeek/ERNIE = DSpark、Hy4 = DFly2/DFly2.1、……）
#   * kv-resident —— Qwen4 / Flash-Next / Qwen3.8-27B 填数字 N；Mistral 5 Nano 只接受 host；
#                    Muse Glimmer 接受 host/auto；其余模型不支持
#   * 专属参数    —— 见下方 PARAM_MODELS（terse 仅 Qwen4、rope/yarn 仅 Flash-Next / Qwen3.8-27B ……）
# kv_bytes = 每 token 的 KV 估算字节（官方文档表 + Qwen4 本机实测标定）；weights_ratio = 未知文件的加载权重 ≈ 文件大小 × 系数
FAMILIES: dict[str, dict] = {
    "qwen4": {
        "label": "Qwen4-35B-A3B", "alias": "qwen4",
        "match": ("qwen4", "qwen-4", "qwen 4"),
        "kv": ["nvfp4", "int8", "fp16", "k8v4", "k8v5"], "kv_default": "fp16", "kv_reset": "nvfp4",
        "drafter": ["dmtp", "dflash2", "mtp"],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "number", "resident_min": 20480,
        "kv_bytes": {"nvfp4": 8192, "int8": 16384, "fp16": 32768, "k8v4": 6144, "k8v5": 7168},
        "weights_ratio": 0.78,
    },
    "qwen38-fn": {
        "label": "Qwen3.8-Flash-Next", "alias": "qwen38-fn",
        "match": ("flash-next", "qwen3.8-fn", "qwen38-fn"),
        "kv": ["fp16", "int8", "nvfp4", "k8v4", "k8v5"], "kv_default": "fp16",
        "drafter": ["dflash2", "mtp"],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "number", "resident_min": 20480,
        "kv_bytes": {"nvfp4": 8192, "int8": 16384, "fp16": 32768, "k8v4": 6144, "k8v5": 7168},
        "weights_ratio": 0.78,
    },
    "deepseek41": {
        "label": "DeepSeek-V4.1-Flash", "alias": "deepseek",
        "match": ("deepseek",),
        "kv": ["fp8", "fp16"], "kv_default": "fp8",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "none",
        "kv_bytes": {"fp8": 920, "fp16": 3200},
        "weights_ratio": 0.95,
    },
    "hy4": {
        "label": "Hy4-flash", "alias": "hy4",
        "match": ("hy4-flash", "hy4_flash", "hy-4-flash", "hy4"),
        "kv": ["fp16", "fp8", "int8", "nvfp4", "f32"], "kv_default": "fp16",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "none",
        "kv_bytes": {"fp16": 14950, "fp8": 8806, "int8": 9421, "nvfp4": 5939, "f32": 29900},
        "weights_ratio": 0.85,
    },
    "hy41": {
        "label": "Hy4.1-flash", "alias": "hy41",
        "match": ("hy4.1", "hy41", "hy-4.1"),
        "kv": ["fp16", "int8", "fp8", "nvfp4"], "kv_default": "fp16",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "none",
        "kv_bytes": {"fp16": 14950, "fp8": 8806, "int8": 9421, "nvfp4": 5939},
        "weights_ratio": 0.85,
    },
    "qwen38-27b": {
        "label": "Qwen3.8-27B", "alias": "qwen38-27b",
        "match": ("qwen3.8-27b", "qwen38-27b"),
        "kv": ["fp16", "int8", "nvfp4", "k8v5"], "kv_default": "fp16",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8", "16", "32"], "spec_max": 16,
        "resident": "number", "resident_min": 0,
        "kv_bytes": {"fp16": 65536, "int8": 33792, "nvfp4": 18432, "k8v5": 29696},
        "weights_ratio": 0.85,
    },
    "qwen36": {
        "label": "Qwen3.6-35B-A3B", "alias": "qwen36",
        "match": ("qwen3.6", "qwen36"),
        "kv": ["fp16", "int8", "nvfp4", "k8v5"], "kv_default": "fp16",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "none",
        "kv_bytes": {"fp16": 21094, "int8": 10547, "nvfp4": 5273, "k8v5": 9318},
        "weights_ratio": 0.85,
    },
    "gemma4": {
        "label": "Gemma 4", "alias": "gemma4",
        "match": ("gemma",),
        "kv": ["fp16", "fp8", "nvfp4"], "kv_default": "fp16",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "none",
        "kv_bytes": {},
        "weights_ratio": 0.85,
    },
    "ernie55": {
        "label": "ERNIE-5.5-Flash", "alias": "ernie",
        "match": ("ernie",),
        "kv": ["fp8", "fp16"], "kv_default": "fp8",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "none",
        "kv_bytes": {"fp8": 4608, "fp16": 8909},
        "weights_ratio": 0.85,
    },
    "inkling2": {
        "label": "Inkling 2 Mini", "alias": "inkling2",
        "match": ("inkling",),
        "kv": ["fp16", "int8", "fp8", "nvfp4"], "kv_default": "fp16",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8"], "spec_max": 8,
        "resident": "none",
        "kv_bytes": {"fp16": 32768, "int8": 18432, "fp8": 16384, "nvfp4": 10240},
        "weights_ratio": 0.85,
    },
    "mistral5": {
        "label": "Mistral 5 Nano", "alias": "mistral5",
        "match": ("mistral",),
        "kv": ["fp8", "int8"], "kv_default": "fp8",
        "drafter": [],
        "spec": ["0", "2", "3", "4"], "spec_max": 4,
        "resident": "host",
        "kv_bytes": {"fp8": 6554, "int8": 6554},
        "weights_ratio": 0.85,
    },
    "museglimmer": {
        "label": "Muse Glimmer 1.5", "alias": "muse",
        "match": ("muse-glimmer", "muse glimmer", "museglimmer", "glimmer"),
        "kv": ["fp16", "int8", "fp8", "nvfp4"], "kv_default": "fp16",
        "drafter": [],
        "spec": ["0", "2", "3", "4", "5", "6", "8", "16"], "spec_max": 16,
        "resident": "host-auto",
        "kv_bytes": {"fp16": 19456, "int8": 10240, "fp8": 19456, "nvfp4": 6144},
        "weights_ratio": 0.85,
    },
    "generic": {
        "label": "通用（未识别模型）", "alias": "qwen4",
        "match": (),
        "kv": ["nvfp4", "int8", "fp16", "k8v4", "k8v5", "fp8", "f32"], "kv_default": "auto",
        "drafter": ["dmtp", "dflash2", "mtp"],
        "spec": ["0", "2", "3", "4", "5", "6", "8", "16", "32"], "spec_max": 32,
        "resident": "number", "resident_min": 20480,
        "kv_bytes": {"nvfp4": 8192, "int8": 16384, "fp16": 32768, "k8v4": 6144, "k8v5": 7168,
                     "fp8": 16384, "f32": 65536},
        "weights_ratio": 0.85,
    },
}

# 匹配顺序：先长名/带版本号的族，避免 "hy41" 被 "hy4" 抢、Qwen3.8 被 Qwen4 抢
_FAMILY_ORDER = ["museglimmer", "mistral5", "hy41", "hy4", "deepseek41",
                 "qwen38-fn", "qwen38-27b", "qwen36", "qwen4", "gemma4", "ernie55", "inkling2"]

# 参数 → (适用模型族集合, 说明)。未列出的参数视为所有模型通用（generic 永远放行）。
_QWEN4EXP = {"qwen4", "qwen38-fn"}
_ALL_MODELS = {"qwen4", "qwen38-fn", "deepseek41", "hy4", "hy41", "qwen38-27b",
               "qwen36", "gemma4", "ernie55", "inkling2", "mistral5", "museglimmer"}
PARAM_MODELS: dict[str, tuple[set[str], str]] = {
    "terse": ({"qwen4"}, "仅 Qwen4"),
    "late-edit-checkpoint": ({"mistral5", "museglimmer"}, "仅 Mistral 5 Nano / Muse Glimmer 1.5"),
    "draft-vocab": ({"inkling2", "mistral5", "qwen4"},
                    "仅 Inkling 2 Mini / Mistral 5 Nano / Qwen4"),
    "draft-experts": ({"deepseek41", "ernie55"}, "仅 DeepSeek / ERNIE-5.5-Flash"),
    "no-prompt-skip": ({"deepseek41"}, "仅 DeepSeek"),
    "vram-elastic": ({"qwen38-fn"}, "仅 Qwen3.8-Flash-Next"),
    "vram-segment-mib": ({"qwen38-fn"}, "仅 Qwen3.8-Flash-Next"),
    "short-read": ({"qwen38-fn"}, "仅 Qwen3.8-Flash-Next"),
    "relaxed-drafting": ({"qwen38-fn"}, "仅 Qwen3.8-Flash-Next"),
    "mtp-max-t": ({"qwen38-fn"}, "仅 Qwen3.8-Flash-Next"),
    "mtp-window": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "prefill": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "prefill-cpu-share": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "adapt-every": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "adapt-swaps": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "peer-adapt-swaps": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "adapt-decay": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "mmap-experts": ({"qwen4", "qwen38-fn", "mistral5"},
                     "仅 Qwen4 / Qwen3.8-Flash-Next / Mistral 5 Nano"),
    "shared-expert-arena": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "resident-cpu-experts": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "resident-experts": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "expert-profile-save": ({"qwen4", "qwen38-fn", "deepseek41"},
                            "仅 Qwen4 / Qwen3.8-Flash-Next / DeepSeek-V4.1"),
    "kv-disk": (_QWEN4EXP, "仅 Qwen4 / Qwen3.8-Flash-Next"),
    "rope-scaling": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "rope-scale": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "rope-freq-base": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "rope-freq-scale": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "yarn-orig-ctx": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "yarn-ext-factor": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "yarn-attn-factor": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "yarn-beta-fast": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "yarn-beta-slow": ({"qwen38-fn", "qwen38-27b"}, "仅 Qwen3.8-Flash-Next / Qwen3.8-27B"),
    "conversation-cache-prefault-mib": ({"qwen4", "mistral5"}, "仅 Qwen4 / Mistral 5 Nano"),
    "ple-io": ({"qwen4", "deepseek41", "hy4", "hy41"},
               "仅带 n-gram 表的模型：Qwen4 / DeepSeek / Hy4"),
    "ple-row-cache": ({"qwen4", "deepseek41"}, "仅 Qwen4 / DeepSeek-V4.1"),
    "ple-inflight": ({"qwen4"}, "仅 Qwen4"),
    "route-tail-skip": ({"qwen4", "qwen38-fn", "deepseek41", "hy4", "hy41", "ernie55"},
                        "仅 Qwen4 / Flash-Next / DeepSeek / Hy4 / ERNIE-5.5-Flash"),
    "route-prior": ({"qwen4", "qwen38-fn", "deepseek41", "hy4", "hy41", "ernie55"},
                    "仅 Qwen4 / Flash-Next / DeepSeek / Hy4 / ERNIE-5.5-Flash"),
    "suffix-draft": (_ALL_MODELS - {"mistral5", "museglimmer"},
                     "Mistral 5 Nano / Muse Glimmer 1.5 不支持（GLM 同样不支持）"),
    "adapter": ({"qwen4", "qwen38-fn", "museglimmer", "mistral5", "deepseek41"},
                "仅 Qwen4 / Qwen3.8-Flash-Next / Muse Glimmer 1.5 / Mistral 5 Nano / DeepSeek 4.1"),
    "drafter": ({"qwen4", "qwen38-fn"},
                "仅 Qwen4（dmtp/dflash2/mtp）与 Qwen3.8-Flash-Next（dflash2/mtp）；其它模型的草稿器由引擎按 pack 自动选"),
}

# 已知模型文件的加载权重 GiB（官方文档 / 本机实测日志）。未命中时按文件大小 × 族系数估算。
MODEL_WEIGHTS = [
    ("qwen4-35b-a3b-stq-4.000bpw", 23.5),       # 本机实测 cuda0 9.1 + ram 14.4
    ("qwen4-35b-a3b-stq-3.000bpw", 20.0),
    ("qwen4-35b-a3b-stq-2.750bpw", 13.2),       # 本机实测
    ("qwen4-35b-a3b-stq-2.500bpw", 12.5),
    ("qwen4-35b-a3b-stq-2.000bpw", 10.5),
    ("qwen4-35b-a3b-abliterated-mxfp8", 58.0),
    ("qwen4-35b-a3b-mxfp8", 58.0),
    ("swift-qwen4-35b-a3b-mxfp8", 58.0),
    ("qwen4-35b-a3b-abliterated-nvfp4", 32.0),
    ("qwen4-35b-a3b-nvfp4", 32.0),
    ("swift-qwen4-35b-a3b-nvfp4", 32.0),
    ("deepseek-v4.1-flash-1214-ud-iq1_m", 242.0),
    ("deepseek-v4.1-flash-1017-ud-iq1_m", 242.0),
    ("qwen3.8-fn-nvfp4-dq6_k", 123.0),
    ("qwen3.8-27b-quasar-nvfp4", 19.7),
    ("qwen3.6-35b-a3b-nvfp4", 21.0),
    ("hy4-flash-nvfp4", 148.0),
    ("hy4.1-flash-nvfp4", 85.4),
    ("hy4.1-flash-stq-4.000bpw", 78.2),
    ("hy4.1-flash-stq-3.500bpw", 69.5),
    ("hy4.1-flash-stq-3.000bpw", 60.9),
    ("inkling-2-mini-nvfp4-mx8", 18.3),
    ("ernie-5.5-flash-preview-mxfp4", 155.0),
    ("gemma-4-26b-a4b-it-nvfp4-f8", 17.2),
    ("gemma-4-31b-it-nvfp4-f8", 24.3),
    ("gemma-4-12b-it-f8", 13.4),
    ("mistral-5-nano-preview-mxfp4", 55.1),
    ("muse-glimmer-1.5-30b-nvfp4", 18.0),
]


def family_key_of(model_name: str) -> str:
    """模型文件名 → 模型族 key；认不出返回 generic。"""
    name = str(model_name or "").replace("\\", "/").rsplit("/", 1)[-1].strip().lower()
    if not name:
        return "generic"
    for key in _FAMILY_ORDER:
        for pat in FAMILIES[key]["match"]:
            if pat in name:
                return key
    return "generic"


def family_of(prof) -> str:
    """profile（或模型文件名）→ 模型族 key。"""
    if isinstance(prof, dict):
        return family_key_of(prof.get("model") or "")
    return family_key_of(str(prof or ""))


def family_info(family) -> dict:
    """族信息；传 profile dict 也行。"""
    key = family if (isinstance(family, str) and family in FAMILIES) else family_of(family)
    return FAMILIES[key]


def family_summary(family) -> str:
    """一行族说明（参数页顶部显示）：模型族 + KV 可选 + 草稿器 / KV 常驻层规则。"""
    key = family if (isinstance(family, str) and family in FAMILIES) else family_of(family)
    info = FAMILIES[key]
    parts = [f"当前模型族：{info['label']}", f"KV 可选 {' / '.join(info['kv'])}（默认 {info['kv_default']}）"]
    if info.get("drafter"):
        parts.append(f"草稿器可选 {' / '.join(info['drafter'])}")
    else:
        parts.append("草稿器由引擎自动选")
    r = info.get("resident", "number")
    if r == "none":
        parts.append("不支持 KV 常驻层")
    elif r == "host":
        parts.append("KV 常驻层只接受 host")
    elif r == "host-auto":
        parts.append("KV 常驻层接受 host / auto")
    elif r == "number" and info.get("resident_min"):
        parts.append(f"KV 常驻层填 N≥{info['resident_min']} 或 auto")
    return "　|　".join(parts)


def param_applicable(key: str, family=None) -> tuple[bool, str]:
    """该参数对当前模型族是否适用；返回 (适用, 说明)。generic（未识别模型）一律放行。"""
    fam = family if (isinstance(family, str) and family in FAMILIES) else family_of(family)
    if fam == "generic":
        return True, ""
    info = FAMILIES[fam]
    if key == "kv-resident":
        r = info.get("resident", "number")
        if r == "none":
            return False, f"{info['label']} 不支持 KV 常驻层（引擎未实现/会拒绝）"
        if r == "host":
            return True, f"{info['label']} 只接受 host"
        if r == "host-auto":
            return True, f"{info['label']} 接受 host 或 auto"
        mn = info.get("resident_min") or 0
        return True, (f"{info['label']} 填数字 N" + (f"（≥{mn}）" if mn else "") + " 或 auto")
    if key == "kv":
        return True, f"{info['label']} 可选：{' / '.join(info['kv'])}（官方默认 {info['kv_default']}）"
    if key == "drafter":
        ds = info.get("drafter") or []
        if not ds:
            return False, f"{info['label']} 的草稿器由引擎按 pack 自动选（不用手选）"
        return True, f"{info['label']} 可选：{' / '.join(ds)}"
    rule = PARAM_MODELS.get(key)
    if rule:
        allowed, note = rule
        if fam in allowed:
            return True, ""
        return False, note
    return True, ""


def param_choices(p: dict, family=None) -> list[str]:
    """参数的候选项（按模型族裁剪 kv / drafter / spec）。"""
    key = p.get("key", "")
    fam = family if (isinstance(family, str) and family in FAMILIES) else family_of(family)
    info = FAMILIES[fam]
    if key == "kv":
        return ["auto"] + list(info["kv"])
    if key == "drafter":
        ds = list(info.get("drafter") or [])
        return ["auto"] + ds if ds else ["auto"]
    if key == "spec":
        return ["auto"] + [s for s in info.get("spec", []) if s != "auto"]
    return [str(x) for x in (p.get("choices") or [])]


def normalize_value(p: dict, raw, family=None) -> str:
    """配置值 → 界面显示值：空 → 默认；开关 on/off；族不支持的值回落到该族默认。"""
    fam = family if (isinstance(family, str) and family in FAMILIES) else family_of(family)
    info = FAMILIES[fam]
    sval = str(raw if raw is not None else "").strip()
    if sval == "":
        sval = str(p.get("default", ""))
    if p.get("kind") == "switch":
        return "on" if sval.lower() in ("on", "1", "true", "yes") else "off"
    choices = param_choices(p, fam)
    if choices and sval not in choices:
        key = p.get("key", "")
        if key == "kv":
            sval = info.get("kv_default") or "auto"
        elif key in ("drafter", "spec"):
            sval = "auto"
        elif "auto" in choices:
            sval = "auto"
        else:
            sval = choices[0]
    return sval


def placeholder_for(key: str, family=None) -> str:
    """输入框占位提示（按模型族变化）。"""
    fam = family if (isinstance(family, str) and family in FAMILIES) else family_of(family)
    info = FAMILIES[fam]
    if key == "kv-resident":
        r = info.get("resident", "number")
        if r == "host":
            return "host（Mistral 5 Nano 只接受 host）"
        if r == "host-auto":
            return "host 或 auto（Muse Glimmer 两种都行）"
        if r == "none":
            return "不适用于该模型（留空）"
        mn = info.get("resident_min")
        return "auto（0 = 全在显存" + (f"；{info['label']} 最小 {mn}" if mn else "") + "）"
    if key == "kv":
        return f"auto（模型自带：{info.get('kv_default', 'auto')}）"
    return PARAM_PLACEHOLDER.get(key) or "auto"


def param_effective(p: dict, raw) -> bool:
    """这个参数的值是否真的会改配置（空 / auto / 与官方默认一致的开关都算没设）。"""
    s = "" if raw is None else str(raw).strip()
    if s == "" or s.lower() == "auto":
        return False
    if p.get("kind") == "switch":
        default_on = str(p.get("default", "off")).lower() in ("on", "true", "1", "yes")
        return (s.lower() in ("on", "true", "1", "yes")) != default_on
    return True


def estimate_weights_gib(model_name: str, family=None, size_bytes: int = 0) -> float:
    """加载权重的粗估（GiB）：已知模型查表 → 否则文件大小 × 族系数 → 再否则 13.2。"""
    name = str(model_name or "").replace("\\", "/").rsplit("/", 1)[-1].strip().lower()
    for pat, gib in MODEL_WEIGHTS:
        if pat in name:
            return float(gib)
    info = family_info(family if family is not None else model_name)
    if size_bytes > 0:
        return round(size_bytes / (1024 ** 3) * float(info.get("weights_ratio", 0.85)), 1)
    return WEIGHTS_GIB_DEFAULT


# 模型下载页「仓库」下拉候选：只是快捷入口，仓库框本身可自由输入任何 HF 仓库。
# 说明：GLM-5.3-Flash 官方没有发布 .basalt pack（需用 Unsloth GGUF 自行 convert），故不列。
REPOS = [
    ("STQ 社区量化 · Qwen4 5 档 v3", "florian862-art/Qwen4-35B-A3B-STQ-Basalt"),
    ("官方 · Qwen4-35B-A3B", "jesdga/Qwen4-35B-A3B-Basalt"),
    ("社区去审 · SC117 Qwen4 abliterated", "SC117/Qwen4-35B-A3B-abliterated-Basalt"),
    ("社区微调 · Swift Qwen4", "ukisai/Swift-Qwen4-35B-A3B-Basalt"),
    ("官方 · Qwen3.8-Flash-Next", "jesdga/Qwen3.8-Flash-Next-Basalt"),
    ("官方 · DeepSeek-V4.1-Flash-1017", "jesdga/DeepSeek-V4.1-Flash-1017-Basalt"),
    ("官方 · DeepSeek-V4.1-Flash-1214（0.12+）", "jesdga/DeepSeek-V4.1-Flash-1214-Basalt"),
    ("官方 · Qwen3.8-27B", "jesdga/Qwen3.8-27B-Basalt"),
    ("官方 · Qwen3.6-35B-A3B", "jesdga/Qwen3.6-35B-A3B-Basalt"),
    ("官方 · Hy4-flash", "jesdga/Hy4-flash-Basalt"),
    ("官方 · Hy4.1-flash（0.12+）", "jesdga/Hy4.1-flash-Basalt"),
    ("社区 STQ · Hy4.1-flash（0.12+）", "florian862-art/Hy4.1-flash-STQ-Basalt"),
    ("官方 · Inkling 2 Mini", "jesdga/Inkling-2-Mini-Basalt"),
    ("社区 · ERNIE-5.5-Flash（florian862-art）", "florian862-art/ERNIE-5.5-Flash-Preview-Basalt"),
    ("官方 · Gemma 4（12B / 26B-A4B / 31B）", "jesdga/Gemma-4-Basalt"),
    ("官方 · Mistral 5 Nano（0.9+）", "jesdga/Mistral-5-Nano-Basalt"),
    ("官方 · Muse Glimmer 1.5（0.10+）", "jesdga/Muse-Glimmer-1.5-Basalt"),
]

# 预设 = (显示名, 仓库, 文件名提示)：按 Basalt v0.10.0 docs/models 与各仓库实际文件名补全（2026-12-21）。
# 文件名提示用于「刷新文件列表」后自动选中对应文件；仓库里其它文件仍可在列表里手动选。
MODEL_PRESETS = [
    # --- Qwen4-35B-A3B：社区 STQ v3（florian862-art，2026-12-20 全量重压 5 档）---
    ("STQ-4.000bpw-24GB v3（新旗舰；24GB 卡 / 16GB+32GB 内存）", "florian862-art/Qwen4-35B-A3B-STQ-Basalt",
     "Qwen4-35B-A3B-STQ-4.000bpw-24GB.basalt"),
    ("STQ-3.000bpw-16GB v3（16GB 卡）", "florian862-art/Qwen4-35B-A3B-STQ-Basalt",
     "Qwen4-35B-A3B-STQ-3.000bpw-16GB.basalt"),
    ("STQ-2.750bpw-12GB v3（12GB 卡）", "florian862-art/Qwen4-35B-A3B-STQ-Basalt",
     "Qwen4-35B-A3B-STQ-2.750bpw-12GB.basalt"),
    ("STQ-2.500bpw-8GB v3（8GB 卡）", "florian862-art/Qwen4-35B-A3B-STQ-Basalt",
     "Qwen4-35B-A3B-STQ-2.500bpw-8GB.basalt"),
    ("STQ-2.000bpw-6GB-8GB v3（6–8GB 卡）", "florian862-art/Qwen4-35B-A3B-STQ-Basalt",
     "Qwen4-35B-A3B-STQ-2.000bpw-6GB-8GB.basalt"),
    # --- Qwen4-35B-A3B：官方 / 社区微调 / 社区去审 ---
    ("Qwen4-35B-A3B NVFP4（官方，32 GiB）", "jesdga/Qwen4-35B-A3B-Basalt",
     "Qwen4-35B-A3B-NVFP4.basalt"),
    ("Qwen4-35B-A3B MXFP8（官方，58 GiB，96GB+ 卡）", "jesdga/Qwen4-35B-A3B-Basalt",
     "Qwen4-35B-A3B-MXFP8.basalt"),
    ("Swift-Qwen4-35B-A3B NVFP4（社区微调）", "ukisai/Swift-Qwen4-35B-A3B-Basalt",
     "Swift-Qwen4-35B-A3B-NVFP4.basalt"),
    ("Swift-Qwen4-35B-A3B MXFP8（社区微调，58 GiB）", "ukisai/Swift-Qwen4-35B-A3B-Basalt",
     "Swift-Qwen4-35B-A3B-MXFP8.basalt"),
    ("Qwen4-35B-A3B 去审 SC117 abliterated NVFP4（社区去审）", "SC117/Qwen4-35B-A3B-abliterated-Basalt",
     "Qwen4-35B-A3B-abliterated-NVFP4.basalt"),
    ("Qwen4-35B-A3B 去审 SC117 abliterated MXFP8（社区去审，58 GiB）", "SC117/Qwen4-35B-A3B-abliterated-Basalt",
     "Qwen4-35B-A3B-abliterated-MXFP8.basalt"),
    # --- 其余 Basalt 官方模型（按 v0.10.0 docs/models，默认包）---
    ("Qwen3.8-Flash-Next 官方 NVFP4-DQ6_K（~123 GiB）", "jesdga/Qwen3.8-Flash-Next-Basalt",
     "Qwen3.8-FN-NVFP4-DQ6_K.basalt"),
    ("DeepSeek-V4.1-Flash-1017 官方 UD-IQ1_M（~242 GiB）", "jesdga/DeepSeek-V4.1-Flash-1017-Basalt",
     "DeepSeek-V4.1-Flash-1017-UD-IQ1_M.basalt"),
    ("DeepSeek-V4.1-Flash-1214 官方 UD-IQ1_M（~242 GiB，0.12+）", "jesdga/DeepSeek-V4.1-Flash-1214-Basalt",
     "DeepSeek-V4.1-Flash-1214-UD-IQ1_M.basalt"),
    ("Qwen3.8-27B 官方 QUASAR-NVFP4（~19.7 GiB）", "jesdga/Qwen3.8-27B-Basalt",
     "Qwen3.8-27B-QUASAR-NVFP4.basalt"),
    ("Qwen3.6-35B-A3B 官方 NVFP4（~21 GiB）", "jesdga/Qwen3.6-35B-A3B-Basalt",
     "Qwen3.6-35B-A3B-NVFP4.basalt"),
    ("Hy4-flash 官方 NVFP4（~148 GiB）", "jesdga/Hy4-flash-Basalt",
     "Hy4-flash-NVFP4.basalt"),
    ("Hy4.1-flash 官方 NVFP4（~85 GiB，96GB 卡，0.12+）", "jesdga/Hy4.1-flash-Basalt",
     "Hy4.1-flash-NVFP4.basalt"),
    ("Hy4.1-flash STQ-4.000bpw（社区 florian862-art，~78 GiB，0.12+）", "florian862-art/Hy4.1-flash-STQ-Basalt",
     "Hy4.1-Flash-STQ-4.000bpw-exp.basalt"),
    ("Hy4.1-flash STQ-3.500bpw（社区 florian862-art，~70 GiB，0.12+）", "florian862-art/Hy4.1-flash-STQ-Basalt",
     "Hy4.1-Flash-STQ-3.500bpw-exp.basalt"),
    ("Hy4.1-flash STQ-3.000bpw（社区 florian862-art，~61 GiB，0.12+）", "florian862-art/Hy4.1-flash-STQ-Basalt",
     "Hy4.1-Flash-STQ-3.000bpw-exp.basalt"),
    ("Inkling 2 Mini 官方 NVFP4-MX8（~18.3 GiB）", "jesdga/Inkling-2-Mini-Basalt",
     "Inkling-2-Mini-NVFP4-MX8.basalt"),
    ("ERNIE-5.5-Flash Preview MXFP4（社区仓库 florian862-art，~155 GiB）", "florian862-art/ERNIE-5.5-Flash-Preview-Basalt",
     "ERNIE-5.5-Flash-Preview-MXFP4.basalt"),
    ("Gemma 4 26B-A4B 官方 NVFP4-F8（~17.2 GiB）", "jesdga/Gemma-4-Basalt",
     "Gemma-4-26B-A4B-it-NVFP4-F8.basalt"),
    ("Gemma 4 31B 官方 NVFP4-F8（~24.3 GiB）", "jesdga/Gemma-4-Basalt",
     "Gemma-4-31B-it-NVFP4-F8.basalt"),
    ("Gemma 4 12B 官方 F8（~13.4 GiB）", "jesdga/Gemma-4-Basalt",
     "Gemma-4-12B-it-F8.basalt"),
    ("Mistral 5 Nano Preview 官方 MXFP4（~55.1 GiB，0.9+）", "jesdga/Mistral-5-Nano-Basalt",
     "Mistral-5-Nano-Preview-MXFP4.basalt"),
    ("Muse Glimmer 1.5 30B 官方 NVFP4（~18.0 GiB，0.10+）", "jesdga/Muse-Glimmer-1.5-Basalt",
     "Muse-Glimmer-1.5-30B-NVFP4.basalt"),
]

SOURCES = [
    ("国内镜像 hf-mirror.com（推荐）", "https://hf-mirror.com"),
    ("Hugging Face 官方", "https://huggingface.co"),
    ("ModelScope（备用）", "https://www.modelscope.cn"),
]


# ---------------------------------------------------------------- 路径（相对启动器目录）
def resolve(base: Path, value) -> Path:
    """相对路径按启动器目录解析；绝对路径原样返回。"""
    raw = str(value or "").strip()
    p = Path(raw) if raw else Path(".")
    if p.is_absolute():
        return p
    return (Path(base) / p).resolve()


def rel_to_base(base: Path, value) -> str:
    """绝对路径 → 相对启动器目录的写法（跨盘/算不出来就原样返回）。"""
    raw = str(value or "").strip()
    if not raw:
        return ""
    p = Path(raw)
    if not p.is_absolute():
        return raw
    try:
        rel = os.path.relpath(str(p), str(base))
    except ValueError:                     # 不同盘符
        return raw
    return rel if len(rel) < len(raw) else raw


# ---------------------------------------------------------------- 基础读写
def load_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def strip_jsonc(text: str) -> str:
    """去掉 JSON 里的 // 与 /* */ 注释（字符串内的不动）。"""
    out, i, n = [], 0, len(text)
    in_str = esc = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def load_jsonc(path: Path) -> dict:
    return json.loads(strip_jsonc(path.read_text(encoding="utf-8-sig")))


# ---------------------------------------------------------------- profile
def blank_profile(name: str = "新模型", family: str | None = None) -> dict:
    """新配置：kv 默认 auto（不写，交给模型自带——各族默认不同）；别名用该族默认。"""
    info = family_info(family or "generic")
    params = {}
    for p in PARAMS:
        params[p["key"]] = p.get("default", "")
    params["kv"] = "auto"
    return {
        "name": name,
        "model": "",
        "alias": info.get("alias") or "qwen4",
        "params": params,
        "extra": {},          # 未被 PARAMS 覆盖的配置键原样保留
    }


def official_profile(name: str = "官方默认", family: str | None = None) -> dict:
    """全部回到官方默认：不指定 = 交给引擎（等价于只写 model/alias/port）。
    kv 按模型族取默认（Qwen4 保留原来的 nvfp4 保守起点；DeepSeek/ERNIE/Mistral 用 fp8；其余 fp16）。"""
    info = family_info(family or "generic")
    prof = blank_profile(name, family)
    for p in PARAMS:
        if p["key"] in ("port", "host", "gpu", "max-running"):
            continue
        prof["params"][p["key"]] = "auto" if p.get("auto") == "omit" else (
            p["default"] if p["kind"] == "switch" else "")
    # 保守起点：官方默认上下文 8192 太小，仍保留 131072 由用户自己确认
    prof["params"]["max-context"] = "131072"
    prof["params"]["kv"] = info.get("kv_reset") or info.get("kv_default") or "auto"
    return prof


def profile_from_config(cfg_path: Path, name: str) -> dict:
    """导入一份现有 basalt_config.json（含注释也行）。"""
    cfg = load_jsonc(cfg_path)
    prof = blank_profile(name)
    models = cfg.get("models") or []
    entry = models[0] if models else {}
    prof["model"] = str(entry.get("model") or "")
    prof["alias"] = str(entry.get("alias") or family_info(family_of(prof)).get("alias") or "qwen4")
    server = cfg.get("server") or {}
    known = set()
    for p in PARAMS:
        key, where = p["key"], p["where"]
        src = server if where == "server" else entry
        if key in src:
            v = src[key]
            if isinstance(v, bool):
                v = "on" if v else "off"
            elif isinstance(v, list):
                v = ",".join(str(x) for x in v)
            prof["params"][key] = str(v)
            known.add(key)
        elif where == "entry" and key in entry:
            known.add(key)
    # 未识别的键留作 extra（entry 与 engine 都收）
    extra = {k: v for k, v in entry.items() if k not in known and k not in ("model", "alias")}
    for k, v in (cfg.get("engine") or {}).items():
        extra.setdefault(k, v)
    prof["extra"] = extra
    return prof


def _coerce(p: dict, raw):
    kind = p["kind"]
    s = str(raw).strip()
    if p.get("key") == "kv-resident" and s.lower() == "host":
        return "host"                 # Mistral 5 Nano / Muse Glimmer：host 是合法取值，不能被 int() 吞掉
    if kind == "int":
        return int(s)
    if kind == "float":
        return float(s)
    if kind == "switch":
        return s.lower() in ("on", "yes", "1", "true")
    if kind == "list":
        parts = [x.strip() for x in re.split(r"[,，]", s) if x.strip()]
        return parts
    if kind == "str" and p["key"] in ("relaxed-drafting", "route-tail-skip", "route-prior"):
        if s.lower() in ("true", "yes", "on"):
            return True
        if s.lower() in ("false", "no", "off"):
            return False
        if re.fullmatch(r"\d+\.\d+", s):
            return float(s)
        if re.fullmatch(r"\d+", s):
            return int(s)
    if kind in ("combo", "str") and p["key"] in NUMERIC_COMBO:
        if re.fullmatch(r"-?\d+", s):
            return int(s)          # 引擎要的是数字，写字符串可能被当成无效值
        if re.fullmatch(r"-?\d+\.\d+", s):
            return float(s)
    return s


def build_config(prof: dict, models_dir: Path | None = None) -> dict:
    """profile → basalt serve 能直接吃的配置 dict。"""
    params = prof.get("params", {})
    entry: dict = {}
    server: dict = {"host": "127.0.0.1", "port": 8080}

    model = str(prof.get("model") or "").strip()
    if model:
        if models_dir and not Path(model).is_absolute():
            model = str(Path(models_dir) / model)
        entry["model"] = model
    entry["alias"] = (str(prof.get("alias") or "").strip()
                      or family_info(family_of(prof)).get("alias") or "qwen4")

    fam_key = family_of(prof)
    for p in PARAMS:
        key = p["key"]
        raw = params.get(key, "")
        s = "" if raw is None else str(raw).strip()
        if s == "" or key == "api-key" or p.get("where") == "cmdline":
            continue
        # 按模型族裁剪：该模型不适用的参数不写进配置（kv / drafter / kv-resident / spec 由 validate 报错让用户改，不静默丢）
        if fam_key != "generic" and key not in ("kv", "drafter", "kv-resident", "spec"):
            if not param_applicable(key, fam_key)[0]:
                continue
        dst = server if p["where"] == "server" else entry
        low = s.lower()
        if key == "kv-pool":
            if low in ("", "auto", "on", "true", "yes", "1"):
                continue                # 默认 true，不写
            if low in ("off", "false", "no", "0"):
                dst[key] = False        # 0.8.0 会拒绝；由校验提前拦下
            elif low == "full":
                dst[key] = "full"
            elif re.fullmatch(r"\d+", s):
                dst[key] = int(s)
            elif re.fullmatch(r"\d+[kKmM]", s):
                dst[key] = s
            continue
        if key == "adapter":
            if low in ("auto", "off", "关", "none"):
                continue
            if s[:1] in ("{", "["):
                try:
                    dst["adapter"] = json.loads(s)
                except Exception:
                    pass            # 非法 JSON 由 validate 报 error
            else:
                ap = Path(s)
                if not ap.is_absolute() and models_dir:
                    ap = Path(models_dir).parent / s
                dst["adapter"] = str(ap)
            continue
        if low == "auto":
            if p.get("auto") == "literal" or (key == "kv-resident" and fam_key == "museglimmer"):
                dst[key] = "auto"       # Muse Glimmer 的 auto 有意义：能放多少放显存，溢出才走主机 NUMA VMM
            continue                    # auto 且引擎不接受 → 不写，交给默认
        try:
            v = _coerce(p, raw)
        except (TypeError, ValueError):
            continue
        if p["kind"] == "switch":
            default_on = str(p.get("default", "off")).lower() in ("on", "true", "1", "yes")
            if bool(v) == default_on:
                continue               # 与官方默认一致不写：配置只留改动过的
            # 默认开的开关关掉 → 显式写 false；个别服务端选项引擎要字符串 "on"/"off"
            dst[key] = ("on" if v else "off") if p.get("as_str") else bool(v)
            continue
        dst[key] = v

    if str(params.get("api-key") or "").strip():
        server["_api_key"] = str(params["api-key"]).strip()   # 由启动器转成命令行参数

    for k, v in (prof.get("extra") or {}).items():
        entry.setdefault(k, v)

    return {"version": 2, "models": [entry], "server": server}


def write_run_config(prof: dict, run_dir: Path, models_dir: Path | None = None) -> Path:
    cfg = build_config(prof, models_dir)
    safe = "".join(ch for ch in prof.get("name", "profile") if ch not in '\\/:*?"<>|').strip() or "profile"
    out = run_dir / f"{safe}.json"
    save_json(out, cfg)
    return out


def api_key_of(prof: dict) -> str:
    return str((prof.get("params") or {}).get("api-key") or "").strip()


# ---------------------------------------------------------------- 校验
def free_ram_gib() -> float:
    """当前可用物理内存 GiB（Windows GlobalMemoryStatusEx）。"""
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return st.ullAvailPhys / (1024 ** 3)
    except Exception:
        pass
    return 0.0


def estimate_memory(prof: dict, card_gib: float = 12.0, models_dir: Path | None = None) -> dict:
    """把权重、KV、视觉分开估：显存放得下的进显存，剩下的进内存。
    权重与每 token KV 字节都按模型族取（DeepSeek fp8 920 B/位置、Hy4 14.6 KB fp16……），只是粗估。"""
    params = prof.get("params", {})
    fam = family_of(prof)
    info = FAMILIES.get(fam, FAMILIES["generic"])
    try:
        ctx = int(str(params.get("max-context") or 131072))
    except ValueError:
        ctx = 131072
    kv_type = str(params.get("kv") or "").strip().lower()
    if kv_type in ("", "auto"):
        kv_type = str(info.get("kv_default") or "fp16").lower()
    kv_table = info.get("kv_bytes") or {}
    per = kv_table.get(kv_type) or KV_BYTES_PER_TOKEN.get(kv_type, 8192)
    kv_gib = ctx * per / (1024 ** 3)
    try:
        slots = max(1, int(str(params.get("max-running") or 1)))
    except ValueError:
        slots = 1
    kp = str(params.get("kv-pool") or "on").strip()
    if kp.lower() == "full":
        kv_gib *= slots
    elif re.fullmatch(r"\d+[kKmM]?", kp):
        m = re.fullmatch(r"(\d+)([kKmM]?)", kp)
        n = int(m.group(1)) * ({"k": 1024, "m": 1024 ** 2, "": 1}[m.group(2).lower()])
        kv_gib = max(kv_gib, n * per / (1024 ** 3))
    vision = str(params.get("vision") or "off").strip().lower()
    vision_gib = 0.0 if vision in ("", "off") else 0.6
    model_file = model_path(prof, models_dir)
    try:
        size = model_file.stat().st_size if model_file.is_file() else 0
    except OSError:
        size = 0
    weights = estimate_weights_gib(prof.get("model", ""), fam, size)
    raw_reserve = str(params.get("vram-reserve-mib") or "").strip().lower()
    if raw_reserve in ("", "auto"):
        reserve = 0.7                                  # 模型自带约 700 MiB
    else:
        try:
            reserve = int(raw_reserve) / 1024
        except ValueError:
            reserve = 0.7
    room = max(0.0, card_gib - reserve - kv_gib - vision_gib)
    vram_weights = min(weights, room)
    ram_weights = max(0.0, weights - vram_weights)
    return {
        "weights": weights, "kv": kv_gib, "vision": vision_gib,
        "vram": vram_weights + kv_gib + vision_gib,
        "ram": ram_weights,
        "total": weights + kv_gib + vision_gib,
        "card": card_gib, "ctx": ctx, "slots": slots,
        "family": fam, "kv_type": kv_type,
    }


def model_path(prof: dict, models_dir: Path | None = None) -> Path:
    """模型路径：相对写法按「模型根目录」解析。"""
    raw = str(prof.get("model") or "").strip()
    p = Path(raw) if raw else Path(".")
    if p.is_absolute() or models_dir is None:
        return p
    return Path(models_dir) / p


def validate(prof: dict, settings: dict, card_gib: float = 12.0) -> list[tuple[str, str]]:
    """返回 [(level, message)]，level: error 阻止启动 / warn 只提示。

    settings 里的路径要已解析成绝对路径（启动器负责 resolve）。
    """
    out: list[tuple[str, str]] = []
    params = prof.get("params", {})

    models_dir = settings.get("models_dir")
    model = model_path(prof, Path(models_dir) if models_dir else None)
    if not str(prof.get("model") or "").strip():
        out.append(("error", "没有选择模型文件（.basalt）"))
    elif not model.is_file():
        out.append(("error", f"模型文件不存在：{model}"))

    engine_dir = Path(str(settings.get("engine_dir") or DEFAULT_ENGINE_DIR))
    exe = engine_dir / "bin" / "basalt.exe"
    if not exe.is_file():
        out.append(("error", f"引擎不存在：{exe}（到「部署环境」页一键下载安装）"))

    cuda_dir = str(settings.get("cuda_dir") or "").strip()
    if cuda_dir:
        cd = Path(cuda_dir)
        if not cd.is_dir():
            out.append(("warn", f"CUDA 运行时目录不存在：{cuda_dir}（缺 DLL 时引擎会静默退出 0xC0000135）"))
        elif not (any(cd.glob("cublas64*.dll")) and any(cd.glob("cublasLt64*.dll"))):
            out.append(("warn", f"CUDA 目录里没找到 cuBLAS 13（cublas64_13.dll / cublasLt64_13.dll）：{cuda_dir}；"
                                f"0.8.0 的 serve 不再需要 cudart，但缺 cuBLAS 会在首次计算时失败（到「部署环境」页安装 CUDA 13 运行时）"))

    fam = family_of(prof)
    info = FAMILIES.get(fam, FAMILIES["generic"])
    fam_label = info["label"]

    kv_raw = str(params.get("kv") or "").strip()
    kv = kv_raw.lower()
    kv_eff = kv if kv not in ("", "auto") else str(info.get("kv_default") or "").lower()
    kv_res_raw = str(params.get("kv-resident") or "").strip()
    kv_res = kv_res_raw.lower()

    # KV 量化：每个模型只接受自己的取值（0.12.0 schema：A model refuses another model's values）
    if kv_raw == "q4_0":
        out.append(("error", "0.8.0 已移除 Qwen4 的 kv=q4_0；请改用该模型支持的 KV 量化（Qwen4：nvfp4 / int8 / fp16 / k8v4 / k8v5）"))
    elif kv not in ("", "auto") and fam != "generic" and kv not in [x.lower() for x in info["kv"]]:
        out.append(("error", f"{fam_label} 的「KV 量化」不接受 {kv_raw}（可选：{' / '.join(info['kv'])}）；引擎会拒绝启动"))
    if kv == "k8v4" and kv_res not in ("", "0", "auto"):
        out.append(("error", "官方限制：k8v4 不能与「KV 常驻层」同时使用；请清空 KV 常驻层或换 KV 量化（k8v5 可流式，但每格固定单卡）"))
    if fam == "qwen38-27b" and kv == "nvfp4" and kv_res not in ("", "0", "auto"):
        out.append(("error", "官方限制：Qwen3.8-27B 的 kv=nvfp4 不能与「KV 常驻层」同时使用"))

    # KV 常驻层：各族规则不同 —— 数字 N / 只接受 host / host 或 auto / 不支持
    res_rule = info.get("resident", "number")
    if kv_res not in ("", "0", "auto"):
        if res_rule == "none" and fam != "generic":
            out.append(("error", f"{fam_label} 不支持「KV 常驻层」（kv-resident）；请留空或 auto"))
        elif res_rule == "host":
            if kv_res != "host":
                out.append(("error", "Mistral 5 Nano 的 KV 常驻层只接受 host（数字 N 与 auto 都会被拒绝）"))
        elif res_rule == "host-auto":
            if kv_res != "host":
                out.append(("error", "Muse Glimmer 1.5 的 KV 常驻层只接受 host 或 auto（数字 N 会被拒绝）"))
        else:
            try:
                rv = int(kv_res_raw)
            except ValueError:
                extra = "" if fam == "generic" else f"（{fam_label} 不支持 host）"
                out.append(("error", "KV 常驻层必须是整数（cells）或 auto" + extra
                            + "；0.12.0 的 host 仅 Mistral 5 Nano / Muse Glimmer 1.5 支持"))
            else:
                mn = int(info.get("resident_min") or 0)
                if mn and rv < mn:
                    out.append(("warn", f"官方要求 {fam_label} 的 KV 常驻层最小 {mn}；实测填更小引擎会静默钳到 {mn}（等价于填 {mn}）"))

    kv_disk = str(params.get("kv-disk") or "").strip()
    if kv_disk and kv_disk.lower() != "auto":
        if fam not in ("qwen4", "qwen38-fn", "generic"):
            out.append(("warn", f"0.12.0：KV 落盘仅 Qwen4 / Qwen3.8-Flash-Next 支持，当前 {fam_label} 可能忽略或拒绝"))
        if kv_eff and kv_eff not in ("int8", "fp16"):
            out.append(("warn", f"0.12.0：KV 落盘要求「KV 量化」= int8 或 fp16（当前 {kv_raw or 'auto'}），否则引擎会拒绝启动"))
        if not (kv_res_raw.isdigit() and int(kv_res_raw) >= 20480):
            out.append(("warn", "0.12.0：KV 落盘要求「KV 常驻层」明确填 ≥20480 的数字（不能 auto/0），否则引擎会拒绝启动"))
        try:
            slots = int(str(params.get("max-running") or 1))
        except ValueError:
            slots = 1
        if slots > 1:
            out.append(("warn", "0.12.0：KV 落盘只支持单个活动对话，建议把「并发槽位」设为 1"))

    ad_raw = str(params.get("adapter") or "").strip()
    if ad_raw and ad_raw.lower() not in ("auto", "off", "关", "none"):
        if ad_raw[:1] in ("{", "["):
            try:
                json.loads(ad_raw)
            except Exception:
                out.append(("error", "适配器（adapter）JSON 解析失败，请检查引号/逗号格式"))
        else:
            ap = Path(ad_raw)
            if not ap.is_absolute() and models_dir:
                ap = Path(str(models_dir)).parent / ad_raw
            if not ap.exists():
                out.append(("error", f"适配器文件/目录不存在：{ap}（0.12.0 的 LoRA / 控制向量文件）"))

    gpu = str(params.get("gpu") or "0").strip()
    mode = str(params.get("gpu-mode") or "").strip()
    multi = ("," in gpu) or gpu == "all"
    if multi and mode in ("", "auto"):
        out.append(("error", "选择了多卡但没填「多卡模式」，引擎会拒绝启动"))
    if mode not in ("", "auto") and not multi:
        out.append(("warn", "单卡时填了多卡模式，引擎会报错（多卡模式只允许配多卡）"))
    if mode == "tensor":
        out.append(("warn", f"0.12.0：gpu-mode=tensor 仅 Qwen4-35B-A3B / Mistral 5 Nano 的 2 张卡支持；"
                            f"当前 {fam_label} 可能被拒绝，请用 peer / split / pool"))

    dr = str(params.get("drafter") or "").strip()
    drl = dr.lower()
    dr_allowed = [x.lower() for x in (info.get("drafter") or [])] if fam != "generic" else ["dmtp", "dflash2", "mtp"]
    if drl not in ("", "auto"):
        if fam != "generic" and drl not in dr_allowed:
            if dr_allowed:
                out.append(("error", f"{fam_label} 的草稿器不接受 {dr}（可选：{' / '.join(info['drafter'])}）；请改回 auto 或换用可选值"))
            else:
                out.append(("error", f"{fam_label} 没有「草稿器」选项（引擎按 pack 自动选），请改回 auto"))
        if drl in ("dflash2", "dmtp") and mode == "split":
            out.append(("warn", "官方限制：dflash2/dmtp 不能用于分层多卡（split），请把「草稿器」改成 mtp 或 auto"))

    spec_raw = str(params.get("spec") or "").strip()
    if spec_raw and spec_raw.lower() != "auto":
        try:
            spec = int(spec_raw)
            sp_max = int(info.get("spec_max") or 8)
            if fam == "generic":
                if spec > 8:
                    out.append(("warn", "官方 Qwen4 默认投机窗口为 8；再大未必更快，草稿接受率可能下降，建议先用 auto/8"))
            elif spec > sp_max:
                hint = {"qwen38-27b": "（配 UBTree 草稿器才到 32）", "mistral5": "（Mistral 5 Nano 默认 4）",
                        "museglimmer": "（Muse Glimmer 默认 16）"}.get(fam, "")
                out.append(("warn", f"官方 {fam_label} 的投机窗口上限约 {sp_max}{hint}；再大未必更快、草稿接受率可能下降，建议先用 auto/{sp_max}"))
        except ValueError:
            out.append(("error", "投机窗口必须是整数（或 auto）"))

    # 按模型限定的参数（PARAM_MODELS）：设了非默认值但当前模型族不适用 → 明确提示
    for p in PARAMS:
        key = p["key"]
        if key == "drafter":                 # 上面已单独校验
            continue
        rule = PARAM_MODELS.get(key)
        if not rule:
            continue
        allowed, note = rule
        if fam == "generic" or fam in allowed:
            continue
        if not param_effective(p, params.get(key, "")):
            continue
        if fam == "deepseek41" and key.startswith(("rope-", "yarn-")):
            out.append(("error", f"DeepSeek-V4.1-Flash 明确拒绝 {key}（官方：Refused flags: --rope-*, --yarn-*），请清空该参数"))
        else:
            out.append(("warn", f"「{p['label']}（{key}）」{note}；当前模型是 {fam_label}，建议清空（留 auto）"))

    # 0.8.0：kv-pool 是下限（on/true/full/数字 token），off/false 已移除
    kv_pool = str(params.get("kv-pool") or "on").strip()
    kpl = kv_pool.lower()
    if kpl in ("off", "false", "0", "no"):
        out.append(("error", "0.8.0 已移除 KV 池关闭（off/false/--no-kv-pool）；请改成 on/auto（随对话伸缩）、full（整上下文预分配）或 token 数字（如 262144、300k）"))
    elif kpl not in ("", "auto", "on", "true", "yes", "1", "full") and not re.fullmatch(r"\d+[kKmM]?", kv_pool):
        out.append(("error", "KV 池取值应为 auto / on / full 或 token 数（整数，可带 k/M，如 300000、300k、1M）"))
    elif kpl == "full":
        try:
            slots = int(str(params.get("max-running") or 1))
        except ValueError:
            slots = 1
        if slots > 1:
            out.append(("warn", "KV 池=full 会为每个并发槽预分配整个 max-context 的 KV；多槽在 12 GB 卡上很可能放不下"))
    if kpl == "full" and kv_res_raw.lower() not in ("", "0", "auto"):
        out.append(("warn", "KV 池=full 与 KV 常驻层同时设置时语义冲突风险高（full 要求全部预分配在显存），建议二选一"))

    # 仅 Linux 的参数
    if os.name == "nt":
        startup = str(params.get("idle-sleep") or "").strip().lower()
        if startup and startup != "auto":
            out.append(("warn", "「闲置睡眠」仅 Linux 支持；Windows 上启动时只告警，不会生效（要释放显存请用「闲置卸载」）"))
        mcache = str(params.get("model-cache-mib") or "").strip().lower()
        if mcache and mcache != "auto":
            out.append(("warn", "「停放模型上限」仅多模型且仅 Linux；Windows 启动时会拒绝该设置，请留空/auto"))

    vision = str(params.get("vision") or "off").strip().lower()
    if vision not in ("", "off") and kv in ("k8v4", "k8v5"):
        out.append(("warn", "（本机经验，非官方限制）12 GB 卡上视觉与 k8v4/k8v5 同时开更吃显存，建议只留一个"))

    try:
        port = int(str(params.get("port") or 8080))
        if not (1 <= port <= 65535):
            out.append(("error", "端口超出范围"))
    except ValueError:
        out.append(("error", "端口必须是整数"))

    host = str(params.get("host") or "127.0.0.1")
    if host == "0.0.0.0" and not api_key_of(prof):
        out.append(("warn", "对外监听（0.0.0.0）却没设 API Key，同一网络内任何人都能调用"))

    est = estimate_memory(prof, card_gib, Path(models_dir) if models_dir else None)
    if est["vram"] > card_gib - 0.3:
        out.append(("warn", f"显存估算 {est['vram']:.1f} / {card_gib:.1f} GiB，几乎没余量"
                            f"（权重 {est['vram'] - est['kv'] - est['vision']:.1f} + KV {est['kv']:.1f}"
                            f" + 视觉 {est['vision']:.1f}）；想留余量就把上下文降到 32768"))
    free = free_ram_gib()
    if est["ram"] > 0 and free and est["ram"] > free - 1.0:
        out.append(("warn", f"要往内存里放 {est['ram']:.1f} GiB 专家，但当前只剩 {free:.1f} GiB 可用内存，"
                            f"启动会退到页面文件、速度会垮；先关掉占内存的程序"))
    return out
