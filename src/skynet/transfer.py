"""Owner-initiated Desktop 0.8.9 copy. Never merge into a running or existing profile."""
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import time
from datetime import datetime

from . import profile as _profile
from . import vosk_pack as _vosk_pack
from .chat import ARCHIVE
from .host import Host
from .language import Understanding
from .native import Windows
from .profile import check,home,token
from .vosk_pack import local,plain

HISTORY = "cognitive-lab-chat/history.sqlite3"
TABLES = {
    "dialogs":"CREATE TABLE dialogs (id INTEGER PRIMARY KEY, created TEXT NOT NULL)",
    "turns":"""CREATE TABLE turns (id INTEGER PRIMARY KEY, dialog INTEGER NOT NULL,
                version TEXT, implementation TEXT, snapshot TEXT, question TEXT, reply TEXT,
                state TEXT, answer TEXT, diagnostic TEXT)"""
}


def history(raw):
    """Project an offline copy onto display data. Never attach a supplied DB to the profile."""
    from .chat import VERSION,IMPLEMENTATION,SNAPSHOT
    from contextlib import closing
    import sqlite3
    check(raw[:16]==b"SQLite format 3\x00" and raw[18:20]==b"\x01\x01","history")
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(raw)
        db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE,True)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,2**21)
        end = time.monotonic()+3
        db.set_progress_handler(lambda: int(time.monotonic()>end),1000)
        schema = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema LIMIT 3").fetchall()
        check(len(schema)==2 and all(kind=="table" and name==table and name in TABLES and
              sql.split()==TABLES[name].split() for kind,name,table,sql in schema),"chat_schema")
        check(db.execute("PRAGMA integrity_check(1)").fetchall()==[("ok",)],"history")
        dialogs = {}
        for ident,created in db.execute("SELECT id,created FROM dialogs ORDER BY id"):
            check(0<ident<=2147483647 and len(dialogs)<500 and type(created) is str and
                  re.fullmatch(r"[0-9]{2}\.[0-9]{2} [0-9]{2}:[0-9]{2}",created),"chat_dialog")
            dialogs[ident] = (created,[])
        check(dialogs,"chat_empty")
        for i,row in enumerate(db.execute("SELECT * FROM turns ORDER BY id")):
            key,dialog,v,impl,snap,q,r,state,answer,diagnostic = row
            check(i<5000 and key>0 and type(dialog) is int and dialog in dialogs and
                  (v,impl,snap)==(VERSION,IMPLEMENTATION,SNAPSHOT),"chat_source")
            check(all(type(s) is str and len(s)<=limit and "\x00" not in s for s,limit in
                      [(q,8000),(r if r is not None else "",8000),(answer,200000),(diagnostic,2**21)]),"chat_text")
            check(state in ("technical_error","timeout","cancelled","missing","unknown_concept","ambiguous",
                            "unsupported","unparsed","proved","unproved","inexpressible","transfer_loss"),"chat_state")
            # Failed worker replies can contain local paths, stdout, stderr or a traceback.
            public = None
            if state=="technical_error":
                answer = "Техническая ошибка. Подробности оставлены в исходнике."
            elif state=="proved":
                record = json.loads(diagnostic,object_pairs_hook=unique)
                reading = record["reading"]
                public = record["proof"]["certificate"]["public"]
                check(record["mode"]=="independent" and reading["question"]==q and reading["reply"]==r
                      and record["proof"]["state"]=="proved" and type(public) is dict,"chat_proof")
                public = json.dumps(public,ensure_ascii=False,allow_nan=False)
                check(len(public)<2**21,"chat_public")
            dialogs[dialog][1].append((key,q,r,state,answer,public))
        return tuple((ident,created,tuple(rows)) for ident,(created,rows) in dialogs.items())


def offline(path):
    check(not any(os.path.lexists(str(path)+suffix) for suffix in ("-wal","-shm","-journal")),"chat_busy")


FILES = {HISTORY:16*2**20,"desktop-input.json":2048,"desktop-voice.json":2048,"recording.json":32768,
         "data/reminders.json":2**20}
VOICES = {"irina":"irina","pavel":"pavel","ruslan":"ruslan","ru-RU-SvetlanaNeural":"edge"}


