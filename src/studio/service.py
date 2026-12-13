"""Run Studio as a macOS background service (launchd LaunchAgent).

The agent starts Studio at login, restarts it if it crashes and keeps it reachable from the
phone (``serve --share``) whenever the Mac is on and Kuba is logged in.
"""

import os
import plistlib
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

LABEL = "pl.pankubaka.studio"
Runner = Callable[..., subprocess.CompletedProcess]

# Where `claude` (Claude Code), uv and Homebrew tools usually live; launchd starts with a
# minimal PATH, so the assistants would not find `claude` without this.
EXTRA_PATH = ["~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]


def plist_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def log_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / "Library" / "Logs" / "studio.log"


def build_plist(
    project_dir: Path, python: str, port: int, home: Path | None = None
) -> dict[str, object]:
    home = home or Path.home()
    path = ":".join(p.replace("~", str(home), 1) for p in EXTRA_PATH)
    log = str(log_path(home))
    return {
        "Label": LABEL,
        "ProgramArguments": [python, "-m", "studio", "serve", "--share", "--port", str(port)],
        # The project folder holds .env (settings) and is where `uv run` would start.
        "WorkingDirectory": str(project_dir),
        "EnvironmentVariables": {"PATH": path, "PYTHONUNBUFFERED": "1"},
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def _domain() -> str:
    return f"gui/{os.getuid()}"


def install(
    project_dir: Path, port: int, run: Runner = subprocess.run, home: Path | None = None
) -> Path:
    """Write the LaunchAgent and (re)load it. Returns the plist path."""
    target = plist_path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    log_path(home).parent.mkdir(parents=True, exist_ok=True)
    data = build_plist(project_dir.resolve(), sys.executable, port, home)
    with target.open("wb") as fh:
        plistlib.dump(data, fh)
    # Unload an older version first; it is fine if nothing was loaded.
    run(["launchctl", "bootout", f"{_domain()}/{LABEL}"], capture_output=True)
    run(["launchctl", "bootstrap", _domain(), str(target)], check=True, capture_output=True)
    return target


def uninstall(run: Runner = subprocess.run, home: Path | None = None) -> bool:
    run(["launchctl", "bootout", f"{_domain()}/{LABEL}"], capture_output=True)
    target = plist_path(home)
    if target.exists():
        target.unlink()
        return True
    return False


def restart(run: Runner = subprocess.run) -> bool:
    proc = run(["launchctl", "kickstart", "-k", f"{_domain()}/{LABEL}"], capture_output=True)
    return proc.returncode == 0


def is_running(run: Runner = subprocess.run) -> bool:
    proc = run(["launchctl", "print", f"{_domain()}/{LABEL}"], capture_output=True, text=True)
    return proc.returncode == 0 and "state = running" in (proc.stdout or "")
