# -*- coding: utf-8 -*-
"""BasaltDeck · 模型启动管理器 v1.1.0（签名 yzwyo）

独立于 StrataDeck：给 Basalt 0.7.3 用的启动器。
  * 部署环境：一键下载安装引擎（GitHub 发布）与 CUDA 13 运行时（PyPI 轮子）
  * 选模型 / 调运行参数（常用 + 高级两档，留空显示官方默认）/ 一键启停
  * 启动器关掉再开能接管仍在跑的服务并续读日志
  * 端口被占自动顺延
  * 模型下载：多连接 + 双网卡分担 + 断点续传 + sha256
  * 测速：短测（读 timings）+ 官方 basalt-bench
  * 路径一律相对启动器目录，整个文件夹搬走也能用

用法： python basalt_launcher.py            图形界面
      python basalt_launcher.py --selftest 不开界面自检
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

import bd_bench as B
import bd_config as C
import bd_download as D
import bd_env as ENV
import bd_monitor as M

FONT = "Microsoft YaHei UI"
MONO = ("Cascadia Mono", 10)


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE = app_dir()
SETTINGS_FILE = BASE / "settings.json"
PROFILES_FILE = BASE / "profiles.json"
RUN_DIR = BASE / "run"
LOG_DIR = RUN_DIR / "logs"
STATE_FILE = RUN_DIR / "launcher_state.json"

THEMES = {
    "dark": {"bg": "#121217", "card": "#1c1c23", "card2": "#242430", "field": "#2a2a35",
             "border": "#3a3a46", "accent": "#4f8cff", "accent_hover": "#3d7ae8",
             "text": "#ececf1", "muted": "#9b9ba7", "green": "#16a34a", "green_hover": "#15803d",
             "red": "#dc2626", "red_hover": "#b91c1c", "yellow": "#eab308",
             "log_bg": "#0d0d12", "log_text": "#c9d1d9", "log_border": "#22222c",
             "ghost": "#242430", "ghost_hover": "#2f2f3c"},
    "light": {"bg": "#f4f5f7", "card": "#ffffff", "card2": "#eef0f4", "field": "#f7f8fa",
              "border": "#d8dbe2", "accent": "#3b82f6", "accent_hover": "#2f6fe0",
              "text": "#1a1d24", "muted": "#6b7280", "green": "#16a34a", "green_hover": "#15803d",
              "red": "#dc2626", "red_hover": "#b91c1c", "yellow": "#ca8a04",
              "log_bg": "#fbfcfe", "log_text": "#24292f", "log_border": "#e2e5ea",
              "ghost": "#e9ecf1", "ghost_hover": "#dde1e7"},
}


def default_settings() -> dict:
    return {"engine_dir": C.DEFAULT_ENGINE_DIR, "cuda_dir": C.DEFAULT_CUDA_DIR,
            "models_dir": C.DEFAULT_MODELS_DIR, "theme": "dark", "show_adv": False,
            "selected_profile": "", "source": C.SOURCES[0][1], "conns": 24, "ifaces": []}


class Launcher(ctk.CTk):
    def __init__(self):
        # 建窗前先定外观：否则系统浅色下先按 Light 建好全部控件，再 apply_theme 切 Dark 会重绘一遍（实测 2.8 s）
        init_settings = {**default_settings(), **C.load_json(SETTINGS_FILE, {})}
        init_mode = str(init_settings.get("theme") or "dark")
        if init_mode not in THEMES:
            init_mode = "dark"
        ctk.set_appearance_mode("Dark" if init_mode == "dark" else "Light")
        super().__init__(fg_color=THEMES[init_mode]["bg"])
        self.settings = init_settings
        # 旧版存的绝对路径 → 相对启动器目录（跨盘算不出来就原样保留）
        for key in ("engine_dir", "cuda_dir", "models_dir"):
            if self.settings.get(key):
                self.settings[key] = C.rel_to_base(BASE, self.settings[key])
        self.mode = init_mode
        self.c = THEMES[self.mode]
        raw = C.load_json(PROFILES_FILE, {})
        self.profiles: list[dict] = raw.get("profiles") if isinstance(raw.get("profiles"), list) else []
        if not self.profiles:
            self.profiles = [C.blank_profile("默认配置")]

        self.q: queue.Queue = queue.Queue()
        self.pvar: dict[str, tk.StringVar] = {}
        self._params_cache: dict[str, str] = {}
        self._pw: dict[str, dict] = {}        # 参数控件登记：key → {widget, label, p}
        self._family = "generic"              # 当前模型族（按模型文件名识别）
        if not PROFILES_FILE.exists() and self._seed_from_existing():
            pass
        self.card_gib = float(self.settings.get("card_gib") or 12.0)
        try:
            gpus = M.gpu_stats()
            if gpus:
                self.card_gib = round(gpus[0]["total"] / 1024, 2)
                self.settings["card_gib"] = self.card_gib
        except Exception:
            pass
        self.running = False
        self.starting = False
        self.current_port = 0
        self.attached = False
        self.dl: D.Downloader | None = None
        self.bench: B.ShortBench | None = None
        self.tool: B.BenchTool | None = None
        self.repo_files: list[dict] = []
        self.releases: list[dict] = []
        self.env_busy = False
        self._gpu_text = ""
        self._health: dict | None = None
        self._stopped_at = 0.0
        self._stopping = False
        self._dead_since: float | None = None

        self.svc = M.ServiceManager(STATE_FILE, self.log_line)
        self._edit_idx = 0

        self._fonts()
        self._built = False
        self._build()
        self._built = True
        self._refresh_profiles()
        self._select_profile(self.settings.get("selected_profile") or self.profiles[0]["name"])
        self.apply_theme(self.mode)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(200, self._drain)
        self._adopt()
        if not self.running:
            self._set_running(False)

    # ------------------------------------------------------------- 字体
    def _fonts(self):
        self.f_title = ctk.CTkFont(family=FONT, size=20, weight="bold")
        self.f_sub = ctk.CTkFont(family=FONT, size=11)
        self.f_label = ctk.CTkFont(family=FONT, size=12)
        self.f_small = ctk.CTkFont(family=FONT, size=11)
        self.f_key = ctk.CTkFont(family=FONT, size=9)
        self.f_btn = ctk.CTkFont(family=FONT, size=14, weight="bold")
        self.f_mono = ctk.CTkFont(family=MONO[0], size=10)

    # ------------------------------------------------------------- 界面
    def _build(self):
        c = self.c
        self.title(f"BasaltDeck 模型启动管理器 v{C.VERSION} · 签名 {C.SIGNATURE}")
        self.geometry("1180x960")
        self.minsize(1100, 880)
        for ico in (BASE / "assets" / "basaltdeck.ico",
                    Path(getattr(sys, "_MEIPASS", BASE)) / "assets" / "basaltdeck.ico"):
            if ico.is_file():
                try:
                    self.iconbitmap(str(ico))
                    break
                except Exception:
                    pass

        # 顶栏
        header = ctk.CTkFrame(self, fg_color=c["card"], corner_radius=14)
        header.pack(fill="x", padx=16, pady=(14, 6))
        head = ctk.CTkFrame(header, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=10)

        box = ctk.CTkFrame(head, fg_color="transparent")
        box.pack(side="left")
        ctk.CTkLabel(box, text="BasaltDeck", font=self.f_title, text_color=c["text"]).pack(anchor="w")
        ctk.CTkLabel(box, text=f"选模型 · 调参 · 一键启停 · 下载 · 测速    v{C.VERSION} · 签名 {C.SIGNATURE}",
                     font=self.f_sub, text_color=c["muted"]).pack(anchor="w")

        ctrl = ctk.CTkFrame(head, fg_color="transparent")
        ctrl.pack(side="right")
        ctk.CTkLabel(ctrl, text="配置", font=self.f_label, text_color=c["muted"]).pack(side="left", padx=(0, 6))
        self.profile_cb = ctk.CTkComboBox(ctrl, values=[""], width=200, height=32, corner_radius=8,
                                          font=self.f_label, fg_color=c["field"], border_color=c["border"],
                                          button_color=c["accent"], text_color=c["text"],
                                          dropdown_fg_color=c["card2"], dropdown_text_color=c["text"],
                                          command=self._select_profile)
        self.profile_cb.pack(side="left", padx=(0, 8))
        self._ghost(ctrl, "新建", self.new_profile, 56).pack(side="left", padx=2)
        self._ghost(ctrl, "删除", self.del_profile, 56).pack(side="left", padx=2)
        ctk.CTkButton(ctrl, text="保存配置", width=86, height=32, corner_radius=8,
                      fg_color=c["accent"], hover_color=c["accent_hover"], text_color="#ffffff",
                      font=self.f_small, command=self.save_profile).pack(side="left", padx=(4, 0))

        # 四个 tab
        self.tabs = ctk.CTkTabview(self, fg_color=c["card"], corner_radius=14,
                                   segmented_button_fg_color=c["card2"],
                                   segmented_button_selected_color=c["accent"],
                                   segmented_button_selected_hover_color=c["accent_hover"],
                                   segmented_button_unselected_color=c["card2"],
                                   segmented_button_unselected_hover_color=c["ghost_hover"],
                                   text_color=c["text"], text_color_disabled=c["muted"])
        self.tabs.pack(fill="both", expand=True, padx=16, pady=6)
        self._build_tab_model(self.tabs.add("  模型与地址  "))
        self._build_tab_env(self.tabs.add("  部署环境  "))
        self._build_tab_params(self.tabs.add("  运行参数  "))
        self._build_tab_download(self.tabs.add("  模型下载  "))
        self._build_tab_bench(self.tabs.add("  测速  "))

        # 底栏
        foot = ctk.CTkFrame(self, fg_color=c["card"], corner_radius=14)
        foot.pack(fill="x", padx=16, pady=(6, 14))
        row = ctk.CTkFrame(foot, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(12, 6))

        self.start_btn = ctk.CTkButton(row, text="▶  启动", width=132, height=40, corner_radius=10,
                                       fg_color=c["green"], hover_color=c["green_hover"],
                                       text_color="#ffffff", font=self.f_btn, command=self.start)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.stop_btn = ctk.CTkButton(row, text="■  停止", width=132, height=40, corner_radius=10,
                                      fg_color=c["red"], hover_color=c["red_hover"],
                                      text_color="#ffffff", font=self.f_btn, command=self.stop,
                                      state="disabled")
        self.stop_btn.pack(side="left", padx=(0, 6))
        self.kill_btn = ctk.CTkButton(row, text="强制结束", width=86, height=40, corner_radius=10,
                                      fg_color=c["ghost"], hover_color=c["ghost_hover"],
                                      text_color=c["text"], font=self.f_small,
                                      command=self.force_stop, state="disabled")
        self.kill_btn.pack(side="left", padx=(0, 12))

        sbox = ctk.CTkFrame(row, fg_color="transparent")
        sbox.pack(side="left", fill="y")
        self.dot = ctk.CTkLabel(sbox, text="●", font=ctk.CTkFont(family=FONT, size=14),
                                text_color=c["muted"])
        self.dot.pack(side="left")
        self.status_var = tk.StringVar(value="未运行")
        ctk.CTkLabel(sbox, textvariable=self.status_var, font=self.f_label,
                     text_color=c["muted"]).pack(side="left", padx=(6, 0))

        self.gpu_var = tk.StringVar(value="")
        ctk.CTkLabel(row, textvariable=self.gpu_var, font=self.f_small,
                     text_color=c["muted"]).pack(side="right")

        self.theme_btns = {}
        tbox = ctk.CTkFrame(row, fg_color="transparent")
        tbox.pack(side="right", padx=(0, 14))
        ctk.CTkButton(tbox, text="清空日志", width=70, height=28, corner_radius=8, font=self.f_small,
                      fg_color=c["ghost"], hover_color=c["ghost_hover"], text_color=c["text"],
                      command=self.clear_log).pack(side="left", padx=(0, 10))
        for label, mode in (("深色", "dark"), ("浅色", "light")):
            b = ctk.CTkButton(tbox, text=label, width=52, height=28, corner_radius=8, font=self.f_small,
                              fg_color=c["accent"] if mode == self.mode else c["ghost"],
                              hover_color=c["accent_hover"] if mode == self.mode else c["ghost_hover"],
                              text_color="#ffffff" if mode == self.mode else c["text"],
                              command=lambda m=mode: self.apply_theme(m))
            b.pack(side="left", padx=3)
            self.theme_btns[mode] = b

        self.log_box = ctk.CTkTextbox(foot, height=170, fg_color=c["log_bg"], text_color=c["log_text"],
                                      corner_radius=10, border_width=1, border_color=c["log_border"],
                                      font=self.f_mono, wrap="none")
        self.log_box.pack(fill="x", padx=14, pady=(0, 12))
        self.log_box.configure(state="disabled")
        self._built = True

    def _ghost(self, master, text, cmd, width=90, height=32):
        c = self.c
        return ctk.CTkButton(master, text=text, width=width, height=height, corner_radius=8,
                             fg_color=c["ghost"], hover_color=c["ghost_hover"],
                             text_color=c["text"], font=self.f_small, command=cmd)

    def _row(self, parent, label, var, browse=None, width=300, row=0):
        c = self.c
        ctk.CTkLabel(parent, text=label, font=self.f_small, text_color=c["muted"],
                     width=110, anchor="w").grid(row=row, column=0, sticky="w", padx=(4, 8), pady=5)
        e = ctk.CTkEntry(parent, textvariable=var, height=32, width=width, corner_radius=8,
                         fg_color=c["field"], border_color=c["border"], text_color=c["text"],
                         font=self.f_small)
        e.grid(row=row, column=1, sticky="we", pady=5)
        if browse:
            ctk.CTkButton(parent, text="浏览…", width=62, height=32, corner_radius=8,
                          fg_color=c["ghost"], hover_color=c["ghost_hover"], text_color=c["text"],
                          font=self.f_small, command=browse).grid(row=row, column=2, padx=(6, 4), pady=5)
        return e

    # ------------------------------------------------------------- Tab1
    def _build_tab_model(self, parent):
        c = self.c
        wrap = ctk.CTkScrollableFrame(parent, fg_color=c["card"])
        wrap.pack(fill="both", expand=True, padx=6, pady=6)

        paths = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        paths.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(paths, text="引擎与环境", font=self.f_label,
                     text_color=c["text"]).grid(row=0, column=0, sticky="w", padx=10, pady=(10, 4))
        paths.grid_columnconfigure(1, weight=1)

        self.v_engine = tk.StringVar(value=self.settings.get("engine_dir", ""))
        self.v_cuda = tk.StringVar(value=self.settings.get("cuda_dir", ""))
        self.v_models_dir = tk.StringVar(value=self.settings.get("models_dir", ""))
        self._row(paths, "引擎目录", self.v_engine, lambda: self._pick_dir(self.v_engine), row=1)
        self._row(paths, "CUDA DLL 目录", self.v_cuda, lambda: self._pick_dir(self.v_cuda), row=2)
        self._row(paths, "模型根目录", self.v_models_dir, lambda: self._pick_dir(self.v_models_dir), row=3)
        ctk.CTkLabel(paths, text="路径都写相对启动器目录（如 engine、..\\models），换盘、搬文件夹不用改；缺引擎/CUDA 到「部署环境」页一键装",
                     font=self.f_small, text_color=c["muted"]).grid(row=4, column=0, columnspan=3,
                                                                    sticky="w", padx=10, pady=(0, 10))

        mdl = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        mdl.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(mdl, text="模型文件", font=self.f_label,
                     text_color=c["text"]).grid(row=0, column=0, sticky="w", padx=10, pady=(10, 4))
        mdl.grid_columnconfigure(1, weight=1)

        self.v_model = tk.StringVar(value="")
        self.v_alias = tk.StringVar(value="qwen4")
        self.v_api = tk.StringVar(value="")
        self.v_model.trace_add("write", lambda *_: self._schedule_family())
        self._row(mdl, "模型 .basalt", self.v_model, self._pick_model, width=340, row=1)
        self._row(mdl, "API 别名", self.v_alias, width=200, row=2)
        self._row(mdl, "API Key", self.v_api, width=240, row=3)
        ctk.CTkLabel(mdl, text="别名就是客户端请求里的 model 名；API Key 只走命令行，不写进配置文件",
                     font=self.f_small, text_color=c["muted"]).grid(row=4, column=0, columnspan=3,
                                                                    sticky="w", padx=10, pady=(0, 10))

        tools = ctk.CTkFrame(wrap, fg_color="transparent")
        tools.pack(fill="x")
        self._ghost(tools, "导入现有配置…", self.import_config, 130).pack(side="left", padx=4)
        self._ghost(tools, "校验配置", self.check_config, 96).pack(side="left", padx=4)
        self._ghost(tools, "打开控制台", self.open_console, 106).pack(side="left", padx=4)
        self._ghost(tools, "刷新网卡", self.refresh_ifaces, 96).pack(side="left", padx=4)

        self.model_info = ctk.CTkTextbox(wrap, height=150, fg_color=c["field"], text_color=c["text"],
                                         corner_radius=10, font=self.f_small, wrap="word")
        self.model_info.pack(fill="x", pady=10)
        self.model_info.configure(state="disabled")

    # ------------------------------------------------------------- Tab · 部署环境
    def _build_tab_env(self, parent):
        c = self.c
        wrap = ctk.CTkScrollableFrame(parent, fg_color=c["card"])
        wrap.pack(fill="both", expand=True, padx=6, pady=6)

        one = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        one.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(one, text="一键部署：先把跑起来需要的两样装好", font=self.f_label,
                     text_color=c["text"]).pack(anchor="w", padx=10, pady=(10, 2))
        ctk.CTkLabel(one, text="① 引擎（GitHub 发布的 windows-x64 包，直连慢会自动换镜像，多连接下载 + sha256 校验）\n"
                              "② CUDA 13 运行时（0.8.0 起 serve 需要 cublas64_13.dll / cublasLt64_13.dll，cudart 不再必需）",
                     font=self.f_small, text_color=c["muted"], justify="left").pack(anchor="w", padx=12)
        row = ctk.CTkFrame(one, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(6, 4))
        self.env_btn = ctk.CTkButton(row, text="一键部署", width=110, height=34, corner_radius=8,
                                     fg_color=c["green"], hover_color=c["green_hover"],
                                     text_color="#ffffff", font=self.f_btn, command=lambda: self.start_env("all"))
        self.env_btn.pack(side="left")
        self.eng_btn = ctk.CTkButton(row, text="只装引擎", width=100, height=34, corner_radius=8,
                                     fg_color=c["accent"], hover_color=c["accent_hover"],
                                     text_color="#ffffff", font=self.f_small, command=lambda: self.start_env("engine"))
        self.eng_btn.pack(side="left", padx=(8, 0))
        self.cuda_btn = ctk.CTkButton(row, text="只装 CUDA", width=100, height=34, corner_radius=8,
                                      fg_color=c["accent"], hover_color=c["accent_hover"],
                                      text_color="#ffffff", font=self.f_small, command=lambda: self.start_env("cuda"))
        self.cuda_btn.pack(side="left", padx=(8, 0))
        self.env_btns = [self.env_btn, self.eng_btn, self.cuda_btn]

        self.env_prog = ctk.CTkProgressBar(one, height=12, corner_radius=6,
                                           progress_color=c["accent"], fg_color=c["card"])
        self.env_prog.set(0)
        self.env_prog.pack(fill="x", padx=12, pady=(6, 2))
        self.env_var = tk.StringVar(value="未开始")
        ctk.CTkLabel(one, textvariable=self.env_var, font=self.f_small,
                     text_color=c["muted"]).pack(anchor="w", padx=12, pady=(0, 10))

        # 引擎
        eng = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        eng.pack(fill="x", pady=(0, 8))
        eng.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(eng, text="引擎版本", font=self.f_label, text_color=c["text"]).grid(
            row=0, column=0, sticky="w", padx=10, pady=(10, 2))
        self.rel_cb = ctk.CTkComboBox(eng, values=["（还没取列表）"], height=30, corner_radius=8,
                                      font=self.f_small, fg_color=c["field"], border_color=c["border"],
                                      button_color=c["accent"], text_color=c["text"],
                                      dropdown_fg_color=c["card"], dropdown_text_color=c["text"])
        self.rel_cb.grid(row=1, column=0, columnspan=3, sticky="we", padx=10, pady=4)
        self.rel_cb.set("（还没取列表）")
        r = ctk.CTkFrame(eng, fg_color="transparent")
        r.grid(row=2, column=0, columnspan=3, sticky="we", padx=10, pady=(2, 4))
        self._ghost(r, "获取版本列表", self.fetch_releases, 116, 30).pack(side="left")
        self.venv_btn = self._ghost(r, "修复依赖", self.repair_venv, 92, 30)
        self.venv_btn.pack(side="left", padx=(8, 0))
        self.rel_state = ctk.CTkLabel(r, text="点左边读取 GitHub 发布（需要能访问 api.github.com）",
                                      font=self.f_small, text_color=c["muted"])
        self.rel_state.pack(side="left", padx=10)
        self.eng_state = ctk.CTkLabel(eng, text="", font=self.f_small, text_color=c["muted"],
                                      anchor="w", justify="left")
        self.eng_state.grid(row=3, column=0, columnspan=3, sticky="we", padx=12, pady=(0, 10))

        # CUDA
        cuda = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        cuda.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(cuda, text="CUDA 13 运行时（PyPI 清华镜像取 nvidia-cuda-runtime / nvidia-cublas 轮子，只抽 DLL）",
                     font=self.f_label, text_color=c["text"]).pack(anchor="w", padx=10, pady=(10, 2))
        self.cuda_state = ctk.CTkLabel(cuda, text="", font=self.f_small, text_color=c["muted"],
                                       anchor="w", justify="left")
        self.cuda_state.pack(anchor="w", padx=12, pady=(0, 10))

        # 路径
        pth = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        pth.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(pth, text="安装位置（相对启动器目录，搬走整个文件夹也不用改）", font=self.f_label,
                     text_color=c["text"]).pack(anchor="w", padx=10, pady=(10, 2))
        self.env_paths_lbl = ctk.CTkLabel(pth, text="", font=self.f_small, text_color=c["muted"],
                                          anchor="w", justify="left")
        self.env_paths_lbl.pack(anchor="w", padx=12, pady=(0, 10))
        self.after(300, self._refresh_env_state)
        for var in (self.v_engine, self.v_cuda, self.v_models_dir):
            var.trace_add("write", lambda *_: self.after(250, self._refresh_env_state))

    def _env_paths(self) -> dict:
        def res(val, fallback):
            s = str(val or "").strip()
            return C.resolve(BASE, s or fallback)
        cuda = str(self.v_cuda.get() or "").strip()
        return {"engine_dir": res(self.v_engine.get(), C.DEFAULT_ENGINE_DIR),
                "cuda_dir": res(cuda, C.DEFAULT_CUDA_DIR) if cuda else Path(""),
                "models_dir": res(self.v_models_dir.get(), C.DEFAULT_MODELS_DIR)}

    def _refresh_env_state(self):
        if not hasattr(self, "eng_state"):
            return
        p = self._env_paths()
        e, cuda = p["engine_dir"], p["cuda_dir"]
        ok = ENV.engine_ok(e)
        ver = ENV.installed_engine_version(e) if ok else ""
        deps = []
        if ok:
            deps = ENV.venv_dep_problems(e) if ENV._venv_ok(e) else ["缺少 .venv"]
        if ok and deps:
            txt = (f"✓ 已安装{'（' + ver + '）' if ver else ''}　{e / 'bin' / 'basalt.exe'}\n"
                   f"⚠ .venv 依赖不符合引擎 pyproject.toml：{'；'.join(deps)}　→ 点「修复依赖」自动补齐")
            col = self.c["yellow"]
        elif ok:
            txt = f"✓ 已安装{'（' + ver + '）' if ver else ''}　{e / 'bin' / 'basalt.exe'}"
            col = self.c["green"]
        else:
            txt = f"✗ 未安装　{e / 'bin' / 'basalt.exe'}"
            col = self.c["red"]
        self.eng_state.configure(text=txt, text_color=col)
        dlls = len(list(cuda.glob("*64_13.dll"))) if str(cuda) else 0
        self.cuda_state.configure(
            text=(f"✓ 已有 {dlls} 个 CUDA 13 DLL　{cuda}" if dlls
                  else f"✗ 缺 DLL　{cuda or '（未设置目录）'}"),
            text_color=self.c["green"] if dlls else self.c["red"])
        self.env_paths_lbl.configure(
            text=f"引擎：{self.v_engine.get() or C.DEFAULT_ENGINE_DIR}　→　{e}\n"
                 f"CUDA：{self.v_cuda.get() or C.DEFAULT_CUDA_DIR}　→　{cuda}\n"
                 f"模型：{self.v_models_dir.get() or C.DEFAULT_MODELS_DIR}　→　{p['models_dir']}")

    def _selected_release(self) -> dict | None:
        label = self.rel_cb.get()
        for r in self.releases:
            if f"{r['tag']}  {r['published']}" == label:
                return r
        return self.releases[0] if self.releases else None

    def fetch_releases(self):
        if self.env_busy:
            return
        self.rel_state.configure(text="读取 GitHub 发布…")
        threading.Thread(target=self._releases_worker, daemon=True).start()

    def _releases_worker(self):
        try:
            self.q.put(("releases", ENV.list_releases(8)))
        except Exception as e:
            self.q.put(("env_log", f"[环境] 读取发布失败：{type(e).__name__} {e}"))

    def _fill_releases(self, rels: list[dict]):
        self.releases = rels
        labels = [f"{r['tag']}  {r['published']}" for r in rels]
        self.rel_cb.configure(values=labels or ["（没有可用的 windows 版本）"])
        if labels:
            self.rel_cb.set(labels[0])
        self.rel_state.configure(text=f"共 {len(rels)} 个版本，默认最新")
        pending = getattr(self, "_pending_env", "")
        if pending:
            self._pending_env = ""
            self.after(100, lambda k=pending: self.start_env(k))

    def _engine_install_target(self) -> tuple[Path, Path | None]:
        """所选版本的安装目录（引擎父目录/资产名）与旧引擎目录（用于复用 venv）。"""
        p = self._env_paths()
        cur = p["engine_dir"]
        rel = self._selected_release()
        asset = ENV.pick_windows_asset(rel) if rel else None
        if not asset:
            return cur, None
        dest = cur.parent / ENV.engine_folder_name(asset)
        old = cur if (cur.resolve() != dest.resolve() and ENV.engine_ok(cur)) else None
        return dest, old

    def repair_venv(self):
        """按引擎 pyproject.toml 校验并补齐 .venv 依赖（如 0.11.0 需要 pillow 13.0.0）。"""
        if self.env_busy:
            messagebox.showinfo("提示", "已经有一个部署任务在跑")
            return
        e = self._env_paths()["engine_dir"]
        if not ENV.engine_ok(e):
            messagebox.showwarning("提示", f"先安装引擎：{e / 'bin' / 'basalt.exe'}")
            return
        if not (ENV.venv_dep_problems(e) if ENV._venv_ok(e) else ["缺少 .venv"]):
            messagebox.showinfo("依赖一致", ".venv 已安装的包版本与引擎 pyproject.toml 一致，无需修复")
            return
        self.env_busy = True
        for b in list(getattr(self, "env_btns", [])) + [self.venv_btn]:
            b.configure(state="disabled")
        self.env_var.set("检查并补齐 .venv 依赖…")

        def work():
            try:
                ok = ENV.repair_engine_venv(e, self.log_line)
            except Exception as ex:
                self.log_line(f"[环境] 依赖修复异常：{type(ex).__name__}: {ex}")
                ok = False
            self.q.put(("venv_repair", ok))

        self.log_line(f"\n=== 校验 .venv 依赖：{e} ===")
        threading.Thread(target=work, daemon=True).start()

    def start_env(self, kind: str):
        if self.env_busy:
            messagebox.showinfo("提示", "已经有一个部署任务在跑")
            return
        if kind in ("engine", "all") and not self.releases:
            self._pending_env = kind                    # 取到版本列表后自动接着装
            self.env_var.set("先读取引擎版本列表…")
            self.fetch_releases()
            return
        if kind in ("engine", "all"):
            dest, _old = self._engine_install_target()
            if ENV.engine_ok(dest):
                if not messagebox.askyesno("已有该版本引擎", f"{dest} 里已有 bin/basalt.exe。\n"
                                                            f"继续会把该目录改名备份后重装，确定吗？"):
                    return
        self.env_busy = True
        for b in self.env_btns:
            b.configure(state="disabled")
        self.env_prog.set(0)
        self.env_var.set("准备中…")
        self.log_line(f"\n=== 部署 {kind} ===")
        threading.Thread(target=self._env_worker, args=(kind,), daemon=True).start()

    def _env_worker(self, kind: str):
        p = self._env_paths()
        log = self.log_line
        prog = lambda d, t, s: self.q.put(("env_prog", (d, t, s)))
        ifaces = [ip for var, ip in getattr(self, "iface_vars", []) if var.get() == "on"]
        conns = int(self.v_conns.get() or 12) if str(self.v_conns.get()).isdigit() else 12
        self._env_new_engine = None
        try:
            if kind in ("engine", "all"):
                rel = self._selected_release()
                asset = ENV.pick_windows_asset(rel) if rel else None
                if not asset:
                    raise RuntimeError("没有可用的 windows-x64 资产，先「获取版本列表」")
                dest, old_engine = self._engine_install_target()
                log(f"[引擎] 安装目标：{ENV.engine_folder_name(asset)}")
                ENV.install_engine(asset, dest, log, prog, conns, ifaces, venv_from=old_engine)
                self._env_new_engine = dest
            if kind in ("cuda", "all"):
                ENV.install_cuda(p["cuda_dir"], log, prog, conns, ifaces)
            self.q.put(("env_done", {"kind": kind, "error": ""}))
        except Exception as e:
            self.q.put(("env_done", {"kind": kind, "error": f"{type(e).__name__}: {e}"}))

    def _on_env_done(self, payload: dict):
        self.env_busy = False
        for b in self.env_btns:
            b.configure(state="normal")
        if payload.get("error"):
            self.env_var.set(f"失败：{payload['error']}")
            self.log_line(f"[环境] 失败：{payload['error']}")
            self._refresh_env_state()
            return
        p = self._env_paths()
        new_eng = getattr(self, "_env_new_engine", None)
        if new_eng:
            self.settings["engine_dir"] = C.rel_to_base(BASE, new_eng)
            self._env_new_engine = None
        else:
            self.settings["engine_dir"] = C.rel_to_base(BASE, p["engine_dir"])
        self.settings["cuda_dir"] = C.rel_to_base(BASE, p["cuda_dir"])
        self.v_engine.set(self.settings["engine_dir"])
        self.v_cuda.set(self.settings["cuda_dir"])
        self.settings["models_dir"] = C.rel_to_base(BASE, p["models_dir"])
        self.v_models_dir.set(self.settings["models_dir"])
        C.save_json(SETTINGS_FILE, self.settings)
        self.env_var.set("完成，可以直接点「▶ 启动」")
        self.env_prog.set(1.0)
        self._refresh_env_state()
        self.log_line("[环境] 部署完成，路径已写回（相对启动器目录）")

    # ------------------------------------------------------------- Tab · 运行参数
    def _build_tab_params(self, parent):
        c = self.c
        top = ctk.CTkFrame(parent, fg_color=c["card2"], corner_radius=10)
        top.pack(fill="x", padx=6, pady=(6, 8))
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=12, pady=8)
        self.mem_var = tk.StringVar(value="显存估算：--")
        ctk.CTkLabel(left, textvariable=self.mem_var, font=self.f_label,
                     text_color=c["text"]).pack(anchor="w")
        self.family_var = tk.StringVar(value=C.family_summary(self._family))
        ctk.CTkLabel(left, textvariable=self.family_var, font=self.f_small,
                     text_color=c["accent"], anchor="w", justify="left",
                     wraplength=820).pack(anchor="w")
        ctk.CTkLabel(left, text="留空/auto = 不写进配置，交给引擎按机器自己定；中文名下方小字是官方参数名（配置键），悬停看默认与说明；选项与提示随当前模型族变化",
                     font=self.f_small, text_color=c["muted"]).pack(anchor="w")

        right = ctk.CTkFrame(top, fg_color="transparent")
        right.pack(side="right", padx=10, pady=8)
        self.adv_var = tk.StringVar(value="on" if self.settings.get("show_adv") else "off")
        self.adv_sw = ctk.CTkSwitch(right, text="高级参数", variable=self.adv_var, onvalue="on",
                                    offvalue="off", font=self.f_small, text_color=c["text"],
                                    progress_color=c["accent"], fg_color=c["border"],
                                    command=self._toggle_adv)
        self.adv_sw.pack(side="left", padx=(0, 10))
        self._ghost(right, "官方默认", self.reset_official, 86, 30).pack(side="left", padx=3)
        self._ghost(right, "校验", self.check_config, 70, 30).pack(side="left", padx=3)

        scroll = ctk.CTkScrollableFrame(parent, fg_color=c["card"])
        scroll.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        self.adv_frames = []
        self._adv_specs = []
        self._adv_built = False
        self._pw = {}
        show_adv = self.settings.get("show_adv") is True
        for gkey, gname in C.GROUPS.items():
            items = [p for p in C.PARAMS if p["group"] == gkey]
            if not items:
                continue
            common = [p for p in items if not p.get("adv")]
            adv = [p for p in items if p.get("adv")]
            frame = ctk.CTkFrame(scroll, fg_color=c["card2"], corner_radius=10)
            frame.pack(fill="x", pady=(0, 10))
            frame.grid_columnconfigure(1, weight=1)
            frame.grid_columnconfigure(3, weight=1)
            ctk.CTkLabel(frame, text=f"{gname}   常用 {len(common)} · 高级 {len(adv)}", font=self.f_label,
                         text_color=c["accent"]).grid(row=0, column=0, columnspan=4,
                                                      sticky="w", padx=10, pady=(8, 2))
            r = 1
            for i, p in enumerate(common):
                rr, col = divmod(i, 2)
                self._param_cell(frame, p, row=r + rr, col=col * 2)
            r += (len(common) + 1) // 2
            if adv:
                advf = ctk.CTkFrame(frame, fg_color="transparent")
                advf.grid(row=r, column=0, columnspan=4, sticky="we", padx=0, pady=(0, 4))
                advf.grid_columnconfigure(1, weight=1)
                advf.grid_columnconfigure(3, weight=1)
                if not show_adv:
                    advf.grid_remove()
                self.adv_frames.append(advf)
                self._adv_specs.append((advf, adv))
        if show_adv:
            # 高级参数 136 项控件较多：必须等首屏窗口完成显示后再建，
            # 60ms 会在窗口首次 map 前抢事件循环、把「窗口出现」拖慢约 2.2 秒
            self._adv_job = self.after(700, self._build_adv)

    def _build_adv(self):
        """首次需要时再创建高级参数控件（延迟到窗口显示后，启动不卡）。"""
        if getattr(self, "_adv_built", False):
            return
        job = getattr(self, "_adv_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._adv_job = None
        self._adv_built = True
        show = self.adv_var.get() == "on"
        for advf, items in getattr(self, "_adv_specs", []):
            for i, p in enumerate(items):
                rr, col = divmod(i, 2)
                self._param_cell(advf, p, row=rr, col=col * 2)
            if show:
                advf.grid()
            else:
                advf.grid_remove()
        self._adv_specs = []

    def _toggle_adv(self):
        show = self.adv_var.get() == "on"
        self.settings["show_adv"] = show
        C.save_json(SETTINGS_FILE, self.settings)
        if show and not getattr(self, "_adv_built", False):
            self._build_adv()
        for f in getattr(self, "adv_frames", []):
            if show:
                f.grid()
            else:
                f.grid_remove()

    def reset_official(self):
        model = self.v_model.get().strip()
        fam = C.family_key_of(model)
        prof = C.official_profile(self.profile_cb.get().strip() or "官方默认", fam)
        prof["model"] = model
        prof["alias"] = self.v_alias.get().strip() or C.family_info(fam).get("alias") or "qwen4"
        prof["extra"] = {}
        idx = self._edit_idx
        if 0 <= idx < len(self.profiles):
            prof["name"] = self.profiles[idx]["name"]
            self.profiles[idx] = prof
        self._apply_profile(prof)
        self.save_profiles()
        self.log_line(f"[参数] 已按「{C.family_info(fam)['label']}」恢复官方默认（留空 = 交给引擎；上下文仍保留当前值）")

    def _norm_value(self, p, val) -> str:
        """把配置里的值规整成界面显示值（按当前模型族：族不支持的值回落到该族默认）。"""
        return C.normalize_value(p, val, getattr(self, "_family", "generic"))

    def _schedule_family(self):
        """模型路径编辑后防抖刷新模型族（避免每敲一个字就切一次选项）。"""
        job = getattr(self, "_family_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._family_job = self.after(350, self._on_model_edit)

    def _on_model_edit(self):
        self._family_job = None
        try:
            self._describe_model()
        except Exception:
            pass

    def _family_tip(self, p: dict, fam: str) -> str:
        official = p.get("official") or ""
        help_text = p.get("help") or ""
        tip = (f"官方默认：{official}    " if official else "") + help_text
        ok, note = C.param_applicable(p["key"], fam)
        if note:
            label = C.family_info(fam)["label"]
            tip += f"\n【当前模型族：{label}】{'' if ok else '不适用 —— '}{note}"
        return tip

    def _style_param(self, key: str, rec: dict, fam: str) -> str:
        """按模型族调一个参数格：裁剪下拉候选、切换占位、重绑悬停、标注不适用。返回提示日志。"""
        c = self.c
        p = rec["p"]
        w = rec["widget"]
        ok, note = C.param_applicable(key, fam)
        try:
            rec["label"].configure(text=p["label"] if ok else f"{p['label']}（不适用）",
                                   text_color=c["text"] if ok else c["muted"])
        except Exception:
            pass
        msg = ""
        if p.get("kind") == "combo":
            choices = C.param_choices(p, fam)
            try:
                w.configure(values=choices)
            except Exception:
                pass
            var = self.pvar.get(key)
            if var is not None and var.get() not in choices:
                old = var.get()
                nv = C.normalize_value(p, old, fam)
                var.set(nv)
                msg = f"[模型族] {C.family_info(fam)['label']}：{key}={old} 不适用，已改为 {nv}"
        elif p.get("kind") != "switch":
            try:
                w.configure(placeholder_text=C.placeholder_for(key, fam))
            except Exception:
                pass
        tip = self._family_tip(p, fam)
        if tip:
            try:
                w.bind("<Enter>", lambda e, t=tip: self._tip(t))
                w.bind("<Leave>", lambda e: self._tip(""))
            except Exception:
                pass
        return msg

    def _resolve_alias(self, alias: str, fam: str) -> str:
        """别名自动跟随模型族：空值，或还是某个族的默认别名（如通用 qwen4）时，改成当前族的默认；
        用户自己起的自定义别名不动；模型族认不出（generic）时也不动。"""
        info = C.FAMILIES.get(fam, C.FAMILIES["generic"])
        target = info.get("alias") or "qwen4"
        cur = str(alias or "").strip()
        if fam == "generic":
            return cur or target
        defaults = {str(v.get("alias") or "").lower() for v in C.FAMILIES.values()}
        if not cur or (cur.lower() in defaults and cur.lower() != target.lower()):
            return target
        return cur

    def _apply_family(self):
        """按当前模型文件识别模型族：参数页的下拉选项、占位与「不适用」标注跟着变。"""
        fam = C.family_key_of(self.v_model.get().strip())
        changed = fam != getattr(self, "_family", None)
        self._family = fam
        try:
            self.family_var.set(C.family_summary(fam))
        except Exception:
            pass
        msgs = []
        for key, rec in list(getattr(self, "_pw", {}).items()):
            try:
                m = self._style_param(key, rec, fam)
                if m:
                    msgs.append(m)
            except Exception:
                pass
        if changed:
            self.log_line(f"[模型族] {C.family_info(fam)['label']}")
            if hasattr(self, "v_alias"):
                old = self.v_alias.get().strip()
                new = self._resolve_alias(old, fam)
                if new != old:
                    self.v_alias.set(new)
                    self.log_line(f"[模型族] API 别名 {old or '（空）'} → {new}（可手动改；自定义别名不会被覆盖）")
        for m in dict.fromkeys(msgs):
            self.log_line(m)
        if hasattr(self, "mem_var"):
            self._schedule_mem()

    def _param_cell(self, parent, p, row, col):
        c = self.c
        key = p["key"]
        fam = getattr(self, "_family", "generic")
        init = self._params_cache.get(key)
        if init is None:
            init = C.normalize_value(p, p.get("default", ""), fam)
        var = tk.StringVar(value=init)
        self.pvar[key] = var
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=row, column=col, sticky="w", padx=(10, 4), pady=3)
        lbl = ctk.CTkLabel(box, text=p["label"], font=self.f_small, text_color=c["text"],
                           anchor="w", height=16)
        lbl.pack(anchor="w")
        ctk.CTkLabel(box, text=key, font=self.f_key, text_color=c["muted"],
                     anchor="w", height=13).pack(anchor="w")
        if p["kind"] == "combo":
            w = ctk.CTkComboBox(parent, values=C.param_choices(p, fam) or [""], variable=var,
                                height=30, corner_radius=8, font=self.f_small,
                                fg_color=c["field"], border_color=c["border"],
                                button_color=c["accent"], text_color=c["text"],
                                dropdown_fg_color=c["card"], dropdown_text_color=c["text"])
        elif p["kind"] == "switch":
            w = ctk.CTkSwitch(parent, text="", variable=var, onvalue="on", offvalue="off",
                              width=46, progress_color=c["accent"], fg_color=c["border"],
                              button_color="#ffffff", font=self.f_small)
        else:
            ph = C.placeholder_for(key, fam)
            w = ctk.CTkEntry(parent, textvariable=var, height=30, corner_radius=8, font=self.f_small,
                             placeholder_text=ph,
                             fg_color=c["field"], border_color=c["border"], text_color=c["text"])
        w.grid(row=row, column=col + 1, sticky="we", padx=(0, 14), pady=4)
        self._pw[key] = {"widget": w, "label": lbl, "p": p}
        self._style_param(key, self._pw[key], fam)
        var.trace_add("write", lambda *_: self._schedule_mem())

    def _tip(self, text: str):
        if not hasattr(self, "tip_label"):
            self.tip_label = ctk.CTkLabel(self, text="", font=self.f_small, text_color=self.c["muted"],
                                          fg_color=self.c["card2"], corner_radius=6)
        if text:
            self.tip_label.configure(text=text)
            self.tip_label.place(relx=0.5, rely=0.985, anchor="s")
        else:
            self.tip_label.place_forget()

    # ------------------------------------------------------------- Tab3
    def _build_tab_download(self, parent):
        c = self.c
        wrap = ctk.CTkScrollableFrame(parent, fg_color=c["card"])
        wrap.pack(fill="both", expand=True, padx=6, pady=6)

        src = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        src.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(src, text="下载源", font=self.f_label,
                     text_color=c["text"]).grid(row=0, column=0, sticky="w", padx=10, pady=(10, 4))
        src.grid_columnconfigure(1, weight=1)
        self.v_source = tk.StringVar(value=C.SOURCES[0][0])
        self.source_cb = ctk.CTkComboBox(src, values=[s[0] for s in C.SOURCES], variable=self.v_source,
                                         height=30, corner_radius=8, font=self.f_small,
                                         fg_color=c["field"], border_color=c["border"],
                                         button_color=c["accent"], text_color=c["text"],
                                         dropdown_fg_color=c["card"], dropdown_text_color=c["text"],
                                         command=lambda _: self._sync_source())
        self.source_cb.grid(row=1, column=1, sticky="we", padx=(0, 10), pady=4)
        self.source_cb.set(self._source_label(self.settings.get("source")))

        self.v_repo = tk.StringVar(value=C.MODEL_PRESETS[0][1])
        repo_row = ctk.CTkFrame(src, fg_color="transparent")
        repo_row.grid(row=2, column=0, columnspan=3, sticky="we", padx=(4, 10), pady=5)
        ctk.CTkLabel(repo_row, text="仓库", font=self.f_small, text_color=c["muted"],
                     width=110, anchor="w").pack(side="left", padx=(0, 8))
        self.repo_entry = ctk.CTkEntry(repo_row, textvariable=self.v_repo, height=32, corner_radius=8,
                                       fg_color=c["field"], border_color=c["border"],
                                       text_color=c["text"], font=self.f_small)
        self.repo_entry.pack(side="left", fill="x", expand=True)
        self.repo_btn = ctk.CTkButton(repo_row, text="仓库 ▾", width=78, height=32, corner_radius=8,
                                      fg_color=c["ghost"], hover_color=c["ghost_hover"],
                                      text_color=c["text"], font=self.f_small,
                                      command=self._show_repo_menu)
        self.repo_btn.pack(side="left", padx=(6, 0))
        self.v_repo.trace_add("write", lambda *_: setattr(self, "file_pick_hint", ""))
        self.preset_cb = ctk.CTkComboBox(src, values=[p[0] for p in C.MODEL_PRESETS], height=30,
                                         corner_radius=8, font=self.f_small, fg_color=c["field"],
                                         border_color=c["border"], button_color=c["accent"],
                                         text_color=c["text"], dropdown_fg_color=c["card"],
                                         dropdown_text_color=c["text"],
                                         command=self._pick_preset)
        self.preset_cb.set(C.MODEL_PRESETS[0][0])
        self.preset_cb.grid(row=3, column=1, sticky="we", padx=(0, 10), pady=4)
        ctk.CTkLabel(src, text="预设", font=self.f_small, text_color=c["muted"],
                     width=110, anchor="w").grid(row=3, column=0, sticky="w", padx=(10, 8))

        bar = ctk.CTkFrame(src, fg_color="transparent")
        bar.grid(row=4, column=0, columnspan=3, sticky="we", padx=10, pady=(4, 10))
        self._ghost(bar, "刷新文件列表", self.list_files, 116, 30).pack(side="left", padx=(0, 6))
        self.dl_btn = ctk.CTkButton(bar, text="开始下载", width=110, height=30, corner_radius=8,
                                    fg_color=c["green"], hover_color=c["green_hover"],
                                    text_color="#ffffff", font=self.f_small, command=self.start_download)
        self.dl_btn.pack(side="left", padx=4)
        self.pause_btn = ctk.CTkButton(bar, text="暂停", width=76, height=30, corner_radius=8,
                                       fg_color=c["ghost"], hover_color=c["ghost_hover"],
                                       text_color=c["text"], font=self.f_small,
                                       command=self.toggle_pause, state="disabled")
        self.pause_btn.pack(side="left", padx=4)
        self.cancel_btn = ctk.CTkButton(bar, text="取消", width=76, height=30, corner_radius=8,
                                        fg_color=c["ghost"], hover_color=c["ghost_hover"],
                                        text_color=c["text"], font=self.f_small,
                                        command=self.cancel_download, state="disabled")
        self.cancel_btn.pack(side="left", padx=4)

        files = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        files.pack(fill="both", expand=True, pady=(0, 8))
        ctk.CTkLabel(files, text="仓库文件（单选）", font=self.f_label,
                     text_color=c["text"]).pack(anchor="w", padx=10, pady=(10, 4))
        self.file_list = tk.Listbox(files, height=6, bg=c["field"], fg=c["text"],
                                    selectbackground=c["accent"], selectforeground="#ffffff",
                                    borderwidth=0, highlightthickness=0, font=self.f_small,
                                    activestyle="none")
        self.file_list.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        opt = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        opt.pack(fill="x", pady=(0, 8))
        opt.grid_columnconfigure(1, weight=1)
        self.v_conns = tk.StringVar(value=str(self.settings.get("conns") or 24))
        self.v_dest_dir = tk.StringVar(value=self.settings.get("models_dir", ""))
        self._row(opt, "连接数", self.v_conns, width=90, row=0)
        self._row(opt, "保存目录", self.v_dest_dir, lambda: self._pick_dir(self.v_dest_dir), row=1)
        self.iface_box = ctk.CTkFrame(opt, fg_color="transparent")
        self.iface_box.grid(row=2, column=0, columnspan=3, sticky="we", padx=10, pady=(2, 8))
        ctk.CTkLabel(self.iface_box, text="绑定网卡（不选=系统默认路由）", font=self.f_small,
                     text_color=c["muted"]).pack(side="left", padx=(0, 8))
        self.iface_vars: list[tuple[tk.StringVar, str]] = []

        prog = ctk.CTkFrame(wrap, fg_color="transparent")
        prog.pack(fill="x")
        self.dl_bar = ctk.CTkProgressBar(prog, height=14, corner_radius=7,
                                         progress_color=c["accent"], fg_color=c["card2"])
        self.dl_bar.set(0)
        self.dl_bar.pack(fill="x", padx=2)
        self.dl_var = tk.StringVar(value="未开始")
        ctk.CTkLabel(prog, textvariable=self.dl_var, font=self.f_small,
                     text_color=c["muted"]).pack(anchor="w", padx=2, pady=(4, 0))
        # 窗口显示后再填网卡框（GetAdaptersAddresses 仅几毫秒，不占建窗路径）
        self.after(250, lambda: self.refresh_ifaces() if self.winfo_exists() else None)

    # ------------------------------------------------------------- Tab4
    def _build_tab_bench(self, parent):
        c = self.c
        wrap = ctk.CTkScrollableFrame(parent, fg_color=c["card"])
        wrap.pack(fill="both", expand=True, padx=6, pady=6)

        box = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        box.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(box, text="短测（走 /v1/chat/completions，读引擎自报 timings）",
                     font=self.f_label, text_color=c["text"]).pack(anchor="w", padx=10, pady=(10, 4))
        self.v_prompt = tk.StringVar(value="写一段 400 字左右的中文说明，介绍固态硬盘为什么比机械硬盘快，不要用列表。")
        ctk.CTkEntry(box, textvariable=self.v_prompt, height=32, corner_radius=8, font=self.f_small,
                     fg_color=c["field"], border_color=c["border"], text_color=c["text"]
                     ).pack(fill="x", padx=10, pady=4)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(2, 10))
        self.v_max_tokens = tk.StringVar(value="600")
        self.v_runs = tk.StringVar(value="2")
        for label, var, w in (("max_tokens", self.v_max_tokens, 80), ("次数", self.v_runs, 60)):
            ctk.CTkLabel(row, text=label, font=self.f_small, text_color=c["muted"]).pack(side="left", padx=(0, 4))
            ctk.CTkEntry(row, textvariable=var, width=w, height=30, corner_radius=8, font=self.f_small,
                         fg_color=c["field"], border_color=c["border"], text_color=c["text"]
                         ).pack(side="left", padx=(0, 12))
        self.bench_btn = ctk.CTkButton(row, text="开始短测", width=100, height=30, corner_radius=8,
                                       fg_color=c["accent"], hover_color=c["accent_hover"],
                                       text_color="#ffffff", font=self.f_small, command=self.run_short_bench)
        self.bench_btn.pack(side="left")

        tool = ctk.CTkFrame(wrap, fg_color=c["card2"], corner_radius=10)
        tool.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(tool, text="官方 basalt-bench（原始输出直接显示）", font=self.f_label,
                     text_color=c["text"]).pack(anchor="w", padx=10, pady=(10, 4))
        r2 = ctk.CTkFrame(tool, fg_color="transparent")
        r2.pack(fill="x", padx=10, pady=(2, 10))
        self.v_depths = tk.StringVar(value="16384,32768,131072")
        self.v_fixtures = tk.StringVar(value="conv,struct,prose")
        for label, var, w in (("-p 深度", self.v_depths, 180), ("-t 夹具", self.v_fixtures, 160)):
            ctk.CTkLabel(r2, text=label, font=self.f_small, text_color=c["muted"]).pack(side="left", padx=(0, 4))
            ctk.CTkEntry(r2, textvariable=var, width=w, height=30, corner_radius=8, font=self.f_small,
                         fg_color=c["field"], border_color=c["border"], text_color=c["text"]
                         ).pack(side="left", padx=(0, 12))
        ctk.CTkButton(r2, text="运行", width=76, height=30, corner_radius=8, fg_color=c["accent"],
                      hover_color=c["accent_hover"], text_color="#ffffff", font=self.f_small,
                      command=self.run_bench_tool).pack(side="left")

        self.bench_out = ctk.CTkTextbox(wrap, height=320, fg_color=c["log_bg"], text_color=c["log_text"],
                                        corner_radius=10, border_width=1, border_color=c["log_border"],
                                        font=self.f_mono, wrap="none")
        self.bench_out.pack(fill="both", expand=True, pady=(0, 6))
        self.bench_out.configure(state="disabled")

    # ------------------------------------------------------------- 主题
    def apply_theme(self, mode: str):
        """换主题：整套界面重建（比逐个改色可靠，也不会漏控件）。"""
        mode = mode if mode in THEMES else "dark"
        changed = mode != self.mode
        self.mode, self.c = mode, THEMES[mode]
        if ctk.get_appearance_mode().lower() != mode:
            ctk.set_appearance_mode(mode)
        self.settings["theme"] = mode
        C.save_json(SETTINGS_FILE, self.settings)
        if not changed or not self._built:
            self.configure(fg_color=self.c["bg"])
            return
        keep = self._collect_profile()
        for w in self.winfo_children():
            w.destroy()
        self.pvar = {}
        self._built = False
        self._build()
        self._refresh_profiles()
        self.profile_cb.set(keep["name"])
        idx = self._edit_idx
        if 0 <= idx < len(self.profiles):
            self.profiles[idx] = keep
        self._apply_profile(keep)
        self._describe_model()
        if self.running:
            self._set_running(True, starting=self.starting)

    def _apply_profile(self, prof: dict):
        """把 profile 灌进界面控件（不动 profile 列表）。参数规整与别名默认都按模型族走。"""
        model = str(prof.get("model") or "")
        fam = C.family_key_of(model)
        self.v_model.set(model)
        self.v_alias.set(self._resolve_alias(prof.get("alias") or "", fam))
        params = prof.get("params") or {}
        self._params_cache = {p["key"]: C.normalize_value(p, params.get(p["key"], p.get("default", "")), fam)
                              for p in C.PARAMS}
        for key, var in self.pvar.items():
            if key in self._params_cache:
                var.set(self._params_cache[key])
        self._apply_family()
        self._update_mem()

    # ------------------------------------------------------------- profile
    def _seed_from_existing(self) -> bool:
        """首次运行：把 <启动器>\\Basalt\\basalt_config.json 导入成「本机部署」配置（纯相对，随目录搬迁）。"""
        for cand in (BASE / "Basalt" / "basalt_config.json", BASE.parent / "Basalt" / "basalt_config.json",
                     BASE / "basalt_config.json"):
            if not cand.is_file():
                continue
            try:
                prof = C.profile_from_config(cand, "本机部署")
            except Exception:
                return False
            m = Path(prof.get("model") or "")
            if str(m) and not m.is_absolute():
                alt = cand.parent / m
                if alt.is_file():
                    prof["model"] = str(alt)
            if not Path(prof.get("model") or "").is_file():
                return False
            md = C.resolve(BASE, self.settings.get("models_dir") or C.DEFAULT_MODELS_DIR)
            prof["model"] = C.rel_to_base(md, prof["model"])   # 存成「模型根目录」下的相对名
            self.profiles = [prof]
            self.save_profiles()
            self.log_line(f"[初始化] 已从 {cand} 导入配置「本机部署」")
            return True
        return False

    def _refresh_profiles(self):
        names = [p.get("name", "") for p in self.profiles]
        cur = self.profile_cb.get().strip()
        self.profile_cb.configure(values=names)
        if names and cur not in names:
            self.profile_cb.set(names[0])

    def _current_index(self) -> int:
        name = self.profile_cb.get()
        for i, p in enumerate(self.profiles):
            if p.get("name") == name:
                return i
        return 0

    def _select_profile(self, name: str):
        idx = next((i for i, p in enumerate(self.profiles) if p.get("name") == name), 0)
        self._edit_idx = idx
        prof = self.profiles[idx]
        self.profile_cb.set(prof.get("name", ""))
        self._apply_profile(prof)
        self.settings["selected_profile"] = prof.get("name", "")
        C.save_json(SETTINGS_FILE, self.settings)
        self._auto_model()
        self._describe_model()
        if getattr(self, "running", False):
            self.status_var.set(f"运行中 · 端口 {self.current_port}"
                                + ("（已接管）" if self.attached else "") + self._run_tag())

    def _collect_profile(self) -> dict:
        model = self.v_model.get().strip()
        if model:
            model = C.rel_to_base(self._env_paths()["models_dir"], model)   # 在模型根目录下就存文件名
        params = {}
        for p in C.PARAMS:
            k = p["key"]
            if k in self.pvar:
                params[k] = self.pvar[k].get()
            else:
                params[k] = self._params_cache.get(k, self._norm_value(p, p.get("default", "")))
        prof = {
            "name": self.profile_cb.get().strip() or "未命名",
            "model": model,
            "alias": self.v_alias.get().strip() or C.family_info(C.family_key_of(model)).get("alias") or "qwen4",
            "params": params,
            "extra": {},
        }
        idx = self._edit_idx
        if 0 <= idx < len(self.profiles):
            prof["extra"] = self.profiles[idx].get("extra") or {}
            if prof["name"] != self.profiles[idx].get("name"):
                prof["extra"] = {}
        return prof

    def new_profile(self):
        existing = {p.get("name") for p in self.profiles}
        n = len(self.profiles) + 1
        name = f"配置 {n}"
        while name in existing:
            n += 1
            name = f"配置 {n}"
        self.profiles.append(C.blank_profile(name))
        self._edit_idx = len(self.profiles) - 1
        self._refresh_profiles()
        self._select_profile(name)
        self.save_profiles()

    def del_profile(self):
        if len(self.profiles) <= 1:
            messagebox.showinfo("提示", "至少保留一个配置")
            return
        idx = self._edit_idx
        name = self.profiles[idx].get("name")
        if not messagebox.askyesno("删除配置", f"确定删除「{name}」？不会删除模型文件。"):
            return
        del self.profiles[idx]
        self._edit_idx = 0
        self._refresh_profiles()
        self._select_profile(self.profiles[0]["name"])
        self.save_profiles()

    def save_profiles(self):
        C.save_json(PROFILES_FILE, {"profiles": self.profiles})

    def save_profile(self):
        prof = self._collect_profile()
        idx = self._edit_idx
        name = prof["name"]
        dup = [p.get("name") for i, p in enumerate(self.profiles) if i != idx and p.get("name") == name]
        if dup:
            messagebox.showwarning("配置重名", f"已有同名配置「{name}」，请换一个名字再保存。")
            return
        if 0 <= idx < len(self.profiles):
            self.profiles[idx] = prof
        else:
            idx = len(self.profiles)
            self._edit_idx = idx
            self.profiles.append(prof)
        self.save_profiles()
        self._refresh_profiles()
        self.profile_cb.set(prof["name"])
        self.settings["selected_profile"] = prof["name"]
        C.save_json(SETTINGS_FILE, self.settings)
        self.log_line(f"[配置] 已保存「{prof['name']}」")

    def _persist_env(self):
        self.settings.update({
            "engine_dir": C.rel_to_base(BASE, self.v_engine.get()),
            "cuda_dir": C.rel_to_base(BASE, self.v_cuda.get()),
            "models_dir": C.rel_to_base(BASE, self.v_models_dir.get()),
            "source": self._source_url(),
            "conns": int(self.v_conns.get() or 24) if str(self.v_conns.get()).isdigit() else 24,
            "ifaces": [ip for var, ip in self.iface_vars if var.get() == "on"],
            "theme": self.mode,
        })
        C.save_json(SETTINGS_FILE, self.settings)

    # ------------------------------------------------------------- 路径/文件
    def _pick_dir(self, var: tk.StringVar):
        p = filedialog.askdirectory(initialdir=var.get() or str(BASE))
        if p:
            var.set(p)

    def _pick_model(self):
        p = filedialog.askopenfilename(initialdir=str(self._env_paths()["models_dir"]),
                                       filetypes=[("Basalt 模型", "*.basalt"), ("所有文件", "*.*")])
        if p:
            self.v_model.set(C.rel_to_base(self._env_paths()["models_dir"], p))
            self._describe_model()
            self._update_mem()

    def _model_abs(self) -> Path:
        """模型路径：界面里可以是相对「模型根目录」的文件名。"""
        return C.model_path({"model": self.v_model.get().strip()}, self._env_paths()["models_dir"])

    def _describe_model(self):
        c = self.c
        self._apply_family()
        fam = getattr(self, "_family", "generic")
        path = self._model_abs()
        lines = [f"模型族：{C.family_info(fam)['label']}　（「运行参数」页的下拉选项、占位与校验按该族裁剪）"]
        if path.is_file():
            st = path.stat()
            lines.append(f"文件：{path.name}")
            lines.append(f"大小：{st.st_size / 2**30:.2f} GiB（{st.st_size:,} 字节）")
            lines.append(f"修改：{time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}")
            lines.append(f"目录：{path.parent}")
        elif str(self.v_model.get()).strip():
            lines.append(f"⚠ 文件不存在：{path}")
            lines.append("相对写法按「模型根目录」解析；要么改成真实路径，要么把文件放到该目录。")
        else:
            lines.append("还没选模型。可以点「模型下载」下一页拉一个，")
            lines.append(f"或把 .basalt 放到 {self._env_paths()['models_dir']}")
        if self.v_api.get().strip():
            lines.append("API Key：已设置（只写在命令行）")
        self.model_info.configure(state="normal")
        self.model_info.delete("1.0", "end")
        self.model_info.insert("1.0", "\n".join(lines))
        self.model_info.configure(state="disabled")

    def import_config(self):
        p = filedialog.askopenfilename(initialdir=str(BASE),
                                       filetypes=[("Basalt 配置", "*.json"), ("所有文件", "*.*")])
        if not p:
            return
        try:
            prof = C.profile_from_config(Path(p), self.profile_cb.get() or Path(p).stem)
        except Exception as e:
            messagebox.showerror("导入失败", f"{type(e).__name__}: {e}")
            return
        idx = self._edit_idx
        prof["name"] = self.profiles[idx]["name"]          # 覆盖当前配置，不新增
        self.profiles[idx] = prof
        self.save_profiles()
        self._select_profile(prof["name"])
        self.log_line(f"[导入] {p} → 配置「{prof['name']}」（未识别的键保留在 extra，会原样写回）")

    # ------------------------------------------------------------- 校验
    def _update_mem(self):
        prof = self._collect_profile()
        est = C.estimate_memory(prof, self.card_gib, self._env_paths()["models_dir"])
        self.mem_var.set(
            f"显存 ≈ {est['vram']:.1f} / {est['card']:.1f} GiB"
            f"（权重 {est['vram'] - est['kv'] - est['vision']:.1f} + KV {est['kv']:.2f}"
            f" + 视觉 {est['vision']:.1f}）"
            f"   内存 ≈ {est['ram']:.1f} GiB   ctx={est['ctx']}  槽={est['slots']}"
            f"   [权重按 {C.family_info(est.get('family', 'generic'))['label']} 粗估]")

    def _schedule_mem(self):
        if getattr(self, "_mem_job", None):
            try:
                self.after_cancel(self._mem_job)
            except Exception:
                pass
        self._mem_job = self.after(120, self._update_mem)

    def check_config(self) -> bool:
        prof = self._collect_profile()
        env = self._env_paths()
        issues = C.validate(prof, {"engine_dir": str(env["engine_dir"]),
                                   "cuda_dir": str(env["cuda_dir"]),
                                   "models_dir": str(env["models_dir"])}, self.card_gib)
        errors = [m for lv, m in issues if lv == "error"]
        warns = [m for lv, m in issues if lv == "warn"]
        if not errors and not warns:
            self.log_line("[校验] 通过，没有发现问题")
            return True
        text = ""
        if errors:
            text += "必须修复：\n" + "\n".join("· " + m for m in errors) + "\n\n"
        if warns:
            text += "提示：\n" + "\n".join("· " + m for m in warns)
        self.log_line("[校验] " + text.replace("\n", " | "))
        if errors:
            messagebox.showerror("校验未通过", text)
            return False
        return messagebox.askyesno("校验提示", text + "\n\n仍要继续吗？")

    # ------------------------------------------------------------- 启停
    def start(self):
        if self.running:
            messagebox.showinfo("提示", "服务已在运行（或已接管），先停止再启动")
            return
        if self._stopping:
            messagebox.showinfo("提示", "服务正在停止，请稍候再启动")
            return
        if not self.check_config():
            return
        self.save_profile()
        self._persist_env()
        prof = self._collect_profile()
        env = self._env_paths()
        run_dir = RUN_DIR
        run_dir.mkdir(parents=True, exist_ok=True)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        try:
            cfg_path = C.write_run_config(prof, run_dir, models_dir=env["models_dir"])
        except Exception as e:
            messagebox.showerror("配置生成失败", f"{type(e).__name__}: {e}")
            return

        want = int(str(prof["params"].get("port") or 8080))
        port = M.next_free_port(want)
        if port != want:
            self.log_line(f"[端口] {want} 被占用，自动顺延到 {port}")
            self.pvar["port"].set(str(port))
            self.save_profile()
            cfg_path = C.write_run_config(self._collect_profile(), run_dir, models_dir=env["models_dir"])

        self.log_line(f"\n=== 启动 {prof['name']}（端口 {port}）===")
        self.log_line(f"配置：{cfg_path}")
        self.log_line(f"引擎：{env['engine_dir']}　CUDA：{env['cuda_dir'] or '（未设）'}")
        ok, msg = self.svc.start(env["engine_dir"], str(env["cuda_dir"]) if str(env["cuda_dir"]) else "",
                                 cfg_path, port, api_key=C.api_key_of(prof), log_dir=LOG_DIR,
                                 config_name=prof["name"])
        self.log_line(msg)
        if not ok:
            messagebox.showerror("启动失败", msg)
            return
        self.current_port, self.attached = port, False
        self._dead_since = None
        self._drop_stale_proc()
        self._set_running(True, starting=True)

    def _drop_stale_proc(self):
        """丢弃启动/接管前入队的旧 proc 快照，避免用历史 alive 覆盖当前状态。"""
        saved = []
        while True:
            try:
                k, v = self.q.get_nowait()
            except queue.Empty:
                break
            if k != "proc":
                saved.append((k, v))
        for k, v in saved:
            self.q.put((k, v))

    def _run_tag(self) -> str:
        """状态栏后缀：运行中的是哪个配置；与界面当前选中的不一致时点出来。"""
        cfg = getattr(self.svc, "config_name", "") or ""
        if not cfg:
            return ""
        cur = (self.profile_cb.get() or "").strip() if hasattr(self, "profile_cb") else ""
        if cur and cur != cfg:
            return f" · 运行配置「{cfg}」（当前显示「{cur}」）"
        return f" · 配置「{cfg}」"

    def _set_running(self, running: bool, starting: bool = False):
        c = self.c
        self.running, self.starting = running, starting
        if not running:
            self._stopped_at = time.time()
        if running:
            self.start_btn.configure(state="disabled", fg_color=c["card2"], hover_color=c["card2"])
            self.stop_btn.configure(state="normal", fg_color=c["red"], hover_color=c["red_hover"])
            self.kill_btn.configure(state="normal", fg_color=c["ghost"], hover_color=c["ghost_hover"])
            self.dot.configure(text_color=c["yellow"] if starting else c["green"])
            self.status_var.set(f"{'启动中' if starting else '运行中'} · 端口 {self.current_port}"
                                + ("（已接管）" if self.attached else "")
                                + ("" if starting else self._run_tag()))
        else:
            self.start_btn.configure(state="normal", fg_color=c["green"], hover_color=c["green_hover"])
            self.stop_btn.configure(state="disabled", fg_color=c["card2"], hover_color=c["card2"])
            self.kill_btn.configure(state="disabled", fg_color=c["card2"], hover_color=c["card2"])
            self.dot.configure(text_color=c["muted"])
            self.status_var.set("未运行")

    def stop(self):
        if not self.running or self._stopping:
            return
        self._stopping = True
        self.svc.gen += 1
        self._dead_since = None
        self._set_stopping_ui()
        self.log_line("=== 正在停止（先 unload 释放显存，再结束进程树）===")
        threading.Thread(target=self._stop_worker, args=(True,), daemon=True).start()

    def force_stop(self):
        if not self.running or self._stopping:
            return
        self._stopping = True
        self.svc.gen += 1
        self._dead_since = None
        self._set_stopping_ui()
        self.log_line("=== 强制结束（结束整个进程树）===")
        threading.Thread(target=self._stop_worker, args=(False,), daemon=True).start()

    def _set_stopping_ui(self):
        try:
            c = self.c
            self.start_btn.configure(state="disabled", fg_color=c["card2"], hover_color=c["card2"])
            self.stop_btn.configure(state="disabled")
            self.kill_btn.configure(state="disabled")
            self.status_var.set(f"正在停止 · 端口 {self.current_port} …")
        except Exception:
            pass

    def _stop_worker(self, graceful: bool):
        try:
            ok = self.svc.stop(graceful=graceful, log=self.log_line)
        except Exception as e:
            self.log_line(f"[停止] 异常：{e}")
            ok = False
        self.q.put(("stopped", ok))

    def _adopt(self):
        st = self.svc.adopt()
        if not st:
            return
        self.current_port = self.svc.port
        self.attached = True
        cfg = getattr(self.svc, "config_name", "") or ""
        if cfg and any(p.get("name") == cfg for p in self.profiles):
            self._select_profile(cfg)          # 下拉框对齐实际在跑的配置
        self._dead_since = None
        self._drop_stale_proc()
        self._set_running(True, starting=False)
        self.log_line(f"[接管] 检测到服务仍在运行，端口 {self.current_port}，PID {self.svc.pid}，已续读日志")

    def _readopt(self, port: int, st: dict):
        """界面显示「未运行」但端口上仍有服务时，恢复接管——否则日志在跳、按钮却是灰的。"""
        if self.running:
            return
        self.svc.port = int(port)
        pid = 0
        try:
            pid = int(st.get("pid") or 0)
        except (TypeError, ValueError):
            pid = 0
        self.svc.pid = pid or M.find_pid_on_port(int(port))
        self.svc.attached = True
        try:
            self.svc.started_at = float(st.get("started") or time.time())
        except (TypeError, ValueError):
            self.svc.started_at = time.time()
        self.svc.console_log = Path(st.get("console_log") or (LOG_DIR / f"basalt-{port}.console.log"))
        self.svc.engine_log = self.svc.engine_log or M.find_engine_log()
        self.svc.config_name = str(st.get("config") or "")
        self.svc.gen += 1
        self.svc.save_state()       # 回写兜底重建的状态，供下次重开直接接管
        self.svc.ensure_tailers()
        self.current_port = int(port)
        self.attached = True
        self._dead_since = None
        self._drop_stale_proc()
        self._set_running(True, starting=False)
        self.log_line(f"[重新接管] 服务仍在运行：端口 {port}，PID {self.svc.pid}，已恢复「运行中」")

    def clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _auto_model(self):
        """模型没填时，从模型根目录/启动器目录里找第一个 .basalt。"""
        if self.v_model.get().strip():
            return
        p = self._env_paths()
        for d in (p["models_dir"], BASE / "models", BASE):
            try:
                files = sorted(x for x in Path(d).glob("*.basalt") if x.is_file())
            except OSError:
                continue
            if files:
                self.v_model.set(C.rel_to_base(p["models_dir"], files[0]))
                self.log_line(f"[模型] 自动填入 {files[0]}")
                return

    def open_console(self):
        port = self.current_port
        if not port:
            try:
                port = int(str(self.pvar["port"].get()).strip() or 8080)
            except (KeyError, ValueError):
                port = 8080
        webbrowser.open(f"http://127.0.0.1:{port}/")

    # ------------------------------------------------------------- 监控
    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "bench_row":
                    self._append_bench(
                        f"#{payload['idx']}  输出 {payload['completion_tokens']} tok  "
                        f"解码 {payload['decode']:.1f} tok/s  预填充 {payload['prefill']:.0f} tok/s  "
                        f"草稿 {payload['draft'] or '-'}  墙钟 {payload['wall']:.1f}s")
                elif kind == "bench_text":
                    self._append_bench(payload)
                elif kind == "proc":
                    self._on_proc(payload)
                elif kind == "stopped":
                    self._stopping = False
                    self._dead_since = None
                    c = self.c
                    self.start_btn.configure(state="normal", fg_color=c["green"], hover_color=c["green_hover"])
                    port = self.current_port
                    still_up = bool(port and M.port_open(port))
                    if still_up:
                        # 端口还被占着：别切「未运行」，按钮恢复可点，方便再点强制结束
                        self._set_running(True, starting=False)
                        owner = M.find_pid_on_port(port)
                        self.svc.pid = owner or self.svc.pid
                        self.attached = True
                        self.log_line(f"[停止] 端口 {port} 仍被占用（PID {owner or '未知'}），"
                                      f"可再点「强制结束」")
                    else:
                        self._set_running(False)
                        self.current_port = 0
                        self.log_line("[已停止]")
                elif kind == "dl_progress":
                    done, total, speed = payload
                    if total:
                        self.dl_bar.set(min(1.0, done / total))
                        self.dl_var.set(f"{D.human(done)} / {D.human(total)}  "
                                        f"{done * 100 // total}%   {D.human(speed)}/s   剩余 {D.eta_text(done, total, speed)}"
                                        + ("（已暂停）" if self.dl and self.dl.paused.is_set() else ""))
                elif kind == "dl_done":
                    self._on_download_done(payload)
                elif kind == "ifaces":
                    self._fill_ifaces(payload)
                elif kind == "files":
                    self._fill_files(payload)
                elif kind == "releases":
                    self._fill_releases(payload)
                elif kind == "env_prog":
                    done, total, speed = payload
                    if total:
                        self.env_prog.set(min(1.0, done / total))
                    self.env_var.set(f"{D.human(done)} / {D.human(total)}   {D.human(speed)}/s"
                                     + (f"   剩余 {D.eta_text(done, total, speed)}" if speed else ""))
                elif kind == "env_done":
                    self._on_env_done(payload)
                elif kind == "env_log":
                    self._append_log(payload)
                elif kind == "venv_repair":
                    self.env_busy = False
                    for b in list(getattr(self, "env_btns", [])) + [getattr(self, "venv_btn", None)]:
                        if b is not None:
                            b.configure(state="normal")
                    self.env_var.set("依赖已对齐" if payload else "依赖补齐失败，请看日志")
                    self._refresh_env_state()
                    if payload:
                        messagebox.showinfo("完成", "引擎 .venv 依赖已与 pyproject.toml 对齐")
                    else:
                        messagebox.showwarning("未完成", "自动补齐失败，详见日志；可在该引擎目录执行 uv sync --locked 或用其 .venv 的 pip 安装对应版本")
        except queue.Empty:
            pass
        self.after(120, self._drain)

    def _on_proc(self, info: dict):
        if info.get("gen") != self.svc.gen:
            return                      # 跨代次（停止前/旧启动）的旧快照一律丢弃
        c = self.c
        if info.get("gpu"):
            self.gpu_var.set("  ".join(info["gpu"]))
        stray = info.get("stray")
        if stray and not self.running:
            self._readopt(*stray)
        if info.get("status"):
            self._apply_status(info["status"])
        h = info.get("health")
        if h:
            self._health = h
            self._dead_since = None
            if h.get("loaded"):
                if self.running and (self.starting or self.status_var.get().startswith("启动中")):
                    self.starting = False
                    self.dot.configure(text_color=c["green"])
                self.status_var.set(f"运行中 · 端口 {self.current_port}"
                                    + ("（已接管）" if self.attached else "") + self._run_tag())
            else:
                pct = h.get("percent")
                self.status_var.set(f"加载中{' %.0f%%' % (pct * 100) if isinstance(pct, (int, float)) else ''}"
                                    f" · 端口 {self.current_port}")
        elif not info.get("alive") and self.running:
            # 当场复核 + 连续掉线 4 秒，防止旧快照/瞬时波动把活着的服务判死
            if self.svc.alive() or (self.current_port and M.serves_basalt(self.current_port, 0.8)):
                self._dead_since = None
            elif self._dead_since is None:
                self._dead_since = time.time()
            elif time.time() - self._dead_since >= 4.0 and not self.svc.alive():
                self.log_line("[进程已退出]")
                self._set_running(False)
                self.current_port = 0
                self.attached = False
                self.svc.clear_state()      # 已确认端口无服务，安全清理死 PID
                self._dead_since = None
        if self.svc.last.get("tok_s"):
            last = self.svc.last
            extra = f"  最近：{last.get('completion', 0)} tok @ {last['tok_s']:.1f} tok/s"
            if last.get("draft_acc"):
                extra += f"  草稿 {last['draft_acc']}"
            if self.status_var.get().startswith("运行中"):
                self.status_var.set(f"运行中 · 端口 {self.current_port}{extra}" + self._run_tag())

    def _apply_status(self, st: dict):
        """用 /v1/status 的 last_timings 更新读数（比等日志刷出来快）。"""
        lt = st.get("last_timings") or {}
        if not lt:
            return
        tok_s = float(lt.get("predicted_per_second") or 0)
        if not tok_s:
            return
        acc = ""
        if lt.get("draft_n"):
            n, d = int(lt.get("draft_n_accepted") or 0), int(lt.get("draft_n") or 0)
            acc = f"  草稿 {n}/{d} ({n * 100 // max(1, d)}%)"
        self.svc.last = {"completion": int(lt.get("predicted_n") or 0), "tok_s": tok_s}
        if not self.status_var.get().startswith("运行中"):
            return
        self.status_var.set(f"运行中 · 端口 {self.current_port}"
                            f"  最近：{int(lt.get('predicted_n') or 0)} tok @ {tok_s:.1f} tok/s"
                            f"  TTFT {lt.get('prompt_ms', 0) / 1000:.1f}s{acc}" + self._run_tag())

    def _monitor_worker(self):
        while True:
            try:
                gpu = [f"GPU{g['index']} {g['used']}/{g['total']} MiB ({g['util']}%)" for g in M.gpu_stats()]
                info = {"gpu": gpu, "alive": self.svc.alive(),
                        "gen": self.svc.gen, "at": time.time()}
                if self.running and self.current_port:
                    info["health"] = self.svc.health()
                    info["status"] = self.svc.status()
                elif not self.running and time.time() - self._stopped_at > 6:
                    # 本地标志说「未运行」，但端口上还有服务：交给 UI 线程恢复接管
                    port, st = self.svc.running_service()
                    if port:
                        info["stray"] = (port, st)
                self.q.put(("proc", info))
            except Exception:
                pass
            time.sleep(2.0)

    # ------------------------------------------------------------- 日志
    def log_line(self, text: str):
        self.q.put(("log", text))

    def _append_log(self, text: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text.rstrip("\n") + "\n")
        self.log_box.see("end")
        if int(self.log_box.index("end-1c").split(".")[0]) > 3000:
            self.log_box.delete("1.0", "600.0")
        self.log_box.configure(state="disabled")

    def _append_bench(self, text: str):
        self.bench_out.configure(state="normal")
        self.bench_out.insert("end", text.rstrip("\n") + "\n")
        self.bench_out.see("end")
        self.bench_out.configure(state="disabled")

    # ------------------------------------------------------------- 下载
    def _source_url(self) -> str:
        label = self.v_source.get()
        for name, url in C.SOURCES:
            if name == label:
                return url
        return C.SOURCES[0][1]

    def _source_label(self, url: str) -> str:
        for name, u in C.SOURCES:
            if u == url:
                return name
        return C.SOURCES[0][0]

    def _sync_source(self):
        self.settings["source"] = self._source_url()
        C.save_json(SETTINGS_FILE, self.settings)

    def _pick_preset(self, label: str):
        for name, repo, fn in C.MODEL_PRESETS:
            if name == label:
                self.file_pick_hint = ""
                self.v_repo.set(repo)
                self.file_pick_hint = fn or ""
                self.log_line(f"[预设] {label} → {repo}" + (f" / {fn}" if fn else "（在文件列表里选）"))
                break

    def _show_repo_menu(self):
        menu = tk.Menu(self, tearoff=0)
        cur = self.v_repo.get().strip()
        for label, repo in C.REPOS:
            mark = "● " if repo == cur else "    "
            menu.add_command(label=f"{mark}{label}  ·  {repo}",
                             command=lambda r=repo: self._set_repo(r))
        x = self.repo_btn.winfo_rootx()
        y = self.repo_btn.winfo_rooty() + self.repo_btn.winfo_height()
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _set_repo(self, repo: str):
        self.v_repo.set(repo)          # trace 会清掉旧的 file_pick_hint
        self.log_line(f"[仓库] {repo}（点「刷新文件列表」读取文件）")

    def refresh_ifaces(self):
        """直读网卡（iphlpapi，几毫秒）：不再启 PowerShell，也不用后台线程/「探测中」闪一下。"""
        try:
            data = M.list_ifaces()
        except Exception:
            data = []
        self._fill_ifaces(data)

    def _fill_ifaces(self, ifaces):
        for ch in self.iface_box.winfo_children():
            ch.destroy()
        self.iface_vars = []
        saved = set(self.settings.get("ifaces") or [])
        for iface in ifaces:
            var = tk.StringVar(value="on" if iface["ipv4"] in saved else "off")
            cb = ctk.CTkCheckBox(self.iface_box, text=f"{iface['ipv4']}  {iface['alias']}",
                                 variable=var, onvalue="on", offvalue="off", font=self.f_small,
                                 text_color=self.c["text"], fg_color=self.c["accent"],
                                 hover_color=self.c["accent_hover"], border_color=self.c["border"],
                                 checkbox_width=18, checkbox_height=18)
            cb.pack(side="left", padx=(0, 12))
            cb._role_ = "text"
            self.iface_vars.append((var, iface["ipv4"]))
        if not self.iface_vars:
            ctk.CTkLabel(self.iface_box, text="（没探测到活动网卡）",
                         font=self.f_small, text_color=self.c["muted"]).pack(side="left")

    def list_files(self):
        repo = self.v_repo.get().strip()
        if not repo:
            messagebox.showinfo("提示", "先填仓库（owner/name），或从「仓库 ▾」下拉里选")
            return
        base = self._source_url()
        self.log_line(f"[清单] 读取 {base} / {repo} …")
        threading.Thread(target=self._list_worker, args=(base, repo), daemon=True).start()

    def _list_worker(self, base: str, repo: str):
        chain = [base] + [u for _, u in C.SOURCES if u != base]
        errs = []
        for i, b in enumerate(chain):
            try:
                files = D.list_repo_files(b, repo, timeout=30 if i == 0 else 15,
                                          tries=3 if i == 0 else 1)
                if not files:
                    raise RuntimeError("仓库不存在或为空（该源没有这个仓库）")
                self.q.put(("files", {"files": files, "source": b, "from": base,
                                      "fallback": i > 0, "repo": repo}))
                return
            except Exception as e:
                errs.append(f"{self._source_label(b)}: {type(e).__name__} {str(e)[:120]}")
                if i + 1 < len(chain):
                    self.q.put(("log", f"[清单] {self._source_label(b)} 读取失败（{type(e).__name__}），"
                                       f"自动尝试下一个下载源…"))
        self.q.put(("log", "[清单] 失败（所有下载源都不可用）：" + "；".join(errs)))

    def _fill_files(self, payload: dict | list):
        if isinstance(payload, dict):
            files = payload.get("files") or []
            src = payload.get("source") or ""
            self._files_repo = payload.get("repo") or self.v_repo.get().strip()
            self._files_source = src
            if src and src != self._source_url():
                label = self._source_label(src)
                self.source_cb.set(label)
                self.v_source.set(label)
                self.settings["source"] = src
                C.save_json(SETTINGS_FILE, self.settings)
                self.log_line(f"[清单] 当前下载源不可用，已自动切换下载源 → {label}（{src}）")
        else:
            files = payload
        self.repo_files = files
        self.file_list.delete(0, "end")
        for f in files:
            self.file_list.insert("end", f"{f['path']}    {f['size'] / 2**30:.2f} GiB")
        self.log_line(f"[清单] {len(files)} 个文件")
        hint = getattr(self, "file_pick_hint", "")
        if hint:
            for i, f in enumerate(files):
                if f["path"] == hint:
                    self.file_list.selection_set(i)
                    self.file_list.see(i)
                    break

    def start_download(self):
        if self.dl and self.dl.is_alive():
            messagebox.showinfo("提示", "已经有下载在跑")
            return
        sel = self.file_list.curselection()
        if not sel or not self.repo_files:
            messagebox.showinfo("提示", "先「刷新文件列表」并选一个文件")
            return
        f = self.repo_files[sel[0]]
        repo = self.v_repo.get().strip()
        base = self._source_url()
        if getattr(self, "_files_repo", "") == repo and getattr(self, "_files_source", ""):
            base = self._files_source          # 用真正列出文件的那个源下载
        url = D.resolve_url(base, repo, f["path"])
        dest = Path(self.v_dest_dir.get().strip() or self.v_models_dir.get().strip() or BASE) / Path(f["path"]).name
        sha = f.get("sha256") or ""
        if not sha:
            sha = D.fetch_sha256(url)
        ifaces = [ip for var, ip in self.iface_vars if var.get() == "on"]
        conns = int(self.v_conns.get() or 24) if str(self.v_conns.get()).isdigit() else 24
        self._persist_env()
        self.log_line(f"[下载] {url}")
        self.log_line(f"[下载] → {dest}")
        self.log_line(f"[下载] {conns} 连接，网卡 {', '.join(ifaces) if ifaces else '默认路由'}，"
                      f"sha256 {'有' if sha else '无（跳过校验）'}")
        self.dl = D.Downloader(url, dest, conns=conns, ifaces=ifaces,
                              on_progress=lambda d, t, s: self.q.put(("dl_progress", (d, t, s))),
                              on_line=self.log_line, expect_sha256=sha)
        self.dl.start()
        threading.Thread(target=self._watch_dl, args=(self.dl,), daemon=True).start()
        self.dl_btn.configure(state="disabled")
        self.pause_btn.configure(state="normal", text="暂停")
        self.cancel_btn.configure(state="normal")

    def _watch_dl(self, dl: D.Downloader):
        dl.done.wait()
        self.q.put(("dl_done", {"error": dl.error, "path": str(dl.dest) if not dl.error else ""}))

    def toggle_pause(self):
        if not self.dl:
            return
        if self.dl.paused.is_set():
            self.dl.paused.clear()
            self.pause_btn.configure(text="暂停")
            self.log_line("[暂停] 继续")
        else:
            self.dl.paused.set()
            self.pause_btn.configure(text="继续")
            self.log_line("[暂停] 已暂停（.part 与进度已保存）")

    def cancel_download(self):
        if self.dl:
            self.dl.cancelled.set()
            self.dl.paused.clear()

    def _on_download_done(self, payload: dict):
        self.dl_btn.configure(state="normal")
        self.pause_btn.configure(state="disabled")
        self.cancel_btn.configure(state="disabled")
        if payload.get("error"):
            self.dl_var.set(f"失败：{payload['error']}")
            return
        self.dl_var.set("完成")
        path = payload.get("path")
        if path:
            self.v_model.set(C.rel_to_base(self._env_paths()["models_dir"], path))
            self._describe_model()
            self.save_profile()
            self.log_line(f"[下载] 完成并已设为当前模型：{path}")

    # ------------------------------------------------------------- 测速
    def run_short_bench(self):
        if not self.running:
            messagebox.showinfo("提示", "先启动服务再测速")
            return
        if self.bench and self.bench.is_alive():
            messagebox.showinfo("提示", "测速还没结束")
            return
        self.bench_out.configure(state="normal")
        self.bench_out.delete("1.0", "end")
        self.bench_out.configure(state="disabled")
        self.bench = B.ShortBench(self.current_port,
                                 self.v_alias.get().strip()
                                 or C.family_info(getattr(self, "_family", "generic")).get("alias") or "qwen4",
                                 self.v_prompt.get(), int(self.v_max_tokens.get() or 512),
                                 int(self.v_runs.get() or 1), api_key=self.v_api.get().strip(),
                                 on_row=lambda r: self.q.put(("bench_row", r)),
                                 on_line=lambda s: self.q.put(("bench_text", s)))
        self.bench.start()

    def run_bench_tool(self):
        if self.tool and self.tool.is_alive():
            messagebox.showinfo("提示", "bench 还在跑")
            return
        self.bench_out.configure(state="normal")
        self.bench_out.delete("1.0", "end")
        self.bench_out.configure(state="disabled")
        paths = self._env_paths()
        cuda = str(paths["cuda_dir"]) if str(paths["cuda_dir"]) else ""
        self.tool = B.BenchTool(paths["engine_dir"], self._model_abs(),
                                self.v_depths.get(), self.v_fixtures.get(),
                                cuda_dir=cuda,
                                on_line=lambda s: self.q.put(("bench_text", s)))
        self.tool.start()

    # ------------------------------------------------------------- 关闭
    def on_close(self):
        self._persist_env()
        if self.running:
            keep = messagebox.askyesno(
                "服务仍在运行",
                "关闭启动器后服务会继续在后台运行（下次打开可自动接管）。\n\n"
                "点「是」= 只关界面，服务保留\n点「否」= 连同服务一起停止")
            if not keep:
                self.svc.stop(graceful=True, log=lambda s: None)
        self.destroy()


# ---------------------------------------------------------------- 自检
def selftest() -> int:
    print(f"{C.APP_NAME} {C.VERSION}")
    print(f"python {sys.version.split()[0]}  base {BASE}")
    ok = True

    prof = C.blank_profile("STQ-12GB")
    prof["model"] = "Qwen4-35B-A3B-STQ-2.750bpw-12GB.basalt"      # 相对「模型根目录」
    prof["params"].update({"max-context": "131072", "kv": "nvfp4", "spec": "auto", "vision": "off"})
    md = C.resolve(BASE, C.DEFAULT_MODELS_DIR)
    cfg = C.build_config(prof, md)
    print("config:", json.dumps(cfg, ensure_ascii=False))
    ok &= cfg["models"][0]["kv"] == "nvfp4" and cfg["server"]["port"] == 8080
    ok &= "spec" not in cfg["models"][0]          # auto(omit) 不写进配置
    ok &= cfg["models"][0]["model"].startswith(str(md))

    est = C.estimate_memory(prof)
    print(f"estimate: vram {est['vram']:.2f} / {est['card']:.1f} GiB, ram {est['ram']:.2f} GiB, "
          f"kv {est['kv']:.2f} GiB, free_ram {C.free_ram_gib():.1f} GiB")

    issues = C.validate(prof, {"engine_dir": str(C.resolve(BASE, C.DEFAULT_ENGINE_DIR)),
                               "cuda_dir": str(C.resolve(BASE, C.DEFAULT_CUDA_DIR)),
                               "models_dir": str(md)})
    for lv, msg in issues:
        print("  validate", lv, msg)

    p = C.write_run_config(prof, RUN_DIR, models_dir=md)
    print("wrote", p, "exists", p.is_file())
    loaded = C.load_jsonc(p)
    ok &= loaded["models"][0]["max-context"] == 131072
    print("env paths:", {k: str(v) for k, v in
                         {"engine": C.resolve(BASE, C.DEFAULT_ENGINE_DIR),
                          "cuda": C.resolve(BASE, C.DEFAULT_CUDA_DIR), "models": md}.items()})
    print("engine ok:", ENV.engine_ok(C.resolve(BASE, C.DEFAULT_ENGINE_DIR)),
          " cuda ok:", ENV.cuda_ok(C.resolve(BASE, C.DEFAULT_CUDA_DIR)))

    # 注释剔除
    sample = '{"a": 1, // c1\n "b": "http://x//y", /* c2 */ "c": [1,2]}'
    parsed = json.loads(C.strip_jsonc(sample))
    ok &= parsed["b"] == "http://x//y" and parsed["c"] == [1, 2]
    print("jsonc ok:", parsed)

    print("port 8080 open:", M.port_open(8080), " next_free:", M.next_free_port(8080))
    print("ifaces:", [(i["ipv4"], i["alias"]) for i in M.list_ifaces()])
    print("gpu:", [(g["index"], g["used"], g["total"]) for g in M.gpu_stats()])
    print("engine_log:", M.find_engine_log())
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    ctk.set_appearance_mode("dark")
    app = Launcher()
    threading.Thread(target=app._monitor_worker, daemon=True).start()
    names = ["  模型与地址  ", "  部署环境  ", "  运行参数  ", "  模型下载  ", "  测速  "]
    for i, a in enumerate(sys.argv):
        if a == "--tab" and i + 1 < len(sys.argv):
            try:
                app.tabs.set(names[int(sys.argv[i + 1])])
            except Exception:
                pass
    if "--autostart" in sys.argv:          # 自测用：开界面后自动点启动
        app.after(1200, app.start)
    app.mainloop()