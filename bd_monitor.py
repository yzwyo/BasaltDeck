# -*- coding: utf-8 -*-
"""BasaltDeck · 进程 / 端口 / 日志 / 显存监控

负责 basalt.exe serve 的整套生命周期：
  start  → Popen(stdout 落盘) + 记录 state.json
  health → GET /health 轮询
  stop   → 先 POST /v1/unload 释放显存，再 terminate，3 秒不退才 kill 进程树
  adopt  → 启动器重开后按 state + 端口探测接管仍在跑的服务
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


# ---------------------------------------------------------------- 端口 / HTTP
def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def next_free_port(start: int, host: str = "127.0.0.1", tries: int = 20) -> int:
    for i in range(tries):
        p = int(start) + i
        if p > 65535:
            break
        if not port_open(p, host):
            return p
    return int(start)


def http_json(port: int, path: str = "/health", timeout: float = 2.0,
              api_key: str = "", host: str = "127.0.0.1"):
    """返回 (obj, status)；连接失败返回 (None, 0)。"""
    url = f"http://{host}:{int(port)}{path}"
    req = urllib.request.Request(url)
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read()
            try:
                return json.loads(body.decode("utf-8", "replace")), r.status
            except json.JSONDecodeError:
                return None, r.status
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8", "replace")), e.code
        except Exception:
            return None, e.code
    except Exception:
        return None, 0


def http_post(port: int, path: str, payload: dict, timeout: float = 3.0,
              api_key: str = "", host: str = "127.0.0.1"):
    url = f"http://{host}:{int(port)}{path}"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace")), r.status
    except Exception as e:
        return None, getattr(e, "code", 0)


# ---------------------------------------------------------------- 进程
def find_pid_on_port(port: int) -> int | None:
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True,
                             timeout=6, creationflags=CREATE_NO_WINDOW)
        for line in out.stdout.decode("mbcs", "replace").splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1].endswith(f":{int(port)}") and parts[3] == "LISTENING":
                pid = int(parts[4])
                if pid > 4:
                    return pid
    except Exception:
        pass
    return None


def pid_is_basalt(pid) -> bool:
    """PID 是否仍是 basalt 引擎进程（防止状态文件里的旧 PID 被系统复用成别的进程后误判为在运行）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0 or not pid_alive(pid):
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        h = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
            k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD,
                                                       ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)]
            ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
            name = os.path.basename(buf.value or "").lower()
            return bool(ok) and name.startswith("basalt")
        finally:
            k32.CloseHandle.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle(h)
    except Exception:
        return False


def listening_ports() -> set[int]:
    """GetTcpTable2 直读 IPv4 LISTEN 端口（毫秒级）。
    本机 loopback 连接被防火墙/筛选延迟 ~2 s 才返回 ECONNREFUSED，
    先查监听表可避免对一堆关闭端口逐个发 HTTP 白等超时。"""
    import ctypes
    from ctypes import wintypes

    class MIB_TCPROW2(ctypes.Structure):
        _fields_ = [("dwState", wintypes.DWORD), ("dwLocalAddr", wintypes.DWORD),
                    ("dwLocalPort", wintypes.DWORD), ("dwRemoteAddr", wintypes.DWORD),
                    ("dwRemotePort", wintypes.DWORD), ("dwOwningPid", wintypes.DWORD),
                    ("dwOffloadState", ctypes.c_int)]

    class MIB_TCPTABLE2(ctypes.Structure):
        _fields_ = [("dwNumEntries", wintypes.DWORD), ("table", MIB_TCPROW2 * 1)]

    fn = ctypes.WinDLL("iphlpapi", use_last_error=True).GetTcpTable2
    fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
    fn.restype = wintypes.DWORD
    size = wintypes.DWORD(0)
    buf = None
    for _ in range(3):
        rc = fn(buf, ctypes.byref(size), False)
        if rc == 122:                               # ERROR_INSUFFICIENT_BUFFER
            buf = ctypes.create_string_buffer(size.value)
            continue
        if rc != 0:
            raise ctypes.WinError(rc)
        break
    else:
        raise OSError("GetTcpTable2 缓冲区大小不稳定")
    if buf is None:
        return set()
    tbl = ctypes.cast(buf, ctypes.POINTER(MIB_TCPTABLE2)).contents
    rows = ctypes.cast(ctypes.addressof(tbl.table),
                       ctypes.POINTER(MIB_TCPROW2 * tbl.dwNumEntries)).contents
    # MIB_TCP_STATE_LISTEN=2；127.0.0.1 = 0x0100007F；0.0.0.0 = 0
    return {socket.ntohs(r.dwLocalPort) for r in rows
            if r.dwState == 2 and r.dwLocalAddr in (0, 0x0100007F)}


