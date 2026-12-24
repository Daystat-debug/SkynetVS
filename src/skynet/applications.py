"""Bind application actions to an owner-selected image and a concrete visible window."""
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess

from . import win32 as win
from .assets import sha
from .profile import check
from .targets import ITEM,program_name


PACKAGES = {"notepad":"Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            "calc":"Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"}
PROTECTED = {"taskmgr.exe","winlogon.exe","csrss.exe","explorer.exe","update.exe","skynetvs.exe",
             "applicationframehost.exe","shellexperiencehost.exe","systemsettings.exe"}
_LAUNCHER_HANDOFF_IMAGES = frozenset({
    "riotclientservices.exe",
    "steam.exe",
    "epicgameslauncher.exe",
    "battle.net.exe",
})
_DWMWA_CLOAKED = 14
_dwmapi_dll = None


def _is_dwm_cloaked(hwnd: int) -> bool:
    """Return True if a top-level window is DWM-cloaked (e.g., suspended background UWP host frame)."""
    global _dwmapi_dll
    try:
        if _dwmapi_dll is None:
            dll = c.WinDLL("dwmapi", use_last_error=True)
            dll.DwmGetWindowAttribute.argtypes = (w.HWND, w.DWORD, c.c_void_p, w.DWORD)
            dll.DwmGetWindowAttribute.restype = c.HRESULT
            _dwmapi_dll = dll
        cloaked = w.DWORD(0)
        hr = int(_dwmapi_dll.DwmGetWindowAttribute(win.PTR(hwnd), _DWMWA_CLOAKED, c.byref(cloaked), c.sizeof(cloaked)))
        return hr == 0 and int(cloaked.value) != 0
    except Exception:
        return False


def _core_window_pids(target) -> set[int]:
    """Enumerate child Windows.UI.Core.CoreWindow owner PIDs inside an ApplicationFrameWindow."""
    owners: set[int] = set()
    if not target or target[4] != "applicationframehost.exe" or target[3] != "ApplicationFrameWindow":
        return owners

    @win.callback
    def child(hwnd, _):
        buf = c.create_unicode_buffer(256)
        if win.u.GetClassNameW(win.PTR(hwnd), buf, len(buf)) and buf.value == "Windows.UI.Core.CoreWindow":
            pid = w.DWORD()
            if win.u.GetWindowThreadProcessId(win.PTR(hwnd), c.byref(pid)):
                owners.add(pid.value)
        return True

    win.u.EnumChildWindows(win.PTR(target[0]), child, 0)
    return owners


def _find_live_package_process_pid(code: str, package: str, launch_pid: int | None = None) -> int | None:
    """Return a live non-zombie OS PID matching `package_id(pid) == package`, else None."""
    import psutil

    if launch_pid is not None and int(launch_pid) > 0:
        try:
            proc = psutil.Process(int(launch_pid))
            if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                if package_id(int(launch_pid)) == package:
                    return int(launch_pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, ValueError, OSError):
            pass

    allowed_imgs = {str(n).lower() for n in ITEM.get(code, {}).get("image_names", ())}
    if not allowed_imgs:
        return None
    for proc in psutil.process_iter(["pid", "name", "status"]):
        try:
            info = proc.info
            pname = str(info.get("name") or "").lower()
            if not pname or pname not in allowed_imgs:
                continue
            status = str(info.get("status") or "").lower()
            if status == "zombie" or status == str(psutil.STATUS_ZOMBIE).lower():
                continue
            pid = int(info.get("pid") or 0)
            if pid > 0 and package_id(pid) == package:
                return pid
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, ValueError, OSError):
            continue
    return None


def _has_live_package_process(code: str, package: str, launch_pid: int | None = None) -> bool:
    """Return True strictly when a live OS process matches `package_id(pid) == package`."""
    return _find_live_package_process_pid(code, package, launch_pid=launch_pid) is not None


