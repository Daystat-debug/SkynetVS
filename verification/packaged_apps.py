"""External UI test of the active, signed EXE. Only an isolated synthetic application."""
import ctypes as c
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/d) for d in ("src","ops","verification")]
from private_desktop import desktop,finish,launch,private,run_private
from skynet import win32 as win
from skynet.profile import check,home,token,LAB


def until(read,seconds=6):
    deadline = time.monotonic()+seconds
    while time.monotonic()<deadline:
        value = read()
        if value:
            return value
        time.sleep(.06)
    raise TimeoutError("observation")


def owned(name,pid):
    private(name)
    if not win.u.GetTopWindow(None):
        return []
    targets = win.windows(pid=pid)
    for t in targets:
        tid = win.u.GetWindowThreadProcessId(win.PTR(t[0]),None)
        check(tid and desktop(tid)==name and win.same(t),"target identity")
    return targets


TITLE = "SkynetVS  ·  Desktop Lab"


OPEN = "открой программу по имени маяк"
CLOSE = "закрой программу по имени маяк"
SCRIPT = [("irina",OPEN),("pavel",OPEN),("irina",OPEN),("irina",CLOSE),
          ("pavel",OPEN),("pavel",CLOSE),("irina",CLOSE)]


def source(name,slot,folder,profile):
    """Replace only the audio device. Run normal Desktop from verified sources."""
    private(name)
    deps = Path(slot).parent/"deps"
    check(LAB in deps.parents and deps.resolve(strict=True)==deps,"stand dependencies")
    sys.path.insert(0,str(deps))
    sys.modules["sounddevice"] = None
    from skynet import sound
    from skynet.main import main
    from skynet.voice import pcm
    check(not home(profile).exists(),"source profile")
    marker = Path(folder)/"source.tmp"
    marker.write_text(str(os.getpid()),"ascii")
    marker.rename(marker.with_suffix(".pid"))
    inputs = iter(range(len(SCRIPT)))

    def blocks(seconds,cancel,device,*,extend):
        index = next(inputs)
        data = pcm((Path(folder)/f"{index}.wav").read_bytes())+bytes(48000)
        for pos in range(0,min(seconds*32000,len(data)),1600):
            check(not cancel.is_set(),"cancel")
            yield data[pos:pos+1600]

    sound.input_binding = lambda device: ("synthetic",)
    sound.blocks = blocks
    sys.argv = ["Desktop","--assets",str(Path(slot)/"assets"),"--profile",profile]
    main()
    check(next(inputs,None) is None,"unused input")


