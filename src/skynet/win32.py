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


def identity(hwnd):
    import psutil
    handle = PTR(hwnd)
    pid = w.DWORD()
    check(u.GetWindowThreadProcessId(handle,c.byref(pid)) and pid.value,"window_closed")
    proc = psutil.Process(pid.value)
    buf = c.create_unicode_buffer(256)
    check(u.GetClassNameW(handle,buf,len(buf)),"window_class")
    return [hwnd,pid.value,proc.create_time(),buf.value,proc.name().lower()]


def title(hwnd):
    text = c.create_unicode_buffer(512)
    u.GetWindowTextW(PTR(hwnd),text,len(text))
    return text.value


def windows():
    result = []
    @callback
    def collect(hwnd,_):
        try:
            if u.IsWindowVisible(PTR(hwnd)) and title(hwnd):
                item = identity(hwnd)
                if item[1]!=os.getpid() and item[3] not in ("Progman","Shell_TrayWnd","WorkerW"):
                    result.append(item)
        except Exception:
            pass
        return True
    check(u.EnumWindows(collect,0),"enumeration")
    return result


def same(target):
    return identity(target[0])==target


def msg(target,number,a=0,b=None):
    check(same(target),"window_changed")
    result = SIZE()
    check(u.SendMessageTimeoutW(PTR(target[0]),number,a,b,2,900,c.byref(result)),"window_timeout")
    return result.value


def editor(target):
    check(target[3].lower()=="edit" and not u.GetWindowLongW(PTR(target[0]),-16)&(0x20|0x800),
          "select_writable_standard_edit")
    n = msg(target,14)
    check(n<=65534,"text_limit")
    buf = c.create_unicode_buffer(n+1)
    check(msg(target,13,n+1,buf)==n,"unreadable")
    sel = msg(target,0xB0)
    check(0<=sel<=0xffffffff and sel!=0xffffffff,"selection")
    return buf.value,sel&65535,sel>>16


def editors(target):
    result = []
    @callback
    def child(hwnd,_):
        try:
            sub = identity(hwnd)
            if sub[1]==target[1] and sub[3].lower()=="edit" and u.IsWindowVisible(PTR(hwnd)):
                result.append(sub)
        except Exception:
            pass
        return True
    if target[3].lower()=="edit":
        return [target]
    u.EnumChildWindows(PTR(target[0]),child,0)
    return result


def patch(target,skill,value):
    before,start,end = editor(target)
    replacement = {"PRESS_ENTER":"\r\n","PRESS_TAB":"\t","PRESS_BACKSPACE":""}.get(skill,value)
    if skill=="PRESS_BACKSPACE" and start==end:
        start -= 2 if before[:start].endswith("\r\n") else 1
    check(0<=start<=end<=len(before) and len(before.encode("utf-16-le"))==len(before)*2,"selection")
    expected = before[:start]+replacement+before[end:]
    check(expected!=before and len(expected)<=65534,"unchanged")
    return before,start,end,replacement,expected


def insert(target,plan):
    _,start,end,replacement,_ = plan
    msg(target,0xB1,start,PTR(end))
    msg(target,0xC2,1,c.create_unicode_buffer(replacement))


def capture(target,path):
    from PySide6.QtGui import QImage
    hwnd = PTR(target[0])
    rect = w.RECT()
    check(same(target) and u.GetWindowRect(hwnd,c.byref(rect)),"window")
    width,height = rect.right-rect.left,rect.bottom-rect.top
    check(1<=width<=8192 and 1<=height<=8192 and not path.exists(),"dimensions")
    dc = PTR(u.GetDC(hwnd))
    mem = PTR(g.CreateCompatibleDC(dc))
    bmp = PTR(g.CreateCompatibleBitmap(dc,width,height))
    prev = PTR(g.SelectObject(mem,bmp))
    try:
        check(bmp and prev and same(target),"capture")
        if not u.PrintWindow(hwnd,mem,2):
            check(target[1]==os.getpid(),"window_capture_unavailable")
            msg(target,0x0318,mem.value,PTR(0x0004|0x0008))
        g.SelectObject(mem,prev)
        image = QImage.fromHBITMAP(bmp.value)
        check(not image.isNull() and same(target),"image")
        sample = image.scaled(min(width,128),min(height,128))
        check(any(sample.pixel(x,y)!=sample.pixel(0,0) for x in range(sample.width())
                  for y in range(sample.height())),"blank_capture")
        check(image.save(str(path),"PNG"),"image_write")
        return [width,height]
    finally:
        if prev:
            g.SelectObject(mem,prev)
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        u.ReleaseDC(hwnd,dc)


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
    stop = time.monotonic()+seconds
    while True:
        if predicate():
            return True
        if time.monotonic()>=stop:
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
