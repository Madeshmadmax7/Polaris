#!/usr/bin/env python3
"""
Polaris (LifeOS) — Unified Cross-Platform Task Runner & Onboarding CLI.

Designed so teammates can install all dependencies and run any service
with one simple command via:
  - `make <cmd>`         (macOS / Linux / Git Bash / Windows with GNU Make)
  - `npm run <cmd>`      (Windows / macOS / Linux — uses existing Node.js)
  - `.\\polaris <cmd>`   (Windows CMD / PowerShell shortcut or double-click menu)
  - `python polaris.py <cmd>`
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"
MOBILE_DIR = ROOT / "mobile"
DESKTOP_DIR = ROOT / "desktop_tracker"
EXTENSION_DIR = ROOT / "extension"
VENV_DIR = ROOT / ".venv"

IS_WINDOWS = sys.platform == "win32"


def _enable_windows_ansi() -> None:
    if not IS_WINDOWS:
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


_enable_windows_ansi()


class Color:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    MAGENTA = "\033[35m"


def info(msg: str) -> None:
    print(f"{Color.CYAN}[POLARIS]{Color.RESET} {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"{Color.GREEN}[OK]{Color.RESET} {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"{Color.YELLOW}[WARN]{Color.RESET} {msg}", flush=True)


def err(msg: str) -> None:
    print(f"{Color.RED}[ERROR]{Color.RESET} {msg}", file=sys.stderr, flush=True)


def venv_python() -> Path:
    if IS_WINDOWS:
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def active_python() -> str:
    vp = venv_python()
    if vp.exists():
        return str(vp)
    return sys.executable


def find_npm() -> str | None:
    candidates = ["npm.cmd", "npm"] if IS_WINDOWS else ["npm"]
    for name in candidates:
        path = shutil.which(name)
        if path:
            return path
    return None


def find_npx() -> str | None:
    candidates = ["npx.cmd", "npx"] if IS_WINDOWS else ["npx"]
    for name in candidates:
        path = shutil.which(name)
        if path:
            return path
    return None


def _run_checked(cmd: list[str], cwd: Path | None = None, step_name: str = "") -> None:
    label = step_name or " ".join(cmd)
    info(f"Running: {label}")
    res = subprocess.run(cmd, cwd=str(cwd or ROOT))
    if res.returncode != 0:
        raise RuntimeError(f"Step failed ({res.returncode}): {label}")


def _ensure_submodules() -> None:
    required = [
        BACKEND_DIR / "requirements.txt",
        FRONTEND_DIR / "package.json",
        MOBILE_DIR / "package.json",
        EXTENSION_DIR / "manifest.json",
        DESKTOP_DIR / "requirements.txt",
    ]
    missing = [p.parent.name for p in required if not p.exists()]
    if not missing:
        ok("All submodules are checked out.")
        return

    warn(f"Submodules missing or empty: {', '.join(missing)}. Initializing git submodules...")
    git = shutil.which("git")
    if not git:
        raise RuntimeError("git is not installed. Please install Git and run `git submodule update --init --recursive`.")
    _run_checked([git, "submodule", "update", "--init", "--recursive"], cwd=ROOT, step_name="git submodule update")


def _ensure_venv() -> str:
    vp = venv_python()
    if not vp.exists():
        info(f"Creating Python virtual environment at {VENV_DIR} ...")
        _run_checked([sys.executable, "-m", "venv", str(VENV_DIR)], cwd=ROOT, step_name="create .venv")
        ok("Created .venv virtual environment.")
    else:
        ok(f"Using existing virtual environment: {vp}")

    # Keep pip reasonably fresh without failing setup if offline/restricted
    subprocess.run(
        [str(vp), "-m", "pip", "install", "--upgrade", "pip"],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return str(vp)


def _copy_env_if_missing(folder: Path, label: str) -> None:
    env_file = folder / ".env"
    example_file = folder / ".env.example"
    if env_file.exists():
        ok(f"{label} .env already exists (kept untouched).")
        return
    if example_file.exists():
        shutil.copyfile(example_file, env_file)
        warn(f"Created {label}/.env from .env.example — remember to check your API keys / credentials inside it.")
    else:
        warn(f"No .env or .env.example found in {label}/.")


def _check_env_placeholders() -> list[str]:
    notes: list[str] = []
    backend_env = BACKEND_DIR / ".env"
    if backend_env.exists():
        content = backend_env.read_text(encoding="utf-8", errors="ignore")
        if "SECRET_KEY=your-super-secret-key" in content:
            notes.append("Update SECRET_KEY in backend/.env for non-local use.")
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("GROQ_API_KEY=") and stripped == "GROQ_API_KEY=":
                notes.append("Set GROQ_API_KEY (or OPENAI_API_KEY) in backend/.env for AI study plans & quizzes.")
                break
    else:
        notes.append("Missing backend/.env (run setup or copy backend/.env.example -> backend/.env).")

    desk_env = DESKTOP_DIR / ".env"
    if desk_env.exists():
        content = desk_env.read_text(encoding="utf-8", errors="ignore")
        if "your_email@example.com" in content:
            notes.append("Optional (for desktop CLI): set LIFEOS_EMAIL/LIFEOS_PASSWORD in desktop_tracker/.env or sign in via GUI.")
    return notes


def cmd_setup_api(_args: argparse.Namespace | None = None) -> int:
    _ensure_submodules()
    py = _ensure_venv()
    req = BACKEND_DIR / "requirements.txt"
    if not req.exists():
        raise RuntimeError(f"Missing {req}")
    info("First-time backend install may take a few minutes (AI/embedding packages)...")
    _run_checked([py, "-m", "pip", "install", "-r", str(req)], cwd=BACKEND_DIR, step_name="install backend Python packages")
    _copy_env_if_missing(BACKEND_DIR, "backend")
    ok("Backend setup complete.")
    return 0


def cmd_setup_desk(_args: argparse.Namespace | None = None) -> int:
    _ensure_submodules()
    if not IS_WINDOWS:
        warn("Desktop Tracker uses Windows APIs (pywin32/winotify); skipping desktop dependencies on non-Windows OS.")
        return 0
    py = _ensure_venv()
    req = DESKTOP_DIR / "requirements.txt"
    if not req.exists():
        raise RuntimeError(f"Missing {req}")
    _run_checked([py, "-m", "pip", "install", "-r", str(req)], cwd=DESKTOP_DIR, step_name="install desktop_tracker Python packages")
    _copy_env_if_missing(DESKTOP_DIR, "desktop_tracker")
    ok("Desktop Tracker setup complete.")
    return 0


def cmd_setup_ui(_args: argparse.Namespace | None = None) -> int:
    _ensure_submodules()
    npm = find_npm()
    if not npm:
        raise RuntimeError("Node.js / npm not found. Install Node.js LTS from https://nodejs.org/")
    _run_checked([npm, "install"], cwd=FRONTEND_DIR, step_name="npm install (frontend)")
    ok("Frontend setup complete.")
    return 0


def cmd_setup_mob(_args: argparse.Namespace | None = None) -> int:
    _ensure_submodules()
    npm = find_npm()
    if not npm:
        raise RuntimeError("Node.js / npm not found. Install Node.js LTS from https://nodejs.org/")
    _run_checked([npm, "install"], cwd=MOBILE_DIR, step_name="npm install (mobile)")
    ok("Mobile setup complete.")
    return 0


def cmd_setup(args: argparse.Namespace | None = None) -> int:
    print(f"\n{Color.BOLD}=== POLARIS FULL PROJECT SETUP ==={Color.RESET}\n")
    _ensure_submodules()
    cmd_setup_api(args)
    cmd_setup_desk(args)
    cmd_setup_ui(args)
    cmd_setup_mob(args)

    print(f"\n{Color.GREEN}{Color.BOLD}Setup finished!{Color.RESET}")
    notes = _check_env_placeholders()
    if notes:
        print(f"\n{Color.YELLOW}Next checklist:{Color.RESET}")
        for note in notes:
            print(f"  - {note}")
    print("\nYou can now start working with:")
    print("  - make dev      (or `npm run dev` / `.\\polaris dev`)       -> Start Backend + Web UI")
    print("  - make api.dev  (or `npm run api.dev` / `.\\polaris api.dev`) -> Backend API only")
    print("  - make mob.dev  (or `npm run mob.dev` / `.\\polaris mob.dev`) -> Mobile Expo app")
    print("  - make desk.dev (or `npm run desk.dev` / `.\\polaris desk.dev`) -> Windows Desktop Agent")
    print(f"  - Chrome Extension: load unpacked folder -> {EXTENSION_DIR}\n")
    return 0


def _ensure_api_ready() -> str:
    py = active_python()
    check = subprocess.run(
        [py, "-c", "import uvicorn, fastapi"],
        cwd=str(BACKEND_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if check.returncode != 0:
        raise RuntimeError(
            "Backend dependencies (uvicorn/fastapi) are not installed in .venv.\n"
            "Run `make setup` (or `npm run setup` / `.\\polaris setup`) first."
        )
    if not (BACKEND_DIR / ".env").exists():
        _copy_env_if_missing(BACKEND_DIR, "backend")
    return py


def _ensure_node_modules(project_dir: Path, name: str) -> str:
    npm = find_npm()
    if not npm:
        raise RuntimeError("Node.js / npm is not installed.")
    if not (project_dir / "node_modules").exists():
        raise RuntimeError(
            f"{name}/node_modules is missing.\n"
            f"Run `make setup` (or `npm run setup` / `.\\polaris setup`) first."
        )
    return npm


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if IS_WINDOWS:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _stream_prefixed(pipe, prefix: str, color: str) -> None:
    try:
        for line in iter(pipe.readline, ""):
            if not line:
                break
            sys.stdout.write(f"{color}[{prefix}]{Color.RESET} {line}")
            sys.stdout.flush()
    except Exception:
        pass
    finally:
        try:
            pipe.close()
        except Exception:
            pass


def _run_concurrent_services(specs: list[dict]) -> int:
    """Launch multiple dev services in parallel with prefixed logs and clean Ctrl+C cleanup."""
    procs: list[tuple[str, subprocess.Popen]] = []
    threads: list[threading.Thread] = []
    base_env = os.environ.copy()
    base_env["PYTHONUNBUFFERED"] = "1"
    base_env.setdefault("FORCE_COLOR", "1")

    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0
    stop_requested = threading.Event()

    def _handle_stop(_signum, _frame):
        stop_requested.set()

    prev_term = signal.signal(signal.SIGTERM, _handle_stop)
    prev_break = (
        signal.signal(signal.SIGBREAK, _handle_stop)
        if IS_WINDOWS and hasattr(signal, "SIGBREAK")
        else None
    )

    try:
        for spec in specs:
            name = spec["name"]
            color = spec["color"]
            proc = subprocess.Popen(
                spec["cmd"],
                cwd=str(spec["cwd"]),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=base_env,
                creationflags=creationflags,
                start_new_session=not IS_WINDOWS,
            )
            procs.append((name, proc))
            t = threading.Thread(
                target=_stream_prefixed,
                args=(proc.stdout, name, color),
                daemon=True,
            )
            t.start()
            threads.append(t)

        info("Press Ctrl+C to stop all running services cleanly.\n")
        while not stop_requested.is_set():
            for name, proc in procs:
                code = proc.poll()
                if code is not None:
                    if code != 0:
                        err(f"{name} exited unexpectedly with code {code}.")
                        return code
                    warn(f"{name} exited.")
                    return 0
            time.sleep(0.4)
        info("Stopping services...")
        return 0
    except KeyboardInterrupt:
        print()
        info("Stopping services...")
        return 0
    finally:
        signal.signal(signal.SIGTERM, prev_term)
        if prev_break is not None and hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, prev_break)
        for _name, proc in procs:
            _terminate_process_tree(proc)


def cmd_api_dev(args: argparse.Namespace | None = None) -> int:
    py = _ensure_api_ready()
    extra = getattr(args, "extra", []) or []
    cmd = [
        py,
        "-m",
        "uvicorn",
        "app.main:app",
        "--reload",
        "--reload-dir",
        "app",
        "--host",
        "0.0.0.0",
        "--port",
        "8000",
        *extra,
    ]
    info("Starting FastAPI Backend at http://localhost:8000 (Docs: http://localhost:8000/docs)")
    try:
        res = subprocess.run(cmd, cwd=str(BACKEND_DIR))
        return res.returncode
    except KeyboardInterrupt:
        return 0


def cmd_ui_dev(args: argparse.Namespace | None = None) -> int:
    npm = _ensure_node_modules(FRONTEND_DIR, "frontend")
    extra = getattr(args, "extra", []) or []
    cmd = [npm, "run", "dev", *(["--", *extra] if extra else [])]
    info("Starting React Frontend at http://127.0.0.1:5173")
    try:
        res = subprocess.run(cmd, cwd=str(FRONTEND_DIR))
        return res.returncode
    except KeyboardInterrupt:
        return 0


def cmd_mob_dev(args: argparse.Namespace | None = None) -> int:
    _ensure_node_modules(MOBILE_DIR, "mobile")
    npx = find_npx()
    if not npx:
        raise RuntimeError("npx not found. Install Node.js LTS.")
    extra = getattr(args, "extra", []) or []
    cmd = [npx, "expo", "start", *extra]
    info("Starting Expo Mobile Dev Server (scan QR code in Expo Go / Dev Build)...")
    try:
        res = subprocess.run(cmd, cwd=str(MOBILE_DIR))
        return res.returncode
    except KeyboardInterrupt:
        return 0


def cmd_desk_dev(args: argparse.Namespace | None = None) -> int:
    if not IS_WINDOWS:
        err("Desktop Tracker currently supports Windows only.")
        return 1
    py = active_python()
    check = subprocess.run(
        [py, "-c", "import customtkinter, win32gui, pystray"],
        cwd=str(DESKTOP_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if check.returncode != 0:
        raise RuntimeError(
            "Desktop Tracker packages are missing in .venv.\n"
            "Run `make setup` (or `npm run setup` / `.\\polaris setup`) first."
        )
    if not (DESKTOP_DIR / ".env").exists():
        _copy_env_if_missing(DESKTOP_DIR, "desktop_tracker")
    extra = getattr(args, "extra", []) or []
    info("Starting POLARIS Desktop Tracker...")
    try:
        res = subprocess.run([py, "gui_app.py", *extra], cwd=str(DESKTOP_DIR))
        return res.returncode
    except KeyboardInterrupt:
        return 0


def cmd_dev(_args: argparse.Namespace | None = None) -> int:
    py = _ensure_api_ready()
    npm = _ensure_node_modules(FRONTEND_DIR, "frontend")
    print(f"\n{Color.BOLD}=== STARTING POLARIS (API + WEB) ==={Color.RESET}")
    print("  API Docs : http://localhost:8000/docs")
    print("  Web App  : http://127.0.0.1:5173\n")
    return _run_concurrent_services(
        [
            {
                "name": "API",
                "color": Color.GREEN,
                "cwd": BACKEND_DIR,
                "cmd": [
                    py,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--reload",
                    "--reload-dir",
                    "app",
                    "--host",
                    "0.0.0.0",
                    "--port",
                    "8000",
                ],
            },
            {
                "name": "WEB",
                "color": Color.CYAN,
                "cwd": FRONTEND_DIR,
                "cmd": [npm, "run", "dev"],
            },
        ]
    )


def cmd_dev_all(_args: argparse.Namespace | None = None) -> int:
    py = _ensure_api_ready()
    npm = _ensure_node_modules(FRONTEND_DIR, "frontend")
    specs = [
        {
            "name": "API",
            "color": Color.GREEN,
            "cwd": BACKEND_DIR,
            "cmd": [
                py,
                "-m",
                "uvicorn",
                "app.main:app",
                "--reload",
                "--reload-dir",
                "app",
                "--host",
                "0.0.0.0",
                "--port",
                "8000",
            ],
        },
        {
            "name": "WEB",
            "color": Color.CYAN,
            "cwd": FRONTEND_DIR,
            "cmd": [npm, "run", "dev"],
        },
    ]
    if IS_WINDOWS:
        specs.append(
            {
                "name": "DESK",
                "color": Color.MAGENTA,
                "cwd": DESKTOP_DIR,
                "cmd": [py, "gui_app.py", "--no-elevate"],
            }
        )
    print(f"\n{Color.BOLD}=== STARTING POLARIS (API + WEB + DESKTOP) ==={Color.RESET}")
    print("  API Docs : http://localhost:8000/docs")
    print("  Web App  : http://127.0.0.1:5173")
    if IS_WINDOWS:
        print("  Desktop  : Starting POLARIS Desktop Agent (--no-elevate)\n")
    return _run_concurrent_services(specs)


def cmd_ext(_args: argparse.Namespace | None = None) -> int:
    print(f"\n{Color.BOLD}=== CHROME EXTENSION LOAD STEPS ==={Color.RESET}")
    print("  1. Open Chrome and visit: chrome://extensions/")
    print("  2. Turn ON 'Developer mode' (top-right toggle)")
    print("  3. Click 'Load unpacked' and select this folder:")
    print(f"     {Color.CYAN}{EXTENSION_DIR}{Color.RESET}\n")
    return 0


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex((host, port)) == 0


def _windows_process_table() -> list[dict]:
    ps_cmd = (
        "Get-CimInstance Win32_Process | "
        "Select-Object ProcessId,ParentProcessId,Name,ExecutablePath,CommandLine | "
        "ConvertTo-Json -Compress"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    data = json.loads(res.stdout)
    return data if isinstance(data, list) else [data]


def _windows_listening_ports(ports: set[int]) -> dict[int, list[int]]:
    """Return {pid: [ports]} for TCP LISTENING sockets on the given ports."""
    out: dict[int, list[int]] = {}
    res = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        return out
    for line in res.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP" or parts[3].upper() != "LISTENING":
            continue
        local_addr = parts[1]
        if ":" not in local_addr:
            continue
        try:
            port = int(local_addr.rsplit(":", 1)[-1])
            pid = int(parts[4])
        except ValueError:
            continue
        if port in ports and pid > 4:
            out.setdefault(pid, []).append(port)
    return out


def _posix_process_table() -> list[dict]:
    res = subprocess.run(["ps", "-eo", "pid=,ppid=,comm=,args="], capture_output=True, text=True, errors="replace")
    rows: list[dict] = []
    if res.returncode != 0:
        return rows
    for line in res.stdout.splitlines():
        parts = line.strip().split(None, 3)
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
        except ValueError:
            continue
        rows.append(
            {
                "ProcessId": pid,
                "ParentProcessId": ppid,
                "Name": parts[2],
                "ExecutablePath": parts[2],
                "CommandLine": parts[3] if len(parts) > 3 else parts[2],
            }
        )
    return rows


def _posix_listening_ports(ports: set[int]) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    if not shutil.which("lsof"):
        return out
    for port in ports:
        res = subprocess.run(
            ["lsof", f"-tiTCP:{port}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            errors="replace",
        )
        if res.returncode != 0:
            continue
        for raw_pid in res.stdout.splitlines():
            try:
                pid = int(raw_pid.strip())
                out.setdefault(pid, []).append(port)
            except ValueError:
                continue
    return out


def _ancestor_pids(rows: list[dict]) -> set[int]:
    parent_by_pid = {}
    for row in rows:
        try:
            parent_by_pid[int(row["ProcessId"])] = int(row.get("ParentProcessId") or 0)
        except (TypeError, ValueError):
            pass
    protected = {0, 4, os.getpid()} if IS_WINDOWS else {0, 1, os.getpid()}
    cur = os.getpid()
    while cur in parent_by_pid and parent_by_pid[cur] not in protected:
        parent = parent_by_pid[cur]
        protected.add(parent)
        cur = parent
    return protected


def _find_local_polaris_processes() -> dict[int, tuple[str, str]]:
    """Identify local Polaris server/agent processes without touching the current shell/IDE."""
    rows = _windows_process_table() if IS_WINDOWS else _posix_process_table()
    protected = _ancestor_pids(rows)
    root_norm = str(ROOT).replace("\\", "/").lower()
    ports = {8000, 5173, 5174, 8081}
    port_map = _windows_listening_ports(ports) if IS_WINDOWS else _posix_listening_ports(ports)

    by_pid = {int(r["ProcessId"]): r for r in rows if r.get("ProcessId") is not None}
    targets: dict[int, tuple[str, str]] = {}

    for pid, row in by_pid.items():
        if pid in protected:
            continue
        name = str(row.get("Name") or "")
        name_l = name.lower()
        exe_l = str(row.get("ExecutablePath") or "").replace("\\", "/").lower()
        cmd_l = str(row.get("CommandLine") or "").replace("\\", "/").lower()

        if name_l == "lifeos_tracker.exe":
            targets[pid] = (name, "Desktop Tracker .exe")
            continue

        is_python = "python" in name_l
        is_node = "node" in name_l
        in_repo = (root_norm in exe_l) or (root_norm in cmd_l)

        if is_python and ("polaris.py kill" in cmd_l or "polaris.py stop" in cmd_l):
            continue

        if is_python:
            if "uvicorn" in cmd_l and "app.main:app" in cmd_l:
                targets[pid] = (name, "FastAPI backend (uvicorn)")
            elif in_repo and any(tok in cmd_l for tok in ("desktop_tracker", "gui_app.py", "main.py", "uvicorn", "polaris.py dev", "polaris.py api", "polaris.py desk")):
                targets[pid] = (name, "Polaris Python process")
        elif is_node and in_repo and any(tok in cmd_l for tok in ("vite", "expo", "metro", "frontend", "mobile")):
            targets[pid] = (name, "Polaris Node dev server")

    for pid, open_ports in port_map.items():
        if pid in protected or pid in targets:
            continue
        row = by_pid.get(pid, {})
        name = str(row.get("Name") or f"PID {pid}")
        name_l = name.lower()
        cmd_l = str(row.get("CommandLine") or "").replace("\\", "/").lower()
        if any(p in (8000, 5173) for p in open_ports) and ("python" in name_l or "node" in name_l or "uvicorn" in cmd_l):
            targets[pid] = (name, f"Listening on port {', '.join(map(str, open_ports))}")
        elif any(p in (5174, 8081) for p in open_ports) and any(tok in cmd_l for tok in ("vite", "expo", "metro", root_norm)):
            targets[pid] = (name, f"Listening on port {', '.join(map(str, open_ports))}")

    return targets


def _kill_pid(pid: int) -> bool:
    try:
        if IS_WINDOWS:
            res = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                text=True,
            )
            return res.returncode == 0
        os.kill(pid, signal.SIGTERM)
        time.sleep(0.3)
        try:
            os.kill(pid, 0)
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        return True
    except Exception:
        return False


def cmd_kill(_args: argparse.Namespace | None = None) -> int:
    info("Scanning for running local Polaris processes...")
    targets = _find_local_polaris_processes()
    if not targets:
        ok("No running local Polaris processes found.")
        return 0

    stopped = 0
    for pid, (name, reason) in sorted(targets.items()):
        if _kill_pid(pid):
            ok(f"Stopped {name} (PID {pid}) — {reason}")
            stopped += 1

    time.sleep(0.4)
    still_open = [p for p in (8000, 5173, 8081) if _is_port_open("127.0.0.1", p)]
    if still_open:
        warn(f"Ports still busy: {', '.join(map(str, still_open))}")
    else:
        ok(f"Stopped {stopped} process(es). Local Polaris ports are clear.")
    return 0


def cmd_doctor(_args: argparse.Namespace | None = None) -> int:
    print(f"\n{Color.BOLD}=== POLARIS ENVIRONMENT CHECK ==={Color.RESET}")
    issues = 0

    print(f"  Python      : {sys.version.split()[0]} ({sys.executable})")
    npm = find_npm()
    node = shutil.which("node")
    if node and npm:
        v = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
        ok(f"Node.js     : {v}")
    else:
        err("Node.js / npm missing! Install Node.js LTS.")
        issues += 1

    vp = venv_python()
    if vp.exists():
        ok(f".venv       : {vp}")
        chk = subprocess.run([str(vp), "-c", "import fastapi, uvicorn"], capture_output=True)
        if chk.returncode == 0:
            ok("Backend pkg : fastapi + uvicorn installed")
        else:
            warn("Backend pkg : missing in .venv (run `setup`)")
            issues += 1
        if IS_WINDOWS:
            dchk = subprocess.run([str(vp), "-c", "import customtkinter, win32gui"], capture_output=True)
            if dchk.returncode == 0:
                ok("Desktop pkg : customtkinter + pywin32 installed")
            else:
                warn("Desktop pkg : missing in .venv (run `setup.desk` or `setup`)")
    else:
        warn(".venv       : not created yet (run `setup`)")
        issues += 1

    for name, folder in (("frontend", FRONTEND_DIR), ("mobile", MOBILE_DIR)):
        if (folder / "node_modules").exists():
            ok(f"{name:11s}: node_modules present")
        else:
            warn(f"{name:11s}: node_modules missing (run `setup`)")
            issues += 1

    for note in _check_env_placeholders():
        warn(note)

    for label, port in (("Backend API", 8000), ("Web Frontend", 5173)):
        if _is_port_open("127.0.0.1", port):
            info(f"Port {port}   : {label} already listening")
        else:
            info(f"Port {port}   : free")

    print()
    if issues == 0:
        ok("Everything looks ready to run!")
    else:
        warn(f"Found {issues} setup item(s) — run `make setup` / `npm run setup` / `.\\polaris setup`.")
    return 0


def cmd_help(_args: argparse.Namespace | None = None) -> int:
    has_make = shutil.which("make") is not None
    print(f"""
{Color.BOLD}POLARIS (LifeOS) — Developer Commands{Color.RESET}

