"""Exercise Qt offscreen. The chat test runs an isolated synthetic Python child."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock,patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/"src"),str(root/"ops"),str(root/"verification")]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication,QPushButton
from skynet.assets import Assets
from skynet.chat import Chat
from skynet.desk import Desktop,settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB,home
from package import verify
import chat_context
import settings_trials
import voice_display
from audit import check_display


def check_drafts(path):
    chat = Chat(None,path,path)
    try:
        chat.input.setPlainText("draft-A\n ")
        chat.new_dialog()
        check(not chat.input.toPlainText(),"new dialog")
        chat.input.setPlainText("draft-B")
        chat.dialogs.setCurrentIndex(0)
        check(chat.input.toPlainText()=="draft-A\n ","first draft")
        with patch.object(QProcess,"start"):
            chat.send.click()
            chat.active[0].errorOccurred.emit(QProcess.FailedToStart)
            check(chat.input.toPlainText()=="draft-A\n " and not chat.db.execute("SELECT 1 FROM turns").fetchone(),
                  "failed send")
            chat.input.setPlainText("sent")
            chat.send.click()
            worker = chat.active[0]
            reply = dict(mode="independent",reading=dict(question="sent",reply=None,state="unsupported"),proof={})
            with patch.object(worker,"readAllStandardOutput",return_value=json.dumps(reply).encode()):
                worker.finished.emit(0,QProcess.NormalExit)
        chat.dialogs.setCurrentIndex(1)
        check(chat.input.toPlainText()=="draft-B","second draft")
        chat.dialogs.removeItem(1)
        check(not chat.input.toPlainText() and chat.db.execute("SELECT dialog,question FROM turns").fetchall()
              ==[(chat.dialogs.currentData(),"sent")],"sent draft")
    finally:
        chat_context.dispose(chat)
    check(b"draft-" not in (path/"chat.sqlite3").read_bytes(),"draft on disk")


@patch("skynet.desk.input_devices",lambda:[])
@patch("skynet.win32.foreground",lambda:())
@patch("skynet.output.snapshot",Mock(side_effect=OSError))
@patch("skynet.win32.volume",Mock(side_effect=OSError))
def check_ui(stand,name):
    app = QApplication([])
    trace = {}
    for first in (True,False):
        port = Windows(Assets(stand/"assets"),Understanding(),{})
        h = Host(name,first,platform=port)
        try:
            port.options.update(settings(home(name)/"settings.json"))
            view = Desktop(Console(h),True)
            view.show()
            app.processEvents()
            try:
                if first:
                    view.select(3)
                    view.widgets["speed"].setValue(96)
                    for key in ("capture","network","system","recycle","record_mic","loopback","interrupt"):
                        view.widgets[key].setChecked(True)
                    def click(title):
                        next(b for b in view.findChildren(QPushButton) if b.text()==title and b.isVisible()).click()
                    view.sites.setText("test.example.org")
                    click("Сохранить")
                    check(not port.options["capture"] and view.widgets["capture"].isChecked(),"unconfirmed capture")
                    view.widgets["speed"].setValue(120)
                    view.sites.setText("https://invalid/")
                    view.select(1)
                    click("Применить")
                    plan = port.plan("START_SCREEN_RECORDING","","test")
                    saved = json.loads((h.profile.path/"settings.json").read_bytes())
                    check(plan.state[:3]==[True,True,True] and port.sites=={"test.example.org"} and
                          saved["speed"]==port.options["speed"]==96 and not saved["capture"] and
                          view.widgets["speed"].value()==120 and view.sites.text()=="https://invalid/","page isolation")
                    view.widgets["capture"].setChecked(False)
                    check(not plan.fresh() and not port.options["capture"],"immediate revocation")
                    check_drafts(h.profile.path)
                    trace["isolated_pages"] = trace["session_drafts"] = True
                    view.send("привет")
                    check("Здравствуйте" in view.log.toPlainText(),"offline")
                    r = view.client.invoke("text","начни обучение")
                    result = view.client.invoke("approve",r["nonce"])
                    check(result["status"]=="SUCCEEDED" and view.stack.currentIndex()==2,"memory")
                    trace["memory_page"] = view.stack.currentIndex()
                    q = view.client.invoke("teach","phrase","ясного утра","GREET")
                    check(view.client.invoke("approve",q["nonce"])["status"]=="LEARNED","offline learning")
                    w = view.client.invoke("listen")
                    r = view.client.invoke("final",w["id"],"ясного утра")
                    reply = view.client.invoke("review",r["review"])
                    check(reply["skill"]=="GREET" and reply["status"]=="ANSWER","offline recall")
                    trace["phrase"] = reply["skill"]
                    view.select(4)
                    check("START_LEARNING" in view.info.toPlainText(),"journal")
                    for text in ("замолчи","перестань слушать"):
                        q = view.client.invoke("text",text)
                        skill,code = (("STOP_TALKING","no_playback") if text=="замолчи"
                                      else ("STOP_LISTEN","no_listener"))
                        check(q["status"]=="DENIED" and q["code"]==code and "nonce" not in q,"idle")
                        trace[skill] = code
                    for text in ("перезапусти себя","заверши работу скайнет"):
                        q = view.client.invoke("text",text)
                        check(q["status"]=="ASK","exit consent")
                        view.cancel()
                        check(view.client.invoke("approve",q["nonce"])["status"]=="DENIED","late")
                    check(not view.exiting and not view.restart,"unrequested exit")
                    trace["lifecycle_cancelled"] = True
                else:
                    check(port.options["speed"]==96 and not any(port.options[k] for k in
                          ("network","capture","system","recycle","record_mic","loopback","interrupt")),"settings reset")
                    trace["restored_speed"] = port.options["speed"]
                    trace["privileges_reset"] = True
                    check(not port.uncertain(),"journal recovery")
                    check(view.client.invoke("text","открой режим разработки")["status"]=="DENIED","developer")
                    with tempfile.TemporaryDirectory(dir=stand) as tmp, patch.object(h.profile,"path",Path(tmp)):
                        view.resize(view.minimumSize())
                        trace["voice_display"] = voice_display.exercise(view)
                        check_display(trace["voice_display"])
                    trace["settings_cleanup"] = settings_trials.exercise(view,stand)
                    settings_trials.verify(trace["settings_cleanup"])
            finally:
                view.exit()
                app.processEvents()
                check(not view.isVisible(),"exit")
        finally:
            h.close()
    trace["chat_context"] = chat_context.exercise(app,stand)
    chat_context.verify(trace["chat_context"])
    check(chat_context.exercise(app,stand)==trace["chat_context"] and
          not any(isinstance(w,Chat) for w in app.topLevelWidgets()),"repeat chat in one Qt application")
    return trace


def check_package(stand):
    from nacl.exceptions import BadSignatureError
    import hashlib
    src = root/"docs/desktop/evidence/package"
    pin = "b614f3bc62a90ebc5279e1d1cf17d797e5bd2451848f205a3d26412eb7061b69"
    with tempfile.TemporaryDirectory(dir=stand) as d:
        target = Path(d)
        for file in ("manifest.json","manifest.sig","test.pub"):
            (target/file).write_bytes((src/file).read_bytes())
        (target/"SkynetVS.zip").write_bytes(b"truncated")
        denied = []
        for label in ("key","archive","signature"):
            if label=="signature":
                (target/"manifest.json").write_bytes(b"{}")
            try:
                verify(target,"0"*64 if label=="key" else pin)
            except BadSignatureError:
                check(label=="signature","signature order")
            except ValueError as exc:
                check(str(exc)=={"key":"untrusted test key","archive":"archive modified"}[label],"guard")
            else:
                raise ValueError("unexpected acceptance")
            denied.append(label)
        return denied


if __name__=="__main__":
    stand = Path(sys.argv[1]).resolve()
    check(stand.is_relative_to(LAB),"stand")
    uid = sys.argv[2]
    output = check_ui(stand,"desk-ui-"+uid)
    output["tamper_rejected"] = check_package(stand)
    path = stand/("ui-"+uid+".json")
    with path.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(output,f,sort_keys=True,indent=2)
    print(path)
