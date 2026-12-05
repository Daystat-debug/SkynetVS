"""Generate all icon sizes from the same Qt painter used by the window and tray."""
import struct
import sys
from pathlib import Path
from PySide6.QtCore import QByteArray, QBuffer, QIODevice
from PySide6.QtWidgets import QApplication
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modules.desktop_style import mark

def write(path):
    app=QApplication.instance() or QApplication([])
    entries=[]
    blobs=[]
    sizes=(16,20,24,32,40,48,64,128,256)
    offset=6+16*len(sizes)
    for n in sizes:
        data=QByteArray()
        buffer=QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        assert mark(n).save(buffer,"PNG")
        raw=bytes(data)
        entries.append(struct.pack("<BBBBHHII",n%256,n%256,0,0,1,32,len(raw),offset))
        blobs.append(raw)
        offset+=len(raw)
    path.write_bytes(struct.pack("<HHH",0,1,len(sizes))+b"".join(entries+blobs))

if __name__=="__main__":
    write(Path(sys.argv[1]))