def scenario(name,exe,fixture,profile,record,voice):
    import psutil
    import comtypes.client as cl
    cl.gen_dir = None
    m = cl.GetModule("UIAutomationCore.dll")
    ui = cl.CreateObject(m.CUIAutomation,interface=m.IUIAutomation)
    os.environ["QT_QPA_PLATFORM"]="windows"
    check(not home(profile).exists(),"fresh profile")
    args = ([sys.executable,"-I","-B","-X","utf8",Path(__file__).resolve(),"source",name,
             exe.parent,fixture.parent,profile] if voice else [exe,"--profile",profile])
    app = launch(name,args)
    children = []
    started = []
    pid = app.pid
    try:
        # Windows venv launchers can delegate to the underlying interpreter.
        if voice:
            marker = fixture.parent/"source.pid"
            until(marker.is_file,15)
            actual = int(marker.read_text("ascii"))
            check(actual==pid or psutil.Process(actual).ppid()==pid,"interpreter parent")
            pid = actual
        def find(title):
            return next((t for t in owned(name,pid) if win.title(t[0])==title),None)

        def controls(t,condition=None):
            check(t in owned(name,pid),"UI identity")
            root = ui.ElementFromHandle(t[0])
            check(root.CurrentProcessId==pid,"UIA process")
            items = root.FindAll(m.TreeScope_Descendants,condition or ui.CreateTrueCondition())
            nodes = [items.GetElement(i) for i in range(items.Length)]
            check(all(n.CurrentProcessId==pid for n in nodes),"UIA scope")
            return nodes

        main = until(lambda:find(TITLE),25)
        check(Path(psutil.Process(pid).exe())==(Path(sys._base_executable) if voice else exe),"process image")
        record["main"]=main
        seed = launch(name,[fixture])
        children.append(seed)
        target = until(lambda:owned(name,seed.pid))[0]
        check(target[3]=="SkynetVS_Application_Trial" and Path(psutil.Process(seed.pid).exe())==fixture,"seed image")
        record["target"]=target
        time.sleep(.4)

        def one(t,kind,label=None):
            def match():
                cond = (ui.CreatePropertyCondition(m.UIA_NamePropertyId,label) if label else
                        ui.CreatePropertyCondition(m.UIA_ClassNamePropertyId,kind))
                found = [n for n in controls(t,cond) if n.CurrentClassName==kind and
                         (label is None or (n.CurrentName or "").replace("&","")==label)]
                check(len(found)<=1,"ambiguous "+kind)
                return found[0] if found else None
            return until(match)

        def pattern(n,key):
            check(n.CurrentProcessId==pid and n.CurrentIsEnabled,"inactive control")
            return n.GetCurrentPattern(getattr(m,"UIA_"+key+"PatternId")).QueryInterface(
                getattr(m,"IUIAutomation"+key+"Pattern"))

        def press(t,label):
            n = one(t,"QPushButton",label)
            pattern(n,"Invoke").Invoke()
            time.sleep(.15)

        press(main,"Окна и запись")
        press(main,"Обновить окна")
        combo = [n for n in controls(main,ui.CreatePropertyCondition(m.UIA_ClassNamePropertyId,"QComboBox"))][0]
        record["value"]=pattern(combo,"Value").CurrentValue
        check(record["value"]=="Не выбрано","unexpected initial selection")
        pattern(combo,"ExpandCollapse").Expand()
        time.sleep(.2)
        label = f"window_fixture.exe · #{target[0]:X} · SkynetVS app check"
        item = one(main,"",label)
        pattern(item,"SelectionItem").Select()
        time.sleep(.2)
        record["selected"]=pattern(item,"SelectionItem").CurrentIsSelected
        check(record["selected"],"not highlighted")
        popup, = [t for t in owned(name,pid) if "Popup" in t[3]]
        rect = item.CurrentBoundingRectangle
        pt = win.w.POINT((rect.left+rect.right)//2,(rect.top+rect.bottom)//2)
        handle = win.PTR(popup[0])
        check(win.u.ScreenToClient(handle,c.byref(pt)) and 0<pt.x<5000 and 0<pt.y<5000,"popup position")
        for number,button in ((0x200,0),(0x201,1),(0x202,0)):
            check(popup in owned(name,pid) and win.u.PostMessageW(handle,number,button,pt.x+(pt.y<<16)),
                  "popup selection")
        time.sleep(.2)
        record["choice"]=pattern(combo,"Value").CurrentValue
        check(record["choice"]==label,"not selected")
        press(main,"Дать имя программе…")
        dialog = until(lambda:find("Программа на этот сеанс"))
        pattern(one(dialog,"QLineEdit"),"Value").SetValue("маяк")
        press(dialog,"OK")
        from hashlib import sha256
        from contextlib import closing
        import sqlite3
        checksum = sha256(fixture.read_bytes()).hexdigest()
        record["fixture_sha256"]=checksum
        events = record["actions"] = []

        def decide(needles,allow=True):
            dialog = until(lambda: find("Решение владельца"))
            text = one(dialog,"QLabel").CurrentName
            events.append(dict(prompt=text,yes=allow))
            check(all(s in text for s in needles),"confirmation target")
            check(sha256(fixture.read_bytes()).hexdigest()==checksum,"fixture hash")
            press(dialog,"Yes" if allow else "No")
            until(lambda: not find("Решение владельца"))

        def history():
            with closing(sqlite3.connect((home(profile)/"control.db").as_uri()+"?mode=ro",uri=True)) as db:
                return [list(row) for row in db.execute("SELECT skill,state FROM external ORDER BY rowid")]

        def settled(index):
            def result():
                rows = history()
                if len(rows)==index and rows[-1][1]!="ARMED":
                    return rows
            rows = until(result,10)
            events.append(dict(history=rows))
            return rows[-1]

        def launched():
            return [p for p in parent.children() if Path(p.exe())==fixture]

        parent = psutil.Process(pid)
        decide(["Связать «маяк»",str(fixture),checksum])
        check(owned(name,seed.pid)==[target] and win.msg(target,0x8002)==0,"seed")
        press(main,"Помощник")
        if voice:
            talk = pattern(one(main,"QPushButton","Микрофон"),"Invoke")
        else:
            entry = pattern(one(main,"QLineEdit"),"Value")
            submit = pattern(one(main,"QPushButton","Отправить"),"Invoke")

        def send(text,accept=True):
            check(main in owned(name,pid) and not find("Решение владельца"),"modal")
            if voice:
                before = history()
                when = time.monotonic()
                talk.Invoke()
                dialog = until(lambda:find("Проверка распознавания"),10)
                one(dialog,"QLabel","Принять распознанный текст?\n"+text)
                check(not find("Решение владельца") and history()==before,"before transcript consent")
                events.append(dict(review=text,accept=accept,before=before))
                press(dialog,"Принять" if accept else "Отмена")
                until(lambda:not find("Проверка распознавания"))
                record.setdefault("review_ms",[]).append(round((time.monotonic()-when)*1000))
            else:
                entry.SetValue(text)
                check(entry.CurrentValue==text,"input")
                submit.Invoke()
                until(lambda:not entry.CurrentValue)
                events.append(dict(submit=text))

        open_prompt = ["OPEN_APP","«маяк»",str(fixture),checksum]
        request,close = OPEN,CLOSE
        if voice:
            send(request,False)
            check(not launched() and not history() and not find("Решение владельца"),"review cancelled")
        send(request)
        decide(open_prompt,False)
        check(not launched() and history()==[],"refused launch")
        events.append(dict(refused_launch=True,history=[]))

        for i in range(2):
            send(request)
            until(lambda:find("Решение владельца"))
            check(not launched() and len(history())==2*i,"premature launch")
            decide(open_prompt)
            proc, = until(launched)
            started.append(proc)
            child, = until(lambda:owned(name,proc.pid))
            check(child[3]=="SkynetVS_Application_Trial" and proc.ppid()==pid,"child")
            events.append(dict(child=child,parent=pid))
            check(settled(2*i+1)==["OPEN_APP","SUCCEEDED"],"launch")
            if i:
                check(win.msg(child,0x8001,1)==1,"veto")
            else:
                decoy = launch(name,[fixture])
                children.append(decoy)
                other, = until(lambda:owned(name,decoy.pid))
                record["decoy"]=other
            send(close)
            until(lambda:find("Решение владельца"))
            check(win.msg(child,0x8002)==0,"premature close")
            decide(["CLOSE_APP",f"window_fixture.exe · #{child[0]:X} · SkynetVS app check",str(fixture)])
            check(settled(2*i+2)==["CLOSE_APP","UNKNOWN" if i else "SUCCEEDED"],"close")
            if not i:
                code = proc.wait(2)
                check(code==0 and not win.u.IsWindow(win.PTR(child[0])),"window survived")
                check(owned(name,decoy.pid)==[other] and win.msg(other,0x8002)==0,"wrong window")
                events.append(dict(exit=code,decoy_requests=win.msg(other,0x8002)))
            else:
                check(win.msg(child,0x8002)==1,"veto request")
                send(close)
                time.sleep(.8)
                record["log"]=pattern(one(main,"QPlainTextEdit"),"Value").CurrentValue
                check("Закрытие не подтверждено." in record["log"] and
                      record["log"].rstrip().endswith("Действие заблокировано. Проверьте диагностику."),"UI outcome")
                events.append(dict(retry=history(),count=win.msg(child,0x8002),prompt=bool(find("Решение владельца"))))
                check(events[-1]["count"]==1 and not events[-1]["prompt"] and len(history())==4,"replay")
    except BaseException:
        record["failure"]=traceback.format_exc()
        record["titles"]=[win.title(t[0]) for t in owned(name,pid)]
        if find(TITLE):
            record["log"]=pattern(one(main,"QPlainTextEdit"),"Value").CurrentValue
        raise
    finally:
        for proc in started:
            if proc.is_running():
                for t in owned(name,proc.pid):
                    if t[3]=="SkynetVS_Application_Trial":
                        win.msg(t,0x8001,0)
                        win.msg(t,16)
                check(proc.wait(3)==0,"fixture exit")
        for child in children:
            for t in owned(name,child.pid):
                if t[3]=="SkynetVS_Application_Trial":
                    win.msg(t,0x8001,0)
                    win.msg(t,16)
            finish(child,3)
        for t in owned(name,pid):
            if win.title(t[0])!=TITLE:
                win.u.PostMessageW(win.PTR(t[0]),16,0,0)
        time.sleep(.15)
        for t in owned(name,pid):
            if win.title(t[0])==TITLE:
                win.u.PostMessageW(win.PTR(t[0]),16,0,0)
        finish(app,8)
        record["clean_exit"]=True


def driver(name,exe,fixture,profile,out,mode):
    private(name)
    check(mode in ("exe","voice") and LAB in Path(exe).parents and LAB in Path(fixture).parents
          and Path(exe).name=="SkynetVS.exe" and Path(fixture).name=="window_fixture.exe","driver inputs")
    record = {}
    try:
        scenario(name,Path(exe),Path(fixture),profile,record,mode=="voice")
    except BaseException:
        record["error"]=traceback.format_exc()
        raise
    finally:
        with Path(out).open("x",encoding="utf-8") as f:
            json.dump(record,f,ensure_ascii=False,indent=2)


def main(stand,work,pin):
    from package import verify,exclusive,checked_slot,state,sources,sha
    check(stand.resolve(strict=True)==stand and LAB in stand.parents and work.parent==stand
          and work.resolve(strict=True)==work,"package location")
    from media import compile_cpp
    with exclusive(stand),tempfile.TemporaryDirectory(dir=stand/"tmp") as tmp:
        doc = verify(work,pin)
        check(doc["sources"]==sources("current"),"source mismatch")
        slot = checked_slot(stand,state(stand)[0],doc)
        fixture = compile_cpp(ROOT/"verification/window_fixture.cpp",Path(tmp))
        from skynet.assets import Assets
        from skynet.sound import Speech
        from contextlib import closing
        import sqlite3
        speech = Speech(Assets(slot/"assets",stand=stand))
        waves = []
        for i,(voice,text) in enumerate(SCRIPT):
            path = Path(tmp)/f"{i}.wav"
            path.write_bytes(speech.render(text,voice))
            waves.append([voice,text,sha(path),path.stat().st_size])
        data = dict(zip=doc["zip"],exe_sha256=sha(slot/"SkynetVS.exe"),fixture=sha(fixture),
                    fixture_source=sha(ROOT/"verification/window_fixture.cpp"),
                    driver=sha(Path(__file__)),isolation=sha(ROOT/"verification/private_desktop.py"),
                    waves=waves)
        for mode in ("exe","voice"):
            profile = "desk-gui-"+token()[:16]
            path = stand/(profile+".json")
            print(path,flush=True)
            run_private(Path(__file__).resolve(),[slot/"SkynetVS.exe",fixture,profile,path,mode])
            row = data[mode] = json.loads(path.read_bytes())
            with closing(sqlite3.connect((home(profile)/"control.db").as_uri()+"?mode=ro",uri=True)) as db:
                row["journal"] = [list(r) for r in db.execute("SELECT id,skill,state,binding,at FROM external ORDER BY rowid")]
            check(row["clean_exit"] and row["fixture_sha256"]==data["fixture"] and
                  [r[1:3] for r in row["journal"]]==row["actions"][-1]["retry"],"post-exit")
        check(data["exe_sha256"]==doc["files"]["SkynetVS.exe"] and
              checked_slot(stand,state(stand)[0],doc)==slot,"changed slot")
        out = stand/("packaged-apps-"+token()[:16]+".json")
        with out.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(data,f,ensure_ascii=False,indent=2)
            f.write("\n")
        print(out)


if __name__=="__main__":
    if sys.argv[1]=="source":
        source(*sys.argv[2:])
    elif sys.argv[1]=="driver":
        driver(*sys.argv[2:])
    else:
        main(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
