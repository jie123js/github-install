import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller frozen bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def get_bundle_dir() -> Path:
    """Read-only bundle root containing static/, data/recipes.json, assets/."""
    if is_frozen():
        return Path(sys._MEIPASS).resolve()
    return Path(__file__).resolve().parent.parent


def get_app_dir() -> Path:
    """Directory where the executable (or source repo root) resides."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_user_data_dir() -> Path:
    """Writable directory for runtime DB, cache, and WebView storage."""
    if is_frozen():
        sys_name = platform.system()
        if sys_name == "Windows":
            base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
            data_dir = base / "GitStore"
        elif sys_name == "Darwin":
            data_dir = Path.home() / "Library" / "Application Support" / "GitStore"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
            data_dir = base / "GitStore"
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir
    return get_bundle_dir() / "data"


def _is_working_python(candidate: str) -> bool:
    """Check that candidate is a real, working Python interpreter (not a stub or GitStore.exe)."""
    try:
        resolved = str(Path(candidate).resolve())
        exe_resolved = str(Path(sys.executable).resolve())
        if resolved.lower() == exe_resolved.lower() and is_frozen():
            return False
    except Exception:
        pass

    kw = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "timeout": 3.0,
        "encoding": "utf-8",
        "errors": "ignore",
    }
    if platform.system() == "Windows":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run([candidate, "--version"], **kw)
        out = (p.stdout or "").strip()
        return p.returncode == 0 and out.startswith("Python")
    except Exception:
        return False


def find_python_executable() -> Optional[str]:
    """Return a real Python interpreter path; never returns frozen GitStore.exe."""
    if not is_frozen():
        return sys.executable

    candidates = []
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found and found not in candidates:
            candidates.append(found)
    if platform.system() == "Windows":
        py_launcher = shutil.which("py")
        if py_launcher and py_launcher not in candidates:
            candidates.append(py_launcher)

    # Prefer non-WindowsApps stubs first
    candidates.sort(key=lambda p: (1 if "windowsapps" in p.lower() else 0))

    for cand in candidates:
        if _is_working_python(cand):
            return cand
    return None
