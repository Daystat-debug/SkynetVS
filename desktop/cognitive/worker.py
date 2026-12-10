"""One local request. The job handle dies with this process, including on UI cancellation."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent


def contain_children():
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, laid out by the Windows ABI.
    size = ctypes.c_size_t
    class Limits(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                    ("flags", wintypes.DWORD), ("min_ws", size), ("max_ws", size),
                    ("processes", wintypes.DWORD), ("affinity", size),
                    ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]
    class Extended(ctypes.Structure):
        _fields_ = [("limits", Limits), ("io", ctypes.c_uint64 * 6), ("memory", size * 4)]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    info = Extended()
    info.limits.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    parent = kernel.OpenProcess(0x00100000, False, os.getppid())  # SYNCHRONIZE
    if not parent:
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    def watch_parent():
        kernel.WaitForSingleObject(parent, 0xFFFFFFFF)
        os._exit(3)
    threading.Thread(target=watch_parent, daemon=True).start()


def main():
    contain_children()
    payload = json.load(sys.stdin)
    if set(payload) != {"question", "reply"} or not isinstance(payload["question"], str):
        raise ValueError("Unexpected question envelope")
    task = json.loads((HERE / "profile.json").read_bytes())
    task["question"] = payload["question"]
    # The supervisor owns this per-request directory and removes it even on cancellation.
    folder = Path(os.environ["TMP"])
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".json", delete=False) as f:
        f.write(json.dumps(task, ensure_ascii=False).encode())
    path = Path(f.name)
    try:
        argv = [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(HERE / "core/tools/core_53/probe.py"),
                str(path), "--mode", "independent"]
        if payload["reply"] is not None:
            argv.append("--reply=" + payload["reply"])
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TMP", "TEMP", "TMPDIR") if k in os.environ}
        env.update(LOCALAPPDATA=str(folder), APPDATA=str(folder), PATH=str(HERE / "git"), GIT_DIR=str(HERE / "source.git"),
                   GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1")
        # Inherit the pipes to preserve the unchanged CLI's bytes and exit code.
        return subprocess.run(argv, env=env, cwd=HERE, stdin=subprocess.DEVNULL).returncode
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
