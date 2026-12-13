"""Narrow Windows adapters. A window is bound to the HWND, PID, birth and class."""
import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256
import os
from pathlib import Path
import time

from .profile import check

u = c.WinDLL("user32",use_last_error=True)
g = c.WinDLL("gdi32",use_last_error=True)
k = c.WinDLL("kernel32",use_last_error=True)
shell = c.WinDLL("shell32",use_last_error=True)
PTR = c.c_void_p
SIZE = c.c_size_t
for fn in (u.CreateWindowExW,u.GetDC,g.CreateCompatibleDC,g.CreateCompatibleBitmap,
           g.SelectObject,k.OpenProcess,u.GetForegroundWindow,u.OpenInputDesktop):
    fn.restype = PTR
u.SendMessageTimeoutW.argtypes = [PTR,w.UINT,SIZE,PTR,w.UINT,w.UINT,c.POINTER(SIZE)]
u.SendMessageTimeoutW.restype = SIZE
callback = c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)


class _SessionLevel1(c.Structure):
    # WTSINFOEX_LEVEL1_W (Windows SDK). Skip all names and trailing statistics.
    _fields_ = [("session",w.DWORD),("state",c.c_int),("flags",w.LONG),
                ("_names",w.WCHAR*(33+21+18)),("logon",c.c_longlong),
                ("connected",c.c_longlong),("_times",c.c_longlong*3),("_stats",w.DWORD*6)]


class _SessionInfo(c.Structure):
    _fields_ = [("level",w.DWORD),("data",_SessionLevel1)]


def _console():
    session = w.DWORD()
    check(k.ProcessIdToSessionId(os.getpid(),c.byref(session)) and 0<session.value<0xffffffff
          and session.value==k.WTSGetActiveConsoleSessionId(),"console_unavailable")
    return session.value


def _lock_state(info,session):
    data = info.data
    check(info.level==1 and data.session==session and data.state==0 and data.flags in (0,1)
          and data.logon>0 and data.connected>0,"console_unavailable")
    return (session,data.logon,data.connected),data.flags==0


def console_lock():
    """Only the calling Windows 10+ process's local, active console session."""
    import sys
    check(sys.getwindowsversion().major>=10,"console_unavailable")
    session = _console()
    api = c.WinDLL("wtsapi32",use_last_error=True)
    query = api.WTSQuerySessionInformationW
    query.argtypes = [w.HANDLE,w.DWORD,c.c_int,c.POINTER(PTR),c.POINTER(w.DWORD)]
    api.WTSFreeMemory.argtypes = [PTR]
    api.WTSFreeMemory.restype = None
    ptr = PTR()
    size = w.DWORD()
    # WTSSessionInfoEx. The WTS buffer never leaves this call.
    check(query(None,session,25,c.byref(ptr),c.byref(size)) and ptr.value,"console_unavailable")
    try:
        check(size.value>=c.sizeof(_SessionInfo) and _console()==session,"console_unavailable")
        return _lock_state(_SessionInfo.from_address(ptr.value),session)
    finally:
        api.WTSFreeMemory(ptr)


def request_lock():
    check(u.LockWorkStation(),"lock")


def identity(hwnd):
    import psutil
    handle = PTR(hwnd)
    pid = w.DWORD()
    check(u.GetWindowThreadProcessId(handle,c.byref(pid)) and pid.value,"window_closed")
    proc = psutil.Process(pid.value)
    buf = c.create_unicode_buffer(256)
    check(u.GetClassNameW(handle,buf,len(buf)),"window_class")
    return [hwnd,pid.value,proc.create_time(),buf.value,proc.name().lower()]


def _visible_owner(hwnd):
    handle = PTR(hwnd)
    pid = w.DWORD()
    thread = u.GetWindowThreadProcessId(handle,c.byref(pid))
    check(thread and pid.value and u.IsWindowVisible(handle) and not u.IsIconic(handle),"no_observation")
    return thread,pid.value


def _focus_key(hwnd):
    # No title, text, executable name or path before the transcript has been accepted.
    import psutil
    thread,pid = _visible_owner(hwnd)
    birth = psutil.Process(pid).create_time()
    buf = c.create_unicode_buffer(256)
    check(u.GetClassNameW(PTR(hwnd),buf,len(buf)),"no_observation")
    check(buf.value not in ("Progman","Shell_TrayWnd","WorkerW"),"no_observation")
    return hwnd,thread,pid,birth,buf.value


def foreground():
    hwnd = u.GetForegroundWindow()
    check(hwnd,"no_observation")
    key = _focus_key(hwnd)
    check(u.GetForegroundWindow()==hwnd,"no_observation")
    return key


