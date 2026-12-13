"""Run one lab driver tree on an unselected Windows desktop. No global input."""
import ctypes as c
from ctypes import wintypes as w
import subprocess
import sys
import uuid

from skynet.profile import check

u = c.WinDLL("user32",use_last_error=True)
k = c.WinDLL("kernel32",use_last_error=True)
P = c.c_void_p
for fn in (u.CreateDesktopW,u.GetThreadDesktop,k.CreateJobObjectW):
    fn.restype = P


class Startup(c.Structure):
    _fields_ = [("size",w.DWORD),("reserved",P),("desktop",w.LPWSTR),("title",P),
                ("fields",w.DWORD*8),("show",w.WORD),("count",w.WORD),("data",P),("io",P*3)]


class Process(c.Structure):
    _fields_ = [("process",P),("thread",P),("pid",w.DWORD),("tid",w.DWORD)]


class Limits(c.Structure):
    _fields_ = [("time",c.c_int64*2),("flags",w.DWORD),("minimum",P),("maximum",P),
                ("active",w.DWORD),("affinity",P),("priority",w.DWORD),("schedule",w.DWORD),
                ("io",c.c_uint64*6),("memory",P*4)]


def desktop(tid):
    handle = u.GetThreadDesktop(tid)
    buf = c.create_unicode_buffer(256)
    n = w.DWORD()
    check(handle and u.GetUserObjectInformationW(P(handle),2,buf,c.sizeof(buf),c.byref(n)),"desktop")
    return buf.value


def private(name):
    check(len(name)==38 and name.startswith("SvLab_") and
          desktop(k.GetCurrentThreadId())==name,"driver isolation")


def launch(name,args,job=None):
    info = Startup(size=c.sizeof(Startup),desktop=name)
    child = Process()
    line = c.create_unicode_buffer(subprocess.list2cmdline(args))
    check(k.CreateProcessW(str(args[0]),line,None,None,False,0x08000004,None,None,
                           c.byref(info),c.byref(child)),"private launch")
    try:
        if job:
            check(k.AssignProcessToJobObject(P(job),P(child.process)),"containment")
        check(k.ResumeThread(P(child.thread))==1,"start")
        return child
    except BaseException:
        k.TerminateProcess(P(child.process),1)  # still suspended
        k.CloseHandle(P(child.process))
        raise
    finally:
        k.CloseHandle(P(child.thread))


def finish(child,seconds):
    handle = P(child.process)
    try:
        code = w.DWORD()
        check(k.WaitForSingleObject(handle,seconds*1000)==0 and
              k.GetExitCodeProcess(handle,c.byref(code)) and code.value==0,"child exit")
    finally:
        k.CloseHandle(handle)


def run_private(script,args):
    name = "SvLab_"+uuid.uuid4().hex
    screen = u.CreateDesktopW(name,None,None,0,0x00cf,None)
    check(screen,"private desktop")
    try:
        job = k.CreateJobObjectW(None,None)
        check(job,"job")
        try:
            limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            check(k.SetInformationJobObject(P(job),9,c.byref(limits),c.sizeof(limits)),"job limits")
            child = launch(name,[sys.executable,"-I","-B","-X","utf8",script,"driver",name,*args],job)
            finish(child,160)
        finally:
            k.CloseHandle(P(job))
    finally:
        check(u.CloseDesktop(P(screen)),"desktop cleanup")
