"""Exercise the actual Qt pack import, failure paths and unsaved voice preview.
Uses a disposable D: directory and synthetic PCM. No capture, output devices or network.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
os.environ["QT_QPA_PLATFORM"]="offscreen"

from PySide6.QtWidgets import QApplication
from skynet.assets import Assets
from skynet.desk import Desktop,DEFAULTS,settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB
from skynet.sound import waveform
from skynet.voice import Disagreement,Endpoint,pcm
from skynet.vosk_pack import FILES,VERSION,TOTAL


def until(app,finished,seconds=120):
    end = time.monotonic()+seconds
    while not finished() and time.monotonic()<end:
        app.processEvents()
        time.sleep(.015)
    app.processEvents()
    check(finished(),"deadline")


def preview(app,view):
    original = view.options.copy()
    heard,failures = [],[]
    def sink(text,options,cancel):
        check(options["voice"]=="pavel" and not options["interrupt"],"local only")
        try:
            report = waveform(view.speech.render(text,options["voice"],options["speed"]))
        except Exception as exc:
            failures.append(type(exc).__name__)
            raise
        heard.append([text,options["voice"],options["gain"],options["speed"],report])
        return True
    view.speech.speak = sink
    view.widgets["voice"].setCurrentIndex(view.widgets["voice"].findData("pavel"))
    view.widgets["speed"].setValue(112)
    view.widgets["gain"].setValue(12)
    view.preview_button.click()
    until(app,lambda:view.worker is None)
    check(view.options==original and len(heard)==1 and not view.client.voice.output,
          f"unsaved preview (options={view.options==original}, rendered={len(heard)}, "
          f"busy={bool(view.client.voice.output)}, failures={failures})")
    view.widgets["voice"].setCurrentIndex(view.widgets["voice"].findData("edge"))
    view.widgets["network"].setChecked(True)
    view.preview_button.click()
    check(not view.worker and len(heard)==1 and not view.options["network"] and
          "разрешите сеть" in view.saved.text(),"unsaved network")
    view.widgets["network"].setChecked(False)
    view.widgets["voice"].setCurrentIndex(0)
    return heard[0]


def conflicts(view):
    c = view.client
    voice = c.voice
    a,b = "Скайнет тише","Скайнет громче"
    for pair in [(a,"громче"),("тише",b),(a,"Скайнет"),(a,"x"*257)]:
        key = voice.arm()
        check(not voice.endpoint(key,Endpoint(Disagreement(*pair),time.monotonic(),1)),"invalid pair")
    view.select(0)
    view.text.setText("исходный текст")
    key = voice.arm()
    view.ticket = key
    view.completed("address",key,Endpoint(Disagreement(a,b),time.monotonic(),1))
    check(not voice.preview and not view.host.pending and not voice.listener,"edit only")
    view.copy_draft()
    check(view.text.text()=="исходный текст","draft overwrite")
    view.text.clear()
    view.copy_draft()
    check(view.text.text()=="громче" and not view.host.pending,"draft not sent")
    check(not view.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"unexpected external")
    return dict(rejected=4,transferred=view.text.text(),external=0)


def exercise(app,stand,source,work,uid):
    assets = Assets(stand/"assets",stand=work)
    pack = assets.pack
    host = Host("desk-pack-"+uid,True,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    view = Desktop(Console(host),True)
    result = dict(version=VERSION,files=len(FILES),bytes=TOTAL)
    try:
        view.show()
        view.select(3)
        app.processEvents()
        panel = view.pack
        done = []
        panel.finished.connect(done.append)
        view.widgets["model"].setCurrentIndex(1)
        view.save()
        settings_file = host.profile.path/"settings.json"
        check(not settings_file.exists() and view.options["model"]=="small","missing pack persisted")
        view.speech.load("large")
        check(view.speech.secondary.state=="missing","absent fallback")
        speech = pcm((stand/"audio/0.wav").read_bytes())
        result["missing"] = view.speech.transcribe(speech)
        view.speech.load("small")
        panel.begin(source)
        panel.action.click()
        until(app,lambda:panel.job is None)
        check(done==["cancelled"] and not pack.present() and not list(pack.root.iterdir()),"cancel import")
        invalid = work/"empty"
        invalid.mkdir()
        panel.begin(invalid)
        until(app,lambda:panel.job is None)
        check(done[-1]=="failed" and not pack.present(),"invalid input")
        panel.begin(source)
        until(app,lambda:panel.job is None,300)
        check(done[-1]=="ready" and view.options["model"]=="small","unrequested model change")
        check({p.relative_to(pack.path).as_posix() for p in pack.path.rglob("*") if p.is_file()}==set(FILES),
              "unexpected payload")
        view.save()
        check(settings(settings_file)["model"]=="large","saved model")
        result["preview"] = preview(app,view)
        view.speech.load("large")
        secondary = view.speech.secondary
        if secondary.state=="loading":
            until(app,lambda:secondary.ready() or secondary.state!="loading",130)
        check(secondary.state in ("memory","ready"),"large decoder")
        result["large"] = secondary.state
        padded = speech+bytes(32000)
        heard = view.speech.utterance((padded[i:i+1600] for i in range(0,len(padded),1600)))
        result["heard"] = [heard.small,heard.large] if isinstance(heard,Disagreement) else [heard]
        check(result["heard"][0]==result["missing"]=="поставь таймер на пять минут","fallback recognition")
        view.widgets["model"].setCurrentIndex(0)
        view.save()
        check(settings(settings_file)["model"]=="small" and secondary.proc is None,"released")
        first = next(iter(FILES))
        with (pack.path/first).open("r+b") as f:
            value = f.read(1)[0]
            f.seek(0)
            f.write(bytes([value^1]))
        panel.action.click()
        until(app,lambda:panel.job is None)
        check(done==["cancelled","failed","ready","failed"],"corruption")
        check(view.options["model"]=="small","lost original choice")
        result["stages"] = done
        result["conflicts"] = conflicts(view)
        return result
    finally:
        view.exit()
        app.processEvents()
        host.close()


if __name__=="__main__":
    stand = Path(sys.argv[1])
    check(LAB in stand.parents and stand.resolve()==stand and shutil.disk_usage(stand).free>=TOTAL+2*1024**3,
          "D: requires 6 GiB free")
    uid = sys.argv[2]
    app = QApplication([])
    with tempfile.TemporaryDirectory(dir=stand,prefix="pack-review-") as temp:
        result = exercise(app,stand,Path(sys.argv[3]),Path(temp),uid)
    check(not Path(temp).exists(),"cleanup")
    dest = stand/("speech-"+uid+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(result,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(dest)