def serves_basalt(port: int, timeout: float = 1.0) -> bool:
    """端口上是否真的是 Basalt 服务：/health 的 service 为 basalt（加载中 503 的 JSON 也算）。
    先用监听表过滤没在听的端口，避免 loopback 探测的秒级延迟。"""
    try:
        if int(port) not in listening_ports():
            return False
    except Exception:
        pass
    try:
        obj, status = http_json(int(port), "/health", timeout=timeout)
    except Exception:
        return False
    if not isinstance(obj, dict):
        return False
    return obj.get("service") == "basalt" or ("loaded" in obj and status in (200, 503))


def pid_alive(pid) -> bool:
    if not pid:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"],
                             capture_output=True, timeout=6, creationflags=CREATE_NO_WINDOW)
        return str(int(pid)) in out.stdout.decode("mbcs", "replace")
    except Exception:
        return False


def kill_tree(pid) -> bool:
    if not pid:
        return False
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(int(pid))],
                       capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
        return True
    except Exception:
        return False


def _list_ifaces_win32() -> list[dict]:
    """iphlpapi.GetAdaptersAddresses 直读网卡（毫秒级，无子进程）。
    结构布局照 MSDN 的 IP_ADAPTER_ADDRESSES_LH / IP_ADAPTER_UNICAST_ADDRESS_LH /
    IP_ADAPTER_GATEWAY_ADDRESS_LH，取到 FriendlyName、IPv4、默认网关。"""
    import ctypes
    from ctypes import wintypes

    class _SOCKADDR_IN(ctypes.Structure):
        _fields_ = [("sin_family", wintypes.USHORT), ("sin_port", wintypes.USHORT),
                    ("sin_addr", ctypes.c_ubyte * 4), ("sin_zero", ctypes.c_char * 8)]

    class _SOCKET_ADDRESS(ctypes.Structure):
        _fields_ = [("lpSockaddr", ctypes.c_void_p), ("iSockaddrLength", ctypes.c_int)]

    class _ADAPTER_UNICAST(ctypes.Structure):
        _fields_ = [("Length", wintypes.ULONG), ("Flags", wintypes.DWORD),
                    ("Next", ctypes.c_void_p), ("Address", _SOCKET_ADDRESS)]

    class _ADAPTER_GATEWAY(ctypes.Structure):
        _fields_ = [("Length", wintypes.ULONG), ("Flags", wintypes.DWORD),
                    ("Next", ctypes.c_void_p), ("Address", _SOCKET_ADDRESS)]

    class _ADAPTER_ADDRESSES(ctypes.Structure):
        pass

    _ADAPTER_ADDRESSES._fields_ = [
        ("Length", wintypes.ULONG), ("IfIndex", wintypes.DWORD),
        ("Next", ctypes.c_void_p),
        ("AdapterName", ctypes.c_char_p),
        ("FirstUnicastAddress", ctypes.POINTER(_ADAPTER_UNICAST)),
        ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p),
        ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", wintypes.LPWSTR),
        ("Description", wintypes.LPWSTR),
        ("FriendlyName", wintypes.LPWSTR),
        ("PhysicalAddress", ctypes.c_ubyte * 8),
        ("PhysicalAddressLength", wintypes.DWORD),
        ("Flags", wintypes.DWORD),
        ("Mtu", wintypes.DWORD),
        ("IfType", wintypes.DWORD),
        ("OperStatus", ctypes.c_int),
        ("Ipv6IfIndex", wintypes.DWORD),
        ("ZoneIndices", wintypes.DWORD * 16),
        ("FirstPrefix", ctypes.c_void_p),
        ("TransmitLinkSpeed", ctypes.c_ulonglong),
        ("ReceiveLinkSpeed", ctypes.c_ulonglong),
        ("FirstWinsServerAddress", ctypes.c_void_p),
        ("FirstGatewayAddress", ctypes.POINTER(_ADAPTER_GATEWAY)),
    ]

    def ipv4_of(ptr) -> str:
        sa = ptr.Address.lpSockaddr
        if not sa:
            return ""
        sin = ctypes.cast(sa, ctypes.POINTER(_SOCKADDR_IN)).contents
        if sin.sin_family != 2:                     # AF_INET
            return ""
        ip = ".".join(str(b) for b in sin.sin_addr)
        return "" if ip.startswith(("127.", "0.")) else ip

    fn = ctypes.WinDLL("iphlpapi", use_last_error=True).GetAdaptersAddresses
    fn.argtypes = [wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG)]
    fn.restype = wintypes.DWORD
    # AF_UNSPEC=0；跳过 anycast/multicast/dns(0x000E)，加 INCLUDE_GATEWAYS(0x0080)
    flags = 0x000E | 0x0080
    size = wintypes.ULONG(0)
    buf = None
    for _ in range(3):
        rc = fn(0, flags, None, buf, ctypes.byref(size))
        if rc == 111:                               # ERROR_BUFFER_OVERFLOW
            buf = ctypes.create_string_buffer(size.value)
            continue
        if rc != 0:
            raise ctypes.WinError(rc)
        if buf is None:
            return []
        break
    else:
        raise OSError("GetAdaptersAddresses 缓冲区大小不稳定")

    out = []
    ad_ptr = ctypes.cast(buf, ctypes.POINTER(_ADAPTER_ADDRESSES))
    while ad_ptr:
        ad = ad_ptr.contents
        # IF_TYPE_SOFTWARE_LOOPBACK=24；IF_OPER_STATUS_UP=1
        if ad.IfType != 24 and ad.OperStatus == 1:
            ip = ""
            u = ad.FirstUnicastAddress
            while u:
                ip = ipv4_of(u.contents)
                if ip and not ip.startswith("169.254."):
                    break
                ip = ""
                u = (ctypes.cast(u.contents.Next, ctypes.POINTER(_ADAPTER_UNICAST))
                     if u.contents.Next else None)
            if ip:
                gw = ""
                g = ad.FirstGatewayAddress
                while g:
                    cand = ipv4_of(g.contents)
                    if cand:
                        gw = cand
                        break
                    g = (ctypes.cast(g.contents.Next, ctypes.POINTER(_ADAPTER_GATEWAY))
                         if g.contents.Next else None)
                out.append({"alias": ad.FriendlyName or "", "ipv4": ip, "gw": gw})
        ad_ptr = (ctypes.cast(ad.Next, ctypes.POINTER(_ADAPTER_ADDRESSES))
                  if ad.Next else None)
    return out


