"""Owner corrections across restarts. Windows audio, output and media isolated throughout."""
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QMessageBox

from skynet import output,win32
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.knowledge import PHRASE_ACTIONS
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check
from skynet.responses import preview


def controls(app,assets,model,name):
    port = Windows(assets,Understanding(model),DEFAULTS.copy())
    h = Host(name,True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    messages = []
    def answer(yes):
        def choose():
            dialog = QApplication.activeModalWidget()
            messages.append([yes,"можно потише" in dialog.text(),"Убавить громкость" in dialog.text()])
            dialog.button(QMessageBox.Yes if yes else QMessageBox.No).click()
        QTimer.singleShot(0,choose)
        view.teach_phrase()
    try:
        view.show()
        app.processEvents()
        phrase = "можно потише"
        view.phrase.setText("осталось в поле")
        view.send(phrase,typed=True)
        check(view.learn_input.isVisible() and view.draft=="тише","NLU suggestion")
        view.learn_input.click()
        check(view.phrase.text()=="осталось в поле" and not view.correction,"overwrite")
        view.phrase.clear()
        view.send(phrase,typed=True)
        h.admin("context","work")
        view.learn_input.click()
        check(not view.phrase.text(),"stale correction")
        h.admin("context","home")
        view.send("не надо громче",typed=True)
        check(not view.correction,"negative")
        view.send(phrase,typed=True)
        view.learn_input.click()
        check(view.stack.currentIndex()==2 and not view.meaning.currentData() and
              view.phrase.text()==phrase and "Убавить громкость" in view.lesson_note.text() and
              not h.pending and not h.memory.records(),"owner label")
        view.meaning.setCurrentIndex(view.meaning.findData("VOLUME_DOWN"))
        view.phrase.setText("другая фраза")
        check(not view.meaning.currentData(),"stale choice")
        view.phrase.setText(phrase)
        view.meaning.setCurrentIndex(view.meaning.findData("VOLUME_DOWN"))
        answer(False)
        check(not h.memory.records() and not h.pending,"declined lesson")
        answer(True)
        [saved] = h.memory.records()
        check(saved["name"]==phrase and saved["value"]=="VOLUME_DOWN" and not view.phrase.text()
              and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"lesson only")
        c.invoke("save")
        return messages
    finally:
        view.exit()
        h.close()


def trials(app,assets,model,uid):
    name = "desk-correction-"+uid
    messages = controls(app,assets,model,name)
    port = Windows(assets,Understanding(),dict(DEFAULTS,headphones="B",speakers="A"))
    h = Host(name,platform=port)
    now = [h.ready()]
    h.clock = lambda:now[0]
    c = Console(h)
    view = Desktop(c,True)
    level = ["A",.42,False]
    writes = []
    class Device:
        def SetMasterVolumeLevelScalar(self,v,_):
            writes.append(round(v*100))
            level[1] = v
    def state():
        return Device(),level.copy()
    def outputs():
        devices = tuple(output.OutputDevice(k,"synthetic") for k in ("A","B","C"))
        return output.Outputs(devices,(level[0],level[0],"C"))
    phrase = "можно потише"
    from music_trials import Manager,isolated
    media = Manager()
    denials = []
    def denied(mode,result):
        check(result["status"]=="DENIED" and not h.pending,mode)
        denials.append([mode,result["code"]])
    def plan(name,skill,ident):
        q = c.invoke("text",name)
        if skill.startswith("MUSIC_"):
            check(q.get("code")=="media_lookup" and port.background.done.wait(5),"media preparation")
            q = c.invoke("collect_background")
        check(q.get("code")=="windows" and q["preview"]["skill"]==skill and
              q["preview"]["evidence"]==(ident,) and ident in preview(q) and name in preview(q) and
              PHRASE_ACTIONS[skill] in preview(q),"approval "+skill)
        return q["nonce"]
    try:
        with patch.object(win32,"volume",state),patch.object(output,"snapshot",outputs),patch.object(
                output,"level",lambda key:(.2,True)),patch.object(output,"_write") as change,isolated(media):
            [saved] = h.memory.records()
            ident = saved["id"]
            def request():
                return plan(phrase,"VOLUME_DOWN",ident)
            key = request()
            c.invoke("context","work")
            denied("context",c.invoke("approve",key))
            denied("other context",c.invoke("text",phrase))
            c.invoke("context","home")
            denied("suffix",c.invoke("text",phrase+" сейчас"))
            denied("negation",c.invoke("text","не "+phrase))
            c.invoke("disable","VOLUME_DOWN")
            denied("disabled",c.invoke("text",phrase))
            c.invoke("enable","VOLUME_DOWN")
            key = request()
            now[0] += 16
            denied("expired",c.invoke("approve",key))
            key = request()
            level[0] = "C"
            denied("new endpoint",c.invoke("approve",key))
            level[0] = "A"
            key = request()
            db = h.profile.db
            db.execute("UPDATE facts SET value='VOLUME_UP'")
            denied("modified pending",c.invoke("approve",key))
            denied("modified stored",c.invoke("text",phrase))
            db.execute("UPDATE facts SET value='VOLUME_DOWN'")
            db.execute("INSERT INTO facts SELECT 'other',kind,name,'VOLUME_UP',context,source,since,version FROM facts")
            denied("conflict",c.invoke("text",phrase))
            c.invoke("erase","other")
            key = request()
            denied("spoken yes",c.invoke("text","да",key))
            denied("spent",c.invoke("approve",key))
            check(not writes and not db.execute("SELECT 1 FROM external").fetchone(),"premature write")
            ticket = c.invoke("listen")["id"]
            word = c.invoke("final",ticket,phrase.upper())
            check("review" in word and not h.pending and not port.language.model,"no classifier")
            q = c.invoke("review",word["review"])
            check(q.get("code")=="windows" and q["preview"]["skill"]=="VOLUME_DOWN" and
                  q["preview"]["evidence"]==(ident,) and not writes,"review only")
            ok = c.invoke("approve",q["nonce"])
            check(ok["status"]=="SUCCEEDED" and writes==[32],"scalar")
            denied("duplicate",c.invoke("approve",q["nonce"]))
            key = request()
            c.invoke("erase",ident)
            denied("erased",c.invoke("approve",key))
            c.invoke("restore")
            denied("after restore",c.invoke("text",phrase))
            check(not h.memory.records(),"revival")
            invalid = []
            for code in sorted((port.skills|port.reads)-set(PHRASE_ACTIONS)):
                try:
                    c.invoke("teach","phrase","любимый момент",code)
                except ValueError as exc:
                    check(str(exc)=="invalid_lesson","forbidden operation")
                    invalid.append(code)
                else:
                    raise ValueError("unapproved skill")
            routes = []
            for skill in PHRASE_ACTIONS:
                lesson = c.invoke("teach","phrase","любимый момент",skill)
                learned = c.invoke("approve",lesson["nonce"])
                level[2] = skill=="UNMUTE"
                level[0] = "B" if skill=="AUDIO_OUTPUT_SPEAKERS" else "A"
                media.first.state = "Paused" if skill=="MUSIC_PLAY" else "Playing"
                key = plan("любимый момент",skill,learned["id"])
                c.invoke("cancel")
                check(c.invoke("approve",key)["status"]=="DENIED","cancel")
                c.invoke("erase",learned["id"])
                routes.append(skill)
            check(not change.called and writes==[32] and not media.first.calls and not media.second.calls,
                  "audio dispatch")
            journal = [list(row) for row in db.execute("SELECT skill,state FROM external ORDER BY rowid")]
            return dict(source="synthetic devices",lesson=messages,disabled_model=port.language.model is None,
                        routes=routes,refused=invalid,denied=denials,writes=writes,journal=journal)
    finally:
        view.exit()
        h.close()