def describe_foreground(before=None,*,observed=None):
    """Report a stable foreground observation. A review may itself have taken focus."""
    check(before is None or before,"no_observation")
    current = foreground()
    check(observed is None or observed==current,"no_observation")
    key = current if before is None else before
    check(key and (key==current or current[2]==os.getpid()),"no_observation")
    hwnd,_,pid,birth,cls = key
    target = identity(hwnd)
    check(target[:4]==[hwnd,pid,birth,cls] and _focus_key(hwnd)==key
          and foreground()==current,"no_observation")
    name = "SkynetVS" if pid==os.getpid() else target[4]
    check(name and name.isprintable() and len(name)<=255,"no_observation")
    when = "До проверки речи на переднем плане было окно" if before is not None else "На переднем плане окно"
    return f"{when} {name} · #{hwnd:X}."


def title(hwnd):
    text = c.create_unicode_buffer(512)
    u.GetWindowTextW(PTR(hwnd),text,len(text))
    return text.value


def windows(*,pid=None,images=None):
    result = []
    @callback
    def collect(hwnd,_):
        try:
            if u.IsWindowVisible(PTR(hwnd)):
                if pid is not None:
                    owner = w.DWORD()
                    u.GetWindowThreadProcessId(PTR(hwnd),c.byref(owner))
                    if owner.value!=pid:
                        return True
                item = identity(hwnd)
                if (pid is not None and item[1]!=pid) or (images is not None and item[4] not in images):
                    return True
                if (item[1]!=os.getpid() and item[3] not in ("Progman","Shell_TrayWnd","WorkerW")
                        and (writable(item) if item[3].lower() in EDIT_CLASSES else title(hwnd))):
                    result.append(item)
        except Exception:
            pass
        return True
    check(u.EnumWindows(collect,0),"enumeration")
    return result


def same(target):
    return identity(target[0])==target


def msg(target,number,a=0,b=None,*,guard=None,claim=None):
    check(same(target),"window_changed")
    if guard is not None:
        check(guard(),"focus_mismatch")
        # The HWND can change owners while the close guard reads the caption or focus.
        check(same(target),"window_changed")
    result = SIZE()
    if claim is not None and not claim():
        return None
    if number==16:  # WM_CLOSE: the HWND can change owners inside identity() or claim().
        pid = w.DWORD()
        check(u.GetWindowThreadProcessId(PTR(target[0]),c.byref(pid)) and pid.value==target[1],"window_changed")
    check(u.SendMessageTimeoutW(PTR(target[0]),number,a,b,2,900,c.byref(result)),"window_timeout")
    return result.value


EDIT_CLASSES = {"edit","richedit20w","richedit50w","richeditd2dpt"}


def writable(target):
    hwnd = PTR(target[0])
    return (target[3].lower() in EDIT_CLASSES and same(target) and u.IsWindowUnicode(hwnd)
            and u.IsWindowEnabled(hwnd) and not u.GetWindowLongW(hwnd,-16)&(0x20|0x800)
            and not msg(target,0xD2))  # ES_PASSWORD, ES_READONLY, EM_GETPASSWORDCHAR


def editor(target):
    check(writable(target),"select_single_edit")
    n = msg(target,14)
    check(n<=65534,"text_limit")
    # RichEdit selection offsets count one CR per paragraph. WM_GETTEXT can expand it.
    rich = target[3].lower()!="edit"
    size = 2*n+2 if rich else n+1
    buf = c.create_unicode_buffer(size)
    count = msg(target,13,size,buf)
    raw = buf.value
    text = raw.replace("\r\n","\r") if rich else raw
    check(units(raw)==count and n in (count,units(text)) and msg(target,14)==n,"unreadable")
    sel = msg(target,0xB0)
    check(sel<0xffffffff and sel&65535<=sel>>16<=units(text),"selection")
    return text,sel&65535,sel>>16


def editors(target):
    check(same(target),"window_changed")
    if target[3].lower() in EDIT_CLASSES:
        return [target] if writable(target) else []
    result = []
    @callback
    def child(hwnd,_):
        try:
            sub = identity(hwnd)
            if (sub[1]==target[1] and u.IsWindowVisible(PTR(hwnd)) and writable(sub)):
                result.append(sub)
        except Exception:
            pass
        return True
    u.EnumChildWindows(PTR(target[0]),child,0)
    return result


def field_name(target):
    rect = w.RECT()
    check(same(target) and u.GetWindowRect(PTR(target[0]),c.byref(rect)),"window_changed")
    return f"{target[3]} · #{target[0]:X} · x {rect.left}, y {rect.top}"


def units(text):
    return len(text.encode("utf-16-le"))//2


def patch(target,skill,value):
    from PySide6.QtCore import QTextBoundaryFinder
    initial = editor(target)
    before,start,end = initial
    cursor = QTextBoundaryFinder(QTextBoundaryFinder.Grapheme,before)
    for position in (end,start):
        cursor.setPosition(position)
        check(not before or cursor.isAtBoundary(),"selection")
    newline = "\r\n" if target[3].lower()=="edit" else "\r"
    replacement = {"PRESS_ENTER":newline,"PRESS_TAB":"\t","PRESS_BACKSPACE":""}.get(skill,value)
    if skill=="PRESS_ENTER":
        check(u.GetWindowLongW(PTR(target[0]),-16)&4,"single_line")
    if skill=="PRESS_BACKSPACE" and start==end:
        start = cursor.toPreviousBoundary()
        check(start>=0,"unchanged")
    data = before.encode("utf-16-le")
    left = data[:2*start].decode("utf-16-le")
    right = data[2*end:].decode("utf-16-le")
    if skill=="APPEND_DRAFT":
        check(value and value.isprintable() and value.strip(),"empty")
        if (start==end and left and not left[-1].isspace() and left[-1] not in "([«“"
                and value[0] not in ".,;:!?)]»…”" and not value[0].isspace()):
            replacement = " "+value
    expected = left+replacement+right
    check(expected!=before and units(expected)<=65534,"unchanged")
    return initial,start,end,replacement,(expected,start+units(replacement),start+units(replacement))