def _list_ifaces_ipconfig() -> list[dict]:
    """备用：ipconfig 文本解析（约 30–60 ms，不启 PowerShell）。"""
    try:
        out = subprocess.run(["ipconfig"], capture_output=True, timeout=5,
                             creationflags=CREATE_NO_WINDOW)
        txt = out.stdout.decode("mbcs", "replace")
        blocks = re.split(r"\n\s*\n", txt)
        res = []
        for b in blocks:
            m_name = re.search(r"^(?:Ethernet|Wireless|无线|以太|本地连接)[^\n:]*:\s*(.+)$",
                               b, re.M | re.I)
            m_ip = re.search(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", b, re.I)
            m_gw = re.search(r"(?:Default Gateway|默认网关)[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", b, re.I)
            if m_ip:
                ip = m_ip.group(1)
                if not ip.startswith(("127.", "169.254.", "0.")):
                    res.append({"alias": (m_name.group(1).strip() if m_name else ""),
                                "ipv4": ip, "gw": (m_gw.group(1) if m_gw else "")})
        return res
    except Exception:
        return []


def list_ifaces() -> list[dict]:
    """列出可用 IPv4 网卡：[{alias, ipv4, gw}]。
    v1.6.0 提速：改 iphlpapi.GetAdaptersAddresses 直读（毫秒级），
    原 PowerShell Get-NetIPConfiguration 实测要 2.8–3.3 s。"""
    try:
        data = _list_ifaces_win32()
        if data:
            return data
    except Exception:
        pass
    return _list_ifaces_ipconfig()


def gpu_stats() -> list[dict]:
    try:
        out = subprocess.run(["nvidia-smi",
                              "--query-gpu=index,name,memory.used,memory.total,utilization.gpu",
                              "--format=csv,noheader,nounits"],
                             capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW)
        rows = []
        for line in out.stdout.decode("utf-8", "replace").splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 5:
                rows.append({"index": parts[0], "name": parts[1],
                             "used": int(float(parts[2])), "total": int(float(parts[3])),
                             "util": parts[4]})
        return rows
    except Exception:
        return []


# ---------------------------------------------------------------- 日志
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
RE_TOK = re.compile(r"(\d+)\s+generated in\s+(\d+(?:\.\d+)?)\s*ms\s*\((\d+(?:\.\d+)?)\s*tok/s\)")
RE_PROMPT = re.compile(r"prompt\s+(\d+)\s+tokens")
RE_DRAFT = re.compile(r"drafts? accepted\s+(\d+)\s+of\s+(\d+)")
RE_CACHE = re.compile(r"expert cache hit rate:\s*([\d.]+)\s*%")
RE_PREFILL = re.compile(r"prompt.*?([\d.]+)\s*tok/s")


class LogTailer(threading.Thread):
    """增量 tail 一个日志文件，行回调。"""

    def __init__(self, path: Path, on_line, preload: int = 0):
        super().__init__(daemon=True)
        self.path = Path(path)
        self.on_line = on_line
        self.preload = preload
        self._stop = threading.Event()
        self._pos = 0

    def stop(self):
        self._stop.set()

    def run(self):
        while not self._stop.is_set():
            try:
                if not self.path.is_file():
                    time.sleep(0.4)
                    continue
                size = self.path.stat().st_size
                if size < self._pos:          # 被截断/重写
                    self._pos = 0
                if size == self._pos:
                    time.sleep(0.25)
                    continue
                with open(self.path, "rb") as f:
                    f.seek(self._pos)
                    chunk = f.read(262144)
                    self._pos = f.tell()
                for enc in ("utf-8", "gbk"):
                    try:
                        text = chunk.decode(enc)
                        break
                    except UnicodeDecodeError:
                        text = chunk.decode("utf-8", "replace")
                text = ANSI_RE.sub("", text)
                for line in text.splitlines():
                    if line.strip():
                        try:
                            self.on_line(line)
                        except Exception:
                            pass
            except Exception:
                time.sleep(0.5)


def find_engine_log(timeout_hint: Path | None = None) -> Path | None:
    """basalt 把引擎日志写在 %LOCALAPPDATA%\\.cache\\basalt\\<hash>\\engine.log，取最新的一份。"""
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / ".cache" / "basalt"
    try:
        logs = sorted(base.glob("*/engine.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        return logs[0] if logs else None
    except OSError:
        return None


# ---------------------------------------------------------------- 服务
class ServiceManager:
    """basalt.exe serve 的启动 / 停止 / 接管。"""

    def __init__(self, state_path: Path, on_line):
        self.state_path = Path(state_path)
        self.on_line = on_line
        self.proc: subprocess.Popen | None = None
        self.pid: int | None = None
        self.port: int | None = None
        self.api_key = ""
        self.console_log: Path | None = None
        self.engine_log: Path | None = None
        self.attached = False
        self.started_at: float = 0.0
        self.config_name = ""
        self._fh = None
        self._tailers: list[LogTailer] = []
        self.last: dict = {}
        self.gen = 0                 # 启动/停止代次：用于丢弃跨代次的旧监控快照

    # -- 状态文件 --
    def save_state(self):
        if not self.port:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps({
                "pid": self.pid, "port": self.port, "console_log": str(self.console_log or ""),
                "engine_log": str(self.engine_log or ""), "started": self.started_at,
                "config": self.config_name, "gen": self.gen,
            }, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def clear_state(self, force: bool = False) -> bool:
        """删除状态文件；只要本实例端口仍有 Basalt 服务就拒绝删除，防止误判导致接管断链。"""
        if not force and self.port and serves_basalt(self.port, timeout=0.8):
            return False
        try:
            self.state_path.unlink()
        except OSError:
            pass
        return True

    def load_state(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _candidate_ports(self) -> list[int]:
        """用于状态文件缺失时的端口兜底扫描：运行配置里出现过的端口 + 8080..8089。"""
        ports: list[int] = []

        def add(p):
            try:
                p = int(p)
            except (TypeError, ValueError):
                return
            if 1024 < p < 65536 and p not in ports:
                ports.append(p)

        add(self.port)
        for p in range(8080, 8090):
            add(p)
        try:
            for f in self.state_path.parent.glob("*.json"):
                try:
                    obj = json.loads(f.read_text(encoding="utf-8"))
                    if isinstance(obj, dict):
                        add((obj.get("server") or {}).get("port"))
                except Exception:
                    pass
        except OSError:
            pass
        return ports

    def running_service(self) -> tuple[int, dict]:
        """找到仍在运行的 Basalt 服务，返回 (port, state)；否则 (0, {})。
        优先读状态文件；状态缺失或失效时按候选端口 + /health 兜底并回写状态文件。
        用于界面自愈：本地 running 标志丢失时，靠端口事实恢复「运行中」。"""
        st = self.load_state()
        try:
            port = int(st.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        if port and serves_basalt(port, timeout=1.0):
            return (port, st)
        for p in self._candidate_ports():
            if serves_basalt(p, timeout=0.6):
                st = {
                    "pid": find_pid_on_port(p), "port": p,
                    "console_log": str(self.state_path.parent / "logs" / f"basalt-{p}.console.log"),
                    "engine_log": str(find_engine_log() or ""), "started": time.time(),
                    "config": "",
                }
                try:
                    self.state_path.parent.mkdir(parents=True, exist_ok=True)
                    self.state_path.write_text(json.dumps(st, ensure_ascii=False, indent=1),
                                               encoding="utf-8")
                except OSError:
                    pass
                return (p, st)
        return (0, {})

    def has_tailers(self) -> bool:
        return bool(self._tailers)

    def ensure_tailers(self):
        """重新接管时补上日志管道（不重复启动）。"""
        if not self._tailers and self.console_log:
            self._start_tailers(self.console_log, self.engine_log)

    # -- 日志管道 --
    def _start_tailers(self, console_log: Path, engine_log: Path | None):
        self.stop_tailers()
        if console_log and Path(console_log).exists():
            t = LogTailer(Path(console_log), self._emit)
            t.start()
            self._tailers.append(t)
        if engine_log and Path(engine_log).exists():
            t = LogTailer(Path(engine_log), self._emit)
            t.start()
            self._tailers.append(t)

    def stop_tailers(self):
        for t in self._tailers:
            t.stop()
        self._tailers = []

    def _emit(self, line: str):
        m = RE_TOK.search(line)
        if m:
            self.last = {"completion": int(m.group(1)), "ms": float(m.group(2)),
                         "tok_s": float(m.group(3))}
        d = RE_DRAFT.search(line)
        if d:
            tot = max(1, int(d.group(2)))
            self.last["draft_acc"] = f"{int(d.group(1))}/{tot} ({int(d.group(1)) * 100 // tot}%)"
        c = RE_CACHE.search(line)
        if c:
            self.last["cache_hit"] = f"{c.group(1)}%"
        p = RE_PROMPT.search(line)
        if p:
            self.last["prompt"] = int(p.group(1))
        self.on_line(line)

    # -- 启动 --
    def start(self, engine_dir: Path, cuda_dir: str, config_path: Path, port: int,
              api_key: str = "", log_dir: Path | None = None,
              config_name: str = "") -> tuple[bool, str]:
        engine_dir = Path(engine_dir)
        exe = engine_dir / "bin" / "basalt.exe"
        if not exe.is_file():
            return False, f"引擎不存在：{exe}"
        log_dir = Path(log_dir) if log_dir else self.state_path.parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.console_log = log_dir / f"basalt-{port}.console.log"
        cmd = [str(exe), "serve", "--config", str(config_path)]
        if api_key:
            cmd += ["--api-key", api_key]

        env = dict(os.environ)
        if cuda_dir:
            env["PATH"] = str(cuda_dir) + os.pathsep + env.get("PATH", "")
        env["PYTHONUTF8"] = "1"
        env["NO_PROXY"] = "*"
        env["no_proxy"] = "*"

        try:
            self._fh = open(self.console_log, "wb", buffering=0)
            self.proc = subprocess.Popen(
                cmd, cwd=str(engine_dir), env=env, stdin=subprocess.DEVNULL,
                stdout=self._fh, stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
        except Exception as e:
            return False, f"启动失败：{e}"

        self.gen += 1
        self.pid = self.proc.pid
        self.port = int(port)
        self.api_key = api_key
        self.attached = False
        self.started_at = time.time()
        self.config_name = config_name
        self.engine_log = None
        self._start_tailers(self.console_log, None)
        self.save_state()
        return True, f"已启动 PID {self.pid}"

    # -- 接管 --
    def adopt(self) -> dict:
        st = self.load_state()
        port = st.get("port")
        pid = st.get("pid")
        if not (pid_is_basalt(pid) or (port and serves_basalt(int(port), timeout=1.0))):
            # 状态文件缺失或已失效：兜底扫描端口，找回仍在跑的服务
            port, st = self.running_service()
            if not port:
                self.clear_state(force=True)
                return {}
            pid = st.get("pid")
        self.gen += 1
        self.port = int(port)
        self.pid = int(pid) if pid_is_basalt(pid) else (find_pid_on_port(int(port)) or None)
        self.attached = True
        self.proc = None
        self.started_at = float(st.get("started") or time.time())
        self.console_log = Path(st["console_log"]) if st.get("console_log") else None
        self.engine_log = Path(st["engine_log"]) if st.get("engine_log") else find_engine_log()
        self.config_name = str(st.get("config") or "")
        if self.console_log:
            self._start_tailers(self.console_log, self.engine_log)
        self.save_state()
        return st

    # -- 健康 --
    def health(self) -> dict | None:
        if not self.port:
            return None
        obj, status = http_json(self.port, "/health", timeout=1.6, api_key=self.api_key)
        return obj if status == 200 else None

    def status(self) -> dict | None:
        """/v1/status 里有 last_timings 与 machine，比解析日志更准。"""
        if not self.port:
            return None
        obj, code = http_json(self.port, "/v1/status", timeout=1.8, api_key=self.api_key)
        return obj if code == 200 else None

    def alive(self) -> bool:
        if self.proc is not None and self.proc.poll() is None:
            return True
        if self.pid and pid_is_basalt(self.pid):
            return True
        return bool(self.port and serves_basalt(self.port, timeout=0.8))

    # -- 停止 --
    def stop(self, graceful: bool = True, log=print) -> bool:
        self.gen += 1                 # 停止期间的旧快照全部作废
        port = int(self.port or 0)
        roots: list[int] = []

        def add(p):
            try:
                p = int(p or 0)
            except (TypeError, ValueError):
                return
            if p > 4 and p not in roots:
                roots.append(p)

        add(self.pid)
        if self.proc is not None:
            add(self.proc.pid)
        if port:
            add(find_pid_on_port(port))
        if not port and not roots:
            return False

        if graceful and port and port_open(port):
            obj, status = http_post(port, "/v1/unload", {"model": None},
                                    timeout=8, api_key=self.api_key)
            log(f"[停止] POST /v1/unload → {status} {json.dumps(obj, ensure_ascii=False) if obj else ''}")

        # 关键顺序：必须先用 taskkill /T 杀整棵进程树，再考虑 terminate。
        # 之前先 proc.terminate() 只杀掉了顶层 basalt.exe 壳，真正监听端口的
        # python.exe / 引擎成了孤儿；而顶层 PID 已死，pid_alive() 为假，
        # kill_tree() 被跳过 → 端口一直在，界面永远停不下来。
        for p in list(roots):
            if pid_alive(p):
                kill_tree(p)
        if self.proc is not None:
            try:
                if self.proc.poll() is None:
                    self.proc.terminate()
            except Exception:
                pass

        deadline = time.time() + 10
        while port and time.time() < deadline and port_open(port):
            owner = find_pid_on_port(port)
            if owner and pid_alive(owner):
                add(owner)
                kill_tree(owner)
            time.sleep(0.4)

        ok = not (port and port_open(port))
        self.stop_tailers()
        try:
            if self._fh:
                self._fh.close()
        except Exception:
            pass
        self._fh = None
        self.proc = None
        if ok:
            self.pid = None
            self.attached = False
            self.clear_state(force=True)
        else:
            # 端口还在：保留状态文件，并记住现在占端口的 PID，方便再次强制结束/重新接管
            owner = find_pid_on_port(port)
            self.pid = owner or None
            self.attached = True
            try:
                self.save_state()
            except Exception:
                pass
            log(f"[停止] 端口 {port} 仍被占用（PID {owner or '未知'}）")
        return ok