@dataclass(frozen=True)
class Preview:
    source: Path
    fingerprint: str
    settings: tuple
    items: tuple
    excluded: tuple
    archive: tuple

    @property
    def name(self):
        return "desk-089-"+self.fingerprint[:24]


def unique(pairs):
    check(len(dict(pairs))==len(pairs),"duplicate_key")
    return dict(pairs)


def copy_path(assets,name):
    check(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}",name) and not Path(name).is_reserved(),"source")
    root = assets.pack.root.parent/"imports"/name
    allowed = (_profile.LAB,_vosk_pack.LAB) if _profile.LAB.is_relative_to(_vosk_pack.LAB) else (_profile.LAB,)
    check(any(r in root.parents for r in allowed),"lab")
    local(root)
    return root


def contents(folder):
    local(folder)
    data = {}
    hashes = {}
    for key,limit in FILES.items():
        path = folder/key
        try:
            if path.parent!=folder:
                plain(path.parent)
            plain(path)
        except FileNotFoundError:
            continue
        check(path.is_file() and path.stat().st_nlink==1 and path.resolve(strict=True)==path,"source_link")
        with path.open("rb") as f:
            raw = f.read(limit+1)
        check(len(raw)<=limit,"size")
        if key==HISTORY:
            offline(path)
            try:
                obj = history(raw)
                check(len(json.dumps(obj,ensure_ascii=False).encode())<=32*2**20,"chat_size")
            except Exception as exc:
                raise ValueError("history") from exc
        else:
            obj = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=unique)
            check(type(obj) is dict,"object")
        data[key] = obj
        hashes[key] = sha256(raw).hexdigest()
    check(data,"empty")
    return data,sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()


def preferences(files):
    changes = {}
    if "desktop-input.json" in files:
        d = files["desktop-input.json"]
        check(set(d)=={"microphone","large"} and type(d["microphone"]) is str and
              len(d["microphone"])<=512 and d["microphone"].isprintable() and type(d["large"]) is bool,"input")
        changes.update(device=d["microphone"],model="large" if d["large"] else "small")
    if "desktop-voice.json" in files:
        d = files["desktop-voice.json"]
        check(set(d)=={"voice","speed","volume"} and type(d["voice"]) is str and d["voice"] in VOICES
              and type(d["speed"]) is int and 70<=d["speed"]<=140
              and type(d["volume"]) is int and 0<=d["volume"]<=100,"voice")
        changes.update(voice=VOICES[d["voice"]],speed=d["speed"],gain=d["volume"])
    if "recording.json" in files:
        d = files["recording.json"]
        check(set(d)=={"folder","video","audio","microphone","system"} and type(d["folder"]) is str
              and type(d["video"]) is int and d["video"] in (0,1)
              and type(d["audio"]) is int and d["audio"] in (96000,128000,192000)
              and type(d["microphone"]) is bool and type(d["system"]) is bool,"recording")
        changes.update(quality=d["video"],bitrate=d["audio"])
    return tuple(changes.items())


def reminders(repo,now):
    check(set(repo)=={"version","reminders"} and type(repo["version"]) is int and repo["version"]==1
          and type(repo["reminders"]) is list,"version")
    ids = set()
    rows = []
    for row in repo["reminders"]:
        check(type(row) is dict and set(row)=={"id","text","created_at_epoch","due_at_epoch"},"fields")
        uid,body = row["id"],row["text"]
        check(type(uid) is str and uid.strip() and uid==uid.strip() and uid not in ids,"duplicate")
        ids.add(uid)
        check(type(body) is str and body.isprintable() and 1<=len(body)<=500
              and body==" ".join(body.split()),"body")
        created,due = row["created_at_epoch"],row["due_at_epoch"]
        check(all(type(t) in (int,float) and 0<t<253402300800 for t in (created,due)),"time")
        rows.append((created,math.ceil(due),body))
    eligible,excluded = [],[]
    for _,due,body in sorted(rows,key=lambda r:r[0]):
        reason = ("срок прошёл" if due<=now else "за пределами 30 дней" if due>now+30*86400 else
                  "больше 120 знаков" if len(body)>120 else "повтор" if (due,body) in eligible else
                  "лимит очереди" if len(eligible)>=256 else "")
        if reason:
            excluded.append((reason,due,body))
        else:
            eligible.append((due,body))
    return tuple(eligible),tuple(excluded)


