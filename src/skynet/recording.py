"""Capture language, inspection and file boundaries. No authority to launch a recorder."""
import ctypes
import hashlib
import threading
import time
import os
import json
import subprocess
import re
import shutil
from . import profile as _profile
from .assets import sha
from .profile import check,token
from .kernel.coordinator import digest
from .intents import Intent


# A capture needs an imperative and a complete typed object. Neither statistical
# fallback nor a bare mention can choose an input. An explicit source is restrictive.
BEGIN = {"начни","начинай","включи","включай","запусти"}
FINISH = {"останови","прекрати","закончи","выключи","заверши"}
SOUND = {"без звука":"silent","с микрофоном":"mic","с системным звуком":"loopback",
         "с микрофоном и системным звуком":"both","с системным звуком и микрофоном":"both"}


def object_type(subject,verb_form):
    if verb_form:
        if re.fullmatch(r"(?:экран(?: компьютера)?|рабочий стол|видео с (?:экрана|рабочего стола)"
                        r"|(?:происходящее|мою работу) на экране)",subject):
            return "screen",""
        if subject in ("аудио","только аудио","звук","наш разговор","нашу беседу"):
            return "audio",""
        if subject in ("голос","мой голос","звук с микрофона"):
            return "audio","mic"
        if subject in ("системный звук","звук с аудиовыхода"):
            return "audio","loopback"
    else:
        if subject=="видеозапись" or re.fullmatch(
                r"(?:видео)?(?:запись|захват)(?: видео)? (?:с )?(?:экрана(?: компьютера)?|рабочего стола)",subject):
            return "screen",""
        if subject=="аудиозапись":
            return "audio",""
        if m:=re.fullmatch(r"(?:аудио)?запись (.+)",subject):
            if m[1] in ("звука","разговора","беседы","нашей беседы","нашего разговора"):
                return "audio",""
            if m[1] in ("голоса","с микрофона","звука с микрофона"):
                return "audio","mic"
            if m[1] in ("системного звука","с аудиовыхода","звукового выхода"):
                return "audio","loopback"


def request(s):
    verb,_,subject = s.removeprefix("сейчас ").partition(" ")
    if verb not in BEGIN|FINISH|{"запиши","записывай","сними"}:
        return None
    subject = subject.removeprefix("пожалуйста ")
    stop = verb in FINISH
    verbal = verb in ("запиши","записывай")
    if stop:
        subject = subject.removeprefix("текущую ")
        if subject=="запись":
            return Intent("STOP_RECORDING")
    if verb=="сними":
        if not subject.startswith("на видео "):
            return None
        verbal,subject = True,subject.removeprefix("на видео ")
    if (verb in ("начни","начинай") or stop) and subject.startswith("записывать "):
        verbal,subject = True,subject.removeprefix("записывать ")
    source = ""
    if not stop:
        for ending,mode in SOUND.items():
            if subject.endswith(" "+ending):
                source,subject = mode,subject.removesuffix(" "+ending)
                break
    item = object_type(subject,verbal)
    if not item:
        return None
    media,device = item
    if verb=="сними" and media!="screen":
        return None
    if stop:
        return Intent("STOP_RECORDING",media)
    if media=="screen":
        return Intent("START_SCREEN_RECORDING",source)
    if source=="silent" or (device and source and device!=source):
        return Intent("DENY")
    return Intent("START_AUDIO_RECORDING",device or source)


def inputs(screen,source,mic,loop):
    check(source in ("","silent","mic","loopback","both"),"unknown_source")
    if source=="silent":
        check(screen,"silent_audio")
        return False,False
    if source in ("mic","both"):
        check(mic,"microphone_not_allowed")
    if source in ("loopback","both"):
        check(loop,"loopback_not_allowed")
    return mic and source!="loopback",loop and source!="mic"


def identity(path):
    check(_profile.LAB in path.parents and path.resolve()==path and path.is_file() and not path.is_symlink()
          and path.suffix in (".mp4",".m4a"),"recording_path")
    info = path.stat()
    check(info.st_nlink==1 and info.st_size>32,"recording_size")
    return [info.st_ino,info.st_size,info.st_mtime_ns]


