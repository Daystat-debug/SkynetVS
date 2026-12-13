"""One foreground sample with explicit owner permission. Never part of automatic runs."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time


def main():
    root = Path(__file__).resolve().parents[1]
    stage = Path(sys.argv[1]).resolve()
    sys.path[:0] = [str(root/"src"),str(stage/"deps")]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from skynet import win32
    from skynet.assets import Assets,sha
    from skynet.classifier import Classifier
    from skynet.desk import Desktop,DEFAULTS
    from skynet.host import Host
    from skynet.interface import Console
    from skynet.language import Understanding
    from skynet.native import Windows
    from skynet.profile import check,LAB,token
    check(LAB in stage.parents and sys.argv[2:]==["--one-own-foreground"],"scope")
    manifest = json.loads((stage/"build46/manifest.json").read_bytes())
    check(manifest["zip"]=="24b428b5e9de9b8c0683d9305c729f5a5412ab67cb608b17d468bdf19e57f139"
          and all(sha(root/"src"/p)==v for p,v in manifest["sources"].items()),"source version")
    app = QApplication([])
    assets = Assets(stage/"assets")
    port = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),dict(DEFAULTS,spoken=False))
    uid = token()[:12]
    host = Host("desk-front-"+uid,True,platform=port)
    rows = []
    class Witness(Console):
        def invoke(self,verb,*args):
            result = super().invoke(verb,*args)
            if verb in ("review","collect_background") and result:
                rows.append([result["status"],result.get("code"),result.get("skill")])
            return result
    client = Witness(host)
    view = Desktop(client,True)
    view.show()
    view.poller.stop()
    app.processEvents()
    u = win32.u
    h = None
    def owned():
        pid = wintypes.DWORD()
        return bool(h and u.GetWindowThreadProcessId(win32.PTR(h),ctypes.byref(pid)) and pid.value==os.getpid())
    def front():
        return owned() and u.GetForegroundWindow()==h
    def pump():
        msg = wintypes.MSG()
        while u.PeekMessageW(ctypes.byref(msg),win32.PTR(h),0,0,1):
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        time.sleep(.005)
    report = dict(events=rows,input="injected transcript",microphone=False,spoken=False,
                  zip=manifest["zip"],runner=sha(Path(__file__)))
    try:
        check(not view.options["spoken"] and not port.target and not host.pending,"scope")
        h = u.CreateWindowExW(0,"STATIC","",0x80800000,120,120,310,110,None,None,None,None)
        check(owned(),"fixture")
        u.ShowWindow(win32.PTR(h),5)
        report["requested"] = bool(u.SetForegroundWindow(win32.PTR(h)))
        until = time.monotonic()+.3
        while time.monotonic()<until:
            pump()
        report["front"] = front()
        if report["front"]:
            ticket = client.invoke("standby")
            if front():
                proposal = client.invoke("final",ticket["id"],"скайнет какое окно активно")
                check(set(proposal)=={"text","review"},"preview")
                if front():
                    r = client.invoke("review",proposal["review"])
                    view.handle(r)
                    job = port.background
                    if job and job.observing:
                        end = time.monotonic()+2
                        while not job.done.is_set() and time.monotonic()<end:
                            pump()
                        if not front() or not job.done.is_set():
                            host.stop_background()
                        view.receive_background()
                    report.update(still_front=front(),matches=f"SkynetVS · #{h:X}." in view.log.toPlainText(),
                                  unchanged=port.target is None and not host.pending)
        report["external"] = host.profile.db.execute("SELECT COUNT(*) FROM external").fetchone()[0]
    finally:
        if owned():
            u.DestroyWindow(win32.PTR(h))
        report["closed"] = not owned()
        view.exit()
        host.close()
    out = stage/("foreground-"+uid+".json")
    with out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(report,f,indent=2)
        f.write("\n")
    print(out,report)


if __name__=="__main__":
    main()