def preview_folder(folder: Path) -> Preview:
    root = Path(folder)
    files,fingerprint = contents(root)
    items,excluded = reminders(files.get("data/reminders.json",dict(version=1,reminders=[])),int(time.time()))
    return Preview(root,fingerprint,preferences(files),items,excluded,files.get(HISTORY,()))


def preview(assets,name):
    return preview_folder(copy_path(assets,name))


def _has_import_files(folder: Path) -> bool:
    for key in FILES:
        path = folder/key
        try:
            if path.parent!=folder:
                plain(path.parent)
            plain(path)
        except (FileNotFoundError,ValueError):
            continue
        if path.is_file():
            return True
    return False


def list_import_sources(assets,outer_lab_profile: Path | None = None) -> list[tuple[str,str,Path]]:
    sources: list[tuple[str,str,Path]] = []
    if outer_lab_profile is not None:
        try:
            outer = Path(outer_lab_profile)
            local(outer)
            if _has_import_files(outer):
                sources.append(("installed",f"Профиль 0.8.9 Lab ({outer.name})",outer))
        except (OSError,ValueError):
            pass
    if assets is not None and getattr(assets,"pack",None) is not None and _profile.INSTALLED_MODELS_ROOT is None:
        imports_dir = assets.pack.root.parent/"imports"
        allowed = (_profile.LAB,_vosk_pack.LAB) if _profile.LAB.is_relative_to(_vosk_pack.LAB) else (_profile.LAB,)
        try:
            if any(r in imports_dir.parents for r in allowed) and imports_dir.is_dir():
                local(imports_dir)
                for entry in sorted(imports_dir.iterdir(),key=lambda p:p.name):
                    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}",entry.name) or Path(entry.name).is_reserved():
                        continue
                    try:
                        local(entry)
                        if _has_import_files(entry):
                            sources.append(("stand",entry.name,entry))
                    except (OSError,ValueError):
                        continue
        except (OSError,ValueError):
            pass
    return sources


def write(path,obj):
    with path.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(obj,f,ensure_ascii=False,sort_keys=True)
        f.flush()
        os.fsync(f.fileno())


def verify(h,plan,expected):
    from .desk import settings
    actual = h.read("LIST_REMINDERS")["value"]
    check([(v["deadline"],v["body"]) for v in actual]==sorted(plan.items,key=lambda r:r[0]),"readback")
    check(settings(h.profile.path/"settings.json")==expected and not h.world.pending() and
          not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"profile")
    archive = h.profile.path/ARCHIVE
    if plan.archive:
        check(archive.read_text("utf-8")==json.dumps(plan.archive,ensure_ascii=False),"archive")
    else:
        check(not archive.exists(),"unexpected_archive")
    operations = {v["id"] for v in actual}
    records = h.profile.db.execute("SELECT id,skill,status FROM certainty").fetchall()
    check({(r[0],r[1],r[2]) for r in records}=={(op,"CREATE_REMINDER","SUCCEEDED") for op in operations}
          and len(operations)==len(plan.items),"receipts")


def inventory(root):
    local(root)
    result = {}
    for p in root.iterdir():
        check(plain(p).is_file() and p.stat().st_nlink==1,"stage_link")
        result[p.name] = sha256(p.read_bytes()).hexdigest()
    return result


