"""Capture language and file boundaries. No authority to launch a recorder."""
import re
import shutil
from .assets import sha
from .profile import check,LAB
from .intents import Intent


def request(s):
    # Both verb and object are required. No free slot text, mentions or statistical fallbacks.
    m = re.fullmatch(r"(начни|начинай|включи|включай|запусти|останови|прекрати|закончи|выключи|заверши)"
                     r"(?: пожалуйста)? (.+)",s)
    if not m:
        return None
    stop = m[1] in ("останови","прекрати","закончи","выключи","заверши")
    subject = m[2].removeprefix("текущую ") if stop else m[2]
    if stop and subject=="запись":
        return Intent("STOP_RECORDING")
    if re.fullmatch(r"(?:(?:видео)?запись|(?:видео)?захват)(?: видео)? (?:с )?(?:экрана|рабочего стола)",subject) or subject=="видеозапись":
        media = "screen"
    elif re.fullmatch(r"(?:аудио)?запись (?:звука|системного звука|звука с микрофона|голоса|с микрофона)",subject) or subject=="аудиозапись":
        media = "audio"
    else:
        return None
    if stop:
        return Intent("STOP_RECORDING",media)
    if media=="screen":
        return Intent("START_SCREEN_RECORDING")
    source = ("loopback" if "системного" in subject else
              "mic" if "микрофона" in subject or "голоса" in subject else "")
    return Intent("START_AUDIO_RECORDING",source)


def export_paths(profile,source,dest):
    root = LAB/("exports-"+profile.name)
    check(root.resolve()==root and profile.resolve()==profile and profile.parent==LAB,"export_root")
    check(source and source.parent==profile and source.resolve()==source and source.is_file()
          and source.stat().st_nlink==1 and re.fullmatch("[0-9a-f]{32}[.](mp4|m4a)",source.name),"recording_path")
    check(dest and dest.parent==root and dest.resolve()==dest and not dest.exists() and
          re.fullmatch(r"[\w -]{1,90}",dest.stem) and not dest.is_reserved()
          and dest.suffix.lower()==source.suffix,"export_destination")
    check(shutil.disk_usage(LAB).free>source.stat().st_size+128*1024**2,"export_space")
    return [str(source),str(dest),source.stat().st_size,source.stat().st_mtime_ns]


def export(profile,source,dest,before):
    check(export_paths(profile,source,dest)==before,"export_changed")
    dest.parent.mkdir(exist_ok=True)
    check(export_paths(profile,source,dest)==before,"export_changed")
    with source.open("rb") as src,dest.open("xb") as out:
        shutil.copyfileobj(src,out,1024*1024)


def identical(source,dest,before):
    return (dest.resolve()==dest and dest.stat().st_nlink==1 and
            source.stat().st_size==dest.stat().st_size==before[2] and
            source.stat().st_mtime_ns==before[3] and sha(source)==sha(dest))
