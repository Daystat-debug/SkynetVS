"""Deterministic motion. VoiceState is the sole source of semantic state."""
from math import sin, pi, exp
from skynet.indication import Core, Mic

VALID_ORB_STYLES = ("salvation_ruby", "synaptic_emerald", "classic_mist")
DEFAULT_ORB_STYLE = "salvation_ruby"


def normalize_orb_style(style):
    clean = str(style or DEFAULT_ORB_STYLE).strip().lower()
    return clean if clean in VALID_ORB_STYLES else DEFAULT_ORB_STYLE


PALETTE = {
    Core.IDLE:       (62,120,118, 28,60,66, .16,.05),
    Core.STANDBY:    (34,204,176, 12,118,120, .38,.28),
    Core.WAKING:     (96,246,222, 26,186,168, .94,.85),
    Core.RECEIVING:  (50,218,198, 18,138,146, .56,.42),
    Core.PROCESSING: (48,202,234, 16,108,166, .78,1.55),
    Core.SPEAKING:   (56,238,198, 16,168,134, .94,.68),
    Core.CONFIRMING: (244,178,64, 180,106,22, .66,.10),
    Core.STOPPING:   (148,186,196, 68,96,112, .42,.14),
    Core.ERROR:      (238,96,96, 148,38,44, .54,.06),
}


def sample(t, seed):
    if sin(t*1.15+seed) < -.74:
        return .04
    a = abs(sin(t*6.8+seed*1.7))
    b = abs(sin(t*11.4+seed*3.1+sin(t*2.3)))
    return min(1, max(.08, (.62*a+.38*b)*(.58+.42*sin(t*2.5+seed))))