def insert(target,plan):
    initial,start,end,replacement,_ = plan
    check(editor(target)==initial,"selection")
    if (start,end)!=initial[1:]:
        msg(target,0xB1,start,PTR(end))
        check(editor(target)==(initial[0],start,end),"selection")
    msg(target,0xC2,1,c.create_unicode_buffer(replacement))


def bitmap(hwnd,width,height,draw):
    """Own and release the entire GDI surface, even on a failed draw."""
    from PySide6.QtGui import QImage
    check(0<width<=32768 and 0<height<=32768 and width*height<=67108864,"dimensions")
    dc = PTR(u.GetDC(hwnd))
    check(dc,"capture")
    mem = PTR(g.CreateCompatibleDC(dc))
    bmp = PTR(g.CreateCompatibleBitmap(dc,width,height))
    prev = None
    try:
        check(mem and bmp,"capture")
        prev = PTR(g.SelectObject(mem,bmp))
        check(prev and g.PatBlt(mem,0,0,width,height,0x42),"capture")
        draw(dc,mem)
        check(g.SelectObject(mem,prev)==bmp.value,"capture")
        prev = None
        image = QImage.fromHBITMAP(bmp.value)
        check(not image.isNull() and (image.width(),image.height())==(width,height),"image")
        return image.convertToFormat(QImage.Format_RGB32)
    finally:
        if prev:
            g.SelectObject(mem,prev)
        g.DeleteDC(mem)
        g.DeleteObject(bmp)
        u.ReleaseDC(hwnd,dc)


def capture_window(target):
    hwnd = PTR(target[0])
    rect = w.RECT()
    check(same(target) and u.GetWindowRect(hwnd,c.byref(rect)),"window")
    width,height = rect.right-rect.left,rect.bottom-rect.top
    check(width<=8192 and height<=8192,"dimensions")
    def draw(dc,mem):
        check(same(target),"window")
        if not u.PrintWindow(hwnd,mem,2):
            check(target[1]==os.getpid(),"window_capture_unavailable")
            msg(target,0x0318,mem.value,PTR(0x0004|0x0008))
    return bitmap(hwnd,width,height,draw)


def volume():
    from pycaw.pycaw import AudioUtilities
    d = AudioUtilities.GetSpeakers()
    check(d is not None,"endpoint_unavailable")
    endpoint = d.EndpointVolume
    return endpoint,[d.id,float(endpoint.GetMasterVolumeLevelScalar()),bool(endpoint.GetMute())]


def set_audio(before,expected):
    endpoint,current = volume()
    check(current==before,"endpoint_changed")
    if expected[2]!=current[2]:
        endpoint.SetMute(int(expected[2]),None)
    else:
        endpoint.SetMasterVolumeLevelScalar(expected[1],None)


def audio_matches(expected):
    _,actual = volume()
    return actual[0]==expected[0] and abs(actual[1]-expected[1])<0.002 and actual[2]==expected[2]


def wait_until(predicate,seconds=2):
    # On Windows with Python 3.12 monotonic() samples coarse system ticks.
    # Measure the full observation interval with QueryPerformanceCounter.
    stop = time.perf_counter()+seconds
    while True:
        if predicate():
            return True
        if time.perf_counter()>=stop:
            return False
        time.sleep(0.06)


def folder(kind):
    buf = c.create_unicode_buffer(32768)
    if kind=="downloads":
        import uuid
        guid = (c.c_char*16).from_buffer_copy(uuid.UUID("374de290-123f-4565-9164-39c4925e467b").bytes_le)
        path = c.c_wchar_p()
        check(shell.SHGetKnownFolderPath(c.byref(guid),0,None,c.byref(path))==0,"downloads")
        try:
            return Path(path.value)
        finally:
            c.windll.ole32.CoTaskMemFree(path)
    check(shell.SHGetFolderPathW(None,{"desktop":16,"documents":5,"pictures":39}[kind],None,0,buf)==0,"folder")
    return Path(buf.value)


def recycle_state():
    class Info(c.Structure):
        _pack_ = 1
        _fields_ = [("size",w.DWORD),("bytes",c.c_longlong),("count",c.c_longlong)]
    info = Info()
    info.size = c.sizeof(info)
    check(shell.SHQueryRecycleBinW(None,c.byref(info))==0,"recycle_bin")
    return [info.bytes,info.count]