def _matches_package_frame_title(code: str, hwnd: int) -> bool:
    """Strict title match for an inactive UWP ApplicationFrameWindow whose CoreWindow is detached."""
    try:
        raw_title = str(win.title(hwnd) or "").strip()
    except Exception:
        raw_title = ""
    low = raw_title.casefold()
    if not low:
        return False
    if code == "calc":
        return low in ("калькулятор", "calculator")
    if code == "notepad":
        return low in ("блокнот", "notepad") or low.endswith((
            "— блокнот",
            "- блокнот",
            "– блокнот",
            "— notepad",
            "- notepad",
            "– notepad",
        ))
    return False


def inactive_package_frame_pid(target, code: str) -> int | None:
    """Verify an inactive, uncloaked UWP ApplicationFrameWindow with 0 child CoreWindows and return live package PID."""
    if code not in PACKAGES:
        return None
    if not target or len(target) < 5:
        return None
    if target[4] != "applicationframehost.exe" or target[3] != "ApplicationFrameWindow":
        return None
    if not win.same(target):
        return None
    if not bool(win.u.IsWindowVisible(win.PTR(target[0]))):
        return None
    if _is_dwm_cloaked(target[0]):
        return None
    if len(_core_window_pids(target)) != 0:
        return None
    if not _matches_package_frame_title(code, target[0]):
        return None
    return _find_live_package_process_pid(code, PACKAGES[code])


def activation_manager():
    import comtypes as com

    class Activation(com.IUnknown):
        _iid_ = com.GUID("{2E941141-7F97-4756-BA1D-9DECDE894A3D}")
        _methods_ = [com.COMMETHOD([],c.HRESULT,"ActivateApplication",
                      (["in"],w.LPCWSTR,"app"),(["in"],w.LPCWSTR,"args"),
                      (["in"],w.DWORD,"options"),(["out"],c.POINTER(w.DWORD),"pid"))]

    return com.CoCreateInstance(com.GUID("{45BA127D-10A8-46EA-8AB7-56EA9078943C}"),
                                interface=Activation,clsctx=com.CLSCTX_LOCAL_SERVER)


def package_id(pid):
    handle = win.k.OpenProcess(0x1000,False,pid)
    check(handle,"package_identity")
    try:
        size = w.UINT(512)
        text = c.create_unicode_buffer(size.value)
        check(win.k.GetApplicationUserModelId(win.PTR(handle),c.byref(size),text)==0,"package_identity")
        return text.value
    finally:
        win.k.CloseHandle(win.PTR(handle))


def hosted_pid(target):
    if target[4]!="applicationframehost.exe":
        return target[1]
    check(target[3]=="ApplicationFrameWindow","wrong_app")
    owners = set()
    @win.callback
    def child(hwnd,_):
        buf = c.create_unicode_buffer(256)
        if win.u.GetClassNameW(win.PTR(hwnd),buf,len(buf)) and buf.value=="Windows.UI.Core.CoreWindow":
            pid = w.DWORD()
            if win.u.GetWindowThreadProcessId(win.PTR(hwnd),c.byref(pid)):
                owners.add(pid.value)
        return True
    win.u.EnumChildWindows(win.PTR(target[0]),child,0)
    check(len(owners)==1 and win.same(target),"wrong_app")
    return owners.pop()


def package_windows(code):
    images = {n.lower() for n in ITEM[code]["image_names"]}|{"applicationframehost.exe"}
    return sorted(win.windows(images=images))


def image(target):
    import psutil
    check(win.same(target) and (target[1]==os.getpid() or win.u.IsWindowVisible(win.PTR(target[0]))),"window_changed")
    path = Path(psutil.Process(target[1]).exe())
    check(win.same(target) and path.name.lower()==target[4],"window_changed")
    return path


def fingerprint(path):
    s = path.stat()
    check(path.is_file() and s.st_ino and not s.st_file_attributes & 1024 and
          path.resolve(strict=True)==path,"application_unavailable")
    return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns]