def inspect_media(assets,path,screen,audio):
    """Check recorder container, promised streams, real decode and stable identity."""
    before = identity(path)
    check(path.suffix==(".mp4" if screen else ".m4a") and (screen or audio),"recording_mode")
    with path.open("rb") as f:
        size = before[1]
        boxes = set()
        while f.tell()+8<=size:
            length = int.from_bytes(f.read(4),"big")
            box = f.read(4)
            header = 8
            if length==1:
                length = int.from_bytes(f.read(8),"big")
                header += 8
            check(header<=length<=size-f.tell()+header,"recording_container")
            boxes.add(box)
            f.seek(length-header,1)
        check(f.tell()==size and {b"ftyp",b"moov",b"mdat"}<=boxes,"recording_boxes")
    reply = subprocess.run([assets.get("inspector"),path],timeout=4,capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    check(reply.returncode==0,"recording_decode")
    data = json.loads(reply.stdout)
    expected = ["AAC"]*int(audio)+["H264"]*int(screen)
    check(data["ms"]>0 and sorted(t["codec"] for t in data["tracks"])==expected,"recording_streams")
    for t in data["tracks"]:
        check(t["samples"]>0 and t["first_ms"]<=t["last_ms"] and t["last_ms"]>=data["ms"]-1000,
              "recording_samples")
        if t["codec"]=="AAC":
            check(t["rate"]==48000 and t["channels"]==2,"recording_audio")
        else:
            check(t["width"]>0 and t["height"]>0,"recording_video")
    check(identity(path)==before,"recording_changed")
    return data


def library(profile):
    profile.db.execute("CREATE TABLE IF NOT EXISTS recordings (name TEXT PRIMARY KEY,"
                       " stamp TEXT, audio INTEGER, checksum TEXT, seal TEXT)")


def entry(profile,name,stamp,audio,checksum):
    check(re.fullmatch("[0-9a-f]{32}[.](mp4|m4a)",name) and audio in (0,1)
          and (audio or name.endswith(".mp4")) and re.fullmatch("[0-9a-f]{64}",checksum),"recording_entry")
    return digest([profile.scope,name,stamp,audio,checksum])


def remember(profile,rec):
    check(rec.finalized and rec.proc is None and rec.receipt and rec.path.parent==profile.path,
          "unfinished_recording")
    stamp,report,checksum = rec.receipt
    check(identity(rec.path)==stamp and report["ms"]>0,"recording_changed")
    values = rec.path.name,json.dumps(stamp),int(rec.expected[1]),checksum
    profile.db.execute("INSERT INTO recordings VALUES(?,?,?,?,?)",(*values,entry(profile,*values)))


def recordings(profile):
    return [r[0] for r in profile.db.execute("SELECT name FROM recordings ORDER BY rowid DESC")
            if type(r[0]) is str and re.fullmatch("[0-9a-f]{32}[.](mp4|m4a)",r[0])]


def lookup(profile,name,assets=None):
    row = profile.db.execute("SELECT * FROM recordings WHERE name=?",(name,)).fetchone()
    check(row and row[4]==entry(profile,*row[:4]),"recording_entry")
    source = profile.path/name
    stamp = identity(source)
    check(row[1]==json.dumps(stamp),"recording_changed")
    if assets:
        inspect_media(assets,source,name.endswith(".mp4"),bool(row[2]))
        check(sha(source)==row[3] and identity(source)==stamp,"recording_changed")
    return source,stamp,row[3],row[2]


def directory(path):
    # Reject UNC, devices and mapped network drives before touching their contents.
    check(path.is_absolute() and re.fullmatch("[a-zA-Z]:",path.drive) and ".." not in path.parts
          and ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2,3,6),"local_folder")
    for parent in (*reversed(path.parents),path):
        check(parent.is_dir() and not parent.lstat().st_file_attributes & 1024,"local_folder")
    info = path.stat()
    check(path.resolve(strict=True)==path and info.st_ino,"local_folder")
    return [info.st_dev,info.st_ino]


def export_paths(profile,name,dest,chosen,assets=None):
    return locations(*lookup(profile,name,assets),dest,chosen)


def locations(source,stamp,checksum,audio,dest,chosen):
    root = _profile.LAB/("exports-"+source.parent.name)
    check(dest and dest.is_absolute() and re.fullmatch(r"[\w -][\w .()-]{0,119}",dest.stem)
          and not dest.stem.endswith((" ",".")) and not dest.is_reserved()
          and dest.suffix.lower()==source.suffix,"export_destination")
    if chosen is None:
        check(dest.parent==root,"export_destination")
        # Only the standard, profile-specific folder may be created by the action.
        parent = directory(_profile.LAB)
        if os.path.lexists(root):
            parent += directory(root)
    else:
        check(dest.parent==chosen and (_profile.LAB not in [chosen,*chosen.parents] or
              chosen==root or root in chosen.parents),"export_destination")
        parent = directory(chosen)
    check(not os.path.lexists(dest),"export_destination")
    check(shutil.disk_usage(dest.anchor).free>stamp[1]+128*1024**2,"export_space")
    return [str(source),str(dest),stamp,checksum,parent,audio]


