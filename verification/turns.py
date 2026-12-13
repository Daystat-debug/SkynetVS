"""Finite turns from synthetic Russian speech. No playback, hardware or approvals."""
import hashlib
import threading
import time
from unittest.mock import patch

from cadence import bounded
from skynet.desk import Desktop,DEFAULTS,settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check
from skynet.sound import CaptureLimit
from skynet.voice import pcm


def samples(data):
    for i in range(0,len(data),1600):
        yield data[i:i+1600]


def compare(c,speech):
    rows = []
    phrases = [("громкость сорок два процента",3800),
               ("поставь таймер на два часа тридцать минут",2900),
               ("напомни через минуту проверить чай",2900),
               ("не открывай блокнот",3700)]
    for voice in ("irina","pavel"):
        for phrase,offset in phrases:
            body = pcm(speech.render(phrase,voice))
            for delay in (0,offset):
                data = bytes(delay*32)+body+bytes(64000)
                row = dict(voice=voice,phrase=phrase,delay_ms=delay,sha=hashlib.sha256(data).hexdigest())
                for mode in (("old","fixed","extend") if delay else ("extend","fixed","old")):
                    key = c.invoke("listen")["id"]
                    budget = CaptureLimit(5,mode=="extend")
                    def chunks():
                        for j,block in enumerate(samples(data)):
                            piece = budget.take(block,j*.05)
                            if not piece:
                                break
                            yield piece
                    text = bounded(speech,chunks()) if mode=="old" else speech.utterance(chunks())
                    r = c.invoke("final",key,text)
                    check(not c.host.pending and not c.invoke("final",key,text).get("review"),"event")
                    row[mode] = [budget.seconds,text,"review" in r]
                    c.invoke("cancel")
                rows.append(row)
    return rows


def limits():
    loud = b"\x00\x10"*800
    rows = []
    for mode in ("silence","click","old sound","low","noise","disabled","exact","late"):
        limit = CaptureLimit(9 if mode=="exact" else 2,mode!="disabled")
        used = 0
        for i in range(220):
            t = i*.05
            audio = loud
            if (mode=="silence" or mode=="click" and i!=36 or mode=="old sound" and i>1 or
                    mode=="late" and i<40):
                audio = bytes(1600)
            elif mode=="low":
                audio = b"\x70\x00"*800
            used += len(limit.take(audio,t))
        rows.append([mode,limit.seconds,used//32])
        check(used==(9000 if mode in ("noise","exact") else 2000)*32,"time bound")
    return rows


def callback(speech,source):
    """Replace only the physical capture and device binding. Run the actual callback and iterator."""
    import sounddevice as sd
    results = []
    for mode in ("normal","cutoff","cancel","overflow","changed"):
        stop = threading.Event()
        closed = threading.Event()
        seen = []
        class Device:
            def __init__(self,**kw):
                self.feed = kw["callback"]
            def start(self):
                self.thread = threading.Thread(target=self.emit)
                self.thread.start()
                return self
            def emit(self):
                for i,block in enumerate(samples(source)):
                    if closed.wait(.05):
                        return
                    if mode=="cancel" and i==5:
                        stop.set()
                    try:
                        self.feed(block,800,None,mode=="overflow" and i==5)
                    except (sd.CallbackStop,sd.CallbackAbort):
                        return
            def close(self,ignore_errors):
                check(not ignore_errors,"silent close")
                closed.set()
                self.thread.join()
        def second(data,text,cancel):
            check(closed.is_set(),"open during comparison")
            seen.append(text)
            return text
        opts = dict(DEFAULTS,seconds=2,finish_phrase=mode!="cutoff")
        def binding(name):
            return 0,"changed" if mode=="changed" and closed.is_set() else "source"
        with patch.object(sd,"RawInputStream",Device),patch("skynet.sound.input_binding",binding),patch.object(
                speech.secondary,"compare",second):
            try:
                result = speech.hear(opts,stop)
            except ValueError as exc:
                result = str(exc)
        check(closed.is_set() and result==dict(normal="поставь таймер на пять минут",cutoff="",
              cancel="cancelled",overflow="input_overrun",changed="changed")[mode],"input lifetime")
        results.append([mode,result,seen,closed.is_set()])
    return results


def trials(assets,uid,directory):
    now = [int(time.time())]
    h = Host("desk-turn-"+uid,True,clock=lambda:now[0],platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    c = Console(h)
    try:
        view = Desktop(c,True)
        try:
            view.speech.load("small")
            view.widgets["finish_phrase"].setChecked(True)
            view.save()
            check(view.options["finish_phrase"] and not settings(h.profile.path/"settings.json")["finish_phrase"],
                  "extension permission")
            rows = compare(c,view.speech)
            source = bytes(28800)+pcm((directory/"audio/0.wav").read_bytes())+bytes(64000)
            io = callback(view.speech,source)
            check(not h.profile.db.execute("SELECT 1 FROM events").fetchone(),"review bypass")
            q = c.invoke("text","поставь таймер на пять")
            check(q["code"]=="ask_unit","question")
            now[0] += 13
            ticket = c.invoke("standby")
            now[0] += 2
            reply = c.invoke("final",ticket["id"],"минут")
            check(reply["status"]=="IGNORED" and not c.voice.preview and not h.world.reader.read().active(now[0]),
                  "expired question")
            check(not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"external effects")
            return dict(rows=rows,callback=io,limits=limits(),expired=reply["status"],events_before_question=0)
        finally:
            view.exit()
    finally:
        h.close()
