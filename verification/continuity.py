"""Two signed deliveries, one fresh migrated profile. No command, device or account inputs."""
from contextlib import closing
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
RELEASES = {
    21: ("3325829f7c5c77fd817a176ebd6059dc6f28e164","93365f1efa861d3d025794f7a5ccd988a3193c8dad1ac4906995d33531c920f0"),
    22: ("068073d5a756055008a261281492309004dd8092","958c0a9118ae80c2258fedfea7fba1ed666a4add4dfde43c7e236f970bc3a255"),
}
BODIES = ("чай","кофе","обед","свечи")
PHRASES = ("солнечного утра","ясного утра","добрых снов")
INITIAL = "проверить почту 📝"
QUESTION = "открой блокнот"
ARCHIVE = "chat-089.json"


def db_rows(path,sql):
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as db:
        return db.execute(sql).fetchall()


def frozen(profile):
    return {f:sha256((profile/f).read_bytes()).hexdigest()
            for f in (ARCHIVE,"import-089.json","settings.json","format.db")}


def check(condition,message):
    if not condition:
        raise ValueError(message)


def chat_step(h,assets,version,index):
    from skynet.chat import Chat
    chat = Chat(None,h.profile.path,assets.get("chat"))
    try:
        archived = version==22
        check(chat.dialogs.count()==1+archived and chat.messages.count()==index,"chat count")
        for i in range(index):
            check(f"шаг {i}" in chat.messages.item(i).text(),"live history")
        if archived:
            chat.dialogs.setCurrentIndex(0)
            check(chat.archived() and not chat.send.isEnabled() and chat.messages.count()==1 and
                  QUESTION in chat.messages.item(0).text(),"archived conversation")
            chat.dialogs.setCurrentIndex(1)
        chat.remember(f"шаг {index}",None,"cancelled","Отменено.",dict(state="cancelled"))
        check(chat.messages.count()==index+1,"chat append")
        return [int(archived),chat.messages.count()]
    finally:
        chat.close()
        chat.db.close()


