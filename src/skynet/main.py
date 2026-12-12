"""Single executable entry. All product requests are bound to Windows."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if not getattr(sys,"frozen",False):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from skynet.profile import LAB,home,check,token
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.language import Understanding
from skynet.host import Host
from skynet.interface import Console


def probe(app,window,assets,lab):
    """No OS changes, microphone or playback. Fresh synthetic profile only."""
    from skynet.voice import pcm
    from skynet.sound import input_devices
    import winrt.windows.media.control
    from skynet import win32
    from skynet.output import AudioOutputControl
    result = {}
    window.show()
    app.processEvents()
    window.send("привет")
    check("Здравствуйте" in window.log.toPlainText(),"window")
    window.select(3)
    window.widgets["speed"].setValue(97)
    window.save()
    result["settings"] = json.loads((window.host.profile.path/"settings.json").read_bytes())["speed"]
    window.select(0)
    window.send("поставь таймер на пять")
    window.send("минут")
    timer = window.host.world.reader.read()
    check(timer.active(window.host.ready()),"timer")
    result["timer"] = timer.generation
    window.send("отмени таймер")
    check(not window.host.world.reader.read().active(window.host.ready()),"stop")
    result["classes"] = len(window.port.language.model.labels)
    result["devices"] = bool(input_devices())
    result["audio_output"] = bool(win32.volume()[1][0])
    result["refusals"] = []
    for text in ("открой ютуб","начни запись экрана","заблокируй экран","не включай музыку"):
        r = window.client.invoke("text",text)
        check(r["status"]=="DENIED","unexpected dispatch")
        result["refusals"].append(r["code"])
    p = window.client.invoke("text","громкость 37")
    if p["status"]!="ASK":
        p = window.client.invoke("text","громкость 38")
    window.cancel()
    check(window.client.invoke("approve",p["nonce"])["status"]=="DENIED","late")
    window.open_chat()
    dialog = window.chat
    result["chat"] = []
    for text in ("В модуле hotword как получить очищенный текст для проверки префикса?","из первого текста"):
        dialog.input.setPlainText(text)
        dialog.submit()
        end = time.monotonic()+34
        while dialog.active and time.monotonic()<end:
            app.processEvents()
            time.sleep(.025)
        result["chat"].append(dialog.db.execute("SELECT state FROM turns ORDER BY rowid DESC LIMIT 1").fetchone()[0])
    check(result["chat"]==["missing","proved"],"chat")
    speech = window.speech
    speech.load("small")
    result["synthesis"] = {voice:len(speech.render("Проверка.",voice)) for voice in ("irina","ruslan")}
    result["wav"] = []
    for i in range(10):
        w = window.client.invoke("listen")
        text = speech.transcribe(pcm((lab/"audio"/f"{i}.wav").read_bytes()))
        offer = window.client.invoke("final",w["id"],text)
        result["wav"].append([i,text,"review" in offer])
        window.cancel()
    check([i for i,t,ok in result["wav"] if ok]==[0,2,4,6,7],"wav gate")
    # Only the timer cases can be exercised here, even if a decoder changes.
    result["roundtrip"] = []
    for i,action in ((0,"SET_TIMER"),(4,"CANCEL_TIMER")):
        text = result["wav"][i][1]
        from skynet.language import parse
        check(parse(text).skill==action,"unexpected timer transcript")
        uid = window.client.invoke("listen")["id"]
        proposal = window.client.invoke("final",uid,text)
        reply = window.client.invoke("review",proposal["review"])
        check(reply.get("action")==action and reply["status"]=="SUCCEEDED","local timer")
        active = window.host.world.reader.read().active(window.host.ready())
        check(active==(action=="SET_TIMER"),"readback")
        audio = speech.render(reply["message"],"irina")
        check(len(audio)>44,"spoken result")
        result["roundtrip"].append([action,active,len(audio)])
    result["clarify"] = []
    for word in ("поставь таймер на пять","минут"):
        uid = window.client.invoke("listen")["id"]
        proposal = window.client.invoke("final",uid,word)
        answer = window.client.invoke("review",proposal["review"])
        result["clarify"].append(answer["status"])
        if answer["status"]=="ASK":
            speaking = window.client.voice.speaking()
            check(speech.render(answer["message"],"irina"),"question")
            window.client.voice.finished(speaking)
    check(result["clarify"]==["ASK","SUCCEEDED"],"spoken clarification")
    window.send("отмени таймер")
    check(not window.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"unexpected effect")
    return result


def main():
    parser = argparse.ArgumentParser(description="SkynetVS Desktop · отдельный профиль на D:")
    parser.add_argument("--profile",default="desk-b")
    parser.add_argument("--assets",type=Path)
    parser.add_argument("--probe",type=Path,help="Fresh D: stand containing test audio/")
    parser.add_argument("--no-classifier",action="store_true")
    args = parser.parse_args()
    base = Path(sys.executable).parent if getattr(sys,"frozen",False) else LAB/"B16-afe96736"
    folder = home(args.profile)
    check(folder.name.startswith("foundation-desk-"),"use a desk- profile")
    lab = (args.probe or LAB/"desktop-b-runtime").resolve()
    check(lab.is_relative_to(LAB) and LAB.resolve()==LAB,"stand")
    if args.probe:
        check(not folder.exists(),"new profile required")
    scratch = lab/"local"
    scratch.mkdir(parents=True,exist_ok=True)
    check(scratch.resolve()==scratch,"scratch")
    for key in ("TEMP","TMP","TMPDIR","LOCALAPPDATA","APPDATA","XDG_CACHE_HOME"):
        os.environ[key] = str(scratch)
    os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(folder)
    if args.probe:
        os.environ["QT_QPA_PLATFORM"]="offscreen"
    from PySide6.QtWidgets import QApplication
    from skynet.desk import Desktop,settings
    from skynet.native import Windows
    app = QApplication([])
    assets = Assets(args.assets or base/"assets")
    model = None
    if not args.no_classifier:
        model = Classifier(assets.get("nlu").read_bytes())
    # Profile verifies all paths and takes the write lock before reading any settings.
    platform = Windows(assets,Understanding(model),{})
    h = Host(args.profile,not folder.exists(),platform=platform)
    try:
        platform.options.update(settings(folder/"settings.json"))
        window = Desktop(Console(h),bool(args.probe))
        if args.probe:
            try:
                result = probe(app,window,assets,lab)
                with (lab/(args.profile+".json")).open("x",encoding="utf-8") as f:
                    json.dump(result,f,ensure_ascii=False,indent=2)
            finally:
                window.exit()
            return
        window.show()
        app.exec()
    finally:
        h.close()
    if window.restart:
        cmd = [sys.executable]
        if not getattr(sys,"frozen",False):
            cmd.extend(["-I","-B",str(Path(__file__).resolve())])
        subprocess.Popen(cmd+sys.argv[1:],env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))


if __name__=="__main__":
    if getattr(sys,"frozen",False) and "--probe" in sys.argv:
        try:
            main()
        except Exception:
            import traceback
            location = Path(sys.argv[sys.argv.index("--probe")+1]).resolve()
            if location.is_relative_to(LAB):
                with (location/("fault-"+token()+".txt")).open("x",encoding="utf-8") as log:
                    traceback.print_exc(file=log)
            sys.exit(1)
    else:
        main()
