"""Repeat the native orb review against a separate, trusted Sync directory on Windows."""
import argparse
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
REFERENCES = ("skynetvs-stage1-v3.html","skynetvs-stage2-v2.html")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def dispose(widget):
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
    volume = getattr(widget,'orb',widget).volume
    assert volume.context is None and volume.dc is None and volume.window is None


def rgb(image):
    target = QImage(image.size(),QImage.Format_RGB32)
    target.fill("#080d13")
    with QPainter(target) as p:
        p.drawImage(0,0,image)
    return target


def pixels(image):
    return np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.width(),4)[:,:,:3].copy()


def shot(widget):
    return rgb(widget.grab().toImage())


def save(result,path):
    if not result.save(str(path),None,100 if path.suffix==".webp" else -1):
        raise RuntimeError(path)
    assert np.array_equal(pixels(result),pixels(QImage(str(path)).convertToFormat(QImage.Format_RGB32)))


# Freeze requestAnimationFrame in an in-memory copy. Render with the original JS functions.
LARGE = """
  if (!glEngine) throw Error("missing WebGL");
  Object.assign(app.anim, motion);
  app.stateKey = ({processing:"thinking",receiving:"listening",confirming:"confirm",
                   waking:"wake",idle:"idle_off",speaking:"speaking_interrupt"})[core] || core;
  app.micOverride = ({address:"standby",interrupt:"bargein"})[mic] || mic;
  const c = document.createElement("canvas");
  c.style.width = c.style.height = size+"px";
  renderVariant(c,true,size === 38 ? 2 : 0);
  return c.toDataURL();
"""
COMPACT = """
  if (!glEngine) throw Error("missing WebGL");
  Object.assign(app.anim, motion);
  app.core = core; app.mic = mic;
  app.cardOpen = size !== 56;
  app.screenKey = size === 84 ? "h600" : "fhd125";
  renderSingleOrb();
  return el.orbCanvas.toDataURL();
"""
CASES = (
    ("sphere",[(270,"standby","address"),(270,"processing","off"),
               (270,"speaking","interrupt"),(270,"confirming","off")],1),
    ("compact",[(38,"speaking","interrupt"),(56,"processing","off"),
                (84,"receiving","command"),(102,"speaking","interrupt"),(102,"error","unknown")],2)
)