def worker(payload):
    """Run only the source snapshot matching the sending or receiving slot."""
    from PySide6.QtWidgets import QApplication
    from skynet.assets import Assets
    from skynet.desk import settings
    from skynet.host import Host
    from skynet.interface import Console
    from skynet.language import Understanding
    from skynet.native import Windows
    from skynet.profile import home
    from skynet.kernel.coordinator import digest
    app = QApplication([])
    name,index,version = payload["name"],payload["index"],payload["version"]
    root = home(name)
    check(name=="desk-089-"+payload["fingerprint"][:24] and frozen(root)==payload["sealed"],"profile identity")
    assets = Assets(Path(payload["assets"]))
    mode = payload["mode"]
    def interrupt(point):
        if mode=="cut" and point==("armed" if index==3 else "written"):
            os._exit(84 if point=="armed" else 85)
    port = Windows(assets,Understanding(),settings(root/"settings.json"))
    check(port.options["speed"]==108 and not any(port.options[k] for k in
          ("network","capture","system","record_mic","loopback","spoken","tray")),"settings reset")
    with closing(Host(name,platform=port,step=interrupt)) as h:
        check(h.profile.inspect()["version"]==(2 if mode=="seed" else 3) and not h.profile.db.execute(
              "SELECT 1 FROM external").fetchone(),"queue only")
        c = Console(h)
        if mode=="seed":
            ids = []
            for phrase in PHRASES:
                q = c.invoke("teach","phrase",phrase,"GREET")
                r = c.invoke("approve",q["nonce"])
                check(r["status"]=="LEARNED","teach")
                ids.append(r["id"])
            c.invoke("save")
            c.invoke("disable","MUTE")
            q = c.invoke("text","напомни через три секунды звонок")
            check(c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","short reminder")
            until = time.monotonic()+7
            while not h.world.alerts() and time.monotonic()<until:
                time.sleep(.04)
            [(uid,body)] = h.world.alerts()
            check(body=="звонок","due")
            c.invoke("ack",uid)
            return dict(ids=ids,ack=uid,scope=h.profile.scope)
        check(h.profile.scope==payload["scope"],"different profile")
        if mode=="cut":
            if index==1:
                c.invoke("revoke",payload["ids"][1])
                c.invoke("erase",payload["ids"][2])
            event = h.event("напомни через час "+BODIES[index],uid=f"row-{index}")
            q = h.submit(event)
            check(q.get("code")=="action" and q["preview"]["target"]["body"]==BODIES[index],"wrong action")
            h.confirm(q["nonce"])
            raise ValueError("missed crash")
        check(mode=="read","mode")
        c.invoke("restore")
        facts = h.memory.records()
        active = 1 if index>=1 else 3
        check([r["id"] for r in facts]==payload["ids"][:active],"resurrected")
        skills = [c.invoke("text",phrase).get("skill") for phrase in PHRASES]
        check(skills==["GREET"]*active+[None]*(3-active),"recall")
        db = h.profile.db
        if index>=1:
            check({r[0] for r in db.execute("SELECT id FROM revoked")}==set(payload["ids"][1:]),"tombstones")
            for table in ("facts","saved"):
                check(not db.execute("SELECT 1 FROM "+table+" WHERE id=?",(payload["ids"][2],)).fetchone(),"erased")
        check(c.invoke("inspect")["disabled"]==["MUTE"] and
              c.invoke("text","выключи звук")["status"]=="DENIED","disabled")
        count = min(index+1,3)
        rows = h.read("LIST_REMINDERS")["value"]
        check(sorted(r["body"] for r in rows)==sorted([INITIAL,"звонок",*BODIES[:count]]),"lost or repeated")
        check(not h.world.alerts() and db_rows(root/"world.db","SELECT id FROM delivered")==[(payload["ack"],)],
              "acknowledgement lost")
        snapshot = h.world.snapshot()
        check(snapshot[0]==count+2,"duplicate revision")
        for i in range(index+1):
            ident = f"row-{i}"
            op = digest([payload["scope"],ident])[:32]
            check(db.execute("SELECT status FROM certainty WHERE id=?",(op,)).fetchone()[0]==
                  ("UNKNOWN" if i==3 else "SUCCEEDED"),"receipt")
            check([r["body"] for r in rows if r["id"]==op]==([BODIES[i]] if i<3 else []),"wrong effect")
            r = h.submit(h.event("напомни через час "+BODIES[i],uid=ident))
            check(r==dict(status="DENIED",code="consumed"),"replay")
        check(h.world.snapshot()==snapshot and not h.pending,"retried")
        blocked = None
        if index==3:
            q = c.invoke("text","напомни через час проба")
            if q["status"]=="ASK":
                q = c.invoke("approve",q["nonce"])
            blocked = q.get("code")
            check(q["status"]=="DENIED" and blocked=="disabled_or_unresolved" and
                  h.world.snapshot()==snapshot,"unresolved")
        chats = chat_step(h,assets,version,payload["visit"])
        check(not db.execute("SELECT 1 FROM external").fetchone(),"external activity")
        return dict(skills=skills,items=len(rows),revision=snapshot[0],chat=chats,denied=index+1,
                    bodies=[r["body"] for r in rows],blocked=blocked,
                    alerts=len(h.world.alerts()),unknown=bool(h.world.pending()),external=0)


def observe(executable,name,root,index):
    """Only this subprocess has the actual Host between the two independent DB reads."""
    import msvcrt
    control = root/"control.db"
    sql = "SELECT id,status FROM certainty ORDER BY rowid"
    before = db_rows(control,sql)
    check(len(before)==3+index and before[-1][1]=="ARMED" and
          all(v=="SUCCEEDED" for _,v in before[:-1]),"precondition")
    world = (root/"world.db").read_bytes()
    proc = subprocess.Popen([executable,"--profile",name],cwd=executable.parent,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        until = time.monotonic()+25
        while proc.poll() is None and time.monotonic()<until:
            after = db_rows(control,sql)
            if before!=after:
                break
            time.sleep(.04)
        check(proc.poll() is None and before!=after,"no EXE reconciliation")
        with (root/"owner.lock").open("rb+") as f:
            try:
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as exc:
                check(exc.errno==13,"other lock error")
            else:
                raise ValueError("unlocked profile")
        check(after==before[:-1]+[(before[-1][0],"UNKNOWN" if index==3 else "SUCCEEDED")],"EXE status")
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)
    check(proc.returncode==1 and after==db_rows(control,sql) and world==(root/"world.db").read_bytes(),
          "restart changed world")
    return dict(pre=[r[1] for r in before],post=[r[1] for r in after],exit=proc.returncode,
                world_same=True,owner_locked=True)


def exercise(stand,lab,*,review=False):
    import package
    from slots import exclusive,state
    from skynet import transfer
    from skynet.assets import Assets
    from skynet.profile import LAB,home,token,Profile
    from skynet.vosk_pack import local
    local(LAB)
    for scratch in (LAB/"desktop-b-runtime",LAB/"desktop-b-runtime"/"local"):
        scratch.mkdir(exist_ok=True)
        local(scratch)
    signed = {}
    packages = {}
    for version,(rev,pin) in RELEASES.items():
        work = stand/f"build{version}"
        doc = package.verify(work,pin)
        check(doc["sources"]==package.sources(rev),"unmatched source")
        archive = subprocess.check_output(["git","archive","--format=zip",rev,"src"],cwd=ROOT)
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            z.extractall(lab/str(version))
        check(package.inventory(lab/str(version)/"src")==doc["sources"],"source extraction")
        packages[version] = work,pin
        signed[version] = doc
    # Current transfer is used only to create new synthetic data. Never find or accept an owner profile.
    folder = lab/"imports"/"fixture"
    (folder/"data").mkdir(parents=True)
    transfer.write(folder/"desktop-voice.json",dict(voice="pavel",speed=108,volume=11))
    now = int(time.time())
    transfer.write(folder/"data/reminders.json",dict(version=1,reminders=[
        dict(id=token(),text=INITIAL,created_at_epoch=now-20,due_at_epoch=now+7200)]))
    source = folder/transfer.HISTORY
    source.parent.mkdir()
    with closing(sqlite3.connect(source)) as db:
        for ddl in transfer.TABLES.values():
            db.execute(ddl)
        from skynet.chat import VERSION,IMPLEMENTATION,SNAPSHOT
        db.execute("INSERT INTO dialogs VALUES(1,'01.01 10:00')")
        db.execute("INSERT INTO turns VALUES(1,1,?,?,?,?,?,?,?,?)",
                   (VERSION,IMPLEMENTATION,SNAPSHOT,QUESTION,None,"cancelled","Отменено.","{}"))
        db.commit()
    package.install(lab,*packages[21])
    first = state(lab)[0]
    assets = Assets(lab/first/"assets",stand=lab)
    plan = transfer.preview(assets,"fixture")
    check(not home(plan.name).exists(),"fresh profile")
    name = transfer.install(assets,plan)
    root = home(name)
    sealed = frozen(root)
    meta = dict(name=name,fingerprint=plan.fingerprint,sealed=sealed)
    def invoke(version,mode,index=0):
        slot = lab/state(lab)[0]
        request = dict(meta,assets=str(slot/"assets"),index=index,version=version,mode=mode)
        boot = ("import sys,runpy,json;sys.path[:0]=sys.argv[1:3];"
                "print(json.dumps(runpy.run_path(sys.argv[3])['worker'](json.load(sys.stdin))))")
        proc = subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",boot,lab/str(version)/"src",
                              stand/"deps",Path(__file__).resolve()],input=json.dumps(request).encode(),
                              stdout=subprocess.PIPE,timeout=45)
        if mode=="cut":
            check(proc.returncode==(84 if index==3 else 85),"sender failed")
            return proc.returncode
        proc.check_returncode()
        return json.loads(proc.stdout)
    with exclusive(lab):
        package.checked_slot(lab,first,signed[21])
        meta.update(invoke(21,"seed"))
    # The second reminder deliberately upgrades a single-entry store to queue-1.
    upgraded = frozen(root)
    check([k for k in sealed if sealed[k]!=upgraded[k]]==["format.db"] and
          db_rows(root/"format.db","SELECT scope,version,dialect FROM format")==
          [(meta["scope"],3,"queue-1")],"schema promotion")
    meta["sealed"] = sealed = upgraded
    try:
        with closing(Profile(name,desktop=False)):
            raise ValueError("old reader accepted queue")
    except ValueError as exc:
        check(str(exc)=="newer_schema","schema guard")
    baseline = transfer.inventory(root)
    package.install(lab,*packages[22])
    package.rollback(lab,*packages[21],state(lab)[0])
    check(state(lab)[0]==first and transfer.inventory(root)==baseline,"rollback before writes")
    rows = []
    sender = 21
    for i,receiver in enumerate((22,21,22,21)):
        with exclusive(lab):
            package.checked_slot(lab,state(lab)[0],signed[sender])
            cut = invoke(sender,"cut",i)
        prior = state(lab)[0]
        if receiver==22:
            package.install(lab,*packages[22])
        else:
            package.rollback(lab,*packages[21],prior)
        check(state(lab)[1]==prior,"wrong predecessor")
        with exclusive(lab):
            slot = package.checked_slot(lab,state(lab)[0],signed[receiver])
            check(frozen(root)==sealed,"changed input")
            transition = observe(slot/"SkynetVS.exe",name,root,i)
            meta["visit"] = i
            seen = invoke(receiver,"read",i)
            check(frozen(root)==sealed,"profile changed")
        rows.append(dict(sender=sender,receiver=receiver,cut=cut,transition=transition,observed=seen))
        sender = receiver
    check(transfer.preview(assets,"fixture")==plan,"modified source")
    for filename in ("format.db","world.db","control.db","timer.db","chat.sqlite3"):
        check(db_rows(root/filename,"PRAGMA integrity_check")==[("ok",)],"integrity")
    if review:
        sys.path.insert(0,str(ROOT/"verification"))
        import dispute_cases
        return dispute_cases.exercise(name,assets)
    return dict(releases=[dict(version=k,revision=rev,pin=pin,zip=signed[k]["zip"],
                               exe=signed[k]["files"]["SkynetVS.exe"]) for k,(rev,pin) in RELEASES.items()],
                format=[2,3],reader="newer_schema",unchanged_before_write=True,databases=5,rows=rows,
                stable=sorted(sealed),speed=108,acknowledged=1,disabled="MUTE")


if __name__=="__main__":
    sys.path[:0] = [str(ROOT/"ops"),str(ROOT/"src")]
    from slots import local,state
    from vault import freeze
    stand = local(Path(sys.argv[1]))
    check(shutil.disk_usage(stand).free>=4*1024**3,"need 4 GiB on D:")
    before = state(stand)
    with tempfile.TemporaryDirectory(prefix="continuity-",dir=stand) as folder:
        review = sys.argv[3:]==["--review"]
        result = exercise(stand,Path(folder),review=review)
    check(not Path(folder).exists() and before==state(stand),"disposable stand")
    out = stand/(("disputes-" if review else "continuity-")+sys.argv[2]+".json")
    with out.open("xb") as f:
        f.write(freeze(result))
    print(out)