class Cancelled(Exception):
    """Raised only before the irreversible rename boundary."""


class Transfer:
    """One approved copy. Worker owns filesystem access, never SQLite or Qt."""
    def __init__(self,assets,source,dest,chosen,before):
        self.assets,self.source,self.dest,self.chosen = assets,source,dest,chosen
        self.before = before
        self.gate = threading.Lock()
        self.cancelled = threading.Event()
        self.deadline = None
        self.sealed = False
        self.aborted = False
        self.copied = 0
        self.stage = "Проверка записи"
        self.published = self.observed = None

    def stop(self):
        with self.gate:
            if self.sealed:
                return False
            self.cancelled.set()
            return True

    def checkpoint(self):
        if self.deadline is not None:
            check(time.monotonic_ns()<self.deadline,"export_deadline")
        if self.cancelled.is_set():
            raise Cancelled()

    def checksum(self,path):
        value = hashlib.sha256()
        with path.open("rb") as stream:
            while True:
                self.checkpoint()
                chunk = stream.read(1024*1024)
                if not chunk:
                    break
                value.update(chunk)
        return value.hexdigest()

    def paths(self):
        stamp = identity(self.source)
        return locations(self.source,stamp,self.before[3],self.before[5],self.dest,self.chosen)

    def apply(self):
        source,dest,before = self.source,self.dest,self.before
        self.checkpoint()
        check(os.name=="nt" and self.paths()==before,"export_changed")
        inspect_media(self.assets,source,source.suffix==".mp4",bool(before[5]))
        check(self.checksum(source)==before[3] and identity(source)==before[2],"recording_changed")
        self.checkpoint()
        if self.chosen is None and len(before[4])==2:
            dest.parent.mkdir()
            created = before.copy()
            created[4] = before[4]+directory(dest.parent)
        else:
            created = before
        target = directory(dest.parent)
        check(self.paths()==created,"export_changed")
        temp = dest.with_name("."+token()+".partial")
        owned = None
        try:
            self.stage = "Копирование"
            with source.open("rb") as src,temp.open("xb") as out:
                owned = os.fstat(out.fileno()).st_ino
                check(owned and temp.stat().st_ino==owned,"export_changed")
                class Reader:
                    def read(_,size):
                        self.checkpoint()
                        block = src.read(size)
                        self.copied += len(block)
                        check(self.copied<=before[2][1],"recording_changed")
                        return block
                shutil.copyfileobj(Reader(),out,1024*1024)
                self.checkpoint()
                out.flush()
                os.fsync(out.fileno())
            self.stage = "Сверка файлов"
            check(self.checksum(temp)==before[3] and self.checksum(source)==before[3]
                  and temp.stat().st_nlink==1 and temp.stat().st_ino==owned
                  and directory(dest.parent)==target and identity(source)==before[2]
                  and not os.path.lexists(dest),"export_changed")
            # No lock over I/O. Stop wins before this gate or reports too late.
            with self.gate:
                self.checkpoint()
                self.sealed = True
                self.stage = "Проверка результата"
            temp.rename(dest)
            self.published = owned
            owned = None
        finally:
            if owned:
                check(directory(dest.parent)==target and temp.stat().st_ino==owned
                      and temp.stat().st_nlink==1,"export_changed")
                temp.unlink()
                check(not os.path.lexists(temp),"export_changed")

    def snapshot(self):
        info = self.dest.stat()
        check(self.dest.resolve(strict=True)==self.dest and info.st_nlink==1 and info.st_ino==self.published
              and identity(self.source)==self.before[2],"export_changed")
        return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,directory(self.dest.parent))

    def verify(self):
        self.observed = self.snapshot()
        return identical(self.source,self.dest,self.before) and self.observed==self.snapshot()

    def current(self,profile):
        # The UI may have been inside a modal dialog after verification.
        try:
            src,stamp,checksum,audio = lookup(profile,self.source.name)
            return (self.observed==self.snapshot() and src==self.source and stamp==self.before[2]
                    and checksum==self.before[3] and audio==self.before[5])
        except (OSError,ValueError):
            return False


def identical(source,dest,before):
    return (dest.resolve()==dest and dest.stat().st_nlink==1 and
            identity(source)==before[2] and dest.stat().st_size==before[2][1]
            and sha(source)==sha(dest)==before[3])