{Color.BOLD}Ways to run (pick whichever works best on your PC):{Color.RESET}
  1. Windows shortcut : {Color.CYAN}.\\polaris <command>{Color.RESET}   (or double-click {Color.CYAN}polaris.bat{Color.RESET} for a menu)
  2. Node / npm       : {Color.CYAN}npm run <command>{Color.RESET}     (works on Windows, Mac, Linux out of the box)
  3. GNU Make         : {Color.CYAN}make <command>{Color.RESET}        ({"installed" if has_make else "not installed on this PC — use option 1 or 2"})

{Color.BOLD}Available commands:{Color.RESET}
  {Color.GREEN}setup{Color.RESET}       Install everything (submodules, .venv, backend, desktop, frontend, mobile, .env)
  {Color.GREEN}dev{Color.RESET}         Start Backend API (:8000) + React Web App (:5173) together
  {Color.GREEN}dev.all{Color.RESET}     Start Backend API + React Web App + Windows Desktop Agent together
  {Color.GREEN}api.dev{Color.RESET}     Start Backend FastAPI server only (http://localhost:8000/docs)
  {Color.GREEN}ui.dev{Color.RESET}      Start React Web dashboard only (http://127.0.0.1:5173)
  {Color.GREEN}mob.dev{Color.RESET}     Start Mobile Expo dev server
  {Color.GREEN}desk.dev{Color.RESET}    Start Windows Desktop Tracker GUI
  {Color.GREEN}ext{Color.RESET}         Show how to load the Chrome Extension
  {Color.GREEN}doctor{Color.RESET}      Check Python, Node, .env, dependencies, and open ports
  {Color.GREEN}kill{Color.RESET}        Stop all running local Polaris processes (API, Web, Mobile, Desktop)
""")
    return 0


def cmd_menu(_args: argparse.Namespace | None = None) -> int:
    options = [
        ("1", "First-time Setup (install all dependencies + create .env)", cmd_setup),
        ("2", "Start Backend API + Web App (dev)", cmd_dev),
        ("3", "Start Backend API + Web + Desktop Agent (dev.all)", cmd_dev_all),
        ("4", "Start Backend API only (api.dev)", cmd_api_dev),
        ("5", "Start React Web UI only (ui.dev)", cmd_ui_dev),
        ("6", "Start Mobile Expo server (mob.dev)", cmd_mob_dev),
        ("7", "Start Windows Desktop Agent (desk.dev)", cmd_desk_dev),
        ("8", "Show Chrome Extension install steps (ext)", cmd_ext),
        ("9", "Run Environment Check (doctor)", cmd_doctor),
        ("10", "Stop all running local Polaris processes (kill)", cmd_kill),
    ]
    while True:
        print(f"\n{Color.BOLD}=== POLARIS LAUNCHER ==={Color.RESET}")
        for key, label, _fn in options:
            print(f"  {Color.CYAN}{key}{Color.RESET}. {label}")
        print(f"  {Color.CYAN}0{Color.RESET}. Exit\n")
        try:
            choice = input("Pick an option number: ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if choice == "0" or choice.lower() in {"q", "exit"}:
            return 0
        matched = next((fn for key, _label, fn in options if key == choice), None)
        if not matched:
            warn("Invalid option. Enter a number from 0 to 10.")
            continue
        try:
            matched(None)
        except Exception as exc:
            err(str(exc))


COMMAND_MAP = {
    "setup": cmd_setup,
    "setup.api": cmd_setup_api,
    "setup.ui": cmd_setup_ui,
    "setup.web": cmd_setup_ui,
    "setup.mob": cmd_setup_mob,
    "setup.mobile": cmd_setup_mob,
    "setup.desk": cmd_setup_desk,
    "setup.desktop": cmd_setup_desk,
    "dev": cmd_dev,
    "dev.all": cmd_dev_all,
    "api.dev": cmd_api_dev,
    "api": cmd_api_dev,
    "ui.dev": cmd_ui_dev,
    "web.dev": cmd_ui_dev,
    "frontend.dev": cmd_ui_dev,
    "ui": cmd_ui_dev,
    "mob.dev": cmd_mob_dev,
    "mobile.dev": cmd_mob_dev,
    "mob": cmd_mob_dev,
    "desk.dev": cmd_desk_dev,
    "desktop.dev": cmd_desk_dev,
    "desk": cmd_desk_dev,
    "ext": cmd_ext,
    "doctor": cmd_doctor,
    "kill": cmd_kill,
    "stop": cmd_kill,
    "help": cmd_help,
    "menu": cmd_menu,
}


def main(argv: list[str] | None = None) -> int:
    raw = argv if argv is not None else sys.argv[1:]
    if not raw:
        return cmd_help()

    cmd = raw[0]
    if cmd in ("-h", "--help"):
        return cmd_help()

    handler = COMMAND_MAP.get(cmd)
    if not handler:
        err(f"Unknown command: '{cmd}'")
        cmd_help()
        return 2

    ns = argparse.Namespace(extra=raw[1:])
    try:
        return int(handler(ns) or 0)
    except Exception as exc:
        err(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
