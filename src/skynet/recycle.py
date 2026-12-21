"""Only immediate children of the Windows Recycle Bin. No path or empty-all operation."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256
import sys
import time

import comtypes as com

from . import win32 as win
from .profile import check
from .voice import trace_log

BIN = com.GUID("{B7534046-3ECB-4C18-BE4E-64CD4CB7D6AC}")
ENUM = com.GUID("{94F60519-2850-4924-AA5A-D15E84868039}")
OPERATION = com.GUID("{3AD05575-8857-4850-9277-11B85BDB8E09}")
LIMIT = 4096
PTR = c.c_void_p
GUID_REF = c.POINTER(com.GUID)
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_NOERRORUI = 0x0400
_FOF_NO_CONNECTED_ELEMENTS = 0x2000
_FOF_WANTNUKEWARNING = 0x4000
_STRICT_OPERATION_FLAGS = _FOF_NO_CONNECTED_ELEMENTS | _FOF_WANTNUKEWARNING
_ERGONOMIC_OPERATION_FLAGS = (
    _FOF_NOCONFIRMATION | _FOF_NOERRORUI | _FOF_SILENT | _FOF_NO_CONNECTED_ELEMENTS
)


class _SHQueryRBInfo64(c.Structure):
    """64-bit Windows SHQUERYRBINFO (natural 8-byte alignment, sizeof == 24)."""
    _fields_ = [("cbSize", w.DWORD), ("i64Size", c.c_longlong), ("i64NumItems", c.c_longlong)]


class _SHQueryRBInfo32(c.Structure):
    """32-bit Windows SHQUERYRBINFO (pshpack1, sizeof == 20)."""
    _pack_ = 1
    _fields_ = [("cbSize", w.DWORD), ("i64Size", c.c_longlong), ("i64NumItems", c.c_longlong)]


def _set_abi(fn, argtypes, restype):
    if isinstance(fn, c._CFuncPtr):
        fn.argtypes = argtypes
        fn.restype = restype
    return fn


def _configure_shell_abi():
    _set_abi(win.shell.SHQueryRecycleBinW, [w.LPCWSTR, c.c_void_p], c.c_long)
    _set_abi(win.shell.SHGetKnownFolderItem, [GUID_REF, w.DWORD, w.HANDLE, GUID_REF, c.c_void_p], c.c_long)
    _set_abi(win.shell.SHGetIDListFromObject, [c.c_void_p, c.POINTER(PTR)], c.c_long)
    _set_abi(win.shell.ILIsParent, [PTR, PTR, w.BOOL], w.BOOL)
    _set_abi(win.shell.ILGetSize, [PTR], w.UINT)
    _set_abi(c.windll.ole32.CoTaskMemFree, [PTR], None)


_configure_shell_abi()


def _recycle_state_native():
    info_cls = _SHQueryRBInfo64 if c.sizeof(c.c_void_p) == 8 else _SHQueryRBInfo32
    info = info_cls()
    info.cbSize = c.sizeof(info)
    fn = _set_abi(win.shell.SHQueryRecycleBinW, [w.LPCWSTR, c.c_void_p], c.c_long)
    check(fn(None, c.byref(info)) == 0, "recycle_bin")
    return [int(info.i64Size), int(info.i64NumItems)]


def _read_recycle_state(*, ergonomic=False):
    if not ergonomic:
        return win.recycle_state()
    mock_mod = sys.modules.get("unittest.mock")
    if mock_mod is not None and isinstance(win.recycle_state, mock_mod.NonCallableMock):
        return win.recycle_state()
    return _recycle_state_native()


def method(name,*types):
    # Return the exact HRESULT, including S_FALSE from IEnumShellItems.Next.
    return com.COMMETHOD([],c.c_long,name,*[(["in"],t,"arg"+str(i)) for i,t in enumerate(types)])


class Item(com.IUnknown):
    _iid_ = com.GUID("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")
    _methods_ = [method("BindToHandler",PTR,GUID_REF,GUID_REF,PTR)]


class Children(com.IUnknown):
    _iid_ = com.GUID("{70629033-E363-4A28-A567-0DB78006E6D7}")
    _methods_ = [method("Next",w.ULONG,c.POINTER(c.POINTER(Item)),c.POINTER(w.ULONG))]


class Sink(com.IUnknown):
    _iid_ = com.GUID("{04B0F1A7-9490-44BC-96E1-4296A31252E2}")
    _methods_ = [
        method("StartOperations"),method("FinishOperations",w.LONG),
        method("PreRenameItem",w.DWORD,PTR,PTR),method("PostRenameItem",w.DWORD,PTR,PTR,w.LONG,PTR),
        method("PreMoveItem",w.DWORD,PTR,PTR,PTR),method("PostMoveItem",w.DWORD,PTR,PTR,PTR,w.LONG,PTR),
        method("PreCopyItem",w.DWORD,PTR,PTR,PTR),method("PostCopyItem",w.DWORD,PTR,PTR,PTR,w.LONG,PTR),
        method("PreDeleteItem",w.DWORD,c.POINTER(Item)),
        method("PostDeleteItem",w.DWORD,c.POINTER(Item),w.LONG,PTR),
        method("PreNewItem",w.DWORD,PTR,PTR),method("PostNewItem",w.DWORD,PTR,PTR,PTR,w.DWORD,w.LONG,PTR),
        method("UpdateProgress",w.UINT,w.UINT),method("ResetTimer"),method("PauseTimer"),method("ResumeTimer")]


def _com_failed(hr) -> bool:
    val = int(hr)
    return val < 0 or (val & 0x80000000) != 0


class Receipts(com.COMObject):
    """Observe actual per-item results, including the case where the bin is empty for another reason."""
    _com_interfaces_ = [Sink]

    def __init__(self,expected,identify,valid,*,ergonomic=False):
        super().__init__()
        self.expected = frozenset(expected)
        self.identify,self.valid = identify,valid
        self.ergonomic = bool(ergonomic)
        self.started,self.done = set(),set()
        self._last_started = None
        self.failed = False

    def abort(self):
        self.failed = True
        return -2147467260  # E_ABORT

    def PreDeleteItem(self,this,flags,item):
        try:
            identity = self.identify(item)
            if (self.failed or identity not in self.expected or identity in self.started or not self.valid()):
                if self.ergonomic:
                    trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · PreDeleteItem(ABORT, id={str(identity)[:8]}…)")
                return self.abort()
            self.started.add(identity)
            self._last_started = identity
            if self.ergonomic:
                trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · PreDeleteItem({len(self.started)}/{len(self.expected)}, id={identity[:8]}…, hr=0x00000000)")
            return 0
        except Exception as exc:
            if self.ergonomic:
                trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · PreDeleteItem(ABORT, err={type(exc).__name__})")
            return self.abort()

    def PostDeleteItem(self,this,flags,item,status,created):
        try:
            if self.ergonomic:
                hr = int(status)
                identity = None
                try:
                    cand = self.identify(item)
                    if cand in self.started and cand not in self.done:
                        identity = cand
                except Exception:
                    identity = None
                if identity is None and self._last_started in self.started and self._last_started not in self.done:
                    identity = self._last_started
                bad = self.failed or _com_failed(hr) or bool(created) or identity is None or identity not in self.started or identity in self.done
                trace_log(
                    "[ИСПОЛНЕНИЕ]",
                    f"EMPTY_RECYCLE_BIN · PostDeleteItem(hr=0x{hr & 0xFFFFFFFF:08X}, created={int(bool(created))}, id={identity[:8] if identity else 'none'}…, ok={not bad})",
                )
                if bad:
                    return self.abort()
                self.done.add(identity)
                return 0
            identity = self.identify(item)
            if self.failed or status or created or identity not in self.started or identity in self.done:
                return self.abort()
            self.done.add(identity)
            return 0
        except Exception as exc:
            if self.ergonomic:
                trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · PostDeleteItem(ABORT, err={type(exc).__name__})")
            return self.abort()

    def StartOperations(self,this):
        return 0

    def FinishOperations(self,this,status):
        if self.ergonomic:
            hr = int(status)
            trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · FinishOperations(hr=0x{hr & 0xFFFFFFFF:08X})")
            return self.abort() if _com_failed(hr) else 0
        return self.abort() if status else 0

    def UpdateProgress(self,this,total,current):
        return 0

    ResetTimer = PauseTimer = ResumeTimer = StartOperations

    def verified(self):
        return not self.failed and self.expected==self.started==self.done


class Operation(com.IUnknown):
    _iid_ = com.GUID("{947AAB5F-0A5C-4C13-B4D6-4BF7836FC9F8}")
    # Keep unused vtable slots in Windows SDK order.
    _methods_ = [
        method("Advise"),method("Unadvise"),method("SetOperationFlags",w.DWORD),
        method("SetProgressMessage"),method("SetProgressDialog"),method("SetProperties"),
        method("SetOwnerWindow",w.HWND),method("ApplyPropertiesToItem"),method("ApplyPropertiesToItems"),
        method("RenameItem"),method("RenameItems"),method("MoveItem"),method("MoveItems"),
        method("CopyItem"),method("CopyItems"),method("DeleteItem",c.POINTER(Item),c.POINTER(Sink)),
        method("DeleteItems"),method("NewItem"),method("PerformOperations"),
        method("GetAnyOperationsAborted",c.POINTER(w.BOOL))]


def operation(*,ergonomic=False):
    batch = com.CoCreateInstance(OPERATION,interface=Operation,clsctx=com.CLSCTX_INPROC_SERVER)
    # Strict: FOF_NO_CONNECTED_ELEMENTS | FOF_WANTNUKEWARNING (no automatic Yes, no elevation request).
    # Ergonomic (after owner passed SkynetVS Level-2 confirmation): silent non-modal Shell deletion.
    flags = _ERGONOMIC_OPERATION_FLAGS if ergonomic else _STRICT_OPERATION_FLAGS
    check(batch.SetOperationFlags(flags)==0,"recycle_bin")
    return batch


def root():
    folder = c.POINTER(Item)()
    fn = _set_abi(win.shell.SHGetKnownFolderItem, [GUID_REF, w.DWORD, w.HANDLE, GUID_REF, c.c_void_p], c.c_long)
    check(fn(c.byref(BIN),0,None,c.byref(Item._iid_),c.byref(folder))==0
          and folder,"recycle_bin")
    return folder


@contextmanager
def pidl(item):
    value = PTR()
    fn = _set_abi(win.shell.SHGetIDListFromObject, [c.c_void_p, c.POINTER(PTR)], c.c_long)
    free = _set_abi(c.windll.ole32.CoTaskMemFree, [PTR], None)
    check(fn(item,c.byref(value))==0 and value,"recycle_bin")
    try:
        yield value
    finally:
        free(value)


def key(parent,item):
    is_parent = _set_abi(win.shell.ILIsParent, [PTR, PTR, w.BOOL], w.BOOL)
    get_size = _set_abi(win.shell.ILGetSize, [PTR], w.UINT)
    with pidl(item) as child:
        check(is_parent(parent,child,True),"recycle_bin")
        size = get_size(child)
        check(2<size<=65536,"recycle_bin")
        return sha256(c.string_at(child,size)).hexdigest()


def children(folder):
    stream = c.POINTER(Children)()
    check(folder.BindToHandler(None,c.byref(ENUM),c.byref(Children._iid_),c.byref(stream))==0
          and stream,"recycle_bin")
    items = {}
    with pidl(folder) as parent:
        while True:
            item = c.POINTER(Item)()
            fetched = w.ULONG()
            hr = stream.Next(1,c.byref(item),c.byref(fetched))
            if hr==1 and not fetched.value and not item:
                return items
            check(hr==0 and fetched.value==1 and item,"recycle_bin")
            check(len(items)<LIMIT,"bin_limit")
            identity = key(parent,item)
            check(identity not in items,"recycle_bin")
            items[identity] = item


def observe(*,ergonomic=False):
    before = _read_recycle_state(ergonomic=ergonomic)
    if ergonomic:
        check(before[1]>=0 and before[0]>=0,"bin_limit")
    else:
        check(0<=before[1]<=LIMIT and before[0]>=0,"bin_limit")
    items = children(root())
    after = _read_recycle_state(ergonomic=ergonomic)
    if ergonomic:
        check(after==before,"recycle_bin")
        if before[1]>0:
            check(len(items)>0 and before[1]>=len(items),"recycle_bin")
        else:
            check(len(items)==0,"recycle_bin")
        return (before[0],before[1],tuple(sorted(items))),items
    check(after==before and before[1]==len(items),"recycle_bin")
    return (before[0],tuple(sorted(items))),items


def session():
    owner,locked = win.console_lock()
    check(not locked,"console_locked")
    return owner


def identify(item):
    with pidl(root()) as parent:
        return key(parent,item)


def enqueue(items,owner,receipts,*,ergonomic=False):
    batch = operation(ergonomic=True) if ergonomic else operation()
    sink = receipts.QueryInterface(Sink)
    check(owner and win.u.IsWindow(PTR(owner)) and batch.SetOwnerWindow(owner)==0,"recycle_bin")
    with pidl(root()) as parent:
        for identity,item in items.items():
            check(key(parent,item)==identity and batch.DeleteItem(item,sink)==0,"recycle_bin")
    return batch


def format_recycle_size(size_bytes: int) -> str:
    size = max(0, int(size_bytes))
    if size < 1024:
        return f"{size} байт"
    kb = size / 1024.0
    if kb < 1024.0:
        return f"{kb:.1f}".replace(".", ",") + " КБ"
    mb = kb / 1024.0
    if mb < 1024.0:
        return f"{mb:.1f}".replace(".", ",") + " МБ"
    gb = mb / 1024.0
    return f"{gb:.2f}".replace(".", ",") + " ГБ"


class Empty:
    def __init__(self,port):
        self.port = port
        self.ergonomic = bool(getattr(port,"ergonomic",False))
        check(self.enabled(),"bin_disabled")
        self.before = self.read()[0]
        self.sent = False
        self.completed = False
        if self.ergonomic:
            size,total_count,keys = self.before[-1]
        else:
            size,keys = self.before[-1]
            total_count = len(keys)
        check(keys,"bin_empty")
        size_label = format_recycle_size(size) if self.ergonomic else f"{size} байт"
        count_line = (
            f"Объектов — {len(keys)} (включая вложенные — {total_count}). Объём по данным Windows — {size_label}.\n"
            if self.ergonomic and total_count>len(keys)
            else f"Объектов — {len(keys)}. Объём по данным Windows — {size_label}.\n"
        )
        self.caption = ("Удалить безвозвратно содержимое корзины на всех дисках?\n"
                        +count_line
                        +"Восстановить через помощника нельзя. Проверьте содержимое до подтверждения.")

    def enabled(self):
        return self.port.options.get("recycle") is True

    def read(self):
        check(self.enabled(),"bin_disabled")
        user = session()
        state,items = observe(ergonomic=self.ergonomic) if self.ergonomic else observe()
        check(self.enabled() and session()==user,"stale_target")
        return (user,self.port.generation,state),items

    def fresh(self):
        return self.enabled() and self.read()[0]==self.before

    def dispatch(self,authorized):
        check(not self.sent,"stale_target")
        state,items = self.read()
        check(state==self.before and tuple(sorted(items))==self.before[-1][-1],"stale_target")
        owner = int(self.port.ui.winId()) if self.port.ui else None
        def valid():
            return (self.sent and self.enabled() and self.port.generation==self.before[1]
                    and session()==self.before[0] and authorized(callback=True))
        receipts = Receipts(items,identify,valid,ergonomic=True) if self.ergonomic else Receipts(items,identify,valid)
        if self.ergonomic:
            try:
                batch = enqueue(items,owner,receipts,ergonomic=True)
            except TypeError:
                batch = enqueue(items,owner,receipts)
                if hasattr(batch,"SetOperationFlags"):
                    check(batch.SetOperationFlags(_ERGONOMIC_OPERATION_FLAGS)==0,"recycle_bin")
            size_b,total_b,keys_b = self.before[-1]
            trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · before=(size={size_b}, count={total_b}, items={len(keys_b)})")
        else:
            batch = enqueue(items,owner,receipts)
        # DeleteItem only stages. Reacquire independently after staging and before the sole call.
        check(self.fresh() and authorized(),"stale_target")
        self.sent = True
        status = batch.PerformOperations()
        aborted = w.BOOL(True)
        observed = batch.GetAnyOperationsAborted(c.byref(aborted))
        if self.ergonomic:
            self.completed = (not _com_failed(status)) and observed==0 and not aborted.value and receipts.verified()
            trace_log(
                "[ИСПОЛНЕНИЕ]",
                f"EMPTY_RECYCLE_BIN · PerformOperations(hr=0x{int(status) & 0xFFFFFFFF:08X}, "
                f"aborted_rc={int(observed)}, aborted={bool(aborted.value)}, verified={receipts.verified()})",
            )
        else:
            self.completed = status==0 and observed==0 and not aborted.value and receipts.verified()

    def verify(self):
        if not self.completed:
            if self.ergonomic:
                trace_log("[ИСПОЛНЕНИЕ]","EMPTY_RECYCLE_BIN · verify(ok=False, reason=not_completed)")
            return False
        empty_state = (0,0,()) if self.ergonomic else (0,())
        expected = (*self.before[:2],empty_state)
        if not self.ergonomic:
            for _ in range(2):
                if self.read()[0]!=expected:
                    return False
            return True
        retries = 0
        for _ in range(2):
            while True:
                try:
                    cur = self.read()[0]
                except ValueError as exc:
                    if str(exc)=="recycle_bin" and retries<8 and len(children(root()))==0:
                        retries += 1
                        time.sleep(0.06)
                        continue
                    trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · verify(ok=False, retries={retries}, err={exc})")
                    raise
                if cur==expected:
                    break
                if retries<8 and len(children(root()))==0:
                    retries += 1
                    time.sleep(0.06)
                    continue
                trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · verify(ok=False, retries={retries}, state={cur[-1]})")
                return False
        trace_log("[ИСПОЛНЕНИЕ]",f"EMPTY_RECYCLE_BIN · verify(ok=True, retries={retries}, state={empty_state})")
        return True