def local_gui(path):
    import re
    check(path.is_absolute() and re.fullmatch("[A-Za-z]:",path.drive)
          and win.k.GetDriveTypeW(path.anchor)==3 and path.suffix.lower()==".exe"
          and path.name.lower() not in PROTECTED and Path(os.environ["SystemRoot"]) not in path.parents
          and str(path).isprintable(),"restricted_program")
    for p in path.parents:
        check(not p.lstat().st_file_attributes & 1024,"restricted_program")
    stamp = fingerprint(path)
    with path.open("rb") as f:
        check(f.read(2)==b"MZ","program_format")
        f.seek(60)
        offset = int.from_bytes(f.read(4),"little")
        check(64<=offset<=stamp[2]-96,"program_format")
        f.seek(offset)
        head = f.read(96)
        check(head[:4]==b"PE\0\0" and not int.from_bytes(head[22:24],"little")&0x2000
              and head[24:26] in (b"\x0b\x01",b"\x0b\x02") and head[92:94]==b"\x02\x00","program_format")
    checksum = sha(path)
    check(fingerprint(path)==stamp,"program_changed")
    return (*stamp,checksum)


@dataclass(frozen=True)
class Pin:
    name: str
    path: Path
    version: tuple

    @classmethod
    def from_window(cls,name,target):
        check(program_name(name) and target[1]!=os.getpid(),"program_name")
        path = image(target)
        return cls(name,path,local_gui(path))


def code_for(value):
    return {"browser":"chrome","editor":"notepad"}.get(value,value)


def selected(code,pin):
    check(pin and code=="pin:"+pin.name,"unbound_program")
    return pin


def installed(code):
    root = Path(os.environ["SystemRoot"])
    paths = {"taskmgr":root/"System32/Taskmgr.exe",
             "chrome":Path(os.environ["ProgramFiles"])/"Google/Chrome/Application/chrome.exe"}
    if code=="discord":
        versions = list(Path(os.environ["LOCALAPPDATA"]).glob("Discord/app-*/Discord.exe"))
        check(len(versions)==1,"discord_unavailable")
        paths[code] = versions[0]
    check(code in paths and paths[code].is_file(),"application_unavailable")
    return paths[code]


def is_eclipse_jvm_window(target) -> bool:
    """Return True strictly when a javaw.exe window belongs to Eclipse IDE."""
    if not target or len(target) < 5 or str(target[4]).lower() != "javaw.exe":
        return False
    try:
        raw_title = str(win.title(target[0]) or "").strip()
    except Exception:
        raw_title = ""
    low_title = raw_title.casefold()
    if (
        low_title in ("eclipse ide", "eclipse ide launcher")
        or low_title.startswith("eclipse ide ")
        or low_title.endswith((
            "- eclipse ide", "— eclipse ide", "– eclipse ide",
            "- eclipse", "— eclipse", "– eclipse",
        ))
    ):
        return True
    try:
        import psutil
        proc = psutil.Process(int(target[1]))
    except Exception:
        return False
    try:
        parent = proc.parent()
        if parent is not None and str(parent.name() or "").lower() in ("eclipse.exe", "eclipsec.exe"):
            return True
    except Exception:
        pass
    try:
        exe_raw = str(proc.exe() or "")
        if exe_raw:
            exe_low = exe_raw.casefold()
            if "org.eclipse.justj" in exe_low:
                return True
            cur = Path(exe_raw).parent
            for _ in range(5):
                if (cur / "eclipse.exe").is_file() and (
                    (cur / ".eclipseproduct").is_file() or (cur / "plugins").is_dir()
                ):
                    return True
                nxt = cur.parent
                if nxt == cur:
                    break
                cur = nxt
    except Exception:
        pass
    try:
        cmdline = proc.cmdline() or []
        if any("org.eclipse.equinox.launcher" in str(arg).casefold() for arg in cmdline):
            return True
    except Exception:
        pass
    return False


