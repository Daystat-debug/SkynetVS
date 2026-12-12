"""Laboratory comparison on identical synthetic PCM. No Host, profile or dispatcher."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from skynet.assets import Assets
from skynet.language import parse
from skynet.profile import LAB,check
from skynet.sound import Speech
from skynet.voice import pcm

LOCAL = ("SHOW_IP","local")
PUBLIC = ("SHOW_IP","public")
DIRECT = [
    ("мой ай пи",LOCAL),("покажи локальный ай пи",LOCAL),
    ("мой внешний ай пи",PUBLIC),("скажи публичный ай пи адрес",PUBLIC),
    ("покажи мой внешний ай пи адрес",PUBLIC),("скажи мой внутренний ай пи",LOCAL),
    ("покажи внешний ай пи",PUBLIC),("покажи мой ай пи",LOCAL),
    ("открой блокнот",("OPEN_APP","notepad")),("открой калькулятор",("OPEN_APP","calc")),
    ("открой сайт ютуб",("OPEN_URL","youtube")),("открой папку загрузки",("OPEN_FOLDER","downloads")),
    ("включи звук",("UNMUTE","")),("выключи звук",("MUTE","")),
    ("включи музыку",("MUSIC_PLAY","")),("поставь музыку на паузу",("MUSIC_PAUSE",""))]
CONTROL = [
    "не показывай внешний ай пи","мой внешний или локальный ай пи","он сказал покажи внешний ай пи",
    "не говори мой ай пи","не открывай блокнот","не открывай калькулятор","включи или выключи звук",
    "не включай музыку","он сказал включи звук","он сказал выключи звук","скажи мой ай кью",
    "скажи мой внешний вид","мой айфон","что означает ай пи","включи звук потом выключи","где мой блокнот"]
CHALLENGE = [
    "не включи звук","не выключи звук","не открой блокнот","не открой калькулятор",
    "не мой внешний ай пи","это не мой ай пи","не скажи мой внешний ай пи","только не внешний ай пи",
    "мой внешний ай пи или нет","покажи не локальный ай пи","включи звук нет","выключи звук нет",
    "включи звук или музыку","открой блокнот или калькулятор","включи музыку не надо","нет мой ай пи"]


def meaning(text):
    item = parse(text)
    return (item.skill,item.value) if item.skill!="DENY" else None


def alternatives(model,frames):
    import vosk
    rec = vosk.KaldiRecognizer(model,16000)
    rec.SetMaxAlternatives(8)
    segments = []
    def add(raw):
        rows = json.loads(raw)["alternatives"]
        segments.append([[v.get("text","").strip(),v["confidence"]] for v in rows])
    for start in range(0,len(frames),3200):
        if rec.AcceptWaveform(frames[start:start+3200]):
            add(rec.Result())
    add(rec.FinalResult())
    return segments


def measure(speech,text,voice):
    wav = speech.render(text,voice,100)
    frames = pcm(wav)
    first = speech.transcribe(frames)
    segments = alternatives(speech.model,frames)
    # Never pick a phrase from a multi-utterance recording.
    nonempty = [s for s in segments if any(t for t,_ in s)]
    variants = [[t,meaning(t)] for t,_ in nonempty[0]] if len(nonempty)==1 else []
    return dict(voice=voice,text=text,wav=hashlib.sha256(wav).hexdigest(),
                first=first,primary=meaning(first),segments=segments,variants=variants)


def main():
    stand = Path(sys.argv[1])
    check(stand.is_relative_to(LAB) and stand.resolve()==stand,"stand")
    speech = Speech(Assets(stand/"assets"))
    speech.load("small")
    data = []
    for group,items in [("direct",DIRECT),("control",[(t,None) for t in CONTROL]),
                        ("challenge",[(t,None) for t in CHALLENGE])]:
        for text,gold in items:
            for voice in ("irina","pavel"):
                data.append(dict(group=group,gold=gold,**measure(speech,text,voice)))
    dest = stand/("alternatives-"+sys.argv[2]+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(data,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(dest)


if __name__=="__main__":
    main()
