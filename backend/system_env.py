import ctypes
import os
import platform
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

from .paths import find_python_executable

_env_cache: Optional[Dict[str, Any]] = None
_env_cache_ts: float = 0.0


def _run_quick(cmd: List[str], timeout: float = 3.0) -> Optional[str]:
    try:
        kw: Dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "timeout": timeout,
            "encoding": "utf-8",
            "errors": "ignore",
        }
        if platform.system() == "Windows":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        p = subprocess.run(cmd, **kw)
        if p.returncode == 0:
            line = (p.stdout or "").strip().splitlines()
            return line[0].strip() if line else "installed"
    except Exception:
        pass
    return None


def _get_memory_gb() -> Dict[str, float]:
    sys_name = platform.system()
    if sys_name == "Windows":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            return {
                "total_gb": round(stat.ullTotalPhys / (1024 ** 3), 1),
                "avail_gb": round(stat.ullAvailPhys / (1024 ** 3), 1),
            }
        except Exception:
            pass
    elif sys_name == "Linux":
        try:
            info = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        info[parts[0].strip()] = int(parts[1].strip().split()[0])
            total = info.get("MemTotal", 0) / (1024 ** 2)
            avail = info.get("MemAvailable", info.get("MemFree", 0)) / (1024 ** 2)
            return {"total_gb": round(total, 1), "avail_gb": round(avail, 1)}
        except Exception:
            pass
    elif sys_name == "Darwin":
        out = _run_quick(["sysctl", "-n", "hw.memsize"])
        if out and out.isdigit():
            total = int(out) / (1024 ** 3)
            return {"total_gb": round(total, 1), "avail_gb": round(total * 0.5, 1)}
    return {"total_gb": 0.0, "avail_gb": 0.0}


def _detect_gpu() -> Dict[str, Any]:
    # Try NVIDIA first
    nv = _run_quick(
        ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
        timeout=3.0,
    )
    if nv and "," in nv:
        parts = [p.strip() for p in nv.split(",")]
        vram_gb = 0.0
        try:
            vram_gb = round(float(parts[1]) / 1024.0, 1)
        except Exception:
            pass
        return {"has_gpu": True, "vendor": "NVIDIA", "name": parts[0], "vram_gb": vram_gb}

    if platform.system() == "Windows":
        ps = _run_quick(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
            ],
            timeout=4.0,
        )
        if ps:
            # Read all adapters if possible; filter out remote virtual display adapters
            try:
                kw: Dict[str, Any] = {
                    "stdout": subprocess.PIPE,
                    "stderr": subprocess.DEVNULL,
                    "text": True,
                    "timeout": 4.0,
                    "encoding": "utf-8",
                    "errors": "ignore",
                    "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
                }
                p = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"],
                    **kw,
                )
                names = [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()]
            except Exception:
                names = [ps]
            virtual_kw = ("todesk", "parsec", "virtual", "oray", "sunlogin", "spacedesk", "microsoft basic", "iddcx")
            real_gpus = [n for n in names if not any(vk in n.lower() for vk in virtual_kw)]
            chosen = real_gpus[0] if real_gpus else names[0]
            vendor = "AMD" if "amd" in chosen.lower() or "radeon" in chosen.lower() else ("Intel" if "intel" in chosen.lower() else "Integrated/Other")
            return {"has_gpu": True, "vendor": vendor, "name": chosen, "vram_gb": 0.0}

    return {"has_gpu": False, "vendor": "None", "name": "未检测到独立显卡", "vram_gb": 0.0}


def _detect_tool(name: str, version_args: List[str]) -> Dict[str, Any]:
    if name == "python":
        path = find_python_executable()
    else:
        path = shutil.which(name)
    if not path:
        return {"installed": False, "version": "", "path": ""}
    ver = _run_quick([path] + version_args, timeout=3.0) or "installed"
    return {"installed": True, "version": ver, "path": path}


