# -*- coding: utf-8 -*-
"""BasaltDeck · 环境部署（引擎 + CUDA 运行时）

和 StrataDeck 一样在启动器里把跑起来所需的两样东西装好：
  1. 引擎：GitHub 发布页的 basalt-v*-windows-x64.zip（直连慢就走 ghfast 镜像，多连接下载）
  2. CUDA 13 cuBLAS：0.8.0 起 serve 需要 cublas64_13.dll / cublasLt64_13.dll（不再需要 cudart）。
     从 PyPI 镜像取 nvidia-cuda-runtime / nvidia-cublas 的 win_amd64 轮子，只把 DLL 抽到指定目录。
  3. 0.8.0 起引擎还需要 .venv（依赖包），0.10.0+ 的 serve 还会按 pyproject.toml/uv.lock 校验包的精确版本；
     install_engine 复用旧 venv 依赖后会用 venv 自带 pip 按新引擎 pyproject.toml 补齐/升级，
     否则试 uv sync --locked；已装引擎的依赖不一致时也会在安装/修复时自动补齐。

两条都不需要管理员权限，全部落在启动器旁边的相对目录里。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import bd_download as D

GITHUB_REPO = "jesdga95/basalt"
API_RELEASES = f"https://api.github.com/repos/{GITHUB_REPO}/releases"
# 资产下载镜像：空 = 直连；其余为前缀代理（GitHub 资产直连常被限速）
ASSET_MIRRORS = ["", "https://ghfast.top/", "https://gh-proxy.com/"]
PYPI = "https://pypi.tuna.tsinghua.edu.cn"

CUDA_PKGS = ("nvidia-cuda-runtime", "nvidia-cublas")
CUDA_DLL_HINT = ("cudart64", "cublas64", "cublasLt64")


# ---------------------------------------------------------------- 网络
def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(url: str, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": D.UA, "Accept": "application/vnd.github+json"})
    with _opener().open(req, timeout=timeout) as r:
        return r.read()


def list_releases(limit: int = 8) -> list[dict]:
    """最近的发布（每个带 windows-x64 资产与其 sha256 摘要）。"""
    data = json.loads(_get(f"{API_RELEASES}?per_page={limit}").decode("utf-8", "replace"))
    out = []
    for rel in data:
        assets = []
        for a in rel.get("assets") or []:
            name = a.get("name") or ""
            if not name.endswith(".zip"):
                continue
            digest = a.get("digest") or ""
            assets.append({
                "name": name,
                "size": int(a.get("size") or 0),
                "url": a.get("browser_download_url") or "",
                "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else "",
                "windows": "windows-x64" in name,
            })
        if any(x["windows"] for x in assets):
            out.append({"tag": rel.get("tag_name") or "", "name": rel.get("name") or "",
                        "published": (rel.get("published_at") or "")[:10], "assets": assets})
    return out


def pick_windows_asset(rel: dict) -> dict | None:
    for a in rel.get("assets") or []:
        if a["windows"]:
            return a
    return None


# ---------------------------------------------------------------- 引擎
def engine_ok(engine_dir: Path) -> bool:
    return (Path(engine_dir) / "bin" / "basalt.exe").is_file()


def installed_engine_version(engine_dir: Path) -> str:
    """读 docs/version 或从目录名猜；读不到返回空。"""
    d = Path(engine_dir)
    for cand in (d / "VERSION", d / "version.txt", d / "bin" / "VERSION"):
        if cand.is_file():
            try:
                return cand.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0][:40]
            except OSError:
                break
    m = re.search(r"v?(\d+\.\d+\.\d+)", d.name or "")
    return m.group(1) if m else ""


def _url_candidates(url: str) -> list[str]:
    return [prefix + url for prefix in ASSET_MIRRORS]


def _probe_speed(url: str, iface: str | None, bytes_max: int = 1 << 20,
                 seconds: float = 6.0) -> float:
    """实测一条线路的起步速度（B/s）；不通就返回 0。

    GitHub 资产直连常常「能拿到 HEAD 但几乎不动」，只看探活会在这一条上卡死，
    所以每条线路先量 1 MiB 的真实速度，快的先用。
    """
    import time

    try:
        total = D.probe_total(url, iface)[0]
        if total <= 0:
            return 0.0
        conn, resp = D.open_range(url, 0, min(bytes_max, total) - 1, iface, timeout=seconds)
        n, t0 = 0, time.time()
        try:
            while n < bytes_max and time.time() - t0 < seconds:
                buf = resp.read(128 << 10)
                if not buf:
                    break
                n += len(buf)
        finally:
            conn.close()
        return n / max(0.05, time.time() - t0)
    except Exception:
        return 0.0


def _download_any(url: str, dest: Path, log, progress, conns: int, ifaces: list[str]) -> str:
    """按实测速度排序尝试各线路，成功返回用到的线路名。"""
    iface = ifaces[0] if ifaces else None
    scored = []
    for i, u in enumerate(_url_candidates(url)):
        name = urllib.parse.urlsplit(u).netloc or "直连"
        sp = _probe_speed(u, iface)
        log(f"[线路] {name} 起步 {D.human(sp)}/s" if sp else f"[线路] {name} 不可用，跳过")
        if sp > 0:
            scored.append((sp, i, u, name))
    if not scored:
        raise RuntimeError("所有下载线路都不可用（直连与镜像均失败），检查网络或代理")
    scored.sort(reverse=True)
    last = ""
    for sp, i, u, name in scored:
        log(f"[线路] 使用 {name}（实测 {D.human(sp)}/s）")
        total = D.probe_total(u, iface)[0]
        dl = D.Downloader(u, dest, conns=conns, ifaces=ifaces, on_progress=progress, on_line=log)
        dl.start()
        dl.done.wait()
        if not dl.error and dest.is_file() and dest.stat().st_size == total:
            return name
        last = dl.error or "下载不完整"
        for p in (dest, Path(str(dest) + ".part"), Path(str(dest) + ".bdstate.json")):
            try:
                p.unlink()
            except OSError:
                pass
        log(f"[线路] {name} 失败（{last}），换下一条")
    raise RuntimeError(f"所有下载线路都失败：{last}")


def engine_folder_name(asset: dict) -> str:
    """资产名 → 安装目录名：basalt-v0.8.0-windows-x64.zip → basalt-v0.8.0-windows-x64。"""
    name = Path(str(asset.get("name") or "basalt-engine.zip")).name
    return name[:-4] if name.lower().endswith(".zip") else name


def _venv_ok(engine_dir: Path) -> bool:
    d = Path(engine_dir) / ".venv"
    return (d / "Scripts" / "python.exe").is_file() or (d / "bin" / "python").is_file()


def engine_deps(dest: Path) -> dict[str, str]:
    """引擎 pyproject.toml 里 [project].dependencies 的精确版本（name -> version）。

    0.10.0+ 的 serve 启动前会用 uv.lock 校验 .venv 里这些包的版本，不符直接拒绝启动
    （例如 0.11.0 要求 pillow==13.0.0）。读不到 pyproject.toml 时返回 {} 不做校验。
    """
    pj = Path(dest) / "pyproject.toml"
    try:
        text = pj.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    m = re.search(r"(?ms)^\[project\]\s*(.*?)(?=^\[|\Z)", text)
    if not m:
        return {}
    dm = re.search(r"(?ms)^dependencies\s*=\s*\[(.*?)\]", m.group(1))
    if not dm:
        return {}
    out: dict[str, str] = {}
    for name, ver in re.findall(r'"([A-Za-z0-9_.\-]+)==([^";\s]+)"', dm.group(1)):
        out[name.lower()] = ver
    return out


def _venv_dist_versions(dest: Path) -> dict[str, str]:
    """扫描 .venv 的 *.dist-info/METADATA 得到已装包版本（不启动解释器）。"""
    sp = Path(dest) / ".venv" / "Lib" / "site-packages"
    if not sp.is_dir():
        cands = sorted((Path(dest) / ".venv" / "lib").glob("python*/site-packages"))
        sp = cands[0] if cands else sp
    out: dict[str, str] = {}
    for d in sp.glob("*.dist-info"):
        meta = d / "METADATA"
        if not meta.is_file():
            continue
        name = ver = ""
        try:
            with open(meta, "r", encoding="utf-8", errors="replace") as f:
                for i, line in enumerate(f):
                    if i > 40:
                        break
                    if line.startswith("Name:") and not name:
                        name = line.split(":", 1)[1].strip().lower()
                    elif line.startswith("Version:") and not ver:
                        ver = line.split(":", 1)[1].strip()
                    if name and ver:
                        break
        except OSError:
            continue
        if name:
            out[name] = ver
    return out


def venv_dep_problems(dest: Path) -> list[str]:
    """按引擎 pyproject.toml 核对 .venv 依赖版本；返回不一致项说明，空列表 = 一致。"""
    want = engine_deps(dest)
    if not want:
        return []
    have = _venv_dist_versions(dest)
    bad: list[str] = []
    for name, ver in want.items():
        got = have.get(name)
        if got != ver:
            bad.append(f"{name} {got or '缺失'}（需要 {ver}）")
    return bad


def repair_engine_venv(dest: Path, log, extra_pip_args: list[str] | None = None) -> bool:
    """让引擎 .venv 的依赖版本与 pyproject.toml 一致：先用 venv 自带 pip 补齐，失败再试 uv sync --locked。

    extra_pip_args 仅供离线/测试时追加 pip 参数（如 --no-index --find-links DIR）。
    """
    dest = Path(dest)
    bad = venv_dep_problems(dest)
    if not bad:
        return True
    log(f"[引擎] .venv 依赖与引擎要求不一致：{'；'.join(bad)}，尝试自动补齐…")
    want = engine_deps(dest)
    have = _venv_dist_versions(dest)
    need = [f"{n}=={v}" for n, v in want.items() if have.get(n) != v]
    py = dest / ".venv" / "Scripts" / "python.exe"
    if not py.is_file():
        py = dest / ".venv" / "bin" / "python"
    if py.is_file() and need:
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        indexes = (["-i", PYPI, "--trusted-host", "pypi.tuna.tsinghua.edu.cn"],
                   ["-i", "https://pypi.org/simple"])
        for index_args in indexes:
            cmd = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                   "--upgrade", *index_args, *(extra_pip_args or []), *need]
            log("[引擎] " + " ".join(cmd[1:]))
            try:
                r = subprocess.run(cmd, cwd=str(dest), env=env, capture_output=True, timeout=900)
            except Exception as e:
                log(f"[引擎] pip 补齐异常：{e}")
                continue
            if r.returncode == 0 and not venv_dep_problems(dest):
                log("[引擎] .venv 依赖已按引擎锁定版本补齐")
                return True
            tail = (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
            log(f"[引擎] pip 未成功（rc={r.returncode}）：{' | '.join(tail)[:300]}")
    uv = shutil.which("uv")
    if uv:
        log("[引擎] 尝试 uv sync --locked（官方方式）…")
        try:
            r = subprocess.run([uv, "sync", "--locked"], cwd=str(dest), capture_output=True, timeout=900)
            if r.returncode == 0 and not venv_dep_problems(dest):
                log("[引擎] uv sync 完成，.venv 依赖已对齐")
                return True
        except Exception as e:
            log(f"[引擎] uv sync 异常：{e}")
    left = venv_dep_problems(dest)
    if left:
        log(f"[引擎] .venv 依赖仍不匹配：{'；'.join(left)}")
        return False
    return True


def setup_engine_venv(dest: Path, old_engine: Path | None, log) -> bool:
    """0.8.0+ 引擎需要 .venv。优先复用旧引擎 venv 的依赖包；其次 uv sync --locked。"""
    dest = Path(dest)
    venv = dest / ".venv"
    old_venv = (Path(old_engine) / ".venv") if old_engine else None
    if old_venv and _venv_ok(old_engine):
        home = ""
        cfg = old_venv / "pyvenv.cfg"
        if cfg.is_file():
            for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith("home"):
                    home = line.split("=", 1)[1].strip()
                    break
        home_py = Path(home) / "python.exe" if home else Path("")
        if home and home_py.is_file():
            log(f"[引擎] 新引擎没有 .venv，复用旧引擎依赖创建 venv（{home_py.name}）…")
            try:
                r = subprocess.run([str(home_py), "-m", "venv", str(venv)],
                                   capture_output=True, timeout=240)
            except Exception as e:
                log(f"[引擎] 创建 venv 失败：{e}")
                r = None
            if r is not None and r.returncode == 0 and _venv_ok(dest):
                src = old_venv / "Lib" / "site-packages"
                dst = venv / "Lib" / "site-packages"
                if src.is_dir() and dst.is_dir():
                    for item in src.iterdir():
                        if item.name == "__pycache__":
                            continue
                        t = dst / item.name
                        if item.is_dir():
                            shutil.copytree(item, t, dirs_exist_ok=True,
                                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                        else:
                            shutil.copy2(item, t)
                    if repair_engine_venv(dest, log):
                        log("[引擎] .venv 就绪（依赖复制自旧引擎 venv，已按新引擎版本校验/补齐）")
                        return True
                    log("[引擎] 复制旧 venv 后依赖版本仍不符，继续尝试 uv")
                else:
                    log("[引擎] venv 已建但旧 site-packages 不可用，继续尝试 uv")
    uv = shutil.which("uv")
    if uv:
        log("[引擎] 尝试 uv sync --locked（官方方式）…")
        try:
            r = subprocess.run([uv, "sync", "--locked"], cwd=str(dest), capture_output=True, timeout=900)
        except Exception as e:
            log(f"[引擎] uv sync 异常：{e}")
            return False
        if r.returncode == 0 and _venv_ok(dest) and not venv_dep_problems(dest):
            log("[引擎] uv sync 完成，.venv 依赖已对齐")
            return True
        err = (r.stderr or b"").decode("utf-8", "replace")[-400:]
        log(f"[引擎] uv sync 失败：{err}")
    return False


def install_engine(asset: dict, dest: Path, log, progress, conns: int = 12,
                   ifaces: list[str] | None = None, venv_from: Path | None = None) -> Path:
    """下载并解压引擎到 dest（应该是按版本独立的目录），返回引擎目录。

    修复：0.7.3 版会直接解压进旧 engine_dir；旧目录已有 bin 时嵌套目录不会被提升。
    现在先解压到临时目录，再把真正含 bin/basalt.exe 的根目录整体移到 dest；dest 已存在则先改名备份。
    """
    dest = Path(dest)
    ifaces = ifaces or []
    tmp_dir = dest.parent / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    zip_path = tmp_dir / asset["name"]
    log(f"[引擎] {asset['name']}  {asset['size'] / 2**20:.1f} MB  sha256 {(asset.get('sha256') or '无')[:16]}")
    _download_any(asset["url"], zip_path, log, progress, conns, ifaces)

    if asset.get("sha256"):
        actual = D.sha256_file(zip_path)
        if actual.lower() != asset["sha256"].lower():
            raise RuntimeError(f"SHA256 不一致（期望 {asset['sha256'][:16]}…，实际 {actual[:16]}…）")
        log("[引擎] SHA256 与 GitHub 发布摘要一致")

    extract_dir = tmp_dir / f"extract_{int(time.time())}"
    if extract_dir.exists():
        shutil.rmtree(extract_dir, ignore_errors=True)
    extract_dir.mkdir(parents=True, exist_ok=True)
    log(f"[引擎] 解压到临时目录…")
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        # 防越界路径（zip-slip）：条目必须落在 extract_dir 里才允许解压
        base_res = extract_dir.resolve()
        for n in names:
            tgt = (extract_dir / n).resolve()
            if tgt != base_res and base_res not in tgt.parents:
                raise RuntimeError(f"压缩包含越界路径，拒绝解压：{n}")
        z.extractall(extract_dir)
    tops = {n.split("/")[0] for n in names if n.strip() and not n.startswith("__MACOSX")}
    root = extract_dir
    if len(tops) == 1:
        cand = extract_dir / next(iter(tops))
        if cand.is_dir():
            root = cand
    if not engine_ok(root):
        raise RuntimeError("解压后没找到 bin/basalt.exe，压缩包结构可能变了")

    if dest.exists():
        bak = dest.with_name(dest.name + ".bak_" + time.strftime("%Y%m%d_%H%M%S"))
        shutil.move(str(dest), str(bak))
        log(f"[引擎] 同版本旧目录已备份为 {bak.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(root), str(dest))
    shutil.rmtree(extract_dir, ignore_errors=True)
    try:
        zip_path.unlink()
    except OSError:
        pass

    if not engine_ok(dest):
        raise RuntimeError("安装后没找到 bin/basalt.exe")
    if not _venv_ok(dest):
        if not setup_engine_venv(dest, venv_from, log):
            raise RuntimeError("新引擎缺少 .venv 依赖，且自动创建失败。请在该目录运行 uv sync --locked（官方 README）后再启动")
    elif not repair_engine_venv(dest, log):
        left = "；".join(venv_dep_problems(dest))
        raise RuntimeError(f"引擎 .venv 依赖与锁定版本不一致，自动补齐失败（{left}）。"
                           f"请在该目录运行 uv sync --locked，或用 venv 的 pip 安装对应版本后再启动")
    log(f"[引擎] 完成：{dest / 'bin' / 'basalt.exe'}")
    return dest


# ---------------------------------------------------------------- CUDA 运行时
def cuda_ok(cuda_dir: Path) -> bool:
    """0.8.0 起 serve 需要 cuBLAS 13 的两个 DLL；cudart 不再必需。"""
    d = Path(cuda_dir)
    if not d.is_dir():
        return False
    return any(d.glob("cublas64*.dll")) and any(d.glob("cublasLt64*.dll"))


def _wheel_links(pkg: str) -> list[tuple[tuple[int, ...], str, str]]:
    """索引页 → [(版本号, 文件名, 完整URL)]，只留 win_amd64。"""
    html = _get(f"{PYPI}/simple/{pkg}/", timeout=40).decode("utf-8", "replace")
    out = []
    for m in re.finditer(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', html):
        href, fn = m.group(1), m.group(2)
        if not fn.endswith("win_amd64.whl"):
            continue
        mv = re.match(re.escape(pkg.replace("-", "_")) + r"-(\d+(?:\.\d+)+)-", fn)
        if not mv:
            continue
        ver = tuple(int(x) for x in mv.group(1).split("."))
        url = href.split("#")[0]
        if not url.startswith("http"):
            url = PYPI + "/" + url.lstrip("./")
        out.append((ver, fn, url))
    return out


def cuda_wheels(pin: str = "13.0.") -> list[tuple[str, str]]:
    """挑 CUDA 13 的运行时与 cuBLAS：优先 13.0.x 里最高的一版（与本机驱动匹配），否则最低的 13.x。"""
    picked = []
    for pkg in CUDA_PKGS:
        links = [x for x in _wheel_links(pkg) if x[0][0] == 13]
        if not links:
            raise RuntimeError(f"{pkg} 在镜像上找不到 CUDA 13 的 win_amd64 轮子")
        pinned = [x for x in links if ".".join(str(v) for v in x[0][:2]) + "." == pin]
        links.sort(key=lambda x: x[0])
        ver, fn, url = (pinned or links)[-1] if pinned else links[0]
        picked.append((fn, url))
    return picked


def install_cuda(dest: Path, log, progress, conns: int = 8, ifaces: list[str] | None = None) -> Path:
    """下载两个轮子，只把 DLL 抽到 dest。"""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    ifaces = ifaces or []
    tmp_dir = dest.parent / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    wheels = cuda_wheels()
    total_all = len(wheels)

    def _p(i):
        def cb(done, total, speed):
            if total and progress:
                progress(done, total, speed)
        return cb

    for i, (fn, url) in enumerate(wheels, 1):
        log(f"[CUDA] ({i}/{total_all}) {fn}")
        wpath = tmp_dir / fn
        dl = D.Downloader(url, wpath, conns=conns, ifaces=ifaces,
                          on_progress=_p(i), on_line=log)
        dl.start()
        dl.done.wait()
        if dl.error or not wpath.is_file():
            raise RuntimeError(f"{fn} 下载失败：{dl.error}")
        n = 0
        with zipfile.ZipFile(wpath) as z:
            for name in z.namelist():
                if not name.lower().endswith(".dll"):
                    continue
                base = Path(name).name
                if not base.lower().startswith(tuple(h.lower() for h in CUDA_DLL_HINT)):
                    continue
                with z.open(name) as src, open(dest / base, "wb") as out:
                    shutil.copyfileobj(src, out)
                n += 1
        log(f"[CUDA] {fn} → {n} 个 DLL")
        try:
            wpath.unlink()
        except OSError:
            pass
    if not cuda_ok(dest):
        raise RuntimeError(f"没抽到 cuBLAS 13 DLL（cublas64_13.dll / cublasLt64_13.dll），目标目录：{dest}")
    log(f"[CUDA] 完成：{dest}")
    return dest


# ---------------------------------------------------------------- 自检
if __name__ == "__main__":
    print("releases:")
    for r in list_releases(4):
        a = pick_windows_asset(r)
        print(" ", r["tag"], r["published"], a["name"] if a else "-", (a or {}).get("sha256", "")[:16])
    print("wheels:", [w[0] for w in cuda_wheels()])
