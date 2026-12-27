"""Embeddable, transparent, fixed logical size PySide6 VoiceState viewer.

Inherited from Astra (Codex) native orb prototype (base 677bf519, skynetvs-native-orb);
minimal Stage 3.1 adaptation: package-relative imports and extended logical sizes
(42, 44, 78, 96 px) for Desktop 3.1 compact/expanded surfaces.
"""
from time import perf_counter
from PySide6.QtCore import Qt, QTimer, QRectF, Signal
from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QPainter
from skynet.indication import Core, Mic, VoiceState
from .motion import DEFAULT_ORB_STYLE, Motion
from .volume import Volume
from .layers import constellation, wave, core_marks, ring, warning

SIZES = (38, 42, 44, 56, 68, 78, 84, 96, 102, 168, 206, 270)


class Orb(QWidget):
    ticked = Signal(float)

    def __init__(self, parent=None, *, side=102, state=VoiceState(Core.IDLE,Mic.OFF),
                 backend="auto", animated=True, external_clock=False, style=DEFAULT_ORB_STYLE,
                 voice_wave=True):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.state = state
        self.motion = Motion(state, style=style, show_wave=voice_wave)
        self.animated = animated
        self.external_clock = external_clock
        self._eco_fps = False
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.texture = None
        self.fallback = None
        self.set_side(side)
        if backend not in ("auto","gpu","cpu"):
            raise ValueError(backend)
        self.backend = backend
        try:
            self.volume = Volume(backend=="cpu")
        except Exception as exc:
            if backend != "auto":
                raise
            self.fallback = str(exc)
            self.volume = Volume(True)
        self.destroyed.connect(self.volume.close)
        self.describe()

    def describe(self):
        flag = " · Освобождение прежнего входа не подтверждено" if self.state.input_release_unconfirmed else ""
        self.setAccessibleName(f"{self.state.core.value} / {self.state.mic.value}{flag}")

    def set_side(self, side):
        if side not in SIZES:
            raise ValueError(side)
        if (
            self.minimumWidth() == side
            and self.maximumWidth() == side
            and self.width() == side
            and self.height() == side
        ):
            return
        self.setFixedSize(side, side)
        self.texture = None
        self.update()

    @property
    def style(self) -> str:
        return self.motion.style

    def set_style(self, style: str) -> None:
        self.motion.set_style(style, self.state)
        self.texture = None
        self.update()

    @property
    def voice_wave(self) -> bool:
        return bool(self.motion.show_wave)

    def set_voice_wave(self, enabled: bool) -> None:
        self.motion.set_show_wave(enabled)
        self.texture = None
        self.update()

    def set_state(self, state):
        if not isinstance(state, VoiceState):
            raise TypeError("VoiceState")
        if state == self.state:
            return
        old, self.state = self.state, state
        if (state.core,state.mic) != (old.core,old.mic):
            self.motion.change(old,state,not self.animated)
            self.texture = None
        self.describe()
        self.update()

    def set_level(self, value=None):
        self.motion.level = None if value is None else min(1.,max(0.,float(value)))
        if not self.animated:
            self.motion.samples(0., self.state, True)
            self.texture = None
            self.update()

    @property
    def eco_fps(self) -> bool:
        return bool(self._eco_fps)

    def set_eco_fps(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self._eco_fps:
            return
        self._eco_fps = val
        self._clock()

    def set_animated(self, enable):
        self.animated = bool(enable)
        self._clock()

    def _clock(self):
        self.timer.stop()
        if self.animated and self.isVisible() and not self.external_clock:
            self.last = perf_counter()
            self.timer.start(33 if (self._eco_fps or self.volume.software) else 16)

    def showEvent(self, event):
        super().showEvent(event)
        self._clock()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _tick(self):
        now = perf_counter()
        self.advance(min(.1,now-self.last))
        self.last = now

    def advance(self, seconds):
        if not self.animated:
            return
        self.motion.step(seconds,self.state)
        self.texture = None
        self.ticked.emit(seconds)
        self.update()

    def paintEvent(self, event):
        side = self.width()
        hero, tiny, small = side in (168, 206, 270), side == 38, side <= 56
        large = hero or tiny
        r = side*(.30 if hero else .28 if tiny else .295)
        diameter = r*2/.72
        px = round(diameter*min(2.,self.devicePixelRatioF()))
        px = max(84,min(540,px)) if large else max(76,min(360,px))
        a = self.motion
        if self.texture is None or self.texture.width()!=px:
            values = a.uniforms(1. if tiny else .5 if small else 0.)
            try:
                self.texture = self.volume.draw(px,large,values)
            except RuntimeError as exc:
                if self.backend!="auto" or self.volume.software:
                    raise
                self.fallback = str(exc)
                self.volume.close()
                self.volume = Volume(True)
                self.destroyed.connect(self.volume.close)
                self._clock()
                self.texture = self.volume.draw(px,large,values)
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.translate(side/2,side/2)
            p.drawImage(QRectF(-diameter/2,-diameter/2,diameter,diameter),self.texture)
            constellation(p,r,a,large,small)
            wave(p,r,a,large,small)
            core_marks(p,r,a,self.state,hero,small)
            ring(p,side*(.415 if hero else .42),a,self.state.mic,hero,small,tiny,side=side)
            if self.state.input_release_unconfirmed:
                warning(p,side)
