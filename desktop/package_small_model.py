"""Package precisely the pinned small Vosk data, independently of release ZIPs."""
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modules.desktop_small_vosk import FILES, RESOURCE, verify

if __name__ == "__main__":
    source, output = (Path(arg).resolve() for arg in sys.argv[1:])
    verify(source)
    with ZipFile(output / RESOURCE, "x") as archive:
        for name in sorted(FILES):
            entry = ZipInfo(name)
            archive.writestr(entry, (source / name).read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    print(RESOURCE)