def compare():
    from playwright.sync_api import sync_playwright
    results = {}
    with sync_playwright() as pw:
        browser = pw.firefox.launch(headless=True,firefox_user_prefs={
            "webgl.force-enabled":True,"webgl.disabled":False,
            "webgl.disable-fail-if-major-performance-caveat":True})
        results["firefox"] = browser.version
        pages = []
        for source,body in zip(REFERENCES,(LARGE,COMPACT)):
            page = browser.new_page(device_scale_factor=1)
            page.route("**/*",lambda route:route.abort())
            html = (bench.parent/source).read_text("utf-8-sig")
            start,end = html.rsplit("})();",1)
            start = start.replace("<script>","<script>window.requestAnimationFrame=()=>0;",1)
            page.set_content(start+"window.readOrb=({motion,size,core,mic})=>{"+body+"};})();"+end)
            pages.append(page)
        for group,cases,scale in CASES:
            step = 284 if scale==1 else 230
            h = 275 if scale==1 else 215
            sheet = QImage(180+step*len(cases),144+4*h,QImage.Format_RGB32)
            sheet.fill("#080d13")
            with QPainter(sheet) as p:
                def text(x,y,value,size=16,color="#d7e2ee",center=False):
                    f = QFont("Segoe UI")
                    f.setPixelSize(size)
                    f.setWeight(QFont.DemiBold)
                    p.setFont(f)
                    p.setPen(QColor(color))
                    p.drawText(x-p.fontMetrics().horizontalAdvance(value)//2 if center else x,y,value)
                text(28,38,"SkynetVS     /     Ядро и созвездие",22,"#7ce5cf")
                text(28,66,f"Синхронный кадр     ·     DPR 1     ·     Масштаб {scale}×     ·     Синтетическая амплитуда 0,76     ·     Предупреждение в нижнем ряду",15,"#9eb1c5")
                for i,(name,driver) in enumerate((("HTML","Firefox · WebGL"),("Qt  /  GPU","OpenGL"),("Qt  /  CPU","Mesa llvmpipe"),("Qt  /  CPU","С флагом"))):
                    text(28,137+h*i+h//2,name,19)
                    text(28,161+h*i+h//2,driver,14,"#9eb1c5")
                for i,(s,core,mic) in enumerate(cases):
                    ix = 0 if s in (38,270) else 1
                    x = 172+step*i+step//2
                    text(x,102,core+" / "+mic,16,center=True)
                    text(x,124,f"{s} px   ·   "+("Stage 1 v3" if ix==0 else "Stage 2 v2"),14,"#9eb1c5",True)
                    frames = []
                    for backend in ("gpu","cpu"):
                        w = Orb(side=s,state=VoiceState(Core(core),Mic(mic)),external_clock=True,backend=backend)
                        w.set_level(.76)
                        for _ in range(42):
                            w.advance(1/30)
                        if not frames:
                            data = dict(motion=vars(w.motion),size=s,core=core,mic=mic)
                            png = pages[ix].evaluate("args=>window.readOrb(args)",data)
                            frames.append(rgb(QImage.fromData(base64.b64decode(png.split(",")[1]))))
                        frames.append(shot(w))
                        if backend=="cpu":
                            w.set_state(VoiceState(Core(core),Mic(mic),True))
                            frames.append(shot(w))
                        dispose(w)
                    key = f"{s}/{core}/{mic}"
                    results[key] = {}
                    for row,image in enumerate(frames):
                        assert image.width()==image.height()==s and pixels(image).max()>90
                        width = s*scale
                        p.drawImage(QRect(x-width//2,136+h*row+(h-width)//2,width,width),image)
                        if row in (1,2):
                            delta = np.abs(pixels(image).astype(int)-pixels(frames[0]))
                            results[key][("gpu","cpu")[row-1]] = round(float(delta.mean()),3)
            save(sheet,out/(group+".webp"))
            sheet.save(str(out/(group+".png")))
        browser.close()
    return results


def video():
    encoder = next((lab/"tools/imageio_ffmpeg/binaries").glob("ffmpeg*.exe"))
    movie = out/"native.mp4"
    win = Studio("gpu",recording=True)
    win.show()
    win.play.click()
    app.processEvents()
    width,height = win.width(),win.height()
    assert not win.orb.timer.isActive()
    fps = 30
    frames = round(sum(step[0] for step in STORY)*fps)
    buffer = QImage(width,height,QImage.Format_RGB32)
    command = [str(encoder),"-nostdin","-loglevel","error","-y","-f","rawvideo","-pix_fmt","bgra",
               "-s",f"{width}x{height}","-r",str(fps),"-i","pipe:0","-an","-c:v","libx264",
               "-threads","4","-crf","15","-pix_fmt","yuv420p","-movflags","+faststart",str(movie)]
    visited = set()
    with subprocess.Popen(command,stdin=subprocess.PIPE) as pipe:
        for i in range(frames):
            duration,side,core,mic,flag = STORY[win.idx]
            assert win.orb.width()==side
            state = VoiceState(Core(core),Mic(mic),bool(flag))
            assert win.orb.state==state
            visited.add(win.idx)
            win.render(buffer)
            pipe.stdin.write(buffer.constBits())
            win.orb.advance(1/fps)
            app.processEvents()
        pipe.stdin.close()
        if pipe.wait():
            raise RuntimeError("video encoder")
    assert len(visited)==len(STORY)
    dispose(win)
    decode = subprocess.check_output([str(encoder),"-v","error","-xerror","-i",str(movie),
                                      "-progress","pipe:1","-f","null","-"],text=True)
    assert f"frame={frames}" in decode.splitlines() and "progress=end" in decode
    return dict(width=width,height=height,fps=fps,frames=frames,scenes=len(visited),
                source="Qt QWidget.render, GPU, fixed step",encoder=encoder.name,sha256=digest(movie))


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms,loop.quit)
    loop.exec()


def timing(w):
    class Counter(QObject):
        count = 0

        def eventFilter(self,obj,event):
            if event.type()==QEvent.Paint:
                self.count += 1
            return False

    count = Counter(w)
    w.installEventFilter(count)
    w.show()
    w.set_animated(True)
    wait(200)
    count.count = 0
    start = perf_counter()
    wait(1500)
    fps = count.count/(perf_counter()-start)
    assert fps>0 and w.timer.isActive()
    w.set_animated(False)
    app.processEvents()
    image = shot(w)
    before = vars(w.motion).copy()
    count.count = 0
    wait(300)
    assert not count.count and not w.timer.isActive()
    assert vars(w.motion)==before and image==shot(w)
    w.set_animated(True)
    wait(160)
    assert w.timer.isActive() and vars(w.motion)!=before
    w.hide()
    assert not w.timer.isActive()
    return round(fps,1)


def channels(w):
    w.set_animated(False)
    w.set_level(.76)
    pairs = 0
    for side in (38,56,84,102,270):
        w.set_side(side)
        centres = {}
        for core in Core:
            rings = set()
            for mic in Mic:
                state = VoiceState(core,mic)
                w.set_state(state)
                clean = shot(w)
                frame = pixels(clean)
                assert frame.shape==(side,side,3)
                centre = frame[side*39//100:side*61//100,side*39//100:side*61//100].tobytes()
                assert centre==centres.setdefault(core,centre)
                rings.add(frame[:round(side*.14)].tobytes())
                flagged = VoiceState(core,mic,True)
                w.set_state(flagged)
                diff = np.any(frame!=pixels(shot(w)),axis=2)
                y,x = np.where(diff)
                assert len(y)>10 and max(y)<side*.4 and max(x)<side*.4
                assert w.state==flagged
                w.set_state(state)
                assert clean==shot(w)
                pairs += 1
            assert len(rings)==len(Mic)
        assert len(set(centres.values()))==len(Core)
    assert pairs==405
    return pairs


def controls(backend):
    win = Studio(backend)
    win.show()
    app.processEvents()
    win.pause.click()
    win.cores[Core.SPEAKING].click()
    win.mics[Mic.INTERRUPT].click()
    win.flag.click()
    win.sizes[56].click()
    win.cadence.click()
    win.slider.setValue(0)
    low = shot(win.orb)
    win.slider.setValue(100)
    assert low!=shot(win.orb)
    assert win.orb.state==VoiceState(Core.SPEAKING,Mic.INTERRUPT,True)
    win.pause.click()
    win.cadence.click()
    win.orb.advance(.04)
    win.pause.click()
    frozen = shot(win.orb)
    win.mics[Mic.OFF].click()
    win.mics[Mic.INTERRUPT].click()
    assert frozen.copy(20,20,16,16)==shot(win.orb).copy(20,20,16,16)
    assert not win.orb.timer.isActive() and win.orb.width()==56
    win.play.click()
    assert win.auto and win.orb.timer.isActive()
    win.pause.click()
    before = win.elapsed
    wait(160)
    assert win.elapsed==before and not win.orb.timer.isActive()
    dispose(win)


def trial(backend):
    start = perf_counter()
    w = Orb(side=270,backend=backend,state=VoiceState(Core.PROCESSING,Mic.OFF),animated=False)
    shot(w)
    cold = round(1000*(perf_counter()-start),2)
    driver = w.volume.driver
    if backend=="cpu":
        assert "llvmpipe" in driver
    else:
        assert not w.volume.software
    pairs = channels(w)
    w.set_state(VoiceState(Core.STANDBY,Mic.ADDRESS))
    w.set_animated(True)
    w.advance(60.)
    before = w.motion.turn
    w.set_state(VoiceState(Core.PROCESSING,Mic.OFF))
    w.advance(1/60)
    assert 0<w.motion.turn-before<.04 and 0<w.motion.linksPresence<.2
    table = {}
    for side in (38,56,84,102,270):
        w.set_side(side)
        canvas = QImage(side,side,QImage.Format_ARGB32_Premultiplied)
        table[side] = {}
        for core,mic in ((Core.PROCESSING,Mic.OFF),(Core.SPEAKING,Mic.INTERRUPT)):
            w.set_state(VoiceState(core,mic))
            w.set_level(.76)
            times = []
            for frame in range(120):
                t = perf_counter()
                w.advance(1/30)
                w.render(canvas)
                if frame>=30:
                    times.append(1000*(perf_counter()-t))
            assert w.texture is not None
            table[side][core.value] = [round(median(times),3),round(sorted(times)[85],3)]
    w.set_level(None)
    fps = timing(w)
    dispose(w)
    controls(backend)
    return dict(driver=driver,first_270_ms=cold,pairs=pairs,paused_paints_300ms=0,
                timer_270_speaking_fps=fps,median_p95_ms=table)


def windows():
    from PySide6.QtTest import QTest
    from unittest.mock import patch
    from volume import Volume
    original = Volume.initialize

    def simulate(self):
        if not self.software:
            raise RuntimeError("simulated GPU failure")
        original(self)

    result = {"dpr":app.devicePixelRatio(),"platform":app.platformName()}
    for mode in ("auto","cpu","failure"):
        with patch.object(Volume,"initialize",simulate if mode=="failure" else original):
            win = Studio("auto" if mode=="failure" else mode)
            win.setAttribute(Qt.WA_DontShowOnScreen,True)
            win.show()
            app.processEvents()
            w = win.orb
            assert mode=="auto" or w.volume.software
            if mode=="failure":
                assert w.fallback=="simulated GPU failure"
            for button in (win.pause,win.flag,win.cores[Core.SPEAKING],win.mics[Mic.INTERRUPT]):
                QTest.mouseClick(button,Qt.LeftButton)
            sizes = []
            for side in (38,56,84,102,270):
                QTest.mouseClick(win.sizes[side],Qt.LeftButton)
                app.processEvents()
                assert not w.timer.isActive() and w.state==VoiceState(Core.SPEAKING,Mic.INTERRUPT,True)
                sizes.append(w.grab().width())
                assert sizes[-1]==int(side*w.devicePixelRatioF()+.5)
            QTest.mouseClick(win.play,Qt.LeftButton)
            QTest.qWait(170)
            assert win.auto and win.elapsed>0
            result[mode] = dict(driver=w.volume.driver,widths=sizes)
            dispose(win)
    return result


def benchmarks():
    info = dict(os=platform.platform(),python=platform.python_version(),qt=qVersion(),
                platform=app.platformName(),dpr=app.devicePixelRatio(),frames=90,warmup=30)
    info["sha256"] = {p.name:digest(p) for p in [
        ROOT/"src/skynet/indication.py",*(bench.parent/n for n in REFERENCES),
        *(bench/n for n in ("demo.py","orb.py","layers.py","motion.py","volume.py",
                            "large.frag","compact.frag","launch.cmd"))]}
    for backend in (("cpu",) if args.mode=="cpu" else ("gpu","cpu")):
        info[backend] = trial(backend)
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bench",type=Path)
    parser.add_argument("lab",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("mode",choices=("compare","video","bench","cpu","windows"))
    args = parser.parse_args()
    bench,lab,out = (p.resolve() for p in (args.bench,args.lab,args.output))
    if not __debug__ or ROOT in (out,*out.parents):
        raise ValueError("Use assertions and an output directory outside the repository")
    out.mkdir(exist_ok=True,parents=True)
    for k,d in {"TEMP":"tmp","TMP":"tmp","TMPDIR":"tmp","APPDATA":"local","LOCALAPPDATA":"local",
                "SKYNETVS_DESKTOP_PROFILE":"profile","XDG_CACHE_HOME":"cache","PLAYWRIGHT_BROWSERS_PATH":"engines"}.items():
        os.environ[k] = str(lab/d)
    platform_name = "windows" if args.mode=="windows" else "offscreen"
    os.environ.update(QT_QPA_PLATFORM=platform_name,QT_SCALE_FACTOR="1")
    pins = ROOT/"docs/desktop/evidence/orb/bench.json"
    if pins.exists():
        for name,expected in json.loads(pins.read_bytes())["sha256"].items():
            folder = ROOT/"src/skynet" if name=="indication.py" else bench.parent if name in REFERENCES else bench
            if digest(folder/name)!=expected:
                raise ValueError(f"Different input: {name}")
    sys.path[:0] = [str(ROOT/"src"),str(bench),str(lab/"tools")]
    import numpy as np
    import PySide6
    from PySide6.QtCore import Qt,QCoreApplication,QEvent,QRect,QObject,QEventLoop,QTimer,qVersion
    from PySide6.QtGui import QImage,QPainter,QColor,QFont
    from PySide6.QtWidgets import QApplication
    from skynet.indication import VoiceState,Core,Mic
    from orb import Orb
    from demo import Studio,STORY
    app = QApplication([])
    assert app.platformName()==platform_name
    assert args.mode=="windows" or app.devicePixelRatio()==1
    assert PySide6.__version__==qVersion()=="6.8.3"
    result = {"compare":compare,"video":video,"bench":benchmarks,"cpu":benchmarks,"windows":windows}[args.mode]()
    report = json.dumps(result,ensure_ascii=False,indent=2)+"\n"
    (out/(args.mode+".json")).write_bytes(report.encode())
    print(report)
