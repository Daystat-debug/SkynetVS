"""Stage only the approved components from a pinned, offline release archive."""
from pathlib import Path
import json
import shutil
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from vault import DESKTOP,PIN,STORE,ROOT,LAB,freeze,sha,tree,verified


def prepare(dst):
    if dst.resolve()!=dst or not dst.is_relative_to(LAB) or dst.exists() or sha(DESKTOP)!=PIN:
        raise ValueError("use a new absolute directory under D:/SkynetVS-Lab and the original 0.8.9 archive")
    dst.mkdir()
    with zipfile.ZipFile(DESKTOP) as z:
        prefix = "SkynetVS/_internal/"
        for item in z.namelist():
            if item.endswith("/") or not (item.startswith(prefix+"cognitive/") or item==prefix+"recorder.exe"):
                continue
            path = dst/item.removeprefix(prefix)
            if path.resolve()!=path or not path.is_relative_to(dst):
                raise ValueError("asset path")
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as f:
                f.write(z.read(item))
    index = json.loads((ROOT/"src/skynet/resources.json").read_bytes())
    for name in ("nlu","small","piper"):
        meta = index[name]
        source = verified(STORE,meta)
        dest = dst/meta["path"]
        if source.is_dir():
            shutil.copytree(source,dest)
        else:
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,dest)
    from media import inspector
    inspector(dst)
    for name,meta in index.items():
        if name!="large":
            print(name,verified(dst,meta).name)


if __name__=="__main__":
    dest = Path(sys.argv[1])
    if sys.argv[2:]==["large"]:
        if dest.resolve()!=dest or not dest.is_relative_to(LAB) or not dest.is_dir():
            raise ValueError("prepare the D stand first")
        info = json.loads((ROOT/"src/skynet/resources.json").read_bytes())["large"]
        src = verified(STORE,info)
        if shutil.disk_usage(dest).free<5*1024**3:
            raise OSError("need 5 GiB free on D:")
        shutil.copytree(src,dest/info["path"])
        print(verified(dest,info))
    else:
        prepare(dest)
