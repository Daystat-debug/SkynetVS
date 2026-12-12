"""Exercise the tagged writer against an isolated D: copy. Never touch an owner profile."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from skynet import transfer as t
from skynet.assets import Assets
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,home,LAB,token

REV = "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba"
WRITER = "9b12c0355c116524b796ae74d22d9a5f3cd53ff12b73ff653926d8c73e371f39"


CHAT = "2e77e2a3ffa10aa3c18b6c8852422437ac4b58aba9fcdb0dbfe5514de273cab2"


def conversation(work,folder,assets):
    raw = subprocess.check_output(["git","show",REV+":modules/desktop_chat.py"],cwd=ROOT)
    check(hashlib.sha256(raw).hexdigest()==CHAT,"chat writer")
    file = work/"chat_writer.py"
    file.write_bytes(raw)
    spec = importlib.util.spec_from_file_location("old_chat",file)
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    chat = writer.Chat(None,folder,assets.get("chat"))
    try:
        for text in ("В модуле hotword как получить очищенный текст для проверки префикса?","из первого текста"):
            chat.input.setPlainText(text)
            chat.submit()
            until = time.monotonic()+34
            while chat.active and time.monotonic()<until:
                app.processEvents()
                time.sleep(.025)
            check(not chat.active,"old chat timed out")
        chat.new_dialog()
        chat.remember("открой блокнот 📝",None,"cancelled","Запрос отменён.",dict(state="cancelled"))
        chat.remember("строка\nдва",None,"technical_error","Техническая ошибка. SECRET_TRACE",
                      dict(stderr="SECRET_TRACE",error="SECRET_TRACE"))
        chat.new_dialog()
        rows = chat.db.execute("SELECT id,question,reply,state,answer,diagnostic FROM turns ORDER BY id").fetchall()
        check([r[3] for r in rows]==["missing","proved","cancelled","technical_error"],"old rows")
    finally:
        chat.close()
        chat.db.close()
    expected = json.loads(rows[1][5])["proof"]["certificate"]["public"]
    return rows,expected


def chat_tests(assets,folder,plan,rows,expected):
    import sqlite3
    from contextlib import closing
    dialogs = plan.archive
    turns = [r for _,_,d in dialogs for r in d]
    check([len(d[2]) for d in dialogs]==[2,2,0] and [r[:5] for r in turns[:3]]==[r[:5] for r in rows[:3]]
          and turns[3][:4]==rows[3][:4] and json.loads(turns[1][5])==expected and "SECRET_TRACE" not in repr(plan),
          "chat readback")
    failures = []
    source = folder/t.HISTORY
    initial = source.read_bytes()
    for name in ("-wal","-shm","-journal"):
        extra = Path(str(source)+name)
        extra.touch(exist_ok=False)
        failures.append(refused(lambda:t.preview(assets,"fixture"),name))
        extra.unlink()
    source.write_bytes(initial[:105])
    failures.append(refused(lambda:t.preview(assets,"fixture"),"truncated"))
    source.write_bytes(initial)
    for reason,sql in [
            ("extra","CREATE TABLE more (id INTEGER PRIMARY KEY)"),
            ("view","CREATE VIEW addresses AS SELECT * FROM dialogs"),
            ("trigger","CREATE TRIGGER extra AFTER INSERT ON turns BEGIN DELETE FROM dialogs; END"),
            ("link","UPDATE turns SET dialog=999 WHERE id=2"),
            ("version","UPDATE turns SET version='0.99' WHERE id=1"),
            ("mismatch","UPDATE turns SET question='другой' WHERE id=2"),
            ("state","UPDATE turns SET state='success' WHERE id=4"),
            ("proof","UPDATE turns SET diagnostic='{}' WHERE id=2"),
            ("empty","DELETE FROM dialogs")]:
        with closing(sqlite3.connect(source)) as db:
            db.execute(sql)
            db.commit()
        failures.append(refused(lambda:t.preview(assets,"fixture"),reason))
        source.write_bytes(initial)
    def change(point):
        if point=="archive":
            with closing(sqlite3.connect(source)) as db:
                db.execute("UPDATE turns SET question='изменено' WHERE id=3")
                db.commit()
    failures.append(refused(lambda:t.install(assets,plan,step=change),"changed"))
    check(not home(plan.name).exists(),"early publish")
    source.write_bytes(initial)
    return dict(writer=CHAT,dialogs=[len(d[2]) for d in dialogs],states=[r[3] for r in turns],
                public_same=True,trace_copied=False,denied=failures)


def historical(work):
    raw = subprocess.check_output(["git","show",REV+":modules/reminder_repository.py"],cwd=ROOT)
    check(hashlib.sha256(raw).hexdigest()==WRITER,"writer")
    file = work/"writer.py"
    file.write_bytes(raw)
    spec = importlib.util.spec_from_file_location("old_writer",file)
    writer = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = writer
    spec.loader.exec_module(writer)
    return writer.ReminderRepository


def fixture(work,repo,now):
    folder = work/"imports"/"fixture"
    folder.mkdir(parents=True)
    t.write(folder/"desktop-voice.json",dict(voice="ru-RU-SvetlanaNeural",speed=140,volume=83))
    t.write(folder/"desktop-input.json",dict(microphone="Микрофон стенда",large=True))
    t.write(folder/"recording.json",dict(folder="old",microphone=True,system=True,audio=192000,video=1))
    (folder/".env").write_text("NO_IMPORT=fixture","utf-8")
    (folder/"unknown.bin").write_bytes(b"fixture")
    source = repo(folder/"data/reminders.json")
    for i,(after,body) in enumerate([(1800.1,"Проверить 📝"),(600,"открой блокнот"),(-10,"прошло"),
                                     (31*86400,"позже"),(800,"а"*121),(600,"открой блокнот")]):
        source.add(text=body,due_at_epoch=now+after,created_at_epoch=now-20+i)
    check(source.count()==6,"source")
    return folder


def readback(assets,plan,now):
    expected = dict(DEFAULTS,voice="edge",speed=140,gain=83,device="Микрофон стенда",model="large",
                    quality=1,bitrate=192000)
    def reopen():
        return Host(plan.name,platform=Windows(assets,Understanding(),{}),clock=lambda:now+601)
    h = reopen()
    try:
        t.verify(h,plan,expected)
        check(not (h.profile.path/".env").exists() and not (h.profile.path/"unknown.bin").exists(),"allowlist")
        receipt = json.loads((h.profile.path/"import-089.json").read_bytes())
        check(receipt==dict(source=plan.fingerprint,count=2,omitted=4,dialogs=3,turns=4,
                            archive=hashlib.sha256((h.profile.path/t.ARCHIVE).read_bytes()).hexdigest()),"receipt")
        records = Console(h).invoke("text","список напоминаний")["value"]
        observed = [[r["deadline"]-now,r["body"]] for r in records]
        check(observed==[[600,"открой блокнот"],[1801,"Проверить 📝"]],"deadline and data")
        check(h.profile.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]==3,"three events")
        [(uid,body)] = h.world.alerts()
        check(body=="открой блокнот","delivery")
        h.admin("ack",uid)
    finally:
        h.close()
    h = reopen()
    try:
        check(not h.world.alerts(),"delivery replay")
        t.verify(h,plan,expected)
    finally:
        h.close()
    return observed


def refused(fn,reason):
    try:
        fn()
    except (ValueError,OSError):
        return reason
    raise AssertionError(reason)


def invalid(assets,folder,now):
    bad = []
    for case in ("..","..\\folder","a/b","C:","CON"):
        bad.append(refused(lambda:t.copy_path(assets,case),"path"))
    def test(name,data):
        parent = folder.parent/name
        parent.mkdir()
        (parent/"desktop-voice.json").write_bytes(data)
        bad.append(refused(lambda:t.preview(assets,name),name))
    test("corrupt",b"{")
    test("oversize",b" "*2049)
    test("duplicate",b'{"speed":80,"speed":81,"voice":"pavel","volume":82}')
    test("boolean",b'{"speed":80,"voice":"pavel","volume":true}')
    test("fields",b'{"speed":80,"voice":"pavel","volume":85,"network":true}')
    alt = folder.parent/"linked"
    alt.mkdir()
    os.link(folder/"desktop-voice.json",alt/"desktop-voice.json")
    try:
        bad.append(refused(lambda:t.preview(assets,"linked"),"hardlink"))
    finally:
        (alt/"desktop-voice.json").unlink()
    row = dict(id="x",text="тест",created_at_epoch=now,due_at_epoch=now+1000)
    for reason,values in [("repeat_id",[row,row]),("infinite",[dict(row,due_at_epoch=float("inf"))]),
                          ("type",[dict(row,due_at_epoch=True)]),("control",[dict(row,text="а\nб")])]:
        bad.append(refused(lambda:t.reminders(dict(version=1,reminders=values),now),reason))
    many = [dict(row,id=str(i),text=str(i)) for i in range(257)]
    chosen,skipped=t.reminders(dict(version=1,reminders=many),now)
    check(len(chosen)==256 and skipped[0][0]=="лимит очереди","limit")
    return bad


def race(assets,work,side):
    plan = t.preview(assets,"pair")
    def barrier(point):
        if point!="before":
            return
        (work/side).touch(exist_ok=False)
        deadline = time.monotonic()+15
        while not all((work/item).exists() for item in ("left","right")):
            check(time.monotonic()<deadline,"concurrency")
            time.sleep(.025)
    try:
        t.install(assets,plan,step=barrier)
    except FileExistsError:
        raise SystemExit(17)
    raise SystemExit(0)


def interrupt(assets,mode):
    plan = t.preview(assets,"fixture")
    t.install(assets,plan,step=lambda point:os._exit(85) if point==mode else None)
    raise AssertionError("missed interruption")


def exercise(stand,work):
    now = int(time.time())
    repo = historical(work)
    folder = fixture(work,repo,now)
    assets = Assets(stand/"assets",stand=work)
    rows,expected = conversation(work,folder,assets)
    plan = t.preview(assets,"fixture")
    chat = chat_tests(assets,folder,plan,rows,expected)
    import skynet.chat as viewer
    damaged = work/"damaged"
    damaged.mkdir()
    t.write(damaged/"import-089.json",dict(archive="0"*64))
    t.write(damaged/t.ARCHIVE,plan.archive)
    from PySide6.QtWidgets import QApplication,QLabel
    app = QApplication.instance() or QApplication([])
    view = viewer.Chat(None,damaged,assets.get("chat"))
    try:
        check(view.send.isEnabled() and not view.archive and
              any("недоступен" in w.text() for w in view.findChildren(QLabel)),"damaged chat")
        chat["corrupt_isolated"] = True
    finally:
        view.close()
        view.db.close()
    reasons = [why for why,_,_ in plan.excluded]
    check(reasons==["срок прошёл","за пределами 30 дней","больше 120 знаков","повтор"],"skipped")
    target = home(plan.name)
    check(not target.exists(),"collision")
    failures = invalid(assets,folder,now)
    voice = folder/"desktop-voice.json"
    initial = voice.read_bytes()
    voice.write_bytes(initial+b" ")
    failures.append(refused(lambda:t.install(assets,plan),"changed"))
    voice.write_bytes(initial)
    with patch.object(t.time,"time",return_value=now+600):
        failures.append(refused(lambda:t.install(assets,plan),"elapsed"))
    check(not target.exists(),"premature publication")
    def change(point):
        if point=="before":
            voice.write_bytes(initial+b" ")
    failures.append(refused(lambda:t.install(assets,plan,step=change),"changed_during"))
    voice.write_bytes(initial)
    check(not target.exists(),"source revoked during copy")
    def child(mode):
        return [sys.executable,"-I","-B","-X","utf8","-c",
            "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')",
            str(stand/"deps"),str(Path(__file__).resolve()),str(stand),str(work),mode]
    observations = []
    for mode in ("archive","row","before","after"):
        process = subprocess.run(child(mode),timeout=45)
        check(process.returncode==85 and target.exists()==(mode=="after"),"interruption")
        observations.append([mode,process.returncode,target.exists()])
    before = t.inventory(target)
    failures.append(refused(lambda:t.install(assets,plan),"published"))
    check(before==t.inventory(target),"replacement")
    observed = readback(assets,plan,now)
    check(t.preview(assets,"fixture")==plan and repo(folder/"data/reminders.json").count()==6,"modified source")
    pair = work/"imports"/"pair"
    pair.mkdir()
    t.write(pair/"desktop-input.json",dict(microphone="fixture-"+token(),large=False))
    twin = t.preview(assets,"pair")
    procs = [subprocess.Popen(child(side)) for side in ("left","right")]
    codes = sorted(p.wait(timeout=45) for p in procs)
    check(codes==[0,17] and home(twin.name).is_dir(),"one publication")
    h = Host(twin.name,platform=Windows(assets,Understanding(),{}))
    try:
        t.verify(h,twin,dict(DEFAULTS,**dict(twin.settings)))
    finally:
        h.close()
    return dict(chat=chat,writer=WRITER,revision=REV,concurrent=codes,input_count=6,items=observed,excluded=reasons,limit=256,
                acknowledged=1,redelivered=0,cuts=observations,denied=failures,external=0,
                settings=["edge",140,83,"large","Микрофон стенда",1,192000],permissions=False,source_same=True)


if __name__=="__main__":
    stand = Path(sys.argv[1])
    check(LAB in stand.parents and stand.resolve()==stand,"stand")
    if len(sys.argv)==4:
        work = Path(sys.argv[2])
        check(work.parent==stand and work.name.startswith("migration-") and work.resolve()==work,"work")
        assets = Assets(stand/"assets",stand=work)
        if sys.argv[3] in ("left","right"):
            race(assets,work,sys.argv[3])
        interrupt(assets,sys.argv[3])
    with tempfile.TemporaryDirectory(dir=stand,prefix="migration-") as root:
        result = exercise(stand,Path(root))
    path = stand/("migration-"+sys.argv[2]+".json")
    t.write(path,result)
    print(path)