class Motion:
    def __init__(self, state, style=DEFAULT_ORB_STYLE, show_wave=True):
        self.style = normalize_orb_style(style)
        self.show_wave = bool(show_wave)
        self.t = self.phase = self.flowPhase = self.thinkSpin = 0.
        self.turn = self.tilt = self.largeSpin = self.largeCalm = 0.
        self.rotX = self.rotXPhase = self.rotY = 0.
        self.wakeTimer = self.wakePinch = self.wakeBloom = self.errorFlash = 0.
        self.skynetAmp = self.userAmp = self.listen = 0.
        self.ring = 1.
        self.level = None
        self.change(None, state, True)

    def _target_links(self, core):
        if self.style == "classic_mist":
            if core == Core.PROCESSING:
                return 1.0
            if core == Core.SPEAKING:
                return min(1.0, 0.42 + 0.45 * self.skynetAmp)
            return 0.0
        if core == Core.PROCESSING:
            return 1.0
        if core == Core.SPEAKING:
            return min(1.0, 0.58 + 0.42 * self.skynetAmp)
        if core in (Core.STANDBY, Core.RECEIVING):
            return 0.46
        if core == Core.IDLE:
            return 0.30
        if core == Core.WAKING:
            return 0.55
        if core == Core.CONFIRMING:
            return 0.34
        if core == Core.STOPPING:
            return 0.24
        return 0.0

    def set_style(self, style, state=None):
        norm = normalize_orb_style(style)
        changed = norm != self.style
        self.style = norm
        if state is not None:
            self.linksPresence = float(self._target_links(state.core))
        return changed

    def set_show_wave(self, enabled):
        val = bool(enabled)
        changed = val != self.show_wave
        self.show_wave = val
        return changed

    def change(self, previous, state, instant):
        if not previous or previous.core != state.core:
            self.wakeTimer = float(state.core == Core.WAKING)
            self.errorFlash = float(state.core == Core.ERROR)
        if previous and previous.mic != state.mic:
            self.ring = 1. if instant else .55
        if instant and previous and previous.core == state.core:
            self.samples(0.,state,True,ring_only=True)
            return
        if instant:
            self.wakeBloom = .65*self.wakeTimer
            self.wakePinch = 0.
            self.step(0., state, True)

    def step(self, dt, state, instant=False):
        core, mic = state.core, state.mic
        self.t += dt
        def approach(name, target, rate=5):
            old = getattr(self, name, 0)
            setattr(self, name, target+(old-target)*exp(-dt*rate) if not instant else float(target))
        for key, value in zip("r g b r2 g2 b2 energy spin".split(), PALETTE[core]):
            approach(key, value)
        approach("thinkAmt", core == Core.PROCESSING)
        approach("errorAmt", core == Core.ERROR)
        approach("confirmAmt", core == Core.CONFIRMING)
        target_links = self._target_links(core)
        approach("linksPresence", target_links, 4.4 if core == Core.PROCESSING else (6.0 if core == Core.SPEAKING else 2.8))
        approach("wavePresence", core == Core.SPEAKING, 4.8 if core == Core.SPEAKING else 2.6)
        approach("ring", 1, 16)
        speed = 1-self.confirmAmt*.88-self.errorAmt*.78
        calm = 1-self.confirmAmt*.70-self.errorAmt*.65
        self.rotY += (.16+self.thinkAmt*.62)*speed*dt
        self.rotXPhase += (.09+self.thinkAmt*.24)*speed*dt
        approach("rotX", sin(self.rotXPhase)*.34*speed+self.thinkAmt*.28)
        self.flowPhase += (.28+PALETTE[core][-1]*.65)*calm*dt
        self.thinkSpin += self.thinkAmt*1.15*dt
        # Integrate velocities even for v3, so state changes never rescale elapsed time.
        delta = dt*(.35+self.spin*1.15)
        self.phase += delta
        self.largeSpin += delta*self.thinkAmt
        self.largeCalm += delta*calm
        self.turn += delta*(.24+self.thinkAmt*.58)*speed
        self.tilt = sin(self.phase*.16)*.34*speed+self.thinkAmt*.28
        self.errorFlash = max(0., self.errorFlash-dt*1.2)
        if self.wakeTimer and dt:
            self.wakeTimer = max(0., self.wakeTimer-dt*.92)
            p = 1-self.wakeTimer
            self.wakePinch = sin(p/.36*pi) if p < .36 else 0
            self.wakeBloom = max(0., (1-p)/.72) if p >= .28 else 0.
        elif not instant:
            approach("wakePinch", 0)
            approach("wakeBloom", 0)
        self.samples(dt,state,instant)

    def samples(self, dt, state, instant, ring_only=False):
        core, mic = state.core, state.mic
        def approach(name, target, rate):
            old = getattr(self,name)
            setattr(self,name,target+(old-target)*exp(-dt*rate) if not instant else float(target))
        tick = int(self.t*20+1e-8)*.05
        out = self.level if self.level is not None else sample(tick, 1.1)
        inp = self.level if self.level is not None else sample(tick, 4.2)
        if not ring_only:
            approach("listen", inp if core == Core.RECEIVING else 0, 13.5)
            approach("skynetAmp", out if core == Core.SPEAKING else 0, 13.5)
        if mic == Mic.INTERRUPT and self.level is None:
            inp = inp*.82 if sin(tick*1.25) > .35 else .02
        approach("userAmp", inp if mic in (Mic.COMMAND, Mic.INTERRUPT) else 0, 13.5)

    def uniforms(self, small):
        hybrid = 0.65 if self.style == "classic_mist" else 1.0
        ruby_core = 1.0 if self.style == "salvation_ruby" else 0.0
        return dict(Time=self.t, Phase=self.phase, Hybrid=hybrid, RubyCore=ruby_core,
                    LargeSpin=self.largeSpin, LargeCalm=self.largeCalm, ThinkSpin=self.thinkSpin,
                    FlowPhase=self.flowPhase, Col1=(self.r/255,self.g/255,self.b/255),
                    Col2=(self.r2/255,self.g2/255,self.b2/255), Energy=self.energy,
                    SkynetAmp=self.skynetAmp, UserAmp=self.listen, WakePinch=self.wakePinch,
                    WakeBloom=self.wakeBloom, ThinkAmt=self.thinkAmt,
                    WavePresence=(self.wavePresence if self.show_wave else 0.0), ConfirmAmt=self.confirmAmt,
                    ErrorAmt=self.errorAmt, Small=small)
