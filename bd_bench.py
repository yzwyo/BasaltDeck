# -*- coding: utf-8 -*-
"""BasaltDeck · 测速

两条路子：
  1) 短测：直接打 /v1/chat/completions，读返回里的 timings（引擎自报 tok/s、草稿接受率）；
  2) 标准测：调用 bin/basalt-bench.exe（-p 预填充深度 / -t 解码夹具），原始输出直接给用户看，
     不猜它的表格格式。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000


def chat_once(port: int, model: str, prompt: str, max_tokens: int = 512,
              temperature: float = 1.0, api_key: str = "", timeout: float = 600,
              host: str = "127.0.0.1") -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": int(max_tokens),
        "temperature": float(temperature),
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"http://{host}:{int(port)}/v1/chat/completions", data=data,
                                 headers={"Content-Type": "application/json"})
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    t0 = time.time()
    try:
        with opener.open(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"HTTP {e.code}: {detail}")
    wall = time.time() - t0
    t = body.get("timings") or {}
    usage = body.get("usage") or {}
    text = ""
    try:
        text = body["choices"][0]["message"]["content"] or ""
    except Exception:
        pass
    acc = ""
    if t.get("draft_n"):
        n, d = int(t.get("draft_n_accepted") or 0), int(t.get("draft_n") or 0)
        acc = f"{n}/{d} ({n * 100 // max(1, d)}%)"
    return {
        "wall": wall,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "decode": float(t.get("predicted_per_second") or 0),
        "prefill": float(t.get("prompt_per_second") or 0),
        "draft": acc,
        "cache_hit": t.get("expert_cache_hit"),
        "chars": len(text),
        "text": text,
    }


class ShortBench(threading.Thread):
    """跑 N 次同一题，统计 tok/s 与接受率。"""

    def __init__(self, port: int, model: str, prompt: str, max_tokens: int, runs: int,
                 api_key: str = "", on_row=None, on_line=None):
        super().__init__(daemon=True)
        self.port, self.model, self.prompt = port, model, prompt
        self.max_tokens, self.runs, self.api_key = max_tokens, max(1, runs), api_key
        self.on_row = on_row or (lambda r: None)
        self.on_line = on_line or (lambda s: None)
        self.rows: list[dict] = []
        self.stop_flag = threading.Event()

    def run(self):
        for i in range(self.runs):
            if self.stop_flag.is_set():
                break
            self.on_line(f"—— 第 {i + 1}/{self.runs} 次 ——")
            try:
                r = chat_once(self.port, self.model, self.prompt, self.max_tokens,
                              api_key=self.api_key)
            except Exception as e:
                self.on_line(f"[失败] {e}")
                continue
            r["idx"] = i + 1
            self.rows.append(r)
            self.on_line(f"输出 {r['completion_tokens']} tok / {r['wall']:.1f}s，"
                         f"解码 {r['decode']:.1f} tok/s，预填充 {r['prefill']:.0f} tok/s，"
                         f"草稿 {r['draft'] or '-'}")
            self.on_row(r)
        if self.rows:
            best = max(r["decode"] for r in self.rows)
            avg = sum(r["decode"] for r in self.rows) / len(self.rows)
            self.on_line(f"== 汇总：{len(self.rows)} 次，平均 {avg:.1f} tok/s，最高 {best:.1f} tok/s ==")


class BenchTool(threading.Thread):
    """调用官方 basalt-bench，逐行回调原始输出。"""

    def __init__(self, engine_dir: Path, model_path: Path, depths: str = "", fixtures: str = "",
                 extra: str = "", on_line=None, cuda_dir: str = ""):
        super().__init__(daemon=True)
        self.engine_dir = Path(engine_dir)
        self.model_path = Path(model_path)
        self.depths = depths.strip()
        self.fixtures = fixtures.strip()
        self.extra = extra.strip()
        self.cuda_dir = str(cuda_dir or "").strip()
        self.on_line = on_line or (lambda s: None)
        self.proc: subprocess.Popen | None = None
        self.stop_flag = threading.Event()

    def run(self):
        exe = self.engine_dir / "bin" / "basalt-bench.exe"
        if not exe.is_file():
            self.on_line(f"[错误] 找不到 {exe}")
            return
        cmd = [str(exe), "--model", str(self.model_path)]
        if self.depths:
            cmd += ["-p", self.depths]
        if self.fixtures:
            cmd += ["-t", self.fixtures]
        if self.extra:
            import shlex
            cmd += shlex.split(self.extra)
        self.on_line("命令：" + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        env = dict(os.environ)
        if self.cuda_dir:
            env["PATH"] = self.cuda_dir + os.pathsep + env.get("PATH", "")
        env["PYTHONUTF8"] = "1"
        env["NO_PROXY"] = "*"
        env["no_proxy"] = "*"
        try:
            self.proc = subprocess.Popen(cmd, cwd=str(self.engine_dir), env=env,
                                         stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         creationflags=CREATE_NO_WINDOW)
        except Exception as e:
            self.on_line(f"[错误] {e}")
            return
        buf = b""
        while True:
            if self.stop_flag.is_set():
                try:
                    self.proc.terminate()
                except Exception:
                    pass
                break
            chunk = self.proc.stdout.read(4096) if self.proc.stdout else b""
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                for enc in ("utf-8", "gbk"):
                    try:
                        text = line.decode(enc)
                        break
                    except UnicodeDecodeError:
                        text = line.decode("utf-8", "replace")
                if text.strip():
                    self.on_line(text.rstrip())
        self.proc.wait()
        self.on_line(f"[结束] 退出码 {self.proc.returncode}")
