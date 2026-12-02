"""Compare every native icon PNG with a render from the actual Qt window/tray icon factory."""
import hashlib, json, struct, sys
from pathlib import Path
import pefile
from PySide6.QtCore import QBuffer,QByteArray,QIODevice,QSize
from PySide6.QtWidgets import QApplication
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from modules.desktop_style import app_icon

def run(exe):
    pe=pefile.PE(str(exe))
    ids={entry.id:entry for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries}
    def raw(entry):
        info=entry.directory.entries[0].data.struct
        return pe.get_data(info.OffsetToData,info.Size)
    images={e.id:raw(e) for e in ids[3].directory.entries}
    group=raw(ids[14].directory.entries[0])
    count=struct.unpack_from("<H",group,4)[0]
    icon=app_icon()
    observed=[]
    for i in range(count):
        w,h,_,_,_,_,size,key=struct.unpack_from("<BBBBHHIH",group,6+i*14)
        length=w or 256
        assert length==(h or 256)
        data=QByteArray()
        buf=QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        assert icon.pixmap(QSize(length,length),1.0).save(buf,"PNG")
        native=images[key]
        assert native==bytes(data) and len(native)==size
        observed.append(length)
    assert sorted(observed)==[16,20,24,32,40,48,64,128,256]
    return dict(exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),identical_native_and_qt_sizes=sorted(observed))
if __name__=="__main__":
    app=QApplication([])
    Path(sys.argv[3]).write_text(json.dumps(run(Path(sys.argv[2])),indent=2),"utf8")