# -*- coding: utf-8 -*-
"""BasaltDeck · 模型下载器

要点（都是本次部署踩过的）：
  * 单连接只有 0.5–0.8 MB/s（国际 CDN 限速），必须多连接分块；
  * 两条网卡时按连接轮流 source_address 绑定，自动按快慢分担；
  * 断点续传：.part + bdstate.json 记录每块已写字节，暂停/关界面/断网都能接着下；
  * 服务器忽略 Range 回 200 时**不能**从头覆盖 .part，标记源异常并换源；
  * 完成后校验 sha256（优先仓库 .sha256 边车文件）。
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BasaltDeck/1.0"
CHUNK = 32 * 1024 * 1024


# ---------------------------------------------------------------- 仓库清单
def list_repo_files(base: str, repo: str, timeout: float = 40, tries: int = 3) -> list[dict]:
    """列出 HF 仓库文件（含大小与 LFS sha256）。429/网络抖动自动重试。"""
    url = f"{base}/api/models/{repo}/tree/main?recursive=true"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with opener.open(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            break
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2.0 * (i + 1))
                continue
            raise
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    else:
        if isinstance(last, urllib.error.HTTPError) and last.code == 429:
            raise RuntimeError("镜像限流（429）：稍等 1 分钟再刷新，或换「Hugging Face 官方」源")
        raise RuntimeError(f"读取仓库清单失败：{last}")
    out = []
    for f in data if isinstance(data, list) else []:
        if f.get("type") != "file":
            continue
        lfs = f.get("lfs") or {}
        out.append({"path": f["path"], "size": int(f.get("size") or 0),
                    "sha256": (lfs.get("oid") or "")})
    return out


def resolve_url(base: str, repo: str, filename: str) -> str:
    return f"{base}/{repo}/resolve/main/{urllib.parse.quote(filename)}"


def fetch_sha256(url: str, timeout: float = 20) -> str:
    """取 <url>.sha256（部分仓库提供），失败返回空。"""
    try:
        req = urllib.request.Request(url + ".sha256", headers={"User-Agent": UA})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            txt = r.read(4096).decode("utf-8", "replace")
        m = re.search(r"\b([0-9a-fA-F]{64})\b", txt)
        return m.group(1).lower() if m else ""
    except Exception:
        return ""


# ---------------------------------------------------------------- HTTP Range
def _connect(url: str, timeout: float, iface: str | None):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return http.client.HTTPSConnection(parts.hostname, parts.port or 443,
                                           timeout=timeout, source_address=(iface, 0) if iface else None)
    return http.client.HTTPConnection(parts.hostname, parts.port or 80,
                                      timeout=timeout, source_address=(iface, 0) if iface else None)


def probe_total(url: str, iface: str | None = None, timeout: float = 20) -> tuple[int, str, bool]:
    """返回 (总大小, 最终URL, 是否支持 Range)。逐跳跟随 302。

    先试 Range 0-0：206 + Content-Range 才算支持分段；回 200 则改用 HEAD 取长度，
    并标记为不支持 Range（单流下载）。
    """
    cur = url
    total, cur, ranged = 0, url, False
    for _ in range(6):
        parts = urllib.parse.urlsplit(cur)
        path = parts.path + (("?" + parts.query) if parts.query else "")
        conn = _connect(cur, timeout, iface)
        try:
            conn.request("GET", path, headers={"User-Agent": UA, "Range": "bytes=0-0",
                                               "Accept-Encoding": "identity"})
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location") or ""
                resp.read()
                cur = urllib.parse.urljoin(cur, loc)
                continue
            cr = resp.getheader("Content-Range") or ""
            m = re.search(r"/(\d+)", cr)
            resp.read()
            if resp.status == 206 and m:
                return int(m.group(1)), cur, True
            break
        finally:
            conn.close()

    # 没有 206：用 HEAD 取真实长度，按单流下载
    for _ in range(6):
        parts = urllib.parse.urlsplit(cur)
        path = parts.path + (("?" + parts.query) if parts.query else "")
        conn = _connect(cur, timeout, iface)
        try:
            conn.request("HEAD", path, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
            resp = conn.getresponse()
            cl = int(resp.getheader("Content-Length") or 0)
            resp.read()
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location") or ""
                cur = urllib.parse.urljoin(cur, loc)
                continue
            return cl, cur, False
        finally:
            conn.close()
    return total, cur, ranged


def open_range(url: str, start: int, end: int, iface: str | None, timeout: float = 30):
    """打开一个 Range 请求，返回 (conn, resp)；206 才可用。"""
    cur = url
    for _ in range(6):
        parts = urllib.parse.urlsplit(cur)
        path = parts.path + (("?" + parts.query) if parts.query else "")
        conn = _connect(cur, timeout, iface)
        conn.request("GET", path, headers={
            "User-Agent": UA, "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"})
        resp = conn.getresponse()
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.getheader("Location") or ""
            resp.read()
            conn.close()
            cur = urllib.parse.urljoin(cur, loc)
            continue
        return conn, resp
    raise RuntimeError("重定向层数过多")


def open_plain(url: str, iface: str | None, timeout: float = 30):
    """不带 Range 的普通 GET（源不支持分段时的单流下载）。"""
    cur = url
    for _ in range(6):
        parts = urllib.parse.urlsplit(cur)
        path = parts.path + (("?" + parts.query) if parts.query else "")
        conn = _connect(cur, timeout, iface)
        conn.request("GET", path, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
        resp = conn.getresponse()
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.getheader("Location") or ""
            resp.read()
            conn.close()
            cur = urllib.parse.urljoin(cur, loc)
            continue
        return conn, resp
    raise RuntimeError("重定向层数过多")


class RangeIgnored(RuntimeError):
    pass


# ---------------------------------------------------------------- 下载器
class Downloader(threading.Thread):
    """多连接分块下载 + 断点续传。回调都在工作线程里，UI 侧负责转成队列。"""

    def __init__(self, url: str, dest: Path, conns: int = 24, ifaces: list[str] | None = None,
                 on_progress=None, on_line=None, expect_sha256: str = ""):
        super().__init__(daemon=True)
        self.url = url
        self.dest = Path(dest)
        self.part = self.dest.with_name(self.dest.name + ".part")
        self.state_path = self.dest.with_name(self.dest.name + ".bdstate.json")
        self.conns = max(1, min(int(conns), 32))
        self.ifaces = [i for i in (ifaces or []) if i]
        self.on_progress = on_progress
        self.on_line = on_line or (lambda s: None)
        self.expect_sha256 = expect_sha256.lower()
        self.paused = threading.Event()
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.error: str | None = None
        self.total = 0
        self.chunks: list[dict] = []
        self._lock = threading.Lock()
        self._bytes = 0
        self._speed = 0.0
        self._final_url = url
        self.ranged = True
        self._fatal: str | None = None        # 工作线程的致命错误（别被「下载不完整」盖掉）

    # -- 回调工具 --
    def log(self, text: str):
        try:
            self.on_line(text)
        except Exception:
            pass

    def _report(self):
        if self.on_progress:
            with self._lock:
                done = sum(c["done"] for c in self.chunks)
            try:
                self.on_progress(done, self.total, self._speed)
            except Exception:
                pass

    # -- 准备 --
    def prepare(self):
        self.dest.parent.mkdir(parents=True, exist_ok=True)
        if self.dest.is_file() and self.dest.stat().st_size > 0:
            if not self.expect_sha256 or sha256_file(self.dest) == self.expect_sha256:
                self.total = self.dest.stat().st_size
                self.done.set()
                self.log(f"[跳过] 已存在且校验通过：{self.dest.name}")
                return False
        iface = self.ifaces[0] if self.ifaces else None
        self.total, self._final_url, self.ranged = probe_total(self.url, iface)
        if self.total <= 0:
            raise RuntimeError("无法获取文件大小（服务器没给 Content-Length/Content-Range）")
        if not self.ranged:
            self.log("[提示] 该源不支持 Range（回 200），改为单流下载：断点续传不可用")
        self.log(f"[信息] 文件大小 {self.total / 2**30:.2f} GiB，"
                 f"{self.conns if self.ranged else 1} 连接")

        chunks = []
        for s in range(0, self.total, CHUNK):
            e = min(s + CHUNK, self.total) - 1
            chunks.append({"start": s, "end": e, "done": 0})

        self.chunks = chunks
        part_ok = self.part.exists() and self.part.stat().st_size == self.total
        if not part_ok:
            with open(self.part, "wb") as f:
                f.truncate(self.total)
        st = {}
        if part_ok:
            try:
                st = json.loads(self.state_path.read_text(encoding="utf-8"))
            except Exception:
                st = {}
        if self.ranged and st.get("total") == self.total and len(st.get("chunks") or []) == len(chunks):
            for c, old in zip(chunks, st["chunks"]):
                c["done"] = max(0, min(int(old.get("done") or 0), c["end"] - c["start"] + 1))
            have = sum(c["done"] for c in chunks)
            if have:
                self.log(f"[续传] 从 {have / 2**30:.2f} GiB 处继续（{have * 100 // self.total}%）")
        return True

    def _save_state(self, force: bool = False):
        try:
            payload = {"url": self.url, "total": self.total,
                       "chunks": [{"done": c["done"]} for c in self.chunks]}
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(tmp, self.state_path)
        except Exception:
            pass

    # -- 工作线程 --
    def _worker(self, wid: int):
        iface = self.ifaces[wid % len(self.ifaces)] if self.ifaces else None
        idx = wid
        while idx < len(self.chunks):
            c = self.chunks[idx]
            length = c["end"] - c["start"] + 1
            guard = 0
            while c["done"] < length:
                if self.cancelled.is_set():
                    return
                if self.paused.is_set():
                    time.sleep(0.2)
                    continue
                pos = c["start"] + c["done"]
                try:
                    conn, resp = open_range(self.url, pos, c["end"], iface)
                    if resp.status != 206:
                        resp.read()
                        conn.close()
                        raise RangeIgnored(
                            f"服务器忽略 Range 返回 {resp.status}（源不支持续传，需从头下载）")
                    with open(self.part, "r+b") as f:
                        f.seek(pos)
                        while c["done"] < length:
                            if self.cancelled.is_set():
                                conn.close()
                                return
                            if self.paused.is_set():
                                break
                            buf = resp.read(1 << 20)
                            if not buf:
                                break
                            f.write(buf)
                            c["done"] += len(buf)
                    conn.close()
                    guard = 0
                except RangeIgnored:
                    raise
                except Exception as e:
                    guard += 1
                    if guard > 6:
                        raise RuntimeError(f"连接反复失败：{type(e).__name__} {e}") from e
                    time.sleep(min(2.0 * guard, 8))
            idx += self.conns

    def _worker_plain(self, _wid: int = 0):
        """源不支持 Range：单流顺序写入，暂停/断线从 0 重下。"""
        iface = self.ifaces[0] if self.ifaces else None
        c = self.chunks[0]
        length = self.total
        attempts = 0
        while c["done"] < length:
            if self.cancelled.is_set() or self.paused.is_set():
                if self.paused.is_set() and not self.cancelled.is_set():
                    c["done"] = 0
                    self.log("[暂停] 该源不支持续传，恢复后需从头下载")
                    while self.paused.is_set() and not self.cancelled.is_set():
                        time.sleep(0.2)
                    if self.cancelled.is_set():
                        return
                else:
                    return
            try:
                conn, resp = open_plain(self.url, iface)
                if resp.status != 200:
                    resp.read()
                    conn.close()
                    raise RuntimeError(f"HTTP {resp.status}")
                with open(self.part, "r+b") as f:
                    pos = c["done"]
                    f.seek(pos)
                    while c["done"] < length:
                        if self.cancelled.is_set() or self.paused.is_set():
                            break
                        buf = resp.read(1 << 20)
                        if not buf:
                            break
                        f.write(buf)
                        c["done"] += len(buf)
                conn.close()
                if c["done"] < length:
                    attempts += 1
                    if attempts > 5:
                        raise RuntimeError(f"单流下载反复中断（{c['done']}/{length} 字节）")
            except Exception as e:
                self.log(f"[重试] {type(e).__name__} {e}")
                time.sleep(2)

    def _guard(self, fn, *args):
        """工作线程兜底：异常记进 _fatal 并让主循环停下，不把真正的原因吞成「下载不完整」。"""
        try:
            fn(*args)
        except RangeIgnored as e:
            self._fatal = f"源不支持断点续传：{e}"
            self.cancelled.set()
        except BaseException as e:          # noqa: BLE001
            self._fatal = f"{type(e).__name__}: {e}"
            self.cancelled.set()

    def run(self):
        try:
            if not self.prepare():
                return
            if not self.ranged:
                threads = [threading.Thread(target=self._guard, args=(self._worker_plain,), daemon=True)]
            else:
                threads = [threading.Thread(target=self._guard, args=(self._worker, i), daemon=True)
                           for i in range(min(self.conns, len(self.chunks)))]
            for t in threads:
                t.start()

            t0, b0 = time.time(), 0
            while any(t.is_alive() for t in threads):
                if self.cancelled.is_set():
                    for t in threads:
                        t.join(timeout=1.0)
                    self._save_state()
                    if self._fatal:
                        raise RuntimeError(self._fatal)
                    self.log("[已取消] 已下载部分保留，下次可继续")
                    return
                with self._lock:
                    done = sum(c["done"] for c in self.chunks)
                now = time.time()
                if now - t0 >= 1.0:
                    self._speed = (done - b0) / (now - t0)
                    t0, b0 = now, done
                    self._bytes = done
                    self._save_state()
                    self._report()
                time.sleep(0.25)

            for t in threads:
                t.join()
            if self._fatal:
                raise RuntimeError(self._fatal)
            self._bytes = sum(c["done"] for c in self.chunks)
            self._report()
            if self._bytes < self.total:
                raise RuntimeError(f"下载不完整：{self._bytes}/{self.total}")

            self.log("[校验] 计算 sha256…")
            got = sha256_file(self.part)
            want = self.expect_sha256
            if not want:
                self.log(f"[校验] sha256 = {got}")
            elif got != want:
                # 校验失败说明 .part 已经损坏：连进度一起清掉，否则下次会「续传完成 → 又校验失败」死循环
                for fp in (self.part, self.state_path):
                    try:
                        fp.unlink()
                    except OSError:
                        pass
                self.log("[校验] sha256 不一致，已删除损坏的 .part 与进度，重下即可")
                raise RuntimeError(f"sha256 不一致\n期望 {want}\n实际 {got}")
            else:
                self.log("[校验] sha256 与仓库一致")
            os.replace(self.part, self.dest)
            try:
                self.state_path.unlink()
            except OSError:
                pass
            self.log(f"[完成] {self.dest}")
        except RangeIgnored as e:
            self.error = f"源不支持断点续传：{e}"
            self.log(f"[错误] {self.error}")
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            self.log(f"[错误] {self.error}")
        finally:
            self.done.set()


def sha256_file(path: Path, chunk: int = 4 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} PB"


def eta_text(done: int, total: int, speed: float) -> str:
    if speed <= 0 or total <= 0:
        return "--"
    left = max(0, total - done) / speed
    m, s = divmod(int(left), 60)
    return f"{m} 分 {s} 秒"
