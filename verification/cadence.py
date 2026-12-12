"""Paired decoder ablation. Same PCM, six phases in a 5.4 s cycle. No hardware."""
from pathlib import Path
import json
import sys
import threading
import hashlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from skynet.assets import Assets
from skynet.profile import check,LAB
from skynet.sound import Speech
from skynet.voice import pcm
from skynet.native import Windows
from skynet.language import Understanding
from skynet.interface import Console
from skynet.host import Host

EXPECTED = {1:"поставь таймер на одну минуту",3:None,5:"громкость сорок два процента",
            7:"открой блокнот",8:None,9:"напомни через минуту проверить чай"}


def bounded(speech,chunks):
    """Previous small-model microphone path, including the forced final at timeout."""
    import vosk
    rec = vosk.KaldiRecognizer(speech.model,16000)
    for block in chunks:
        if rec.AcceptWaveform(block):
            text = json.loads(rec.Result())["text"].strip()
            if text:
                return text
    return json.loads(rec.FinalResult())["text"].strip()


def attempt(c,speech,data,continuous):
    c.invoke("cancel")
    offset = 0
    events = []
    def chunks(cap):
        nonlocal offset
        end = min(offset+cap,len(data))
        while offset<end:
            start = offset
            offset = min(end,offset+1600)
            yield data[start:offset]
    while offset<len(data):
        if continuous:
            ticket = c.voice.arm()
            ep = speech.addressed(chunks(len(data)),threading.Event())
            offer = c.voice.endpoint(ticket,ep) or {}
            text = ep.text if ep else ""
        else:
            ticket = c.invoke("standby")["id"]
            text = bounded(speech,chunks(5*32000))
            offer = c.invoke("final",ticket,text)
        result = offer["text"] if "review" in offer else None
        events.append([offset//2,text,offer.get("status","review" if result else "IGNORED"),result])
        if continuous or result:
            break
        offset += 12800  # 400 ms pause, no extra device startup costs
    check(not c.host.pending,"no consent")
    return events


def main():
    directory = Path(sys.argv[1]).resolve()
    check(LAB in directory.parents,"stand")
    uid = sys.argv[2]
    assets = Assets(directory/"assets")
    speech = Speech(assets)
    speech.load("small")
    h = Host("desk-cadence-"+uid,True,platform=Windows(assets,Understanding(),{}))
    rows = []
    try:
        c = Console(h)
        for i,expected in EXPECTED.items():
            body = pcm((directory/"dialogue"/f"{i}.wav").read_bytes())
            for phase in range(0,5400,900):
                data = bytes(phase*32)+body+bytes(32000)
                row = dict(i=i,phase_ms=phase,expected=expected,pcm=hashlib.sha256(data).hexdigest())
                for key in (("continuous","bounded") if len(rows)%2 else ("bounded","continuous")):
                    row[key] = attempt(c,speech,data,key=="continuous")
                rows.append(row)
        check(not h.profile.db.execute("SELECT 1 FROM events").fetchone(),"unexpected event")
        check(not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"unexpected request")
    finally:
        h.close()
    dest = directory/("cadence-"+uid+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(rows,out,ensure_ascii=False,indent=2)
    print(dest)
    for key in ("bounded","continuous"):
        print(key,"exact",sum(bool(r["expected"]) and r[key][-1][3]==r["expected"] for r in rows),
              "inexact transcript",sum(bool(r[key][-1][3]) and r[key][-1][3]!=r["expected"] for r in rows),
              "negative review",sum(not r["expected"] and bool(r[key][-1][3]) for r in rows))


if __name__=="__main__":
    main()