def install(assets,plan,*,step=lambda point:None):
    """Only invoked after approval of the entire displayed list."""
    from .desk import DEFAULTS
    check(plan.items or plan.settings or plan.archive,"no_selection")
    target = home(plan.name)
    check(not os.path.lexists(target) and preview(assets,plan.source.name)==plan,"changed")
    expected = dict(DEFAULTS,**dict(plan.settings))
    name = "import-"+token()
    stage = home(name)
    h = Host(name,True,platform=Windows(assets,Understanding(),{}))
    try:
        write(stage/"settings.json",dict(plan.settings))
        if plan.archive:
            write(stage/ARCHIVE,plan.archive)
            step("archive")
        for due,body in plan.items:
            q = h.draft_import_reminder(due,body)
            check(q.get("code")=="action" and q["preview"]["skill"]=="CREATE_REMINDER" and
                  q["preview"]["target"]["body"]==body and q["preview"]["target"]["deadline"]==due,"consent")
            check(h.confirm(q["nonce"])["status"]=="SUCCEEDED","create")
            step("row")
        verify(h,plan,expected)
        receipt = dict(source=plan.fingerprint,count=len(plan.items),omitted=len(plan.excluded))
        if plan.archive:
            receipt.update(dialogs=len(plan.archive),turns=sum(len(d[2]) for d in plan.archive),
                           archive=sha256((stage/ARCHIVE).read_bytes()).hexdigest())
        write(stage/"import-089.json",receipt)
    finally:
        h.close()
    h = Host(name,platform=Windows(assets,Understanding(),{}))
    try:
        verify(h,plan,expected)
    finally:
        h.close()
    proof = inventory(stage)
    step("before")
    check(preview(assets,plan.source.name)==plan and proof==inventory(stage),"changed")
    # Windows refuses to replace an existing directory. Both names are direct children of LAB.
    os.rename(stage,target)
    step("after")
    check(inventory(target)==proof,"published")
    return plan.name


def _already_imported(target: Path,fingerprint: str) -> bool:
    local(target)
    ready_file = plain(target/"ready")
    receipt_file = plain(target/"import-089.json")
    check(ready_file.is_file() and ready_file.read_bytes()==b"SV-LAB-1","published")
    check(receipt_file.is_file(),"published")
    doc = json.loads(receipt_file.read_bytes().decode("utf-8"),object_pairs_hook=unique)
    check(type(doc) is dict and doc.get("source")==fingerprint,"published")
    return True


def install_folder(assets,folder: Path,plan: Preview,*,step=lambda point:None) -> tuple[str,bool]:
    """Idempotent folder import for 1-click wizard. Never mutates source folder."""
    from .desk import DEFAULTS
    folder = Path(folder)
    check(plan.items or plan.settings or plan.archive,"no_selection")
    target = home(plan.name)
    if os.path.lexists(target):
        _already_imported(target,plan.fingerprint)
        return plan.name,False
    check(plan.source==folder and preview_folder(folder)==plan,"changed")
    expected = dict(DEFAULTS,**dict(plan.settings))
    name = "import-"+token()
    stage = home(name)
    published = False
    try:
        h = Host(name,True,platform=Windows(assets,Understanding(),{}))
        try:
            write(stage/"settings.json",dict(plan.settings))
            if plan.archive:
                write(stage/ARCHIVE,plan.archive)
                step("archive")
            for due,body in plan.items:
                q = h.draft_import_reminder(due,body)
                check(q.get("code")=="action" and q["preview"]["skill"]=="CREATE_REMINDER" and
                      q["preview"]["target"]["body"]==body and q["preview"]["target"]["deadline"]==due,"consent")
                check(h.confirm(q["nonce"])["status"]=="SUCCEEDED","create")
                step("row")
            verify(h,plan,expected)
            receipt = dict(source=plan.fingerprint,count=len(plan.items),omitted=len(plan.excluded))
            if plan.archive:
                receipt.update(dialogs=len(plan.archive),turns=sum(len(d[2]) for d in plan.archive),
                               archive=sha256((stage/ARCHIVE).read_bytes()).hexdigest())
            write(stage/"import-089.json",receipt)
        finally:
            h.close()
        h = Host(name,platform=Windows(assets,Understanding(),{}))
        try:
            verify(h,plan,expected)
        finally:
            h.close()
        proof = inventory(stage)
        step("before")
        check(preview_folder(folder)==plan and proof==inventory(stage),"changed")
        try:
            os.rename(stage,target)
            published = True
        except FileExistsError:
            _already_imported(target,plan.fingerprint)
            return plan.name,False
        step("after")
        check(inventory(target)==proof,"published")
        return plan.name,True
    finally:
        if not published and stage.exists():
            shutil.rmtree(stage,ignore_errors=True)


