"""Offline Russian Vosk 0.42. Only pinned decoder data enters the lab cache."""
from contextlib import nullcontext
from pathlib import Path
import hashlib
import json
import re
import shutil
import tempfile

from . import profile as _profile
from .profile import check

LAB = _profile.LAB

FILES = json.loads(Path(__file__).with_name("vosk_ru.json").read_bytes())
VERSION = hashlib.sha256(json.dumps(FILES,sort_keys=True,separators=(",",":")).encode()).hexdigest()
TOTAL = sum(v[0] for v in FILES.values())
DIRECTORIES = {p.as_posix() for name in FILES for p in Path(name).parents if p!=Path(".")}


def plain(path):
    check(not path.lstat().st_file_attributes & 1024,"pack_link")
    return path


def local(folder):
    import ctypes
    check(folder.is_absolute() and re.fullmatch("[a-zA-Z]:",folder.drive) and ".." not in folder.parts
          and ctypes.windll.kernel32.GetDriveTypeW(str(folder.anchor))==3,"local_only")
    for p in (*reversed(folder.parents),folder):
        plain(p)
    check(folder.is_dir() and folder.resolve(strict=True)==folder,"pack_folder")


def paths(root):
    for name,(size,digest) in FILES.items():
        path = root
        for part in Path(name).parts:
            path = plain(path/part)
        check(path.is_file() and path.stat().st_nlink==1 and path.stat().st_size==size,"pack_file")
        yield name,path,size,digest


def raise_io(exc):
    raise exc


def transfer(root,output,cancel,progress):
    done = 0
    local(root)
    if output is None:
        for folder,dirs,files in root.walk(on_error=raise_io):
            for name in dirs+files:
                relative = plain(folder/name).relative_to(root).as_posix()
                check(relative in (DIRECTORIES if name in dirs else FILES),"extra_model_file")
    for name,path,size,digest in paths(root):
        total = 0
        checksum = hashlib.sha256()
        if output:
            dest = output/name
            dest.parent.mkdir(parents=True,exist_ok=True)
        with path.open("rb") as src, (dest.open("xb") if output else nullcontext()) as out:
            while True:
                if cancel and cancel.is_set():
                    raise InterruptedError()
                block = src.read(1024**2)
                if not block:
                    break
                total += len(block)
                check(total<=size,"pack_size")
                checksum.update(block)
                if out:
                    out.write(block)
                done += len(block)
                progress(done)
        check(total==size and checksum.hexdigest()==digest,"pack_hash")
    return root


class Pack:
    def __init__(self,stand):
        if _profile.INSTALLED_MODELS_ROOT is not None:
            m_root = _profile.INSTALLED_MODELS_ROOT
            check(m_root.is_absolute() and ".." not in m_root.parts,"pack_stand")
            for p in (*reversed(m_root.parents),m_root):
                if p.exists() or p.is_symlink() or p.is_junction():
                    plain(p)
            self.installed = True
            self.root = m_root
            self.path = self.root/VERSION
        else:
            self.installed = False
            stand = Path(stand)
            allowed = (_profile.LAB,LAB) if _profile.LAB.is_relative_to(LAB) else (_profile.LAB,)
            check(any(r in stand.parents for r in allowed) and ".." not in stand.parts,"pack_stand")
            self.root = stand/"vosk-packs"
            self.path = self.root/VERSION

    def present(self):
        try:
            local(self.path)
            return True
        except (OSError,ValueError):
            return False

    def verify(self,cancel=None,progress=lambda n:None):
        return transfer(self.path,None,cancel,progress)

    def install(self,source,cancel=None,progress=lambda n:None):
        if getattr(self,"installed",False):
            for p in reversed(self.root.parents):
                if p.exists() or p.is_symlink() or p.is_junction():
                    plain(p)
            self.root.parent.mkdir(exist_ok=True)
            local(self.root.parent)
        else:
            local(self.root.parent)
        self.root.mkdir(exist_ok=True)
        local(self.root)
        if self.path.exists():
            return self.verify(cancel,lambda n:progress(n*100//TOTAL))
        local(source)
        check(not self.root.is_relative_to(source) and not source.is_relative_to(self.root),"pack_overlap")
        check(shutil.disk_usage(self.root).free>=TOTAL+1024**3,"pack_space")
        with tempfile.TemporaryDirectory(dir=self.root,prefix="import-") as tmp:
            stage = Path(tmp)/"model"
            stage.mkdir()
            transfer(source,stage,cancel,lambda n:progress(n*50//TOTAL))
            transfer(stage,None,cancel,lambda n:progress(50+n*50//TOTAL))
            if cancel and cancel.is_set():
                raise InterruptedError()
            local(self.root)
            try:
                stage.rename(self.path)  # Windows refuses to replace another installation.
            except FileExistsError:
                return self.verify(cancel)
        return self.path