def _detect_browsers(os_key: str) -> Dict[str, str]:
    found: Dict[str, str] = {}
    if os_key == "windows":
        candidates = {
            "chrome": [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            ],
            "edge": [
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ],
        }
        for name, paths in candidates.items():
            for p in paths:
                if os.path.isfile(p):
                    found[name] = p
                    break
    elif os_key == "macos":
        for name, p in [
            ("chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            ("edge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
        ]:
            if os.path.isfile(p):
                found[name] = p
    else:
        for name, exe in [("chrome", "google-chrome"), ("chromium", "chromium"), ("edge", "microsoft-edge")]:
            w = shutil.which(exe)
            if w:
                found[name] = w
    return found


def detect_environment(force_refresh: bool = False) -> Dict[str, Any]:
    global _env_cache, _env_cache_ts
    if not force_refresh and _env_cache and (time.time() - _env_cache_ts < 120):
        return _env_cache

    sys_raw = platform.system().lower()
    os_key = "windows" if "windows" in sys_raw else ("macos" if "darwin" in sys_raw else "linux")
    mem = _get_memory_gb()
    disk = shutil.disk_usage(str(Path(__file__).resolve().parent.parent))

    # Detect GPU & all runtime tools in parallel (6x faster: ~1s instead of ~8s)
    tool_specs = [
        ("git", ["--version"]),
        ("python", ["--version"]),
        ("node", ["-v"]),
        ("npm", ["-v"]),
        ("docker", ["--version"]),
        ("uv", ["--version"]),
        ("vscode", ["--version"]),
        ("ffmpeg", ["-version"]),
    ]
    if os_key == "windows":
        tool_specs.append(("winget", ["--version"]))

    tools: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        f_gpu = pool.submit(_detect_gpu)
        f_tools = {name: pool.submit(_detect_tool, "code" if name == "vscode" else name, args) for name, args in tool_specs}
        gpu = f_gpu.result()
        for name, fut in f_tools.items():
            tools[name] = fut.result()

    if "winget" not in tools:
        tools["winget"] = {"installed": False, "version": "", "path": ""}

    # Detect local Chromium browsers for 1-click extension trial launch
    browsers = _detect_browsers(os_key)

    # Readiness score for beginners
    score = 40
    if tools["git"]["installed"]:
        score += 20
    if tools["python"]["installed"]:
        score += 20
    if tools["node"]["installed"]:
        score += 10
    if tools["docker"]["installed"]:
        score += 10

    tips = []
    if not tools["git"]["installed"]:
        tips.append("建议安装 Git，以支持从源码一键克隆安装所有开源项目。")
    if not tools["docker"]["installed"]:
        tips.append("未检测到 Docker：纯本地工具/AI Python/绿色软件均可正常一键安装；若需运行 Dify、n8n 等服务端应用，建议安装 Docker Desktop。")
    if tools["node"]["installed"] and tools["node"]["version"].startswith("v14"):
        tips.append("当前 Node.js 版本较旧 (v14)，部分现代前端类仓库建议升级到 Node 20 LTS。")
    if gpu["vendor"] == "NVIDIA" and gpu["vram_gb"] >= 6:
        tips.append(f"检测到独立显卡 {gpu['name']} ({gpu['vram_gb']}GB 显存)，可流畅运行主流本地 AI 模型与绘图工具！")
    elif gpu["vendor"] != "NVIDIA":
        tips.append("未检测到 NVIDIA 独立显卡，推荐优先体验轻量 AI 工具、API 类界面、效率与绿色单文件软件。")

    result = {
        "os": os_key,
        "os_label": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "cpu_cores": os.cpu_count() or 4,
        "memory": mem,
        "disk_free_gb": round(disk.free / (1024 ** 3), 1),
        "gpu": gpu,
        "tools": tools,
        "browsers": browsers,
        "readiness_score": min(100, score),
        "tips": tips,
        "checked_at": time.time(),
    }
    _env_cache = result
    _env_cache_ts = time.time()
    return result


def evaluate_compatibility(item: Dict[str, Any], env: Dict[str, Any]) -> Dict[str, Any]:
    reasons: List[str] = []
    level = "compatible"  # compatible | warning | incompatible

    platforms = item.get("platforms") or ["windows", "macos", "linux"]
    if env["os"] not in platforms:
        return {
            "level": "incompatible",
            "badge": "系统不兼容",
            "reasons": [f"该项目仅支持 {', '.join(platforms)}，当前系统为 {env['os']}"],
        }

    if item.get("needs_docker") and not env["tools"]["docker"]["installed"]:
        level = "warning"
        reasons.append("需要 Docker 环境（可点击下方【一键补装依赖】安装 Docker Desktop，或下载脚本到服务器运行）")

    install_type = item.get("install_type", "")
    missing_deps: List[Dict[str, str]] = []

    if item.get("needs_docker") and not env["tools"]["docker"]["installed"]:
        missing_deps.append({"id": "docker", "name": "Docker Desktop", "winget_id": "Docker.DockerDesktop", "url": "https://www.docker.com/products/docker-desktop/"})
    if install_type in ("python_pip_pkg", "git_python_venv") and not env["tools"]["python"]["installed"]:
        level = "warning"
        reasons.append("需要 Python 3 环境")
        missing_deps.append({"id": "python", "name": "Python 3.12", "winget_id": "Python.Python.3.12", "url": "https://www.python.org/downloads/"})
    if install_type in ("git_python_venv", "git_node", "git_clone_only", "docker_compose", "browser_extension") and not env["tools"]["git"]["installed"]:
        level = "warning"
        reasons.append("需要 Git 环境")
        missing_deps.append({"id": "git", "name": "Git", "winget_id": "Git.Git", "url": "https://git-scm.com/downloads"})
    if install_type == "git_node":
        if not env["tools"]["node"]["installed"]:
            level = "warning"
            reasons.append("需要 Node.js 环境")
            missing_deps.append({"id": "node", "name": "Node.js LTS", "winget_id": "OpenJS.NodeJS.LTS", "url": "https://nodejs.org/"})
        elif env["tools"]["node"]["version"].startswith(("v12", "v14", "v16")):
            level = "warning"
            reasons.append(f"当前 Node.js 版本较旧 ({env['tools']['node']['version']})，建议一键升级到 Node.js LTS 以防编译报错")
            missing_deps.append({"id": "node", "name": "Node.js LTS (升级)", "winget_id": "OpenJS.NodeJS.LTS", "url": "https://nodejs.org/"})
    if install_type == "vscode_extension" and not env["tools"].get("vscode", {}).get("installed"):
        level = "warning"
        reasons.append("未检测到 VS Code 命令行 (`code`)，下载后可在 VS Code 内导入 .vsix 或先一键安装 VS Code")
        missing_deps.append({"id": "vscode", "name": "Visual Studio Code", "winget_id": "Microsoft.VisualStudioCode", "url": "https://code.visualstudio.com/"})

    min_ram = item.get("min_ram_gb", 0)
    total_ram = env["memory"].get("total_gb", 0)
    if min_ram and total_ram and total_ram < min_ram:
        level = "warning"
        reasons.append(f"建议内存 {min_ram}GB+（当前约 {total_ram}GB）")

    if item.get("needs_gpu"):
        min_vram = item.get("min_vram_gb", 4)
        if env["gpu"].get("vendor") != "NVIDIA" or env["gpu"].get("vram_gb", 0) < min_vram:
            level = "warning"
            reasons.append(f"建议配备 {min_vram}GB+ 独立显存以获得流畅体验（CPU 模式较慢）")

    if not reasons:
        return {
            "level": "compatible",
            "badge": "本机完美适配",
            "reasons": ["已通过本机系统、内存与运行环境检测，可直接一键安装"],
            "missing_deps": [],
        }

    return {
        "level": level,
        "badge": "需注意环境" if level == "warning" else "系统不兼容",
        "reasons": reasons,
        "missing_deps": missing_deps,
    }