def describe(plan):
    lines = [f"Копия Desktop 0.8.9  ·  {plan.source}",f"Новый профиль  ·  {plan.name}",
             "Текущий профиль останется открытым. Настройки безопасности сбросятся.",
             "Папка старых записей, разрешения, учётные данные и модели не копируются.",""]
    if plan.archive:
        lines.extend([f"Архив чата  ·  диалогов {len(plan.archive)}, сообщений {sum(len(d[2]) for d in plan.archive)}",
                      "Копируются вопросы, уточнения, ответы и публичные доказательства для чтения.",
                      "Служебная диагностика и детали технических ошибок останутся в исходнике.",
                      "Авторство и правильность архивных ответов не проверяются.",""])
    labels = {"device":"Микрофон","model":"Модель Vosk","voice":"Голос","speed":"Темп, %",
              "gain":"Громкость речи, %","quality":"Видео","bitrate":"Битрейт звука, бит/с"}
    for key,value in plan.settings:
        if key=="quality":
            value = ("720p · 15 FPS","1080p · 30 FPS")[value]
        elif key=="device" and not value:
            value = "Системный вход"
        lines.append(labels[key]+"  ·  "+str(value))
    if dict(plan.settings).get("model")=="large":
        lines.append("Для большой модели нужен установленный пакет и доступная память.")
    lines.append(f"\nК переносу напоминаний  ·  {len(plan.items)}")
    for due,body in plan.items:
        lines.append(time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(due))+"  ·  "+body)
    lines.append(f"\nОстанутся только в исходнике  ·  {len(plan.excluded)}")
    for why,due,body in plan.excluded:
        try:
            when = datetime.fromtimestamp(due).strftime("%d.%m.%Y %H:%M:%S")
        except (ValueError,OSError,OverflowError):
            when = f"Unix {due}"
        lines.append(f"{why}  ·  {when}  ·  {body}")
    return "\n".join(lines)


def failure(exc):
    if isinstance(exc,FileExistsError) and re.fullmatch("desk-089-[a-f0-9]{24}",str(exc)):
        return "Профиль "+str(exc)+" уже существует. Замена запрещена."
    if isinstance(exc,FileNotFoundError):
        return "Проверьте наличие копии в папке imports."
    return {"empty":"Нет настроек, чата или напоминаний Desktop 0.8.9.",
            "history":"Не удалось проверить историю чата 0.8.9. Сверьте формат и размер.",
            "chat_busy":"Используйте копию истории после полного закрытия старого приложения.",
            "source":"Укажите только имя папки из латинских букв, цифр, дефиса или подчёркивания.",
            "changed":"После просмотра изменились данные или сроки. Сверьте профиль и повторите просмотр.",
            "published":"Не удалось подтвердить новый профиль. Перед использованием проверьте его."}.get(
                str(exc),"Перенос не подтверждён. Проверьте формат копии и состояние папки назначения.")


def review(assets,name,parent=None):
    from PySide6.QtWidgets import QDialog,QDialogButtonBox,QPlainTextEdit,QVBoxLayout,QCheckBox
    plan = preview(assets,name)
    if os.path.lexists(home(plan.name)):
        raise FileExistsError(plan.name)
    dialog = QDialog(parent)
    dialog.setWindowTitle("Перенос из Desktop 0.8.9")
    dialog.resize(700,520)
    layout = QVBoxLayout(dialog)
    text = QPlainTextEdit(readOnly=True)
    text.setPlainText(describe(plan))
    layout.addWidget(text)
    consent = QCheckBox("Подтверждаю перенос перечисленных данных в новый профиль")
    consent.setEnabled(bool(plan.settings or plan.items or plan.archive))
    layout.addWidget(consent)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel|QDialogButtonBox.Ok)
    accept = buttons.button(QDialogButtonBox.Ok)
    accept.setText("Создать профиль")
    accept.setEnabled(False)
    cancel = buttons.button(QDialogButtonBox.Cancel)
    cancel.setText("Отмена")
    cancel.setDefault(True)
    accept.setAutoDefault(False)
    consent.toggled.connect(accept.setEnabled)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec()!=QDialog.Accepted or not consent.isChecked():
        return None
    return install(assets,plan)
