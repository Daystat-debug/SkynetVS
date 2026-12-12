"""Capture language, inspection and file boundaries. No authority to launch a recorder."""
import json
import subprocess
import re
import shutil
from .assets import sha
from .profile import check,LAB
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
    check(LAB in path.parents and path.resolve()==path and path.is_file() and not path.is_symlink()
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


def export_paths(profile,source,dest):
    root = LAB/("exports-"+profile.name)
    check(root.resolve()==root and profile.resolve()==profile and profile.parent==LAB,"export_root")
    check(source and source.parent==profile and source.resolve()==source and source.is_file()
          and source.stat().st_nlink==1 and re.fullmatch("[0-9a-f]{32}[.](mp4|m4a)",source.name),"recording_path")
    check(dest and dest.parent==root and dest.resolve()==dest and not dest.exists() and
          re.fullmatch(r"[\w -]{1,90}",dest.stem) and not dest.is_reserved()
          and dest.suffix.lower()==source.suffix,"export_destination")
    check(shutil.disk_usage(LAB).free>source.stat().st_size+128*1024**2,"export_space")
    return [str(source),str(dest),*identity(source)]


def export(profile,source,dest,before):
    check(export_paths(profile,source,dest)==before,"export_changed")
    dest.parent.mkdir(exist_ok=True)
    check(export_paths(profile,source,dest)==before,"export_changed")
    with source.open("rb") as src,dest.open("xb") as out:
        shutil.copyfileobj(src,out,1024*1024)


def identical(source,dest,before):
    return (dest.resolve()==dest and dest.stat().st_nlink==1 and
            identity(source)==before[2:] and dest.stat().st_size==before[3] and sha(source)==sha(dest))
