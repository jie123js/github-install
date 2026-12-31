import hashlib
import json
import locale
import os
import platform
import queue
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import db
from .github_client import analyze_repository, get_latest_release_tag, get_recipe
from .paths import find_python_executable
from .system_env import detect_environment

WINGET_ALREADY_UP_TO_DATE_CODES = {2316632107, -1978335189, 2316632161, -1978335135}


def _is_winget_up_to_date(rc: int, logs: List[str]) -> bool:
    """Return True when Winget exit code/output indicates the package is already at the latest version."""
    if rc in WINGET_ALREADY_UP_TO_DATE_CODES:
        return True
    recent = "\n".join(logs[-15:]).lower()
    markers = (
        "找不到可用的升级",
        "配置的源中没有可用的较新的包版本",
        "no available upgrade found",
        "no newer package versions",
        "already installed",
    )
    return any(m in recent for m in markers)


def _is_publishable_npm_cli(pkg: Optional[Dict[str, Any]]) -> Optional[str]:
    """Return npm package name if package.json describes a published (non-private) CLI/MCP package."""
    if not isinstance(pkg, dict) or pkg.get("private"):
        return None
    name = str(pkg.get("name") or "").strip()
    bin_field = pkg.get("bin")
    has_bin = (isinstance(bin_field, dict) and bool(bin_field)) or (isinstance(bin_field, str) and bool(bin_field.strip()))
    if name and has_bin:
        return name
    return None


def _fetch_raw_package_json(repo_id: str, default_branch: str, settings: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Fetch root package.json from GitHub raw content to check for pre-built npm packages before cloning."""
    raw_url = f"https://raw.githubusercontent.com/{repo_id}/{default_branch or 'main'}/package.json"
    candidates = [raw_url]
    if settings.get("china_mirror", True) and settings.get("github_mirror_prefix"):
        prefix = settings["github_mirror_prefix"].rstrip("/") + "/"
        candidates.insert(0, prefix + raw_url)
    for url in candidates:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "GitStore-Installer/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if isinstance(data, dict):
                    return data
        except Exception:
            continue
    return None


def _install_published_npm_pkg(
    task: "InstallTask",
    pkg_name: str,
    app_dir: Path,
    env_info: Dict[str, Any],
    settings: Dict[str, Any],
) -> Optional[Path]:
    """Install a pre-built published npm package into app_dir sandbox (skips git clone & source build!)."""
    if not env_info.get("tools", {}).get("npm", {}).get("installed"):
        return None
    app_dir.mkdir(parents=True, exist_ok=True)
    sandbox_pkg = app_dir / "package.json"
    if not sandbox_pkg.exists():
        sandbox_pkg.write_text(
            json.dumps({"name": "gitstore-sandbox", "private": True}, indent=2) + "\n",
            encoding="utf-8",
        )
    tool_env = _build_tool_env(env_info)
    npm_exe = env_info["tools"]["npm"].get("path") or ("npm.cmd" if platform.system() == "Windows" else "npm")
    use_mirror = bool(settings.get("china_mirror", True))
    npm_mirror = settings.get("npm_mirror", "https://registry.npmmirror.com")

    registries = []
    if use_mirror and npm_mirror:
        registries.append((f"--registry={npm_mirror}", "国内 npm 镜像"))
    registries.append(("", "npm 官方源"))

    for reg_flag, label in registries:
        cmd = [npm_exe, "install", "--no-audit", "--no-fund", "--ignore-scripts"]
        if reg_flag:
            cmd.append(reg_flag)
        cmd.append(pkg_name)
        task.emit(f"尝试通过【{label}】直接安装官方预编译包 {pkg_name}（跳过易卡死的原生编译脚本）...", progress=45, step=f"安装 {pkg_name}")
        rc = _run_stream_cmd(task, cmd, cwd=app_dir, env_extra={"PATH": tool_env["PATH"]})
        if rc == 0:
            pkg_dir = app_dir / "node_modules" / Path(*pkg_name.split("/"))
            if (pkg_dir / "package.json").exists():
                return pkg_dir
        if task.cancelled:
            return None
        task.emit(f"{label} 安装未成功，尝试切换源/方案...")
    return None


def _inspect_node_project_meta(app_dir: Path, repo_name: str, env_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Inspect package.json (supports both pre-built npm sandbox and cloned source repo) for MCP/CLI guides."""
    pkg_json = app_dir / "package.json"
    if not pkg_json.exists():
        return {}
    try:
        root_pkg = json.loads(pkg_json.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}

    is_sandbox = False
    pkg_root = app_dir
    pkg = root_pkg

    # Layout A: Pre-built published npm package installed inside gitstore-sandbox
    if root_pkg.get("name") == "gitstore-sandbox" and isinstance(root_pkg.get("dependencies"), dict) and root_pkg["dependencies"]:
        dep_name = next(iter(root_pkg["dependencies"].keys()))
        cand_root = app_dir / "node_modules" / Path(*dep_name.split("/"))
        cand_pkg = cand_root / "package.json"
        if cand_pkg.exists():
            try:
                pkg = json.loads(cand_pkg.read_text(encoding="utf-8", errors="ignore"))
                pkg_root = cand_root
                is_sandbox = True
            except Exception:
                return {}

    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    bin_field = pkg.get("bin")
    start_val = str(scripts.get("start") or "")
    has_mcp_script = "mcp" in start_val.lower()
    is_mcp = bool(pkg.get("mcpName")) or (pkg_root / "mcp.json").exists() or has_mcp_script
    is_cli = (not is_mcp) and bool(bin_field) and ("dev" not in scripts)

    nvmrc_file = app_dir / ".nvmrc"
    nvmrc_version = ""
    if not is_sandbox and nvmrc_file.is_file():
        try:
            nvmrc_version = nvmrc_file.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0].strip()
        except Exception:
            pass

    npm_pkg_name = _is_publishable_npm_cli(pkg) if not is_sandbox else str(pkg.get("name") or "")

    build_script = ""
    if not is_sandbox:
        if "build:cached" in scripts:
            build_script = "build:cached"
        elif "build" in scripts:
            build_script = "build"

    dist_dir = pkg_root / "dist"
    has_dist = dist_dir.is_dir() and any(dist_dir.iterdir())
    needs_build = (not is_sandbox) and bool(build_script) and not has_dist

    out: Dict[str, Any] = {
        "build_script": build_script,
        "needs_build": needs_build,
        "is_prebuilt_npm": is_sandbox,
        "npm_pkg_name": npm_pkg_name or "",
        "nvmrc_version": nvmrc_version,
    }
    if not (is_mcp or is_cli):
        return out

    # Primary bin entry script path (if defined in package.json)
    bin_rel = ""
    bin_name = repo_name
    if isinstance(bin_field, dict) and bin_field:
        bin_name, bin_rel = next(iter(bin_field.items()))
    elif isinstance(bin_field, str) and bin_field.strip():
        bin_rel = bin_field.strip()

    node_exe = ((env_info or detect_environment()).get("tools", {}).get("node") or {}).get("path") or "node"
    entry_path = str((pkg_root / bin_rel).resolve()) if bin_rel else ""

    cli_example = ""
    if entry_path:
        cli_example = f'"{node_exe}" "{entry_path}" --help'
    elif bin_name:
        cli_example = f"npx {bin_name} --help"

    mcp_config_snippet = ""
    if is_mcp and entry_path:
        args = [entry_path]
        if has_mcp_script:
            args.append("mcp")
        server_key = re.sub(r"[^a-zA-Z0-9_-]+", "-", (bin_name or repo_name).lower()).strip("-") or "mcp-server"
        mcp_config_snippet = json.dumps(
            {
                "mcpServers": {
                    server_key: {
                        "command": node_exe,
                        "args": args,
                    }
                }
            },
            ensure_ascii=False,
            indent=2,
        )

    usage_guide: List[str] = [
        "它不是点击后会弹出窗口/网页的传统软件，而是给 AI 助手（MCP）或命令行终端调用的底层工具。",
    ]
    if is_sandbox:
        ver = pkg.get("version") or ""
        usage_guide.append(f"✓ 已自动安装官方预编译发行包 {npm_pkg_name}{(' v' + ver) if ver else ''}，无需再编译，开箱即用！")
    elif needs_build and build_script:
        if npm_pkg_name and nvmrc_version:
            usage_guide.append(f"首次使用点击上方【🔨 一键编译构建】，会自动切换为官方免编译发行包 {npm_pkg_name}（绕过源码 .nvmrc: {nvmrc_version} 限制）。")
        else:
            usage_guide.append(f"首次使用请先点击上方【🔨 一键编译构建】完成编译（自动执行 npm run {build_script}，仅需一次）。")
    if is_mcp and mcp_config_snippet:
        usage_guide.append("接入第三方 AI 工具（推荐）：点击【📋 复制 MCP 配置】，粘贴到 Cursor / Claude Desktop / Claude Code / Antigravity 的 MCP 配置文件中，重启客户端即可让 AI 直接调用。")
    if cli_example:
        usage_guide.append("直接在终端使用：点击【💻 打开专属终端】，粘贴下方终端命令即可查看全部用法。")

    out.update({
        "app_kind": "mcp_cli" if is_mcp else "cli",
        "is_mcp": is_mcp,
        "cli_example": cli_example,
        "mcp_config_snippet": mcp_config_snippet,
        "usage_guide": usage_guide,
    })
    return out


