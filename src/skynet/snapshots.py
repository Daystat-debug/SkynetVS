"""One explicit region, one acquisition, one verified PNG in the active lab profile."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256
import os

from . import profile as _profile
from . import win32 as win
from .profile import check,token

LABEL = {"window":"Выбранное окно","primary":"Основной экран","all":"Все экраны"}


class _Info(c.Structure):
    _fields_ = [("size",w.DWORD),("area",w.RECT),("work",w.RECT),
                ("flags",w.DWORD),("name",w.WCHAR*32)]


class _Device(c.Structure):
    _fields_ = [("size",w.DWORD),("name",w.WCHAR*32),("description",w.WCHAR*128),
                ("flags",w.DWORD),("interface",w.WCHAR*128),("key",w.WCHAR*128)]


@contextmanager
def physical():
    set_dpi = win.u.SetThreadDpiAwarenessContext
    set_dpi.restype = win.PTR
    old = set_dpi(win.PTR(-4))
    check(old,"display_layout")
    try:
        yield
    finally:
        check(set_dpi(win.PTR(old)),"display_layout")


def layout():
    rows = []
    @c.WINFUNCTYPE(w.BOOL,w.HANDLE,w.HDC,c.POINTER(w.RECT),w.LPARAM)
    def visit(handle,dc,rect,param):
        info = _Info(c.sizeof(_Info))
        if not win.u.GetMonitorInfoW(win.PTR(handle),c.byref(info)):
            return False
        ids = []
        device = _Device(c.sizeof(_Device))
        index = 0
        while win.u.EnumDisplayDevicesW(info.name,index,c.byref(device),1):
            if device.flags & 1 and device.interface:
                ids.append(sha256(device.interface.encode()).hexdigest())
            index += 1
        if not ids:
            return False
        r = info.area
        rows.append((handle,info.name,tuple(sorted(ids)),bool(info.flags&1),
                     (r.left,r.top,r.right,r.bottom)))
        return True
    with physical():
        check(win.u.EnumDisplayMonitors(None,None,visit,0) and rows,"display_layout")
    return tuple(sorted(rows))


def region(monitors,mode):
    check(mode in ("primary","all") and sum(row[3] for row in monitors)==1,"display_layout")
    boxes = []
    for *_,primary,(x,y,r,b) in monitors:
        check(r>x and b>y and all(r<=l or x>=right or b<=t or y>=bottom
              for l,t,right,bottom in boxes),"display_layout")
        boxes.append((x,y,r,b))
    if mode=="primary":
        boxes = [row[4] for row in monitors if row[3]]
    left,top,right,bottom = zip(*boxes)
    x,y = min(left),min(top)
    width,height = max(right)-x,max(bottom)-y
    check(width<=32768 and height<=32768 and width*height<=67108864,"display_layout")
    return (x,y,width,height),tuple(boxes)


def read_pixels(area,boxes,ready):
    x,y,width,height = area
    def draw(dc,mem):
        # The destination starts black. Never copy pixels outside selected rectangles.
        for l,t,r,b in boxes:
            check(ready(),"stale_target")
            check(win.g.BitBlt(mem,l-x,t-y,r-l,b-t,dc,l,t,0x40CC0020),"capture")
    with physical():
        return win.bitmap(None,width,height,draw)


def identity(path):
    info = path.lstat()
    check(info.st_ino and info.st_nlink==1 and not info.st_file_attributes&0x400
          and path.resolve(strict=True)==path and path.is_file(),"image_write")
    return info.st_dev,info.st_ino


def folder(path):
    info = path.lstat()
    check(_profile.LAB in path.parents and info.st_ino and path.is_dir() and
          not info.st_file_attributes&0x400 and path.resolve(strict=True)==path,"image_write")
    return info.st_dev,info.st_ino


def encode(image):
    from PySide6.QtCore import QBuffer,QIODevice
    from PySide6.QtGui import QImage
    sample = image.scaled(min(image.width(),128),min(image.height(),128))
    check(any(sample.pixel(x,y)!=sample.pixel(0,0) for x in range(sample.width())
              for y in range(sample.height())),"blank_capture")
    buffer = QBuffer()
    check(buffer.open(QIODevice.WriteOnly) and image.save(buffer,"PNG"),"image_write")
    data = bytes(buffer.data())
    check(QImage.fromData(data,"PNG").convertToFormat(QImage.Format_RGB32)==image,"image_write")
    return data


class Snapshot:
    def __init__(self,port,mode,dest):
        self.port,self.mode,self.dest = port,mode,dest
        self.receipt = None
        check(mode in LABEL and not os.path.lexists(dest),"image_write")
        self.state = self.observe()
        target = self.state[-1]
        if mode=="window":
            detail = target[1]
        else:
            (x,y,width,height),boxes = region(target,mode)
            detail = f"{width} × {height} · дисплеев {len(boxes)}. В кадр попадут видимые окна и уведомления."
        self.caption = f"{LABEL[mode]} · {detail}\nPNG в папке профиля · {dest.name}"

    def observe(self):
        p = self.port
        check(self.mode=="window" or p.screens,"screens_disabled")
        session,locked = win.console_lock()
        check(not locked,"console_locked")
        if self.mode=="window":
            window = p.window()
            target = window,p.caption(window)
        else:
            target = layout()
        return self.mode,p.generation,session,folder(self.dest.parent),target

    def fresh(self):
        return not os.path.lexists(self.dest) and self.observe()==self.state

    def apply(self):
        check(self.fresh(),"stale_target")
        target = self.state[-1]
        if self.mode=="window":
            image = win.capture_window(target[0])
        else:
            area,boxes = region(target,self.mode)
            image = read_pixels(area,boxes,self.fresh)
            check((image.width(),image.height())==area[2:],"dimensions")
        check(self.fresh() and not image.isNull(),"capture")
        data = encode(image)
        signature = sha256(data).digest()
        check(self.fresh(),"stale_target")
        part = self.dest.with_name(token()+".part")
        file_id = None
        try:
            with part.open("xb") as stream:
                file_id = identity(part)
                check(stream.write(data)==len(data),"image_write")
                stream.flush()
                os.fsync(stream.fileno())
            check(self.fresh() and identity(part)==file_id,"stale_target")
            os.rename(part,self.dest)  # Windows refuses replacement.
            self.receipt = file_id,len(data),signature
        finally:
            if file_id and os.path.lexists(part) and identity(part)==file_id:
                part.unlink()

    def verify(self):
        from PySide6.QtGui import QImage
        file_id,size,signature = self.receipt
        path = self.dest
        if self.observe()!=self.state or identity(path)!=file_id or path.stat().st_size!=size:
            return False
        with path.open("rb") as stream:
            data = stream.read(size+1)
        return (sha256(data).digest()==signature and not QImage.fromData(data,"PNG").isNull()
                and identity(path)==file_id and path.stat().st_size==size)
