"""Only immediate children of the Windows Recycle Bin. No path or empty-all operation."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256

import comtypes as com

from . import win32 as win
from .profile import check

BIN = com.GUID("{B7534046-3ECB-4C18-BE4E-64CD4CB7D6AC}")
ENUM = com.GUID("{94F60519-2850-4924-AA5A-D15E84868039}")
OPERATION = com.GUID("{3AD05575-8857-4850-9277-11B85BDB8E09}")
LIMIT = 4096
PTR = c.c_void_p
GUID_REF = c.POINTER(com.GUID)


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


class Receipts(com.COMObject):
    """Observe actual per-item results, including the case where the bin is empty for another reason."""
    _com_interfaces_ = [Sink]

    def __init__(self,expected,identify,valid):
        super().__init__()
        self.expected = frozenset(expected)
        self.identify,self.valid = identify,valid
        self.started,self.done = set(),set()
        self.failed = False

    def abort(self):
        self.failed = True
        return -2147467260  # E_ABORT

    def PreDeleteItem(self,this,flags,item):
        try:
            identity = self.identify(item)
            if (self.failed or identity not in self.expected or identity in self.started or not self.valid()):
                return self.abort()
            self.started.add(identity)
            return 0
        except Exception:
            return self.abort()

    def PostDeleteItem(self,this,flags,item,status,created):
        try:
            identity = self.identify(item)
            if self.failed or status or created or identity not in self.started or identity in self.done:
                return self.abort()
            self.done.add(identity)
            return 0
        except Exception:
            return self.abort()

    def StartOperations(self,this):
        return 0

    def FinishOperations(self,this,status):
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


def operation():
    batch = com.CoCreateInstance(OPERATION,interface=Operation,clsctx=com.CLSCTX_INPROC_SERVER)
    # FOF_NO_CONNECTED_ELEMENTS | FOF_WANTNUKEWARNING. No automatic Yes, no elevation request.
    check(batch.SetOperationFlags(0x2000|0x4000)==0,"recycle_bin")
    return batch


def root():
    folder = c.POINTER(Item)()
    check(win.shell.SHGetKnownFolderItem(c.byref(BIN),0,None,c.byref(Item._iid_),c.byref(folder))==0
          and folder,"recycle_bin")
    return folder


@contextmanager
def pidl(item):
    value = PTR()
    check(win.shell.SHGetIDListFromObject(item,c.byref(value))==0 and value,"recycle_bin")
    try:
        yield value
    finally:
        c.windll.ole32.CoTaskMemFree(value)


def key(parent,item):
    with pidl(item) as child:
        check(win.shell.ILIsParent(parent,child,True),"recycle_bin")
        size = win.shell.ILGetSize(child)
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
    before = win.recycle_state()
    if ergonomic:
        check(before[1]>=0 and before[0]>=0,"bin_limit")
    else:
        check(0<=before[1]<=LIMIT and before[0]>=0,"bin_limit")
    items = children(root())
    after = win.recycle_state()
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


def enqueue(items,owner,receipts):
    batch = operation()
    sink = receipts.QueryInterface(Sink)
    check(owner and win.u.IsWindow(PTR(owner)) and batch.SetOwnerWindow(owner)==0,"recycle_bin")
    with pidl(root()) as parent:
        for identity,item in items.items():
            check(key(parent,item)==identity and batch.DeleteItem(item,sink)==0,"recycle_bin")
    return batch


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
        count_line = (
            f"Объектов — {len(keys)} (включая вложенные — {total_count}). Объём по данным Windows — {size} байт.\n"
            if self.ergonomic and total_count>len(keys)
            else f"Объектов — {len(keys)}. Объём по данным Windows — {size} байт.\n"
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
        receipts = Receipts(items,identify,valid)
        batch = enqueue(items,owner,receipts)
        # DeleteItem only stages. Reacquire independently after staging and before the sole call.
        check(self.fresh() and authorized(),"stale_target")
        self.sent = True
        status = batch.PerformOperations()
        aborted = w.BOOL(True)
        observed = batch.GetAnyOperationsAborted(c.byref(aborted))
        self.completed = status==0 and observed==0 and not aborted.value and receipts.verified()

    def verify(self):
        if not self.completed:
            return False
        empty_state = (0,0,()) if self.ergonomic else (0,())
        expected = (*self.before[:2],empty_state)
        for _ in range(2):
            if self.read()[0]!=expected:
                return False
        return True