def _build_tool_env(env_info: Dict[str, Any], base_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Prepend winning detected tool bin directories (e.g. newest Node.js) to subprocess PATH."""
    env = dict(base_env or os.environ)
    sep = ";" if platform.system() == "Windows" else ":"
    existing = env.get("PATH") or ""
    prepend: List[str] = []
    tools = (env_info or {}).get("tools") or {}
    for key in ("node", "git", "docker", "ffmpeg", "vscode"):
        bdir = (tools.get(key) or {}).get("bin_dir") or ""
        if bdir and os.path.isdir(bdir) and bdir not in prepend:
            prepend.append(bdir)
    if prepend:
        env["PATH"] = sep.join(prepend) + (sep + existing if existing else "")
    return env


def find_free_port(preferred: int, max_tries: int = 50) -> int:
    """Return preferred port if free on 127.0.0.1, otherwise scan upward for an open port."""
    for port in range(preferred, preferred + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(131072)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def parse_expected_sha256(checksum_text: str, target_filename: str) -> Optional[str]:
    """Parse standard sha256sum / BSD / bare single-hash checksum text for target_filename."""
    t_low = target_filename.lower()
    lines = [ln.strip() for ln in (checksum_text or "").splitlines() if ln.strip()]
    if len(lines) == 1 and re.fullmatch(r"[0-9a-fA-F]{64}", lines[0]):
        return lines[0].lower()
    for ln in lines:
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", ln)
        if m:
            fname = m.group(2).strip().split("/")[-1].split("\\")[-1].lower()
            if fname == t_low:
                return m.group(1).lower()
        m2 = re.match(r"^SHA256\s*\(([^)]+)\)\s*=\s*([0-9a-fA-F]{64})$", ln, re.IGNORECASE)
        if m2 and m2.group(1).strip().lower() == t_low:
            return m2.group(2).lower()
    return None


def verify_downloaded_sha256(file_path: Path, checksum_assets: List[Dict[str, Any]], task: Optional["InstallTask"] = None) -> Dict[str, Any]:
    """Compute SHA256 and cross-check against official GitHub checksum asset (fetched directly, bypassing proxy)."""
    actual = compute_file_sha256(file_path)
    if task:
        task.emit(f"计算本地文件 SHA256: {actual[:16]}...{actual[-8:]}")
    if not checksum_assets:
        return {"verified": None, "actual": actual, "expected": None}

    fname = file_path.name
    ordered = sorted(checksum_assets, key=lambda a: 0 if fname.lower() in a["name"].lower() else 1)
    for ca in ordered[:3]:
        url = ca.get("download_url") or ""
        if not url:
            continue
        try:
            # Always fetch checksum directly from GitHub official origin (never through third-party proxy!)
            req = urllib.request.Request(url, headers={"User-Agent": "GitStore-Verifier/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                txt = resp.read(262144).decode("utf-8", errors="ignore")
            expected = parse_expected_sha256(txt, fname)
            if expected:
                if expected == actual:
                    if task:
                        task.emit(f"✓ SHA256 官方完整性校验通过（比对自 {ca['name']}，文件未被篡改）")
                    return {"verified": True, "actual": actual, "expected": expected, "source": ca["name"]}
                if task:
                    task.emit(f"✗ 安全警报：SHA256 不一致！期望 {expected[:16]}... 实际 {actual[:16]}...")
                return {"verified": False, "actual": actual, "expected": expected, "source": ca["name"]}
        except Exception:
            continue
    return {"verified": None, "actual": actual, "expected": None}


def _is_pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        if platform.system() == "Windows":
            p = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=3,
            )
            return str(pid) in (p.stdout or "")
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _kill_pid(pid: int) -> None:
    if not pid or pid <= 0:
        return
    try:
        if platform.system() == "Windows":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=5,
            )
        else:
            os.kill(pid, 15)
    except Exception:
        pass


def _safe_dir_name(repo_id: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "__", repo_id.strip())
    clean = clean.strip("._-") or "app"
    return clean[:80]


def _force_remove_readonly(func, path, exc_info):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def _rmtree_safe(path: Path, retries: int = 5) -> bool:
    if not path.exists():
        return True
    for attempt in range(retries):
        try:
            if sys.version_info >= (3, 12):
                shutil.rmtree(str(path), onexc=lambda fn, p, e: _force_remove_readonly(fn, p, e))
            else:
                shutil.rmtree(str(path), onerror=_force_remove_readonly)
        except Exception:
            pass
        if not path.exists():
            return True
        time.sleep(0.25 * (attempt + 1))
    return not path.exists()


def _dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    try:
        for root, _, files in os.walk(path):
            for f in files:
                fp = os.path.join(root, f)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    except Exception:
        pass
    return round(total / (1024 * 1024), 2)


class InstallTask:
    def __init__(self, task_id: str, repo_id: str, env_vars: Dict[str, str], preferred_asset: Optional[Dict[str, Any]] = None):
        self.task_id = task_id
        self.repo_id = repo_id
        self.env_vars = env_vars
        self.preferred_asset = preferred_asset
        self.status = "running"  # running | success | failed | cancelled
        self.progress = 0
        self.step = "准备中..."
        self.logs: List[str] = []
        self.error: Optional[str] = None
        self.result: Optional[Dict[str, Any]] = None
        self.cancelled = False
        self.current_proc: Optional[subprocess.Popen] = None
        self.created_at = time.time()
        self.subscribers: List[queue.Queue] = []
        self._lock = threading.Lock()

    def emit(self, line: Optional[str] = None, progress: Optional[int] = None, step: Optional[str] = None, status: Optional[str] = None) -> None:
        with self._lock:
            if line is not None:
                ts = time.strftime("%H:%M:%S")
                formatted = f"[{ts}] {line}"
                self.logs.append(formatted)
                if len(self.logs) > 600:
                    self.logs = self.logs[-600:]
            else:
                formatted = None
            if progress is not None:
                self.progress = max(0, min(100, int(progress)))
            if step is not None:
                self.step = step
            if status is not None:
                self.status = status

            event = {
                "task_id": self.task_id,
                "status": self.status,
                "progress": self.progress,
                "step": self.step,
                "line": formatted,
                "error": self.error,
                "result": self.result,
            }
            for q in list(self.subscribers):
                try:
                    q.put_nowait(event)
                except Exception:
                    pass

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self.subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self.subscribers:
                self.subscribers.remove(q)

    def cancel(self) -> None:
        self.cancelled = True
        proc = self.current_proc
        if proc and proc.poll() is None:
            _kill_proc_tree(proc)
        self.emit("用户已取消安装任务", status="cancelled", step="已取消")

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "task_id": self.task_id,
                "repo_id": self.repo_id,
                "status": self.status,
                "progress": self.progress,
                "step": self.step,
                "logs": list(self.logs),
                "error": self.error,
                "result": self.result,
                "created_at": self.created_at,
            }


def _kill_proc_tree(proc: subprocess.Popen) -> None:
    try:
        if platform.system() == "Windows":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=5,
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _decode_console_line(raw: bytes) -> str:
    """Decode subprocess console output cleanly on both UTF-8 and Windows GBK/CP936 locales."""
    if not raw:
        return ""
    for enc in ("utf-8", locale.getpreferredencoding(False) or "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


class RunningApp:
    def __init__(self, app_id: str, proc: subprocess.Popen, launch_url: str, command: str):
        self.app_id = app_id
        self.proc = proc
        self.launch_url = launch_url
        self.command = command
        self.started_at = time.time()
        self.logs: List[str] = []
        self._lock = threading.Lock()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        if not self.proc.stdout:
            return
        try:
            for raw_line in iter(self.proc.stdout.readline, b""):
                if not raw_line:
                    break
                line = _decode_console_line(raw_line).rstrip("\r\n")
                with self._lock:
                    self.logs.append(line)
                    if len(self.logs) > 250:
                        self.logs = self.logs[-250:]
        except Exception:
            pass

    @property
    def is_alive(self) -> bool:
        return self.proc.poll() is None

    def get_logs(self) -> List[str]:
        with self._lock:
            return list(self.logs)


_tasks: Dict[str, InstallTask] = {}
_running_apps: Dict[str, RunningApp] = {}
_manager_lock = threading.RLock()


def get_task(task_id: str) -> Optional[InstallTask]:
    return _tasks.get(task_id)


def _run_stream_cmd(task: InstallTask, cmd: List[str], cwd: Optional[Path] = None, env_extra: Optional[Dict[str, str]] = None) -> int:
    if task.cancelled:
        return -1
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if env_extra:
        env.update(env_extra)

    pretty = " ".join(cmd)
    task.emit(f"$ {pretty}")

    kw: Dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "env": env,
    }
    if cwd:
        kw["cwd"] = str(cwd)
    if platform.system() == "Windows":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.Popen(cmd, **kw)
    task.current_proc = proc
    assert proc.stdout is not None
    for raw_line in iter(proc.stdout.readline, b""):
        if task.cancelled:
            _kill_proc_tree(proc)
            return -1
        clean = _decode_console_line(raw_line).rstrip("\r\n")
        if clean:
            task.emit(clean)
    rc = proc.wait()
    task.current_proc = None
    return rc


def _download_file(task: InstallTask, url: str, dest: Path, use_mirror: bool, mirror_prefix: str) -> bool:
    candidates = []
    if use_mirror and mirror_prefix and url.startswith("https://github.com/"):
        prefix = mirror_prefix.rstrip("/") + "/"
        candidates.append((prefix + url, "国内加速通道"))
    candidates.append((url, "GitHub 官方直连"))

    for target_url, label in candidates:
        if task.cancelled:
            return False
        task.emit(f"尝试通过【{label}】下载: {dest.name}")
        try:
            req = urllib.request.Request(target_url, headers={"User-Agent": "GitStore-Installer/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                last_report = 0.0
                with open(dest, "wb") as f:
                    while True:
                        if task.cancelled:
                            return False
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        now = time.time()
                        if now - last_report > 0.7:
                            last_report = now
                            if total > 0:
                                pct = int((downloaded / total) * 100)
                                mb = round(downloaded / (1024 * 1024), 2)
                                tot_mb = round(total / (1024 * 1024), 2)
                                task.emit(f"下载进度: {mb} / {tot_mb} MB ({pct}%)", progress=min(75, 15 + int(pct * 0.6)))
                            else:
                                mb = round(downloaded / (1024 * 1024), 2)
                                task.emit(f"已下载: {mb} MB...")
                task.emit(f"下载完成: {dest.name}")
                return True
        except Exception as e:
            task.emit(f"【{label}】下载失败: {e}，尝试切换备用通道...")
            if dest.exists():
                try:
                    dest.unlink()
                except OSError:
                    pass
    return False


def _git_clone_with_mirror(task: InstallTask, repo_id: str, dest: Path, settings: Dict[str, Any]) -> bool:
    if dest.exists() and (dest / ".git").exists():
        task.emit("检测到沙箱目录已存在源码，执行增量更新 (git pull)...")
        rc = _run_stream_cmd(task, ["git", "pull", "--ff-only"], cwd=dest)
        return rc == 0

    if dest.exists():
        _rmtree_safe(dest)

    raw_url = f"https://github.com/{repo_id}.git"
    urls = []
    if settings.get("china_mirror") and settings.get("github_mirror_prefix"):
        prefix = settings["github_mirror_prefix"].rstrip("/") + "/"
        urls.append((prefix + raw_url, "GitHub 国内镜像加速"))
    urls.append((raw_url, "GitHub 官方直连"))

    for clone_url, label in urls:
        if task.cancelled:
            return False
        task.emit(f"正在通过【{label}】克隆仓库 {repo_id} ...")
        rc = _run_stream_cmd(task, ["git", "clone", "--depth", "1", clone_url, str(dest)])
        if rc == 0:
            return True
        task.emit(f"【{label}】克隆失败，清理残留并尝试下一通道...")
        if dest.exists():
            _rmtree_safe(dest)
    return False


def _venv_paths(app_dir: Path) -> Dict[str, Path]:
    venv_dir = app_dir / ".venv"
    if platform.system() == "Windows":
        bin_dir = venv_dir / "Scripts"
        py = bin_dir / "python.exe"
    else:
        bin_dir = venv_dir / "bin"
        py = bin_dir / "python"
    return {"venv_dir": venv_dir, "bin_dir": bin_dir, "python": py}


def _create_venv(task: InstallTask, app_dir: Path) -> Optional[Dict[str, Path]]:
    vp = _venv_paths(app_dir)
    if vp["python"].exists():
        task.emit("已存在隔离 Python 虚拟环境 (.venv)，直接复用")
        return vp
    py_exe = find_python_executable()
    if not py_exe:
        task.emit("未检测到本机 Python 环境，请先点击【环境体检】一键安装 Python 后重试", progress=30, step="缺少 Python")
        return None
    task.emit("正在创建独立 Python 虚拟环境 (.venv)，绝不污染系统全局环境...", progress=30, step="创建隔离环境")
    rc = _run_stream_cmd(task, [py_exe, "-m", "venv", str(vp["venv_dir"])])
    if rc != 0 or not vp["python"].exists():
        return None
    return vp


def _write_env_file(app_dir: Path, env_vars: Dict[str, str]) -> None:
    if not env_vars:
        return
    lines = [f"{k}={v}" for k, v in env_vars.items() if str(k).strip()]
    (app_dir / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _render_template(tpl: str, mapping: Dict[str, str]) -> str:
    out = tpl
    for k, v in mapping.items():
        out = out.replace("{" + k + "}", v)
    return out


def _find_main_binary(app_dir: Path, repo_name: str) -> Optional[Path]:
    sys_name = platform.system()
    rn = repo_name.lower()

    if sys_name == "Windows":
        exes: List[Path] = []
        msis: List[Path] = []
        for root, _, files in os.walk(app_dir):
            for f in files:
                p = Path(root) / f
                low = f.lower()
                if low.endswith(".exe") and not any(bad in low for bad in ("unins", "crash", "vc_redist", "updater")):
                    exes.append(p)
                elif low.endswith(".msi"):
                    msis.append(p)
        pool = exes or msis
        if not pool:
            return None
        for c in pool:
            if rn in c.stem.lower() or c.stem.lower() in rn:
                return c
        return pool[0]

    if sys_name == "Darwin":
        apps: List[Path] = []
        installers: List[Path] = []
        bins: List[Path] = []
        for root, dirs, files in os.walk(app_dir):
            for d in list(dirs):
                if d.lower().endswith(".app"):
                    apps.append(Path(root) / d)
                    dirs.remove(d)
            for f in files:
                p = Path(root) / f
                low = f.lower()
                if low.endswith((".dmg", ".pkg")):
                    installers.append(p)
                elif os.access(str(p), os.X_OK) and not p.is_dir():
                    bins.append(p)
        pool = apps or installers or bins
        if not pool:
            return None
        for c in pool:
            if rn in c.stem.lower() or c.stem.lower() in rn:
                return c
        return pool[0]

    # Linux
    appimages: List[Path] = []
    bins: List[Path] = []
    for root, _, files in os.walk(app_dir):
        for f in files:
            p = Path(root) / f
            if f.lower().endswith(".appimage"):
                try:
                    os.chmod(str(p), os.stat(str(p)).st_mode | stat.S_IEXEC)
                except Exception:
                    pass
                appimages.append(p)
            elif os.access(str(p), os.X_OK) and not p.is_dir():
                bins.append(p)
    pool = appimages or bins
    if not pool:
        return None
    for c in pool:
        if rn in c.stem.lower() or c.stem.lower() in rn:
            return c
    return pool[0]


def _extract_archive_if_needed(task: InstallTask, dl_file: Path, app_dir: Path) -> None:
    """Automatically extract .zip / .tar.gz / .tar.xz (and unwrap nested zip if present)."""
    low = dl_file.name.lower()
    if low.endswith(".zip"):
        task.emit(f"正在自动解压 ZIP 压缩包: {dl_file.name} ...", progress=80, step="自动解压")
        with zipfile.ZipFile(str(dl_file), "r") as zf:
            zf.extractall(str(app_dir))
        dl_file.unlink(missing_ok=True)
    elif low.endswith((".tar.gz", ".tgz", ".tar.xz")):
        task.emit(f"正在自动解压 TAR 归档包: {dl_file.name} ...", progress=80, step="自动解压")
        with tarfile.open(str(dl_file), "r:*") as tf:
            tf.extractall(str(app_dir))
        dl_file.unlink(missing_ok=True)
    elif low.endswith((".exe", ".msi", ".dmg", ".pkg", ".appimage")):
        task.emit(f"已将程序保存至沙箱目录: {dl_file.name}", progress=85, step="准备启动")

    # Unwrap nested single zip if no runnable binary was found yet
    if not _find_main_binary(app_dir, dl_file.stem):
        nested_zips = list(app_dir.rglob("*.zip"))
        if len(nested_zips) == 1:
            nz = nested_zips[0]
            task.emit(f"检测到压缩包内嵌二层 ZIP ({nz.name})，正在自动二次解压...", progress=86, step="二次解压")
            try:
                with zipfile.ZipFile(str(nz), "r") as zf:
                    zf.extractall(str(nz.parent))
                nz.unlink(missing_ok=True)
            except Exception:
                pass


def _find_extension_dir(app_dir: Path) -> Optional[Path]:
    """Find the real directory containing a browser extension manifest.json (preferring dist/build)."""
    candidates: List[Path] = []
    for root, dirs, files in os.walk(app_dir):
        # Skip heavy irrelevant folders
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".venv", ".trial_profile")]
        if "manifest.json" in files:
            mf = Path(root) / "manifest.json"
            try:
                data = json.loads(mf.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(data, dict) and ("manifest_version" in data or "permissions" in data or "browser_action" in data or "action" in data):
                    candidates.append(Path(root))
            except Exception:
                pass
    if not candidates:
        return None
    # Prefer built output directories (dist / build / out / extension) over raw src
    for pref in ("dist", "build", "extension", "out", "release"):
        for c in candidates:
            if pref in str(c).lower():
                return c
    return candidates[0]


def _auto_prepare_env_example(task: InstallTask, app_dir: Path, env_vars: Dict[str, str]) -> bool:
    """Copy .env.example / .env.sample to .env if needed so user can edit it easily."""
    target = app_dir / ".env"
    created = False
    for sample_name in (".env.example", ".env.sample", "env.example"):
        sample = app_dir / sample_name
        if sample.exists() and not target.exists():
            shutil.copyfile(str(sample), str(target))
            task.emit(f"已自动复制配置模板 {sample_name} -> .env（装完后可点【打开配置文件】按需填写密钥）")
            created = True
            break
    if env_vars:
        _write_env_file(app_dir, env_vars)
        created = True
    return created or target.exists()


def _execute_install(task: InstallTask) -> None:
    try:
        settings = db.get_settings()
        env_info = detect_environment()
        task.emit(f"开始分析仓库 {task.repo_id} 并准备隔离沙箱...", progress=5, step="分析仓库")

        info = analyze_repository(task.repo_id)
        if info.get("error"):
            raise RuntimeError(info["error"])

        recipe = info.get("recipe")
        install_type = info.get("install_type", "git_clone_only")
        install_root = Path(settings.get("install_root") or db.DEFAULT_INSTALL_ROOT).resolve()
        install_root.mkdir(parents=True, exist_ok=True)
        app_dir = install_root / _safe_dir_name(info["id"])
        app_dir.mkdir(parents=True, exist_ok=True)

        # Merge default env fields with user inputs
        env_vars: Dict[str, str] = {}
        for f in info.get("env_fields") or []:
            env_vars[f["key"]] = str(task.env_vars.get(f["key"], f.get("default", "")))
        for k, v in task.env_vars.items():
            env_vars[k] = str(v)

        # Auto-resolve port conflicts for Web apps (e.g. two apps both defaulting to 8080)
        if "PORT" in env_vars and str(env_vars["PORT"]).isdigit():
            req_port = int(env_vars["PORT"])
            free_port = find_free_port(req_port)
            if free_port != req_port:
                env_vars["PORT"] = str(free_port)
                task.emit(f"⚠️ 检测到端口 {req_port} 已被其他程序占用，已自动为你切换至空闲端口 {free_port}！")

        _write_env_file(app_dir, env_vars)
        task.emit(f"独立应用目录: {app_dir}", progress=10, step="准备目录")

        start_command = ""
        work_dir = str(app_dir)
        launch_url = ""
        extension_dir = ""
        has_env_file = False
        used_winget_id = ""
        node_bin_dir = (env_info.get("tools", {}).get("node") or {}).get("bin_dir", "")
        node_meta: Dict[str, Any] = {}
        docker_container = ""
        docker_compose_dir = ""
        sha256_info: Dict[str, Any] = {}
        use_mirror = bool(settings.get("china_mirror", True))
        pip_mirror = settings.get("pip_mirror", "https://pypi.tuna.tsinghua.edu.cn/simple")
        npm_mirror = settings.get("npm_mirror", "https://registry.npmmirror.com")

        # --- Strategy 1: Python pip package in isolated venv ---
        if install_type == "python_pip_pkg" and recipe:
            pkg = recipe["pip_package"]
            vp = _create_venv(task, app_dir)
            if not vp:
                raise RuntimeError("创建 Python 虚拟环境失败，请确认本机 Python 安装完整")

            pip_cmd = [str(vp["python"]), "-m", "pip", "install", "--upgrade", pkg]
            if use_mirror and pip_mirror:
                pip_cmd += ["-i", pip_mirror]
                task.emit(f"已开启国内加速源: {pip_mirror}", progress=45, step=f"安装 {pkg}")
            else:
                task.emit(f"正在通过 PyPI 官方源安装 {pkg}...", progress=45, step=f"安装 {pkg}")

            rc = _run_stream_cmd(task, pip_cmd, cwd=app_dir)
            if rc != 0 and use_mirror:
                task.emit("国内镜像安装失败，自动回退到 PyPI 官方源重试...")
                rc = _run_stream_cmd(task, [str(vp["python"]), "-m", "pip", "install", "--upgrade", pkg], cwd=app_dir)
            if rc != 0:
                raise RuntimeError(f"pip 安装 {pkg} 失败 (退出码 {rc})")

            # Optional post-install commands
            tpl_map = {
                "venv_python": f'"{vp["python"]}"',
                "venv_bin": str(vp["bin_dir"]),
                **env_vars,
            }
            for post_cmd in recipe.get("post_install_cmds") or []:
                rendered = _render_template(post_cmd, tpl_map)
                task.emit("执行后置初始化步骤...", progress=80, step="后置初始化")
                rc_post = _run_stream_cmd(task, [rendered] if platform.system() != "Windows" else ["cmd", "/c", rendered], cwd=app_dir)
                if rc_post != 0:
                    task.emit(f"提示：后置步骤返回码 {rc_post}，请查看上方日志")

            if recipe.get("start_command"):
                raw_sc = recipe["start_command"]
                if platform.system() == "Windows":
                    raw_sc = raw_sc.replace("{venv_bin}/", f'"{vp["bin_dir"]}\\')
                    # Add closing quote for executable token if needed
                    parts = raw_sc.split(" ", 1)
                    if parts[0].startswith('"') and not parts[0].endswith('"'):
                        raw_sc = parts[0] + '.exe"' + (" " + parts[1] if len(parts) > 1 else "")
                else:
                    raw_sc = raw_sc.replace("{venv_bin}/", f'"{vp["bin_dir"]}/')
                    parts = raw_sc.split(" ", 1)
                    if parts[0].startswith('"') and not parts[0].endswith('"'):
                        raw_sc = parts[0] + '"' + (" " + parts[1] if len(parts) > 1 else "")
                start_command = _render_template(raw_sc, tpl_map)

            if recipe.get("launch_url"):
                launch_url = _render_template(recipe["launch_url"], env_vars)

        # --- Strategy 2: Git Clone + Python Venv ---
        elif install_type == "git_python_venv":
            task.emit("步骤 1/3：克隆项目源码...", progress=15, step="克隆源码")
            if not _git_clone_with_mirror(task, info["id"], app_dir, settings):
                raise RuntimeError("Git 克隆仓库失败，请检查网络连接或开启/关闭国内加速开关后重试")

            has_env_file = _auto_prepare_env_example(task, app_dir, env_vars)
            vp = _create_venv(task, app_dir)
            if not vp:
                raise RuntimeError("创建 Python 虚拟环境失败")

            req_file = app_dir / ((recipe or {}).get("requirements_file") or "requirements.txt")
            task.emit("步骤 3/3：安装 Python 项目依赖...", progress=55, step="安装依赖")
            pip_base = [str(vp["python"]), "-m", "pip", "install"]
            if use_mirror and pip_mirror:
                pip_base += ["-i", pip_mirror]

            if req_file.exists():
                rc = _run_stream_cmd(task, pip_base + ["-r", str(req_file)], cwd=app_dir)
                if rc != 0:
                    raise RuntimeError("安装 requirements.txt 依赖失败，请检查上方日志")
            elif (app_dir / "pyproject.toml").exists() or (app_dir / "setup.py").exists():
                rc = _run_stream_cmd(task, pip_base + ["-e", "."], cwd=app_dir)
                if rc != 0:
                    raise RuntimeError("安装 pyproject.toml / setup.py 依赖失败")
            else:
                task.emit("未检测到标准 requirements.txt，已完成源码拉取与虚拟环境准备")

            tpl_map = {"venv_python": f'"{vp["python"]}"', "venv_bin": str(vp["bin_dir"]), **env_vars}
            if recipe and recipe.get("start_command"):
                start_command = _render_template(recipe["start_command"], tpl_map)
            elif (app_dir / "app.py").exists():
                start_command = f'"{vp["python"]}" app.py'
            elif (app_dir / "main.py").exists():
                start_command = f'"{vp["python"]}" main.py'
            if recipe and recipe.get("launch_url"):
                launch_url = _render_template(recipe["launch_url"], env_vars)

        # --- Strategy 3: Published npm CLI/MCP Package OR Git Clone + Node.js ---
        elif install_type == "git_node":
            if not env_info["tools"]["npm"]["installed"]:
                raise RuntimeError("本机未检测到 npm / Node.js，请先安装 Node.js LTS 后再安装此项目")

            tool_env = _build_tool_env(env_info)
            npm_exe = env_info["tools"]["npm"].get("path") or ("npm.cmd" if platform.system() == "Windows" else "npm")
            used_prebuilt_npm = False

            raw_pkg = _fetch_raw_package_json(info["id"], info.get("default_branch") or "main", settings)
            pub_pkg_name = _is_publishable_npm_cli(raw_pkg)
            if pub_pkg_name:
                task.emit(
                    f"检测到该项目已发布官方预编译 npm 包 ({pub_pkg_name})，优先直接安装发行版（免源码编译、更省空间）...",
                    progress=25,
                    step="安装预编译 npm 包",
                )
                if app_dir.exists():
                    _rmtree_safe(app_dir)
                pkg_dir = _install_published_npm_pkg(task, pub_pkg_name, app_dir, env_info, settings)
                if pkg_dir:
                    used_prebuilt_npm = True
                    node_meta = _inspect_node_project_meta(app_dir, info["repo"], env_info)
                    if node_meta.get("cli_example"):
                        start_command = node_meta["cli_example"].replace(" --help", " mcp") if node_meta.get("is_mcp") else node_meta["cli_example"]
                    task.emit(f"✓ 官方预编译包 {pub_pkg_name} 安装完成，免编译即装即用！", progress=92, step="安装完成")

            if not used_prebuilt_npm:
                task.emit("步骤 1/2：克隆项目源码...", progress=20, step="克隆源码")
                if not _git_clone_with_mirror(task, info["id"], app_dir, settings):
                    raise RuntimeError("Git 克隆失败")
                has_env_file = _auto_prepare_env_example(task, app_dir, env_vars)

                task.emit("步骤 2/2：安装 Node.js 依赖 (npm install)...", progress=55, step="安装依赖")
                npm_cmd = [npm_exe, "install"]
                if use_mirror and npm_mirror:
                    npm_cmd += [f"--registry={npm_mirror}"]
                rc = _run_stream_cmd(task, npm_cmd, cwd=app_dir, env_extra={"PATH": tool_env["PATH"]})
                if rc != 0:
                    raise RuntimeError("npm install 失败（提示：部分现代前端项目需要 Node 18+，请检查当前 Node 版本）")

                node_meta = _inspect_node_project_meta(app_dir, info["repo"], env_info)
                if node_meta.get("needs_build") and node_meta.get("build_script"):
                    bscript = node_meta["build_script"]
                    task.emit(f"检测到项目需要先编译 ({bscript})，正在自动构建运行时...", progress=75, step="自动编译构建")
                    brc = _run_stream_cmd(task, [npm_exe, "run", bscript], cwd=app_dir, env_extra={"PATH": tool_env["PATH"]})
                    if brc == 0:
                        node_meta = _inspect_node_project_meta(app_dir, info["repo"], env_info)
                        task.emit("✓ 自动编译构建完成！", progress=92, step="构建完成")
                    else:
                        task.emit(f"⚠️ 自动编译返回码 {brc}，装完后可在卡片中点击【🔨 一键编译构建】重试。")

                npm_quoted = f'"{npm_exe}"' if " " in npm_exe else npm_exe
                start_command = f"{npm_quoted} run dev"
                pkg_json = app_dir / "package.json"
                if pkg_json.exists():
                    try:
                        scripts = json.loads(pkg_json.read_text(encoding="utf-8")).get("scripts", {})
                        if "start" in scripts and "dev" not in scripts:
                            start_command = f"{npm_quoted} start"
                    except Exception:
                        pass

        # --- Strategy 4: Release Binary or Winget ---
        elif install_type in ("release_binary", "winget_or_release"):
            used_winget = False
            if (
                install_type == "winget_or_release"
                and platform.system() == "Windows"
                and recipe
                and recipe.get("winget_id")
                and env_info["tools"]["winget"]["installed"]
                and task.env_vars.get("__prefer_release") != "true"
            ):
                wid = recipe["winget_id"]
                task.emit(f"检测到 Windows 官方包管理器 Winget，正在一键安装 {wid} ...", progress=30, step="Winget 自动安装")
                rc = _run_stream_cmd(
                    task,
                    [
                        "winget",
                        "install",
                        "--id",
                        wid,
                        "-e",
                        "--accept-package-agreements",
                        "--accept-source-agreements",
                    ],
                )
                if rc == 0 or _is_winget_up_to_date(rc, task.logs):
                    used_winget = True
                    used_winget_id = wid
                    if rc == 0:
                        task.emit("Winget 安装成功！你可以在系统开始菜单直接启动该应用（注意：Winget 安装在系统目录，卸载时将自动调用 winget uninstall）。", progress=90, step="安装完成")
                    else:
                        task.emit("Winget 检测到本机已安装最新版，可直接在开始菜单使用！", progress=90, step="已安装最新版")
                    if recipe.get("launch_url"):
                        launch_url = _render_template(recipe["launch_url"], env_vars)
                else:
                    task.emit(f"Winget 安装返回码 {rc}，尝试自动切换为 GitHub Release 下载安装...")

            if not used_winget:
                asset = None
                if task.preferred_asset and task.preferred_asset.get("download_url"):
                    asset = task.preferred_asset
                else:
                    asset = info.get("matched_asset")
                if not asset or not asset.get("download_url"):
                    raise RuntimeError(
                        f"未在 GitHub Releases 找到适配当前系统与架构 ({env_info.get('os')} / {env_info.get('arch')}) 的预编译包，请在详情页手动选择其他包或使用一键脚本"
                    )

                # Clean previous sandbox files before extracting a fresh release bundle
                if app_dir.exists():
                    _rmtree_safe(app_dir)
                app_dir.mkdir(parents=True, exist_ok=True)
                _write_env_file(app_dir, env_vars)

                dl_file = app_dir / asset["name"]
                task.emit(f"准备下载官方发布包: {asset['name']} ({asset.get('size_mb', '?')} MB)", progress=15, step="下载安装包")
                ok = _download_file(task, asset["download_url"], dl_file, use_mirror, settings.get("github_mirror_prefix", ""))
                if not ok:
                    raise RuntimeError("下载官方安装包失败，请检查网络连接")

                sha256_info = verify_downloaded_sha256(dl_file, info.get("checksum_assets") or [], task=task)
                if sha256_info.get("verified") is False:
                    dl_file.unlink(missing_ok=True)
                    raise RuntimeError("安全警报：下载文件的 SHA256 与 GitHub 官方校验值不一致，已自动删除以防篡改！请关闭第三方镜像代理后重试。")

                _extract_archive_if_needed(task, dl_file, app_dir)

                binary = _find_main_binary(app_dir, info["repo"])
                if binary:
                    work_dir = str(binary.parent)
                    b_low = binary.name.lower()
                    tpl_map = {"binary": f'"{binary}"', **env_vars}
                    if platform.system() == "Windows" and b_low.endswith(".msi"):
                        start_command = f'msiexec /i "{binary}"'
                        task.emit("已就绪 MSI 安装程序：点击【一键启动】将自动弹出安装向导。")
                    elif platform.system() == "Darwin" and b_low.endswith((".app", ".dmg", ".pkg")):
                        start_command = f'open "{binary}"'
                        task.emit(f"已就绪 macOS 安装包 ({binary.name})：点击【一键启动】即可直接打开。")
                    elif recipe and recipe.get("start_command"):
                        start_command = _render_template(recipe["start_command"], tpl_map)
                    else:
                        start_command = f'"{binary}"'
                if recipe and recipe.get("launch_url"):
                    launch_url = _render_template(recipe["launch_url"], env_vars)

        # --- Strategy 5: Docker Run / Docker Compose ---
        elif install_type in ("docker_run", "docker_compose"):
            if not env_info["tools"]["docker"]["installed"]:
                raise RuntimeError(
                    "当前电脑未安装 Docker！你可以点击【下载一键脚本】在安装了 Docker 的电脑/服务器/NAS 上秒级部署，或先安装 Docker Desktop。"
                )
            if install_type == "docker_run" and recipe:
                image = recipe["docker_image"]
                ports = _render_template(recipe.get("docker_ports", "8080:80"), env_vars)
                cname = "gitstore-" + _safe_dir_name(info["repo"]).lower()
                task.emit(f"正在拉取 Docker 镜像 {image} ...", progress=35, step="拉取镜像")
                rc = _run_stream_cmd(task, ["docker", "pull", image])
                if rc != 0:
                    raise RuntimeError("Docker 拉取镜像失败，请检查 Docker Desktop 是否已启动以及镜像网络设置")
                subprocess.run(["docker", "rm", "-f", cname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                task.emit(f"正在启动容器 {cname} ({ports}) ...", progress=75, step="启动容器")
                rc2 = _run_stream_cmd(task, ["docker", "run", "-d", "--name", cname, "-p", ports, "--restart", "unless-stopped", image])
                if rc2 != 0:
                    raise RuntimeError("启动 Docker 容器失败")
                docker_container = cname
                start_command = f"docker start {cname}"
                if recipe.get("launch_url"):
                    launch_url = _render_template(recipe["launch_url"], env_vars)
            else:
                task.emit("克隆仓库与 Docker Compose 配置...", progress=25, step="克隆源码")
                if not _git_clone_with_mirror(task, info["id"], app_dir, settings):
                    raise RuntimeError("Git 克隆失败")
                compose_dir = app_dir / (recipe.get("compose_subdir", "") if recipe else "")
                if (compose_dir / ".env.example").exists() and not (compose_dir / ".env").exists():
                    shutil.copyfile(str(compose_dir / ".env.example"), str(compose_dir / ".env"))
                task.emit("执行 docker compose up -d ...", progress=60, step="启动容器编排")
                rc = _run_stream_cmd(task, ["docker", "compose", "up", "-d"], cwd=compose_dir)
                if rc != 0:
                    raise RuntimeError("docker compose up 失败，请检查 Docker 服务状态")
                docker_compose_dir = str(compose_dir)
                start_command = "docker compose up -d"
                if recipe and recipe.get("launch_url"):
                    launch_url = _render_template(recipe["launch_url"], env_vars)

        # --- Strategy 5.5: Browser Extension (Chrome / Edge) ---
        elif install_type == "browser_extension":
            asset = task.preferred_asset if (task.preferred_asset and task.preferred_asset.get("download_url")) else info.get("matched_asset")
            if asset and asset.get("download_url"):
                if app_dir.exists():
                    _rmtree_safe(app_dir)
                app_dir.mkdir(parents=True, exist_ok=True)
                dl_file = app_dir / asset["name"]
                task.emit(f"正在下载浏览器插件发布包: {asset['name']} ({asset.get('size_mb', '?')} MB)", progress=25, step="下载插件包")
                ok = _download_file(task, asset["download_url"], dl_file, use_mirror, settings.get("github_mirror_prefix", ""))
                if not ok:
                    raise RuntimeError("下载浏览器插件包失败，请检查网络或切换国内加速")
                if dl_file.name.lower().endswith(".zip"):
                    task.emit("正在解压浏览器扩展包...", progress=70, step="解压扩展")
                    with zipfile.ZipFile(str(dl_file), "r") as zf:
                        zf.extractall(str(app_dir))
                    dl_file.unlink(missing_ok=True)
            else:
                task.emit("未检测到预编译扩展包，正在克隆插件源码...", progress=20, step="克隆插件源码")
                if not _git_clone_with_mirror(task, info["id"], app_dir, settings):
                    raise RuntimeError("Git 克隆插件仓库失败")
                # Try building if package.json has build script and no ready manifest yet
                ext_found = _find_extension_dir(app_dir)
                if not ext_found and (app_dir / "package.json").exists() and env_info["tools"]["npm"]["installed"]:
                    try:
                        scripts = json.loads((app_dir / "package.json").read_text(encoding="utf-8", errors="ignore")).get("scripts", {})
                        if "build" in scripts:
                            tool_env = _build_tool_env(env_info)
                            npm_exe = env_info["tools"]["npm"].get("path") or ("npm.cmd" if platform.system() == "Windows" else "npm")
                            task.emit("检测到源码需要打包编译，正在自动安装依赖并构建扩展...", progress=45, step="自动打包插件")
                            npm_cmd = [npm_exe, "install"] + ([f"--registry={npm_mirror}"] if (use_mirror and npm_mirror) else [])
                            if _run_stream_cmd(task, npm_cmd, cwd=app_dir, env_extra={"PATH": tool_env["PATH"]}) == 0:
                                _run_stream_cmd(task, [npm_exe, "run", "build"], cwd=app_dir, env_extra={"PATH": tool_env["PATH"]})
                    except Exception:
                        pass

            ext_dir = _find_extension_dir(app_dir)
            if ext_dir:
                extension_dir = str(ext_dir)
                task.emit(f"✓ 已自动定位到包含 manifest.json 的扩展目录: {extension_dir}", progress=92, step="定位扩展目录")
            else:
                extension_dir = str(app_dir)
                task.emit("已下载扩展文件至沙箱目录，可在完成后的傻瓜向导中查看加载指引。", progress=92, step="准备完成")

        # --- Strategy 5.6: VS Code Extension (.vsix) ---
        elif install_type == "vscode_extension":
            asset = task.preferred_asset if (task.preferred_asset and task.preferred_asset.get("download_url")) else info.get("matched_asset")
            if not asset or not asset.get("download_url"):
                raise RuntimeError("未找到 .vsix 扩展文件")
            dl_file = app_dir / asset["name"]
            task.emit(f"正在下载 VS Code 插件: {asset['name']}", progress=30, step="下载 .vsix")
            ok = _download_file(task, asset["download_url"], dl_file, use_mirror, settings.get("github_mirror_prefix", ""))
            if not ok:
                raise RuntimeError("下载 .vsix 插件失败")
            code_path = env_info["tools"].get("vscode", {}).get("path") or shutil.which("code")
            if code_path:
                task.emit("检测到本机已安装 VS Code，正在执行真·一键静默安装...", progress=70, step="装入 VS Code")
                rc = _run_stream_cmd(task, [code_path, "--install-extension", str(dl_file)])
                if rc == 0:
                    task.emit("✓ 插件已成功安装到 VS Code！重启或刷新 VS Code 即可生效。", progress=95, step="安装成功")
                else:
                    task.emit("自动安装返回非零状态，请打开 VS Code 扩展栏 -> 从 VSIX 安装：" + str(dl_file))
            else:
                task.emit(f"未检测到 code 命令，已将插件包保存至 {dl_file}，可在 VS Code 扩展栏选择“从 VSIX 安装”。")

        # --- Strategy 5.7: Tampermonkey Userscript (.user.js) ---
        elif install_type == "userscript":
            us_url = (info.get("store_links") or {}).get("userscript_url", "")
            if us_url:
                fname = us_url.split("/")[-1]
                dl_file = app_dir / fname
                task.emit(f"正在备份油猴脚本到本地: {fname}", progress=40, step="下载脚本")
                _download_file(task, us_url, dl_file, use_mirror, settings.get("github_mirror_prefix", ""))
                launch_url = us_url
                task.emit("✓ 脚本已就绪！点击【一键唤起油猴安装】即可在浏览器确认安装。", progress=92, step="准备完成")

        # --- Strategy 6: Git Clone Only / Docs ---
        else:
            task.emit("正在一键克隆仓库到独立沙箱目录...", progress=30, step="克隆仓库")
            if not _git_clone_with_mirror(task, info["id"], app_dir, settings):
                raise RuntimeError("Git 克隆失败，请检查网络或切换镜像加速设置")
            has_env_file = _auto_prepare_env_example(task, app_dir, env_vars)

        if task.cancelled:
            return

        record = {
            "app_id": info["id"],
            "owner": info["owner"],
            "repo": info["repo"],
            "name": info["name"],
            "install_dir": str(app_dir),
            "install_type": install_type,
            "start_command": start_command,
            "launch_url": launch_url,
            "repo_url": info["html_url"],
            "env": env_vars,
            "meta": {
                "category_label": info.get("category_label", ""),
                "tagline": info.get("tagline", ""),
                "language": info.get("language", ""),
                "post_install_tip": (recipe or {}).get("post_install_tip", ""),
                "work_dir": work_dir,
                "install_mode": info.get("install_mode", "direct_launch"),
                "install_mode_label": info.get("install_mode_label", ""),
                "guided_steps": info.get("guided_steps", []),
                "store_links": info.get("store_links", {}),
                "extension_dir": extension_dir,
                "has_env_file": has_env_file,
                "installed_tag": info.get("release_tag", ""),
                "winget_id": used_winget_id,
                "node_bin_dir": node_bin_dir,
                "docker_container": docker_container,
                "docker_compose_dir": docker_compose_dir,
                "sha256_verified": sha256_info.get("verified"),
                "sha256": sha256_info.get("actual", ""),
                **node_meta,
            },
        }
        db.upsert_installed_app(record)
        task.result = record
        task.emit("安装全部完成！你现在可以在【已安装】中一键启动、打开目录或彻底卸载。", progress=100, step="安装成功", status="success")
    except Exception as e:
        task.error = str(e)
        task.emit(f"安装失败: {e}", status="failed", step="安装失败")


def start_build_app_task(app_id: str) -> InstallTask:
    """Run npm build script for an installed Node.js project (e.g. build:cached / build)."""
    app = db.get_installed_app(app_id)
    task_id = "bld-" + uuid.uuid4().hex[:10]
    task = InstallTask(task_id, app_id, {})
    with _manager_lock:
        _tasks[task_id] = task

    def _run() -> None:
        try:
            if not app or not os.path.isdir(app["install_dir"]):
                raise RuntimeError("未找到该应用安装目录")
            app_dir = Path(app["install_dir"])
            env_info = detect_environment()
            node_meta = _inspect_node_project_meta(app_dir, app["repo"], env_info)
            bscript = node_meta.get("build_script")
            npm_pkg_name = node_meta.get("npm_pkg_name") or ""
            nvmrc_ver = node_meta.get("nvmrc_version") or ""
            cur_node_ver = (env_info["tools"]["node"].get("version") or "").lstrip("v")
            nvmrc_mismatch = bool(nvmrc_ver) and bool(cur_node_ver) and not cur_node_ver.startswith(nvmrc_ver.lstrip("v"))

            def _switch_to_prebuilt_npm(reason_msg: str) -> bool:
                if not npm_pkg_name:
                    return False
                task.emit(reason_msg, progress=25, step="切换预编译发行包")
                settings = db.get_settings()
                stop_installed_app(app_id)
                _rmtree_safe(app_dir)
                pkg_dir = _install_published_npm_pkg(task, npm_pkg_name, app_dir, env_info, settings)
                if not pkg_dir:
                    return False
                fresh_meta = _inspect_node_project_meta(app_dir, app["repo"], env_info)
                new_start = app.get("start_command") or ""
                if fresh_meta.get("cli_example"):
                    new_start = fresh_meta["cli_example"].replace(" --help", " mcp") if fresh_meta.get("is_mcp") else fresh_meta["cli_example"]
                updated = {
                    **app,
                    "start_command": new_start,
                    "meta": {
                        **(app.get("meta") or {}),
                        **fresh_meta,
                        "node_bin_dir": (env_info["tools"]["node"].get("bin_dir") or ""),
                    },
                }
                db.upsert_installed_app(updated)
                task.result = updated
                task.emit(
                    f"✓ 已自动切换并安装官方预编译发行包 {npm_pkg_name}！无需再编译，现在可直接复制 MCP 配置或打开专属终端使用。",
                    progress=100,
                    step="已就绪",
                    status="success",
                )
                return True

            if nvmrc_mismatch and npm_pkg_name:
                if _switch_to_prebuilt_npm(
                    f"检测到源码编译锁死了特定 Node 版本 (.nvmrc: {nvmrc_ver}，本机为 {cur_node_ver})，正在自动切换为官方免编译 npm 发行包 ({npm_pkg_name})..."
                ):
                    return

            if not bscript:
                if npm_pkg_name and _switch_to_prebuilt_npm(f"未找到编译脚本，正在直接安装官方预编译包 ({npm_pkg_name})..."):
                    return
                raise RuntimeError("该项目 package.json 中未定义 build 或 build:cached 脚本")

            tool_env = _build_tool_env(env_info)
            npm_exe = env_info["tools"]["npm"].get("path") or ("npm.cmd" if platform.system() == "Windows" else "npm")
            task.emit(f"正在使用 {env_info['tools']['node'].get('version') or 'Node'} 执行 npm run {bscript} ...", progress=20, step="编译构建")
            rc = _run_stream_cmd(task, [npm_exe, "run", bscript], cwd=app_dir, env_extra={"PATH": tool_env["PATH"]})
            if rc != 0:
                if npm_pkg_name and _switch_to_prebuilt_npm(
                    f"源码编译失败，正在自动兜底切换为官方已编译好的 npm 发行包 ({npm_pkg_name})..."
                ):
                    return
                raise RuntimeError(f"编译构建失败 (退出码 {rc})，请查看上方日志")
            task.emit("✓ 编译构建已完成！现在可以按卡片内的【新手使用教程】接入 AI 客户端或打开专属终端使用。", progress=100, step="构建完成", status="success")
        except Exception as e:
            task.error = str(e)
            task.emit(f"构建未完成: {e}", status="failed", step="构建失败")

    threading.Thread(target=_run, daemon=True).start()
    return task


def start_update_task(app_id: str) -> InstallTask:
    """One-click update for an installed app (stops running instance and pulls latest release/code/pip)."""
    app = db.get_installed_app(app_id)
    if not app:
        task_id = "upd-" + uuid.uuid4().hex[:10]
        t = InstallTask(task_id, app_id, {})
        t.error = "未找到该已安装应用"
        t.emit("未找到该已安装应用", status="failed", step="更新失败")
        with _manager_lock:
            _tasks[task_id] = t
        return t

    stop_installed_app(app_id)
    # Reuse the unified install pipeline with preserved env vars (it handles git pull / pip -U / fresh latest release cleanly!)
    return start_install_task(app["app_id"], env_vars=app.get("env") or {})


def start_install_task(repo_id: str, env_vars: Optional[Dict[str, str]] = None, preferred_asset: Optional[Dict[str, Any]] = None) -> InstallTask:
    task_id = uuid.uuid4().hex[:12]
    task = InstallTask(task_id, repo_id.strip(), env_vars or {}, preferred_asset=preferred_asset)
    with _manager_lock:
        _tasks[task_id] = task
    t = threading.Thread(target=_execute_install, args=(task,), daemon=True)
    t.start()
    return task


def list_apps_with_runtime() -> List[Dict[str, Any]]:
    apps = db.list_installed_apps()
    persisted_pids = db.list_running_pids()
    with _manager_lock:
        for a in apps:
            key = a["app_id"].lower()
            run = _running_apps.get(key)
            if run and run.is_alive:
                a["running"] = True
                a["runtime_logs"] = run.get_logs()[-60:]
            else:
                pinfo = persisted_pids.get(key)
                if pinfo and _is_pid_alive(int(pinfo.get("pid") or 0)):
                    a["running"] = True
                    a["runtime_logs"] = run.get_logs()[-60:] if run else [f"[服务重启已自动找回运行中进程 PID={pinfo['pid']}]"]
                else:
                    if pinfo:
                        db.remove_running_pid(key)
                    a["running"] = False
                    a["runtime_logs"] = run.get_logs()[-60:] if run else []
            a["size_mb"] = _dir_size_mb(Path(a["install_dir"])) if a["exists_on_disk"] else 0.0
            if a.get("install_type") == "git_node" and a["exists_on_disk"]:
                node_meta = _inspect_node_project_meta(Path(a["install_dir"]), a["repo"])
                if node_meta:
                    a["meta"] = {**(a.get("meta") or {}), **node_meta}
    return apps


def _resolve_app_cwd(app: Dict[str, Any], cmd: str) -> Optional[str]:
    """Resolve working directory safely; only switch to exe.parent for release binaries inside install_dir."""
    install_dir = app.get("install_dir") or ""
    cwd = (app.get("meta") or {}).get("work_dir") or install_dir
    if app.get("install_type") in ("release_binary", "winget_or_release") and install_dir:
        m_exe = re.match(r'^"([^"]+)"', cmd)
        if m_exe and os.path.isfile(m_exe.group(1)):
            try:
                exe_path = Path(m_exe.group(1)).resolve()
                root_path = Path(install_dir).resolve()
                exe_path.relative_to(root_path)
                cwd = str(exe_path.parent)
            except ValueError:
                pass
    if not cwd or not os.path.exists(cwd):
        cwd = install_dir if (install_dir and os.path.exists(install_dir)) else None
    return cwd


def start_installed_app(app_id: str) -> Dict[str, Any]:
    app = db.get_installed_app(app_id)
    if not app:
        return {"ok": False, "error": "未找到该已安装应用"}
    key = app["app_id"].lower()
    with _manager_lock:
        existing = _running_apps.get(key)
        if existing and existing.is_alive:
            return {"ok": True, "already_running": True, "launch_url": app.get("launch_url", ""), "message": "应用已在运行中"}

    cmd = (app.get("start_command") or "").strip()
    if not cmd:
        open_app_folder(app_id)
        return {"ok": True, "opened_folder": True, "message": "该应用为绿色文件/源码项目，已为你直接打开所在文件夹"}

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    saved_node_bin = (app.get("meta") or {}).get("node_bin_dir") or ""
    if not saved_node_bin and app.get("install_type") == "git_node":
        saved_node_bin = (detect_environment().get("tools", {}).get("node") or {}).get("bin_dir", "")
    if saved_node_bin and os.path.isdir(saved_node_bin):
        sep = ";" if platform.system() == "Windows" else ":"
        env["PATH"] = saved_node_bin + sep + (env.get("PATH") or "")
    for k, v in (app.get("env") or {}).items():
        if v is not None:
            env[str(k)] = str(v)

    cwd = _resolve_app_cwd(app, cmd)
    kw: Dict[str, Any] = {
        "shell": True,
        "cwd": cwd,
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
    }
    if platform.system() == "Windows":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.Popen(cmd, **kw)
    runner = RunningApp(app["app_id"], proc, app.get("launch_url", ""), cmd)
    with _manager_lock:
        _running_apps[key] = runner
    db.save_running_pid(app["app_id"], proc.pid, launch_url=app.get("launch_url", ""), command=cmd)

    # Brief health check (0.55s): detect immediate CLI completion vs immediate crash
    time.sleep(0.55)
    rc = proc.poll()
    if rc is not None:
        db.remove_running_pid(app["app_id"])
        if rc == 0:
            return {
                "ok": True,
                "exited_cleanly": True,
                "launch_url": app.get("launch_url", ""),
                "message": "程序已执行完成（若为命令行工具，点卡片右侧【⋯ 更多 → 💻 专属终端】即可直接输入命令使用）",
            }
        return {
            "ok": False,
            "crashed": True,
            "error": f"程序启动后异常退出 (退出码 {rc})，请查看卡片下方日志或点【🩺 诊断日志】排查原因",
        }

    return {
        "ok": True,
        "pid": proc.pid,
        "launch_url": app.get("launch_url", ""),
        "message": "应用已启动！" + ("稍等几秒服务就绪后可点【🌐 打开界面】访问。" if app.get("launch_url") else "已在后台运行或弹出桌面窗口。"),
    }


def stop_installed_app(app_id: str) -> Dict[str, Any]:
    key = app_id.lower()
    with _manager_lock:
        run = _running_apps.get(key)
        if run and run.is_alive:
            _kill_proc_tree(run.proc)
        _running_apps.pop(key, None)
    pinfo = db.list_running_pids().get(key)
    if pinfo:
        _kill_pid(int(pinfo.get("pid") or 0))
        db.remove_running_pid(key)
    return {"ok": True, "message": "已停止应用进程"}


def stop_all_running_apps() -> Dict[str, Any]:
    stopped = 0
    with _manager_lock:
        for key, run in list(_running_apps.items()):
            if run and run.is_alive:
                _kill_proc_tree(run.proc)
                stopped += 1
            _running_apps.pop(key, None)
    for key, pinfo in list(db.list_running_pids().items()):
        pid = int(pinfo.get("pid") or 0)
        if _is_pid_alive(pid):
            _kill_pid(pid)
            stopped += 1
        db.remove_running_pid(key)
    return {"ok": True, "stopped": stopped, "message": f"已一键停止 {stopped} 个运行中的应用"}


def open_install_root_folder() -> Dict[str, Any]:
    settings = db.get_settings()
    root = Path(settings.get("install_root") or db.DEFAULT_INSTALL_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    path = str(root)
    sys_name = platform.system()
    try:
        if sys_name == "Windows":
            os.startfile(path)
        elif sys_name == "Darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return {"ok": True, "path": path}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def uninstall_installed_app(app_id: str) -> Dict[str, Any]:
    stop_installed_app(app_id)
    app = db.get_installed_app(app_id)
    if not app:
        return {"ok": False, "error": "应用记录不存在"}

    settings = db.get_settings()
    install_root = Path(settings.get("install_root") or db.DEFAULT_INSTALL_ROOT).resolve()
    target = Path(app["install_dir"]).resolve()

    # Safety boundary: only delete directories strictly inside install_root (or legacy installed_apps)
    legacy_root = (db.BASE_DIR / "installed_apps").resolve()
    removed_cleanly = True
    allowed_roots = [install_root, legacy_root]
    in_allowed = False
    for r in allowed_roots:
        try:
            target.relative_to(r)
            if target != r:
                in_allowed = True
                break
        except ValueError:
            continue

    meta = app.get("meta") or {}
    notes: List[str] = []

    if meta.get("docker_container") and shutil.which("docker"):
        subprocess.run(["docker", "rm", "-f", meta["docker_container"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        notes.append(f"已移除 Docker 容器 {meta['docker_container']}")
    if meta.get("docker_compose_dir") and os.path.isdir(meta["docker_compose_dir"]) and shutil.which("docker"):
        subprocess.run(["docker", "compose", "down"], cwd=meta["docker_compose_dir"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        notes.append("已停止并清理 Docker Compose 容器组")
    if meta.get("winget_id") and platform.system() == "Windows" and shutil.which("winget"):
        try:
            subprocess.run(
                ["winget", "uninstall", "--id", meta["winget_id"], "-e", "--silent"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=45,
            )
            notes.append(f"已调用 Winget 卸载 {meta['winget_id']}")
        except Exception:
            notes.append(f"如开始菜单仍有残留，可在 Windows 设置→应用中卸载 {meta['winget_id']}")

    if in_allowed and target.exists():
        time.sleep(0.2)  # Allow Windows to release exe file handles after process termination
        removed_cleanly = _rmtree_safe(target, retries=6)

    db.delete_installed_app(app["app_id"])
    extra = ("；" + "，".join(notes)) if notes else ""
    if not removed_cleanly:
        return {
            "ok": True,
            "warning": True,
            "message": f"已卸载 {app['name']}{extra}（部分文件正被系统占用，请关闭相关窗口后手动删除目录 {target}）",
        }
    return {"ok": True, "message": f"已卸载 {app['name']} 并清理应用目录{extra}"}


# ---- One-click Update Check for All Installed Apps ----
def check_installed_updates() -> Dict[str, Any]:
    apps = db.list_installed_apps()
    results: Dict[str, Dict[str, Any]] = {}

    def _check_one(app: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        aid = app["app_id"]
        installed_tag = str((app.get("meta") or {}).get("installed_tag") or "").strip()
        latest_tag = get_latest_release_tag(aid)
        has_update = bool(latest_tag and installed_tag and latest_tag.lstrip("vV") != installed_tag.lstrip("vV"))
        return aid, {
            "installed_tag": installed_tag,
            "latest_tag": latest_tag,
            "has_update": has_update,
        }

    with ThreadPoolExecutor(max_workers=6) as pool:
        for aid, info in pool.map(_check_one, apps):
            results[aid] = info

    updates_count = sum(1 for v in results.values() if v.get("has_update"))
    return {"updates_count": updates_count, "items": results}


# ---- Server-side Persistent Batch Install Queue (with automatic 1x retry) ----
_batches: Dict[str, Dict[str, Any]] = {}
_batch_lock = threading.RLock()


def start_batch_install(repos: List[str]) -> Dict[str, Any]:
    clean_repos = [str(r).strip() for r in repos if str(r).strip() and "/" in str(r)]
    batch_id = "batch-" + uuid.uuid4().hex[:10]
    batch: Dict[str, Any] = {
        "batch_id": batch_id,
        "status": "running",  # running | done | cancelled
        "cancelled": False,
        "created_at": time.time(),
        "items": [{"repo": r, "status": "pending", "progress": 0, "step": "排队中", "retries": 0, "error": ""} for r in clean_repos],
    }
    with _batch_lock:
        _batches[batch_id] = batch

    def _worker():
        for entry in batch["items"]:
            if batch["cancelled"]:
                entry["status"] = "cancelled"
                entry["step"] = "已取消"
                continue
            for attempt in range(2):
                if batch["cancelled"]:
                    entry["status"] = "cancelled"
                    break
                entry["status"] = "running"
                entry["retries"] = attempt
                entry["step"] = "正在安装..." if attempt == 0 else "自动重试中 (第2次)..."
                task = start_install_task(entry["repo"], env_vars={})
                while task.status == "running":
                    if batch["cancelled"]:
                        task.cancel()
                        break
                    entry["progress"] = task.progress
                    entry["step"] = task.step
                    time.sleep(0.6)
                entry["progress"] = task.progress
                if task.status == "success":
                    entry["status"] = "success"
                    entry["step"] = "安装成功"
                    entry["error"] = ""
                    break
                entry["error"] = task.error or "安装失败"
                if attempt == 0 and not batch["cancelled"]:
                    time.sleep(1.0)
                    continue
                entry["status"] = "cancelled" if batch["cancelled"] else "failed"
                entry["step"] = "已取消" if batch["cancelled"] else "安装失败"
        batch["status"] = "cancelled" if batch["cancelled"] else "done"

    threading.Thread(target=_worker, daemon=True).start()
    return batch


def get_batch_status(batch_id: str) -> Optional[Dict[str, Any]]:
    with _batch_lock:
        b = _batches.get(batch_id)
        return json.loads(json.dumps(b, ensure_ascii=False)) if b else None


def cancel_batch_install(batch_id: str) -> Dict[str, Any]:
    with _batch_lock:
        b = _batches.get(batch_id)
        if b:
            b["cancelled"] = True
            return {"ok": True}
    return {"ok": False, "error": "批量任务不存在"}


def create_desktop_shortcut(app_id: str) -> Dict[str, Any]:
    """Create a real desktop shortcut (.lnk / .url on Windows, .command on macOS) so beginners can double-click to launch."""
    app = db.get_installed_app(app_id)
    if not app:
        return {"ok": False, "error": "未找到该应用记录"}

    desktop = Path.home() / "Desktop"
    if not desktop.exists():
        desktop = Path.home()

    safe_label = re.sub(r'[\\/:*?"<>|]+', "_", app["name"]).strip()[:48] or app["repo"]
    sys_name = platform.system()
    cmd = (app.get("start_command") or "").strip()
    work_dir = (app.get("meta") or {}).get("work_dir") or app["install_dir"]
    launch_url = (app.get("launch_url") or "").strip()

    try:
        if sys_name == "Windows":
            # Case 1: Direct executable (.exe) -> native Windows .lnk shortcut pointing to exe
            m_exe = re.match(r'^"([^"]+\.exe)"(?:\s+(.*))?$', cmd, re.IGNORECASE)
            if m_exe and os.path.isfile(m_exe.group(1)):
                target_exe = m_exe.group(1)
                args_str = (m_exe.group(2) or "").strip()
                lnk_path = desktop / f"{safe_label}.lnk"
                ps_script = (
                    "$ws = New-Object -ComObject WScript.Shell; "
                    f"$s = $ws.CreateShortcut('{str(lnk_path).replace(chr(39), chr(39)*2)}'); "
                    f"$s.TargetPath = '{target_exe.replace(chr(39), chr(39)*2)}'; "
                    f"$s.Arguments = '{args_str.replace(chr(39), chr(39)*2)}'; "
                    f"$s.WorkingDirectory = '{str(Path(target_exe).parent).replace(chr(39), chr(39)*2)}'; "
                    "$s.Save()"
                )
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps_script],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=8,
                )
                if lnk_path.exists():
                    return {"ok": True, "path": str(lnk_path), "message": f"已在桌面创建快捷方式「{lnk_path.name}」，以后直接双击桌面图标就能启动！"}

            # Case 2: Python/Web/Script app -> generate clean launcher .bat on Desktop (or open launch_url)
            bat_path = desktop / f"启动-{safe_label}.bat"
            lines = ["@echo off", "chcp 65001 >nul", f"cd /d \"{work_dir}\""]
            if launch_url:
                lines.append(f"start \"\" \"{launch_url}\"")
            if cmd:
                lines.append(cmd)
            else:
                lines.append(f"explorer \"{app['install_dir']}\"")
            bat_path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
            return {"ok": True, "path": str(bat_path), "message": f"已在桌面创建一键启动图标「{bat_path.name}」，以后双击桌面就能用！"}

        elif sys_name == "Darwin":
            cmd_path = desktop / f"{safe_label}.command"
            body = f"#!/usr/bin/env bash\ncd \"{work_dir}\"\n{cmd or 'open .'}\n"
            cmd_path.write_text(body, encoding="utf-8")
            os.chmod(str(cmd_path), 0o755)
            return {"ok": True, "path": str(cmd_path), "message": f"已在桌面创建启动图标「{cmd_path.name}」"}

        return {"ok": False, "error": "当前系统暂不支持自动创建桌面图标"}
    except Exception as e:
        return {"ok": False, "error": f"创建桌面快捷方式失败: {e}"}


def open_app_terminal(app_id: str) -> Dict[str, Any]:
    """Open an interactive terminal pre-configured with the app's isolated venv / binary PATH."""
    app = db.get_installed_app(app_id)
    if not app or not os.path.exists(app["install_dir"]):
        return {"ok": False, "error": "应用目录不存在"}

    app_dir = Path(app["install_dir"])
    work_dir = Path((app.get("meta") or {}).get("work_dir") or app_dir)
    if not work_dir.exists():
        work_dir = app_dir
    tip = (app.get("meta") or {}).get("post_install_tip") or f"已为你进入 {app['name']} 沙箱目录，可直接运行命令！"
    sys_name = platform.system()

    try:
        if sys_name == "Windows":
            venv_scripts = app_dir / ".venv" / "Scripts"
            path_parts = [str(work_dir), str(app_dir)]
            saved_node_bin = (app.get("meta") or {}).get("node_bin_dir") or ""
            if saved_node_bin and os.path.isdir(saved_node_bin):
                path_parts.append(saved_node_bin)
            if venv_scripts.exists():
                path_parts.insert(0, str(venv_scripts))
            extra_path = ";".join(path_parts)
            # Launch an interactive visible cmd window with PATH & venv already active
            title = f"GitStore 终端 - {app['repo']}"
            init_cmd = f'title {title} && set "PATH={extra_path};%PATH%" && chcp 65001 >nul && echo ============================================== && echo  {app["name"]} 专属沙箱终端已就绪！ && echo  提示: {tip} && echo =============================================='
            subprocess.Popen(
                ["cmd.exe", "/k", init_cmd],
                cwd=str(work_dir),
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
            return {"ok": True, "message": "已为你打开专属沙箱终端窗口（环境变量与虚拟环境已自动激活）！"}
        elif sys_name == "Darwin":
            script = f'tell application "Terminal" to do script "cd \'{work_dir}\' && export PATH=\\"{app_dir}/.venv/bin:{work_dir}:$PATH\\" && echo \'{tip}\'"'
            subprocess.Popen(["osascript", "-e", script])
            return {"ok": True, "message": "已打开 macOS 终端窗口"}
        else:
            return {"ok": False, "error": f"请在终端中 cd \"{work_dir}\" 运行"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def open_app_folder(app_id: str) -> Dict[str, Any]:
    app = db.get_installed_app(app_id)
    if not app or not os.path.exists(app["install_dir"]):
        return {"ok": False, "error": "安装目录不存在"}
    ext_dir = (app.get("meta") or {}).get("extension_dir")
    path = ext_dir if (ext_dir and os.path.exists(ext_dir)) else app["install_dir"]
    sys_name = platform.system()
    try:
        if sys_name == "Windows":
            os.startfile(path)
        elif sys_name == "Darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return {"ok": True, "path": path}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def open_app_env_file(app_id: str) -> Dict[str, Any]:
    app = db.get_installed_app(app_id)
    if not app:
        return {"ok": False, "error": "应用不存在"}
    env_path = Path(app["install_dir"]) / ".env"
    if not env_path.exists():
        env_path.write_text("# 在此处填写项目所需的环境变量/API Key 后保存\n", encoding="utf-8")
    try:
        if platform.system() == "Windows":
            os.startfile(str(env_path))
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(env_path)])
        else:
            subprocess.Popen(["xdg-open", str(env_path)])
        return {"ok": True, "path": str(env_path)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def launch_extension_trial(app_id: str) -> Dict[str, Any]:
    """Launch an isolated Chrome/Edge window with the downloaded browser extension pre-loaded."""
    app = db.get_installed_app(app_id)
    if not app:
        return {"ok": False, "error": "未找到该插件应用"}
    ext_dir = (app.get("meta") or {}).get("extension_dir") or app["install_dir"]
    if not os.path.isdir(ext_dir):
        return {"ok": False, "error": "插件目录不存在"}
    if not os.path.isfile(os.path.join(ext_dir, "manifest.json")):
        return {
            "ok": False,
            "error": "当前目录未找到 manifest.json（可能该源码仓库需要手动构建或下载 Release 扩展包），已为你保留文件夹供查看。",
        }

    env_info = detect_environment()
    browsers = env_info.get("browsers") or {}
    exe = browsers.get("chrome") or browsers.get("edge") or browsers.get("chromium")
    if not exe:
        return {"ok": False, "error": "未在本机检测到 Chrome 或 Edge 浏览器"}

    profile_dir = Path(app["install_dir"]) / ".trial_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe,
        f"--user-data-dir={profile_dir}",
        f"--load-extension={ext_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "chrome://extensions/",
    ]
    subprocess.Popen(cmd)
    bname = "Chrome" if "chrome" in exe.lower() else "Edge"
    return {
        "ok": True,
        "browser": bname,
        "extension_dir": ext_dir,
        "message": f"已启动独立的 {bname} 试用窗口并自动加载了该插件！你可以在新窗口右上角拼图图标里立即体验。",
    }


def start_dep_install_task(dep_id: str) -> InstallTask:
    """Install a missing system runtime dependency (git/node/python/docker/vscode/ffmpeg) via winget."""
    dep_map = {
        "docker": ("Docker Desktop", "Docker.DockerDesktop"),
        "node": ("Node.js LTS", "OpenJS.NodeJS.LTS"),
        "python": ("Python 3.12", "Python.Python.3.12"),
        "git": ("Git", "Git.Git"),
        "vscode": ("Visual Studio Code", "Microsoft.VisualStudioCode"),
        "ffmpeg": ("FFmpeg", "Gyan.FFmpeg"),
    }
    name, winget_id = dep_map.get(dep_id.lower(), (dep_id, ""))
    task_id = "dep-" + uuid.uuid4().hex[:10]
    task = InstallTask(task_id, f"dependency/{dep_id}", {})
    with _manager_lock:
        _tasks[task_id] = task

    def _run():
        try:
            if not winget_id:
                raise RuntimeError(f"暂不支持自动安装依赖: {dep_id}")
            if platform.system() != "Windows" or not shutil.which("winget"):
                raise RuntimeError("当前系统未检测到 Windows 官方包管理器 Winget，请前往官网手动下载安装该依赖。")
            task.emit(f"正在通过微软官方 Winget 一键安装/升级 {name} ({winget_id}) ...", progress=20, step=f"安装 {name}")
            rc = _run_stream_cmd(
                task,
                [
                    "winget",
                    "install",
                    "--id",
                    winget_id,
                    "-e",
                    "--accept-package-agreements",
                    "--accept-source-agreements",
                ],
            )
            if rc == 0 or _is_winget_up_to_date(rc, task.logs):
                env_now = detect_environment(force_refresh=True)
                tool_info = (env_now.get("tools") or {}).get(dep_id.lower()) or {}
                ver = tool_info.get("version") or "最新版"
                if rc != 0:
                    task.emit(f"✓ {name} 在你的电脑上已经是最新版本（GitStore 已自动识别并接管 {ver}），无需重复安装或手动修改环境变量！")
                else:
                    task.emit(f"✓ {name} 安装/升级完成（已即时识别 {ver}），无需重启软件即可直接使用！")
                if tool_info.get("shadowed_by"):
                    task.emit(f"ℹ️ 检测到电脑上另有旧版 {tool_info['shadowed_by']}，GitStore 已自动绕过旧版并优先使用 {ver}，你无需任何手动操作。")
                task.emit("依赖环境已就绪，现在可以返回直接一键安装软件啦！", progress=100, step="依赖已就绪", status="success")
            else:
                raise RuntimeError(f"Winget 安装返回码 {rc}（部分系统级依赖如 Docker 可能需要点击管理员授权弹窗 UAC，或检查网络连接后重试）")
        except Exception as e:
            task.error = str(e)
            task.emit(f"依赖安装未完成: {e}", status="failed", step="安装失败")

    threading.Thread(target=_run, daemon=True).start()
    return task


def diagnose_log(log_text: str) -> Dict[str, Any]:
    """Rule-based instant beginner-friendly diagnosis for install/launch errors."""
    low = (log_text or "").lower()
    findings: List[Dict[str, str]] = []

    if (
        "与你运行的 windows 版本不兼容" in low
        or "与你运行的windows版本不兼容" in low
        or "not compatible with the version of windows" in low
        or "bad cpu type" in low
        or "exec format error" in low
        or "cannot execute binary file" in low
        or (("arm64" in low or "aarch64" in low) and (".exe" in low or "不兼容" in log_text or "incompatible" in low))
    ):
        findings.append({
            "title": "安装包 CPU 架构与当前电脑不匹配",
            "reason": "当前下载的安装包架构与本机 CPU 不一致（例如在常见的 Intel/AMD 64位电脑上误下载了 ARM64 版本）。",
            "fix": "请卸载该应用后重新点击【一键安装】（GitStore 已自动按本机 CPU 架构强过滤），或在详情页【选择 Release 安装包】下拉框中手动选择带 x64 / amd64 / x86_64 标识的版本。",
        })

    if (
        "2316632107" in low
        or "找不到可用的升级" in log_text
        or "配置的源中没有可用的较新的包版本" in log_text
        or "no available upgrade found" in low
    ):
        findings.append({
            "title": "系统已安装最新版本（无需重复升级）",
            "reason": "微软 Winget 检测到你的电脑上已经安装了最新版本；如果之前软件仍提示版本过旧，通常是电脑里同时装了 nvm 等旧版本工具抢占了默认顺序。",
            "fix": "无需手动改环境变量！点击【环境体检 -> 刷新环境】即可由 GitStore 自动接管电脑上的最新版。",
        })

    if "address already in use" in low or "eaddrinuse" in low or "10048" in low:
        findings.append({
            "title": "端口被其他程序占用",
            "reason": "该应用要使用的本地端口已被另一个正在运行的软件占用了。",
            "fix": "在【已安装管理】先停止占用端口的其他应用，或在详情页配置向导里换一个新端口（如 8088）重新安装。",
        })
    if "modulenotfounderror" in low or "no module named" in low:
        findings.append({
            "title": "缺少 Python 依赖模块",
            "reason": "该项目的 requirements.txt 可能漏写了部分依赖包。",
            "fix": "可打开应用沙箱目录，在目录内运行 `.venv\\Scripts\\pip install <缺失模块名>` 补装即可。",
        })
    if "enoent" in low and "package.json" in low:
        findings.append({
            "title": "启动目录未找到 package.json",
            "reason": "npm 在当前工作目录找不到项目的 package.json（常见于启动工作目录选错，或项目是包含子目录的 monorepo）。",
            "fix": "GitStore 已修复外部 npm 启动目录误覆盖问题，请直接重新点击【一键启动】；若仍提示找不到，可点【⋯ 更多 → 专属终端】查看目录结构。",
        })
    if (
        "unsupported engine" in low
        or "ebadengine" in low
        or "not compatible with your version of node" in low
        or bool(re.search(r"requires?\s+node(?:\.js)?\s*(?:>=|>|v?\d)", low))
        or bool(re.search(r"node(?:\.js)?\s*(?:>=|>)\s*(?:18|20|22|24)", low))
    ):
        findings.append({
            "title": "本机 Node.js 版本过旧",
            "reason": "当前电脑的 Node.js 版本低于项目要求（大多数新项目需要 Node 18 或 20 LTS）。",
            "fix": "在详情页或环境体检页点击【一键升级 Node.js LTS】，升级后重启 GitStore 即可。",
        })
    if "docker" in low and ("not recognized" in low or "daemon" in low or "pipe" in low):
        findings.append({
            "title": "Docker 未安装或未启动",
            "reason": "该项目依赖 Docker 容器引擎，但当前未检测到运行中的 Docker 服务。",
            "fix": "先一键安装并打开 Docker Desktop，等待右下角鲸鱼图标变绿后再点安装。",
        })
    if "timed out" in low or "connection reset" in low or "ssl" in low or "failed to connect" in low or "could not resolve" in low:
        findings.append({
            "title": "网络连接 GitHub / 镜像源超时",
            "reason": "拉取代码或依赖时遇到网络波动。",
            "fix": "请点击顶部【国内加速】开关切换加速通道，或稍后重试。",
        })
    if "vcruntime" in low or "msvcp" in low or "dll" in low:
        findings.append({
            "title": "缺少 Windows VC++ 运行库",
            "reason": "部分 C++/Rust/AI 软件需要微软 Visual C++ 2015-2022 运行库。",
            "fix": "在终端运行 `winget install Microsoft.VCRedist.2015+.x64` 或安装微软常用运行库合集即可解决。",
        })
    if ".nvmrc" in low or "pinned in .nvmrc" in low:
        findings.append({
            "title": "源码编译要求锁定的特定 Node 版本 (.nvmrc)",
            "reason": "该项目的源码构建脚本锁死了开发者使用的精确 Node 版本，与本机最新版 Node 不同。",
            "fix": "GitStore 已支持自动绕过源码编译，直接切换安装官方已编译好的 npm 发行包！直接再点一次【🔨 一键编译构建】（或卸载重装）即可自动完成。",
        })

    if "compiled runtime is missing" in low or ("npm run build" in low) or ("run `" in low and "build" in low):
        findings.append({
            "title": "项目源码尚未编译构建",
            "reason": "该开源项目拉取的是原始源码，需要先执行一次编译（build）生成 dist 运行文件后才能启动。",
            "fix": "直接点击卡片上的【🔨 一键编译构建】按钮等待完成；如果这是 MCP/命令行工具，编译后请按卡片内的【新手使用教程】接入 AI 客户端或打开专属终端使用。",
        })

    is_runtime_missing_err = "compiled runtime is missing" in low or "npm error" in low
    if (not is_runtime_missing_err) and ("缺少" in log_text or "missing" in low or "manifest.json" in low):
        findings.append({
            "title": "缺少配套资源文件夹或压缩包选错",
            "reason": "程序运行需要同级目录下的资源文件，不能只下单独的 .exe。",
            "fix": "请回到详情页，在【选择 Release 安装包】下拉框里切换为完整 `.zip` 压缩包重新安装。",
        })

    if not findings:
        findings.append({
            "title": "通用排查建议",
            "reason": "未命中已知常见报错模式，可能是该项目本身需要特殊配置或特定系统版本。",
            "fix": "建议：① 切换顶部国内加速开关重试；② 点击【打开目录】查看是否有 `.env` 配置待填写；③ 点击【一键翻译 README】查看作者特殊说明。",
        })

    return {"findings": findings}


def generate_install_script(repo_id: str, os_type: str = "windows") -> Dict[str, Any]:
    info = analyze_repository(repo_id)
    if info.get("error"):
        return {"error": info["error"]}

    settings = db.get_settings()
    use_mirror = bool(settings.get("china_mirror", True))
    mirror = settings.get("github_mirror_prefix", "https://gh-proxy.com/").rstrip("/") + "/"
    pip_m = settings.get("pip_mirror", "https://pypi.tuna.tsinghua.edu.cn/simple")
    npm_m = settings.get("npm_mirror", "https://registry.npmmirror.com")

    recipe = info.get("recipe") or {}
    itype = info.get("install_type", "git_clone_only")
    safe_folder = _safe_dir_name(info["repo"])
    clone_url = (mirror if use_mirror else "") + f"https://github.com/{info['id']}.git"

    if os_type == "windows":
        lines = [
            "@echo off",
            "chcp 65001 >nul",
            f"title GitStore 一键安装 - {info['name']}",
            "echo ==========================================",
            f"echo  GitStore 傻瓜式一键安装脚本: {info['name']}",
            f"echo  仓库地址: https://github.com/{info['id']}",
            "echo ==========================================",
            "echo.",
        ]
        if itype == "python_pip_pkg" and recipe.get("pip_package"):
            pkg = recipe["pip_package"]
            lines += [
                f"mkdir \"{safe_folder}\" 2>nul",
                f"cd /d \"{safe_folder}\"",
                "echo [1/2] 创建独立 Python 虚拟环境...",
                "python -m venv .venv || (echo 请先安装 Python 3 && pause && exit /b 1)",
                f"echo [2/2] 安装 {pkg} ...",
                f".venv\\Scripts\\python.exe -m pip install -U {pkg}" + (f" -i {pip_m}" if use_mirror else ""),
                "echo 安装完成！虚拟环境位于当前目录 .venv 文件夹。",
            ]
        elif itype == "release_binary" and (info.get("matched_asset") or {}).get("download_url"):
            asset = info["matched_asset"]
            aname = asset["name"]
            dl_url = (mirror if use_mirror else "") + asset["download_url"]
            lines += [
                f"mkdir \"{safe_folder}\" 2>nul",
                f"cd /d \"{safe_folder}\"",
                f"echo [1/2] 正在下载官方预编译包: {aname} ...",
                f"curl.exe -L --fail -o \"{aname}\" \"{dl_url}\" || curl.exe -L --fail -o \"{aname}\" \"{asset['download_url']}\"",
            ]
            if aname.lower().endswith(".zip"):
                lines += [
                    "echo [2/2] 正在自动解压...",
                    f"tar -xf \"{aname}\" && del /q \"{aname}\"",
                    f"echo 安装完成！所有文件位于当前文件夹 {safe_folder}。",
                ]
            else:
                lines += [
                    f"echo [2/2] 下载完成！正在直接启动 {aname} ...",
                    f"start \"\" \"{aname}\"",
                ]
        elif itype == "winget_or_release" and recipe.get("winget_id"):
            lines += [
                f"echo 正在通过微软官方 Winget 一键安装 {recipe['winget_id']} ...",
                f"winget install --id {recipe['winget_id']} -e --accept-package-agreements --accept-source-agreements",
            ]
        elif itype == "release_binary" and (info.get("matched_asset") or {}).get("download_url"):
            asset = info["matched_asset"]
            aname = asset["name"]
            dl_url = (mirror if use_mirror else "") + asset["download_url"]
            lines += [
                f"mkdir -p \"{safe_folder}\" && cd \"{safe_folder}\"",
                f"echo '正在下载 {aname} ...'",
                f"curl -fSL -o \"{aname}\" \"{dl_url}\" || curl -fSL -o \"{aname}\" \"{asset['download_url']}\"",
            ]
            if aname.lower().endswith(".zip"):
                lines += [f"unzip -o \"{aname}\" && rm -f \"{aname}\""]
            elif aname.lower().endswith((".tar.gz", ".tgz", ".tar.xz")):
                lines += [f"tar -xf \"{aname}\" && rm -f \"{aname}\""]
            lines += ["echo '安装完成！'"]
        elif itype == "docker_run" and recipe.get("docker_image"):
            port = (recipe.get("docker_ports") or "8080:80").replace("{PORT}", "8080")
            lines += [
                f"docker pull {recipe['docker_image']}",
                f"docker run -d --name gitstore-{safe_folder.lower()} -p {port} --restart unless-stopped {recipe['docker_image']}",
                "echo Docker 容器已启动！",
            ]
        elif itype == "git_python_venv":
            lines += [
                f"git clone --depth 1 {clone_url} \"{safe_folder}\"",
                f"cd /d \"{safe_folder}\"",
                "python -m venv .venv",
                f".venv\\Scripts\\python.exe -m pip install -r requirements.txt" + (f" -i {pip_m}" if use_mirror else ""),
                "echo 依赖安装完成！",
            ]
        elif itype == "git_node":
            lines += [
                f"git clone --depth 1 {clone_url} \"{safe_folder}\"",
                f"cd /d \"{safe_folder}\"",
                "npm install" + (f" --registry={npm_m}" if use_mirror else ""),
                "echo 依赖安装完成，可运行 npm run dev 启动！",
            ]
        else:
            lines += [
                f"git clone --depth 1 {clone_url} \"{safe_folder}\"",
                f"echo 已一键克隆至目录 {safe_folder} ！",
            ]
        lines += ["echo.", "pause"]
        return {
            "filename": f"install-{safe_folder}.bat",
            "content": "\r\n".join(lines) + "\r\n",
            "os": "windows",
        }
    else:
        lines = [
            "#!/usr/bin/env bash",
            "set -e",
            f"echo '=== GitStore 一键安装: {info['name']} ({info['id']}) ==='",
        ]
        if itype == "python_pip_pkg" and recipe.get("pip_package"):
            pkg = recipe["pip_package"]
            lines += [
                f"mkdir -p \"{safe_folder}\" && cd \"{safe_folder}\"",
                "python3 -m venv .venv",
                f"./.venv/bin/python -m pip install -U {pkg}" + (f" -i {pip_m}" if use_mirror else ""),
                "echo '安装完成！'",
            ]
        elif itype == "release_binary" and (info.get("matched_asset") or {}).get("download_url"):
            asset = info["matched_asset"]
            aname = asset["name"]
            dl_url = (mirror if use_mirror else "") + asset["download_url"]
            lines += [
                f"mkdir -p \"{safe_folder}\" && cd \"{safe_folder}\"",
                f"echo '正在下载 {aname} ...'",
                f"curl -fSL -o \"{aname}\" \"{dl_url}\" || curl -fSL -o \"{aname}\" \"{asset['download_url']}\"",
            ]
            if aname.lower().endswith(".zip"):
                lines += [f"unzip -o \"{aname}\" && rm -f \"{aname}\""]
            elif aname.lower().endswith((".tar.gz", ".tgz", ".tar.xz")):
                lines += [f"tar -xf \"{aname}\" && rm -f \"{aname}\""]
            lines += ["echo '安装完成！'"]
        elif itype == "docker_run" and recipe.get("docker_image"):
            port = (recipe.get("docker_ports") or "8080:80").replace("{PORT}", "8080")
            lines += [
                f"docker pull {recipe['docker_image']}",
                f"docker run -d --name gitstore-{safe_folder.lower()} -p {port} --restart unless-stopped {recipe['docker_image']}",
            ]
        elif itype == "git_python_venv":
            lines += [
                f"git clone --depth 1 {clone_url} \"{safe_folder}\"",
                f"cd \"{safe_folder}\"",
                "python3 -m venv .venv",
                f"./.venv/bin/python -m pip install -r requirements.txt" + (f" -i {pip_m}" if use_mirror else ""),
            ]
        elif itype == "git_node":
            lines += [
                f"git clone --depth 1 {clone_url} \"{safe_folder}\"",
                f"cd \"{safe_folder}\"",
                "npm install" + (f" --registry={npm_m}" if use_mirror else ""),
            ]
        else:
            lines += [f"git clone --depth 1 {clone_url} \"{safe_folder}\""]
        return {
            "filename": f"install-{safe_folder}.sh",
            "content": "\n".join(lines) + "\n",
            "os": "unix",
        }