def close_allowed(target,code,pin,*,ergonomic: bool = False):
    path = image(target)
    if code.startswith("pin:"):
        bound = selected(code,pin)
        check(path==bound.path and local_gui(path)==bound.version,"wrong_app")
    elif code.startswith("dyn:"):
        from .nlu.app_atlas import dynamic_app_info,dynamic_app_window_images
        allowed_imgs = dynamic_app_window_images(code)
        img_l = target[4].lower()
        eclipse_jvm = (code == "dyn:eclipse" and img_l == "javaw.exe" and is_eclipse_jvm_window(target))
        check(
            (eclipse_jvm or (bool(allowed_imgs) and img_l in allowed_imgs))
            and img_l not in PROTECTED,
            "wrong_app",
        )
        ent,inst = dynamic_app_info(code)
        title = inst.title if inst is not None else (ent.title if ent is not None else "")
        return f"{title} · {path}" if title else str(path)
    elif code in PACKAGES:
        try:
            pid = hosted_pid(target)
        except ValueError as exc:
            if not ergonomic or str(exc) != "wrong_app":
                raise
            fb_pid = inactive_package_frame_pid(target, code)
            check(fb_pid is not None, "wrong_app")
            pid = fb_pid
        check(package_id(pid)==PACKAGES[code],"wrong_app")
        return f"{path} · {PACKAGES[code]} · PID {pid}"
    elif code and code!="explorer":
        check(path==installed(code),"wrong_app")
    elif code=="explorer":
        check(target[4]=="explorer.exe","wrong_app")
    if target[4]=="explorer.exe":
        check(code=="explorer" and target[3]=="CabinetWClass" and
              path==Path(os.environ["SystemRoot"])/"explorer.exe","protected")
    else:
        check(target[4] not in PROTECTED,"protected")
    return str(path)


def _pick_primary_window(candidates,*,prefer_classes=()):
    fg = win.u.GetForegroundWindow()
    for t in candidates:
        if fg and t[0]==fg:
            return t
    for cls in prefer_classes:
        for t in candidates:
            if t[3]==cls:
                return t
    return candidates[0]


def find_existing_dynamic_windows(code: str,dyn_images) -> list:
    images = {str(n).lower() for n in (dyn_images or ())}-PROTECTED
    matched = []
    seen_hwnds = set()
    if images:
        for t in win.windows(images=images):
            if str(t[4]).lower() in PROTECTED:
                continue
            if not win.u.IsWindowVisible(win.PTR(t[0])):
                continue
            matched.append(t)
            seen_hwnds.add(t[0])
    if code == "dyn:eclipse":
        for t in win.windows(images={"javaw.exe"}):
            if t[0] in seen_hwnds:
                continue
            if not win.u.IsWindowVisible(win.PTR(t[0])):
                continue
            if is_eclipse_jvm_window(t):
                matched.append(t)
                seen_hwnds.add(t[0])
        swt_wins = [t for t in matched if str(t[3]) == "SWT_Window0"]
        if swt_wins and len(swt_wins) < len(matched):
            matched = swt_wins
    return matched


def _catalog_images(code,path):
    images = {n.lower() for n in ITEM.get(code,{}).get("image_names",())}
    if not images and path is not None:
        images = {path.name.lower()}
    return images


