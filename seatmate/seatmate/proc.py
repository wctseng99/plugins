"""Background processes that outlive the Claude command that started them."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Optional

# Popen objects for children started by this process, so they are reaped
# through Popen.poll() and not reported as leaked when garbage-collected.
_CHILDREN: dict = {}


def _start_time(pid: int) -> Optional[str]:
    """The process's start time as `ps` reports it, or None if there is no such process."""
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None


def write_pid_file(pid_path: Path, pid: int) -> None:
    """Record the pid with its start time, so a later reuse of the pid is not mistaken for it."""
    pid_path.write_text(f"{pid}\n{_start_time(pid) or ''}\n", encoding="utf-8")


def spawn_detached(cmd: list, log_path: Path, pid_path: Path, env: Optional[dict] = None) -> int:
    with open(log_path, "ab") as log:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             start_new_session=True, env=env)
    _CHILDREN[p.pid] = p
    write_pid_file(pid_path, p.pid)
    return p.pid


def read_pid(pid_path: Path) -> Optional[int]:
    """The pid in pid_path, or None when missing or when that pid now belongs to another process."""
    try:
        lines = pid_path.read_text(encoding="utf-8").splitlines()
        pid = int(lines[0].strip())
    except (OSError, ValueError, IndexError):
        return None
    stored = lines[1].strip() if len(lines) > 1 else ""
    if stored:
        current = _start_time(pid)
        if current is not None and current != stored:
            return None
    return pid


def is_alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    child = _CHILDREN.get(pid)
    if child is not None:
        if child.poll() is None:
            return True
        del _CHILDREN[pid]
        return False
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return False
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_pid(pid_path: Path, sig: int = signal.SIGINT, timeout: float = 10.0) -> bool:
    """Signal the process in pid_path and wait for it to exit. False if it was not running."""
    pid = read_pid(pid_path)
    if not is_alive(pid):
        pid_path.unlink(missing_ok=True)
        return False
    os.kill(pid, sig)
    deadline = time.monotonic() + timeout
    while is_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if is_alive(pid):
        os.kill(pid, signal.SIGKILL)
        end = time.monotonic() + 2
        while is_alive(pid) and time.monotonic() < end:
            time.sleep(0.1)
    pid_path.unlink(missing_ok=True)
    return True