class Launch:
    """Only a window of the returned PID counts. No fallback to a title or process-name match."""
    def __init__(self,code,pin,*,ergonomic=False):
        self.code = code
        self.ergonomic = bool(ergonomic)
        self.child = self.window = None
        self.args = ()
        self.dyn_images = frozenset()
        self.is_launcher_handoff = False
        self.handoff_verified = False
        self.reused_existing = False
        self._start_wall = 0.0
        self.package = PACKAGES.get(code)
        if self.package:
            self.path = None
            self.version = [self.package]
            self.caption = ITEM[code]["title"]+" · "+self.package
            self.old = package_windows(code)
            self._uncloaked_old = [
                t for t in self.old
                if win.u.IsWindowVisible(win.PTR(t[0])) and not _is_dwm_cloaked(t[0])
            ] if self.ergonomic else []
            return
        if code.startswith("pin:"):
            self.path = selected(code,pin).path
            check(local_gui(self.path)==pin.version,"program_changed")
            self.version = list(pin.version)
            self.caption = f"«{pin.name}» · {self.path}\nSHA-256 · {pin.version[-1]}"
        elif code.startswith("dyn:"):
            import re
            check(self.ergonomic,"application_unavailable")
            from .nlu.app_atlas import resolve_installed_dynamic_app
            spec = resolve_installed_dynamic_app(code)
            check(spec is not None,"application_unavailable")
            self.path = spec.exe_path
            check(self.path.is_absolute() and re.fullmatch("[A-Za-z]:",self.path.drive)
                  and win.k.GetDriveTypeW(self.path.anchor)==3 and self.path.suffix.lower()==".exe"
                  and self.path.name.lower() not in PROTECTED and str(self.path).isprintable(),
                  "restricted_program")
            self.version = fingerprint(self.path)
            self.args = tuple(spec.launch_args)
            self.dyn_images = frozenset(
                (set(spec.window_images)|{self.path.name.lower()})-PROTECTED
            )
            self.is_launcher_handoff = bool(
                spec.source in ("riot","steam")
                or spec.kind=="game"
                or bool(self.args)
                or bool(self.dyn_images & _LAUNCHER_HANDOFF_IMAGES)
            )
            self.caption = f"{spec.title} · {self.path}"
            self.old = sorted(find_existing_dynamic_windows(code,self.dyn_images)) if self.ergonomic else []
            return
        else:
            self.path = installed(code)
            self.version = fingerprint(self.path)
            self.caption = str(self.path)
        if self.ergonomic and not code.startswith("pin:"):
            images = _catalog_images(code,self.path)
            self.old = sorted(win.windows(images=images)) if images else []
        else:
            self.old = []

    def binding(self):
        base = (self.code,self.caption,str(self.path),self.package,tuple(self.version),
                tuple(tuple(window) for window in self.old))
        return (*base,self.args) if self.args else base

    def fresh(self,pin):
        if self.package:
            return self.old==package_windows(self.code)
        if self.code.startswith("pin:"):
            bound = selected(self.code,pin)
            return self.path==bound.path and list(local_gui(self.path))==self.version==list(bound.version)
        return fingerprint(self.path)==self.version

    def start(self,claim=None):
        import psutil
        import time
        self.handoff_verified = False
        self.reused_existing = False
        if self.ergonomic and self.code == "dyn:eclipse":
            existing = [
                t for t in find_existing_dynamic_windows(self.code,self.dyn_images)
                if win.u.IsWindowVisible(win.PTR(t[0]))
            ]
            if existing:
                if claim is not None and not claim():
                    return
                self._start_wall = time.time()
                chosen = _pick_primary_window(existing,prefer_classes=("SWT_Window0",))
                hwnd_ptr = win.PTR(chosen[0])
                if win.u.IsIconic(hwnd_ptr):
                    win.u.ShowWindow(hwnd_ptr,9)
                win.u.SetForegroundWindow(hwnd_ptr)
                self.reused_existing = True
                self.window = chosen
                self.pid = chosen[1]
                self.birth = chosen[2]
                self.child = None
                check(self.pid>0,"activation")
                return
        manager = activation_manager() if self.package else None
        if claim is not None and not claim():
            return
        self._start_wall = time.time()
        if self.package:
            self.pid = manager.ActivateApplication(self.package,None,0)
        else:
            cmd = [str(self.path),*self.args] if self.args else [str(self.path)]
            self.child = subprocess.Popen(cmd,cwd=self.path.parent)
            self.pid = self.child.pid
        if self.ergonomic and self.package:
            check(self.pid >= 0, "activation")
            if self.pid > 0:
                try:
                    self.birth = psutil.Process(self.pid).create_time()
                except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, ValueError):
                    self.birth = None
            else:
                self.birth = None
        else:
            check(self.pid>0,"activation")
            try:
                self.birth = psutil.Process(self.pid).create_time()
            except psutil.NoSuchProcess:
                if (self.ergonomic and not self.package and not self.code.startswith("pin:")
                        and self.child and self.child.poll() in (None,0)):
                    self.birth = None
                else:
                    raise

    def observe(self):
        if not self.ergonomic or self.code.startswith("pin:"):
            if self.child and self.child.poll() is not None:
                return False
            if self.package:
                import psutil
                if psutil.Process(self.pid).create_time()!=self.birth or package_id(self.pid)!=self.package:
                    return False
                matches = []
                for t in package_windows(self.code):
                    if t not in self.old:
                        try:
                            if hosted_pid(t)==self.pid:
                                matches.append(t)
                        except (ValueError,OSError):
                            continue
            else:
                matches = win.windows(pid=self.pid)
            if len(matches)!=1:
                return False
            target, = matches
            if not self.package and (target[2]!=self.birth or image(target)!=self.path):
                return False
            self.window = target
            return True
        if self.package:
            uncloaked_old = getattr(self, "_uncloaked_old", self.old)
            visible_uncloaked = [
                t for t in package_windows(self.code)
                if win.u.IsWindowVisible(win.PTR(t[0])) and not _is_dwm_cloaked(t[0])
            ]
            pkg_wins = []
            for t in visible_uncloaked:
                try:
                    if package_id(hosted_pid(t))==self.package:
                        pkg_wins.append(t)
                except (ValueError,OSError):
                    continue
            new_wins = [t for t in pkg_wins if t not in uncloaked_old]
            if new_wins:
                self.window = _pick_primary_window(new_wins,prefer_classes=("Notepad","ApplicationFrameWindow"))
                return True
            existing = [t for t in pkg_wins if not win.u.IsIconic(win.PTR(t[0]))]
            if existing:
                self.window = _pick_primary_window(existing,prefer_classes=("Notepad","ApplicationFrameWindow"))
                return True
            # Inactive UWP window without foreground focus (Windows 11 ForegroundLockTimeout):
            # ApplicationFrameWindow is visible and uncloaked, but holds 0 child CoreWindow frames yet.
            frame_candidates = []
            for t in visible_uncloaked:
                if t[4] != "applicationframehost.exe" or t[3] != "ApplicationFrameWindow":
                    continue
                if win.u.IsIconic(win.PTR(t[0])) or not win.same(t):
                    continue
                if len(_core_window_pids(t)) != 0:
                    continue
                frame_candidates.append(t)
            if frame_candidates and _has_live_package_process(self.code, self.package, getattr(self, "pid", None)):
                new_frames = [t for t in frame_candidates if t not in uncloaked_old]
                if new_frames:
                    titled_new = [t for t in new_frames if _matches_package_frame_title(self.code, t[0])]
                    self.window = _pick_primary_window(
                        titled_new if titled_new else new_frames,
                        prefer_classes=("ApplicationFrameWindow",),
                    )
                    return True
                titled_frames = [t for t in frame_candidates if _matches_package_frame_title(self.code, t[0])]
                if titled_frames:
                    self.window = _pick_primary_window(titled_frames, prefer_classes=("ApplicationFrameWindow",))
                    return True
            return False
        if self.ergonomic and self.code.startswith("dyn:"):
            if self.reused_existing:
                return bool(
                    self.window is not None
                    and win.same(self.window)
                    and win.u.IsWindowVisible(win.PTR(self.window[0]))
                )
            rc = self.child.poll() if self.child else None
            if rc is not None and rc != 0:
                return False
            if rc is None:
                pid_wins = []
                for t in win.windows(pid=self.pid):
                    if not win.u.IsWindowVisible(win.PTR(t[0])):
                        continue
                    if self.birth is not None and t[2]!=self.birth:
                        continue
                    try:
                        if image(t)==self.path:
                            pid_wins.append(t)
                    except (ValueError,OSError):
                        continue
                if pid_wins:
                    self.window = _pick_primary_window(pid_wins)
                    return True
            if self.dyn_images or self.code == "dyn:eclipse":
                matched = [
                    t for t in find_existing_dynamic_windows(self.code,self.dyn_images)
                    if not win.u.IsIconic(win.PTR(t[0]))
                ]
                new_wins = [t for t in matched if t not in self.old]
                if new_wins:
                    self.window = _pick_primary_window(new_wins)
                    return True
                if matched and (rc==0 or any(win.u.GetForegroundWindow()==t[0] for t in matched)):
                    self.window = _pick_primary_window(matched)
                    return True
            return False
        if self.child and self.child.poll() is not None:
            if self.child.returncode!=0:
                return False
            images = _catalog_images(self.code,self.path)
            matched = []
            for t in win.windows(images=images):
                if not win.u.IsWindowVisible(win.PTR(t[0])) or win.u.IsIconic(win.PTR(t[0])):
                    continue
                try:
                    if image(t)==self.path:
                        matched.append(t)
                except (ValueError,OSError):
                    continue
            if not matched:
                return False
            new_wins = [t for t in matched if t not in self.old]
            self.window = _pick_primary_window(new_wins if new_wins else matched)
            return True
        pid_wins = []
        for t in win.windows(pid=self.pid):
            if not win.u.IsWindowVisible(win.PTR(t[0])):
                continue
            if self.birth is not None and t[2]!=self.birth:
                continue
            try:
                if image(t)==self.path:
                    pid_wins.append(t)
            except (ValueError,OSError):
                continue
        if not pid_wins:
            return False
        self.window = _pick_primary_window(pid_wins)
        return True

    def _verify_live_launcher_handoff(self):
        if not (self.ergonomic and self.code.startswith("dyn:") and self.is_launcher_handoff):
            return False
        rc = self.child.poll() if self.child else None
        if rc is not None and rc != 0:
            return False
        if not self.dyn_images:
            return False
        import psutil
        allowed = self.dyn_images - PROTECTED
        if not allowed:
            return False
        min_birth = (self._start_wall - 2.0) if self._start_wall > 0.0 else 0.0
        own_pid = getattr(self,"pid",None)
        for proc in psutil.process_iter(["pid","name","status","create_time"]):
            try:
                info = proc.info
                pname = str(info.get("name") or "").lower()
                if not pname or pname not in allowed or pname in PROTECTED:
                    continue
                status = str(info.get("status") or "").lower()
                if status == "zombie" or status == str(psutil.STATUS_ZOMBIE).lower():
                    continue
                pid = info.get("pid")
                ctime = info.get("create_time")
                if (own_pid is not None and pid == own_pid) or (
                    ctime is not None and float(ctime) >= min_birth
                ):
                    if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                        return True
            except (psutil.NoSuchProcess,psutil.AccessDenied,psutil.ZombieProcess,OSError,ValueError):
                continue
        return False

    def verified(self):
        import time
        self.handoff_verified = False
        if self.ergonomic and self.code.startswith("dyn:"):
            timeout = 15.0 if self.is_launcher_handoff else 6.0
        elif self.ergonomic:
            timeout = 8.0
        else:
            timeout = 7
        pause = 0.08 if self.ergonomic else .25
        if self.ergonomic:
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    break
                if not win.wait_until(self.observe, remaining):
                    break
                first = self.window
                if first is None:
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(min(pause, max(0.0, deadline - time.monotonic())))
                    continue
                time.sleep(pause)
                ok2 = self.observe()
                if ok2 and self.window == first:
                    return True
                while ok2 and self.window is not None and time.monotonic() < deadline:
                    prev = self.window
                    time.sleep(pause)
                    ok2 = self.observe()
                    if ok2 and self.window == prev:
                        return True
            if self.is_launcher_handoff and self._verify_live_launcher_handoff():
                self.window = None
                self.handoff_verified = True
                return True
            return False
        if win.wait_until(self.observe,timeout):
            first = self.window
            time.sleep(pause)
            return self.observe() and self.window==first
        return False
