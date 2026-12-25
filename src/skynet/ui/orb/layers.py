"""Independent vector overlays in logical pixels relative to the orb centre."""
from functools import lru_cache
from math import sin, cos, pi, tau, sqrt, dist, degrees
from PySide6.QtCore import Qt, QPointF as Pt, QRectF as Box
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPolygonF, QBrush, QFont)
from skynet.indication import Core, Mic


def ink(rgb, opacity=1):
    c = QColor(rgb) if isinstance(rgb, str) else QColor(*map(round, rgb))
    c.setAlphaF(max(0., min(1., opacity)))
    return c


def mix(a, rgb, amount):
    return [x+(y-x)*amount for x,y in zip((a.r,a.g,a.b),rgb)]


def stroke(p, color, width, dash=None, rounded=False):
    pen = QPen(QBrush(color), width)
    pen.setCapStyle(Qt.RoundCap if rounded else Qt.FlatCap)
    pen.setJoinStyle(Qt.RoundJoin)
    if dash:
        pen.setDashPattern([x/width for x in dash])
    p.setBrush(Qt.NoBrush)
    p.setPen(pen)


def dot(p, at, radius, color):
    p.setBrush(color)
    p.setPen(Qt.NoPen)
    p.drawEllipse(at, radius, radius)


def arc(p, r, start, span):
    p.drawArc(Box(-r,-r,2*r,2*r), round(-degrees(start)*16), round(-degrees(span)*16))


@lru_cache(maxsize=3)
def graph(large, small):
    n = 48 if large else 12 if small else 36
    points, edges, degree = [], [], [0]*n
    for i in range(n):
        inner = i < (14 if large else int(n*.28))
        if large:
            k = i if inner else i-14
            y = 1-2*k/(13 if inner else 33)
            radius = .34+i%4*.05 if inner else .68+i%4*.055
        else:
            k, y, radius = i, 1-(i+.5)*2/n, .36 if inner else .72
        theta = pi*(3-sqrt(5))*k
        r = sqrt(max(0,1-y*y))*radius
        points.append((cos(theta)*r, y*radius, sin(theta)*r, inner))
    for i in range(n):
        for j in range(i+1, n):
            if degree[i] >= 3 or (not large and degree[j] >= 3):
                continue
            if dist(points[i][:3],points[j][:3]) < (.56 if large else .92 if small else .62):
                edges.append((i,j,((i*11+j*17)%100)/100))
                degree[i] += 1
                if not large:
                    degree[j] += 1
    return points, edges


def constellation(p, r, a, large, small):
    tiny = large and small
    if tiny and a.linksPresence < .08 and a.confirmAmt < .15:
        return
    points, edges = graph(large, small)
    r *= 1+a.skynetAmp*.05-a.wakePinch*.055+a.wakeBloom*.04
    p.save()
    path = QPainterPath()
    path.addEllipse(Pt(), r*.96, r*.96)
    p.setClipPath(path)
    rx, ry = (a.tilt,a.turn) if large else (a.rotX,a.rotY)
    cx,sx,cy,sy = cos(rx),sin(rx),cos(ry),sin(ry)
    xy, z = [], []
    for i,(x0,y0,z0,inner) in enumerate(points):
        scale = (1+sin(a.t*.95+i*1.73)*(.025 if large else .022)*a.energy)
        scale *= 1-a.wakePinch*(.34 if inner else .22)
        if a.confirmAmt > .05:
            scale *= 1-a.confirmAmt*((.18 if inner else .08) if large else .12)
        x1,z1 = x0*cy-z0*sy,x0*sy+z0*cy
        y2,z2 = y0*cx-z1*sx,y0*sx+z1*cx
        z.append(z2*scale)
        f = r*.88*2.75*scale/(2.75-z[-1])
        xy.append(Pt(x1*f,y2*f))
    links = a.linksPresence*(1-.85*a.errorAmt)
    ruby_amt = (1. if getattr(a, "style", "salvation_ruby") == "salvation_ruby" else 0.) * (1. - .85 * max(a.confirmAmt, a.errorAmt))
    if links > .02:
        for e,(i,j,off) in enumerate(edges):
            if tiny and e%5 and (i%8 or j%8):
                continue
            depth = min(1,max(.15 if large else .16,(z[i]+z[j]+2)*.28))
            pulse = max(0,sin((a.phase*4.4 if large else a.flowPhase*4.2)+off*22))
            speak_boost = a.wavePresence * a.skynetAmp * 0.42
            alpha = min(1.0, depth*links*((.28+.36*pulse) if large else (.30+.34*pulse)) + speak_boost * 0.28)
            both_inner = bool(points[i][3] and points[j][3])
            if ruby_amt > .05 and both_inner:
                base_col = mix(a, (255, 118, 140), min(1., (.68 + .24 * pulse) * ruby_amt))
                color = [c + (t - c) * (.55 * ruby_amt) for c, t in zip(base_col, (255, 118, 140))]
                pulse_rgb = (255, 140, 160)
            elif ruby_amt > .05:
                color = mix(a, (144, 250, 236), .42 + .26 * pulse + speak_boost * 0.32)
                pulse_rgb = (144, 250, 236)
            else:
                color = mix(a,(175,245,255) if large else (180,248,255), .35+.25*pulse + speak_boost * 0.35)
                pulse_rgb = (210,252,255)
            stroke(p,ink(color,alpha), (.75 if tiny else .72) if small else .85+pulse*(.45 if large else .35)+speak_boost*0.35)
            p.drawLine(xy[i],xy[j])
            if not tiny and e%2 == 0:
                u = (a.t*1.45+off*6)%1
                dot(p, xy[i]*(1-u)+xy[j]*u, 1 if small else depth*(1.65 if large else 1.35),
                    ink(pulse_rgb, depth*links*(.88 if large else .85)))
    p.setCompositionMode(QPainter.CompositionMode_Plus)
    pop = max(a.linksPresence,a.wakePinch*.9,a.wakeBloom*.7,a.confirmAmt*.85)
    base = (1-a.errorAmt*.9)*(1-a.wavePresence*.28)*(.42+a.energy*.45)
    outer_color = mix(a, (144, 250, 236), .64) if ruby_amt > .05 else mix(a, (245, 255, 252), .58)
    inner_ruby_color = [c + (t - c) * min(1., .86 * ruby_amt) for c, t in zip(outer_color, (255, 118, 140))]
    for i,pt in enumerate(xy):
        if tiny and i%8:
            continue
        vis = pop if i%3 else (.48+.52*pop if large else .45+.55*pop)
        if vis < .04:
            continue
        d = min(1,max(.18,(z[i]+1.05)*.52))
        if large:
            size = (1.05 if tiny else 2.1 if points[i][3] else 1.55)*(.62+d*.65)*(1+a.wakePinch*.45)
            twinkle = .72+.28*sin(a.t*2.1+i*1.73)
        else:
            size = (1.18 if small else 1.50)*(.65+d*.55)*(1+a.wakePinch*.35)
            twinkle = .74+.26*sin(a.t*2+i*1.73)
        v_col = inner_ruby_color if (ruby_amt > .05 and points[i][3]) else outer_color
        dot(p,pt,size,ink(v_col,d*vis*base*twinkle))
    p.restore()


def wave(p,r,a,large,small):
    if not getattr(a, "show_wave", True):
        return
    v = a.wavePresence
    if v < .01:
        return
    r *= 1+a.skynetAmp*.055
    tiny = large and small
    n,span,gain,power,f1,f2,glow,width = (
        (28,1.86,.46,1.15,1.75,3.1,2.6,1.55) if tiny else
        (72,1.76,.36,1.4,2.55,4.4,5.2,2.15) if large else
        (34,1.84,.44,1.35,2.45,4.2,3,1.65) if small else
        (54,1.78,.38,1.35,2.45,4.2,4.4,2))
    amp = r*((.045 if large else .048)+a.skynetAmp*gain)
    span *= r
    primary, echo = QPolygonF(), QPolygonF()
    for i in range(n+1):
        u = i/n
        x = (u-.5)*span
        w = sin(u*tau*f1+a.t*7)*.68+cos(u*tau*f2-a.t*9.2)*.32
        primary.append(Pt(x,w*amp*sin(u*pi)**power))
        if large and not small:
            w = sin(u*tau*2.2-a.t*5.6+1.1)*.65+cos(u*tau*3.8+a.t*8)*.35
            echo.append(Pt(x,w*amp*.68*sin(u*pi)**1.45))
    color = (a.r,a.g,a.b)
    if echo.size():
        stroke(p,ink(color,.42*v),1.8)
        p.drawPolyline(echo)
    stroke(p,ink(color,(.5 if large else .48)*v),glow,rounded=True)
    p.drawPolyline(primary)
    g = QLinearGradient(-span/2,0,span/2,0)
    for at in (0.,1.):
        g.setColorAt(at,ink(color,(.1 if large else .12)*v))
    for at in (.22,.78):
        g.setColorAt(at,ink(mix(a,(235,255,250),.55 if large else .58),.96*v))
    g.setColorAt(.5,ink((235,255,250) if large else (238,255,250),(.96 if large else .98)*v))
    stroke(p,g,width,rounded=True)
    p.drawPolyline(primary)


def core_marks(p,r,a,state,hero,small):
    if a.wakeBloom > .01:
        b = a.wakeBloom
        stroke(p,ink((148,252,234),b*.73),(2.1 if hero else 1.2 if small else 1.8)*b)
        x = r*(1.2-.84*b)
        p.drawEllipse(Pt(),x,x)
    if a.confirmAmt > .04:
        stroke(p,ink((250,198,92),.86*a.confirmAmt),2.1 if hero else 1.45 if small else 1.9,rounded=True)
        for k in range(4):
            arc(p,r*1.07,pi/4+pi/2*k-.22,.44)
    if state.core == Core.STOPPING:
        stroke(p,ink((210,232,240),.78),1.3 if small else 1.8)
        p.drawRect(Box(-r*.22,-r*.22,r*.44,r*.44))
    if a.errorAmt > .05:
        if hero and a.errorFlash > .02:
            stroke(p,ink((252,118,118),a.errorFlash*.66),2.1)
            x = r*(1.16-a.errorFlash*.22)
            p.drawEllipse(Pt(),x,x)
        col = ink((255,196,196),a.errorAmt*.92)
        stroke(p,col,2.5 if hero else 1.65 if small else 2.2,rounded=True)
        p.drawLine(Pt(0,-r*.216),Pt(0,r*.06))
        dot(p,Pt(0,r*.204),1.9 if hero else 1.1 if small else 1.7,col)


def microphone(p,r,mode):
    p.save()
    p.translate(0,r)
    edge, color = {
        Mic.COMMAND: ((96,238,214,.78),"#84f6e3"), Mic.ADDRESS: ((138,204,194,.58),"#9dc8c1"),
        Mic.OFF: ((138,160,172,.42),"#7e939e"), Mic.INTERRUPT: ((164,228,220,.72),"#cceee9")
    }[mode]
    stroke(p,ink(edge[:3],edge[3]),1.45 if mode==Mic.COMMAND else 1.2,
           (3.2,2.4) if mode==Mic.INTERRUPT else None)
    p.setBrush(ink("#080d13"))
    p.drawEllipse(Pt(),12.5,12.5)
    if mode == Mic.INTERRUPT:
        stroke(p,ink(color),1.8,rounded=True)
        for x in (-2.28,2.28):
            p.drawLine(Pt(x,-3.64),Pt(x,2.08))
        p.translate(0,.78)
        stroke(p,ink(color),1.2,rounded=True)
        arc(p,5.2,.18*pi,.64*pi)
    else:
        stroke(p,ink(color),1.35,rounded=True)
        if mode == Mic.COMMAND:
            p.setBrush(ink(color))
            p.setPen(Qt.NoPen)
        p.drawRoundedRect(Box(-1.75,-4.03,3.51,6.11),1.75,1.75)
        stroke(p,ink(color),1.3,rounded=True)
        arc(p,3.64,.1*pi,.8*pi)
        p.drawPolyline(QPolygonF([Pt(0,3.51),Pt(0,5.85),Pt(-2.2,5.85),Pt(2.2,5.85)]))
        if mode == Mic.OFF:
            for c,w in (("#080d13",3.1),(color,1.5)):
                stroke(p,ink(c),w,rounded=True)
                p.drawLine(Pt(-5.46,5.2),Pt(5.46,-5.2))
    p.restore()


def badge(p,r,mode,br):
    data = {
        Mic.OFF: ("#aabcc6",.72,"#080d13","#d2dfe6"),
        Mic.INTERRUPT: ("#a4e4dc",.8,"#080d13","#d5f5ef"),
        Mic.REVOKING: ("#f5ba54",.85,"#1a1306","#ffd98c"),
        Mic.ERROR: ("#ef6363",.9,"#220a0d","#ffc2c2"),
        Mic.UNKNOWN: ("#f8b142",1,"#5a1814","#fff1cf")
    }
    if mode not in data:
        return
    p.save()
    p.translate(r/sqrt(2),r/sqrt(2))
    edge,opacity,fill,color = data[mode]
    stroke(p,ink(edge,opacity),1.25)
    p.setBrush(ink(fill))
    p.drawEllipse(Pt(),br,br)
    stroke(p,ink(color),1.5,rounded=mode!=Mic.OFF)
    if mode == Mic.OFF:
        s = br*.48
        p.drawLine(Pt(-s,s),Pt(s,-s))
    elif mode == Mic.REVOKING:
        p.drawLine(Pt(-br*.42,0),Pt(br*.42,0))
    elif mode == Mic.INTERRUPT:
        for x in (-.22,.22):
            p.drawLine(Pt(br*x,-br*.34),Pt(br*x,br*.34))
    elif mode == Mic.ERROR:
        p.drawLine(Pt(0,-br*.46),Pt(0,br*.08))
        dot(p,Pt(0,br*.45),max(.85,br*.115),ink(color))
    else:
        font = QFont("Segoe UI")
        font.setPixelSize(round(br*1.52))
        font.setBold(True)
        p.setFont(font)
        p.drawText(Box(-br,-br+.2,2*br,2*br),Qt.AlignCenter,"?")
    p.restore()


def ring(p,r,a,mode,hero,small,tiny,*,side=None):
    p.save()
    if mode not in (Mic.ERROR,Mic.UNKNOWN,Mic.REVOKING):
        p.setOpacity(a.ring)
    u = a.userAmp
    def circle(radius, rgb, alpha, width, dash=None, angle=0):
        p.save()
        p.rotate(degrees(angle))
        stroke(p,ink(rgb,alpha),width,dash)
        p.drawEllipse(Pt(),radius,radius)
        p.restore()
    if mode in (Mic.COMMAND,Mic.INTERRUPT) and u>.03:
        cmd = mode==Mic.COMMAND
        expand = (2.2 if hero or tiny else 2)+u*(8.5 if hero else 1.8 if tiny else 2.6 if small else 5.8)
        circle(r+expand,"#54e8d0" if cmd else "#9cded6",(.22 if cmd else .20)*u,
               .9 if small else 1.2,None if cmd else (10,8) if hero else (4.2,3.4) if small else (8,6.5))
    if mode == Mic.OFF:
        circle(r,"#8aa2ae",.2 if hero or tiny else .22,1.25 if hero else 1.15)
    elif mode == Mic.OPENING:
        circle(r,"#74c0d6",.2,1.1)
        stroke(p,ink("#80e0f2",.78),1.9,rounded=True)
        arc(p,r,a.rotY*2.2-.4,pi*.95+.4)
    elif mode == Mic.ADDRESS:
        circle(r,"#80cac0",.38 if hero or tiny else .42,1.3 if hero else 1.15 if tiny else 1.25,
               (2,7) if hero else (1.4,3.8) if tiny else (1.4,3.6) if small else (1.8,5.5),
               a.t*.05 if hero or tiny else a.rotY*.2)
        length = 6 if hero else 2.4 if tiny else 3.2 if small else 5
        stroke(p,ink("#9aded4",.68 if hero or tiny else .72),1.55 if hero else 1.2 if small else 1.45,rounded=True)
        for _ in range(4):
            p.drawLine(Pt(r-length*.45,0),Pt(r+length*.55,0))
            p.rotate(90)
    elif mode == Mic.COMMAND:
        w = 1.85 if hero else 1.55 if tiny else 1.75 if small else 2.
        circle(r+u*(2.2 if hero else .7 if small else 1.8),"#58e8d0",
               (.62 if hero or tiny else .68)+u*.24,w+u*(.65 if hero else .30 if tiny else .45))
        if hero:
            circle(r-4.2,"#58e8d0",.13+u*.11,.85)
    elif mode == Mic.INTERRUPT:
        circle(r+u*(1.8 if hero else .6 if small else 1.5),"#a4e4dc",
               .68+u*.22 if hero or tiny else .76+u*.20,(1.6 if small else 1.85)+u*(.50 if hero or tiny else .4),
               (12,9.2) if hero else (3.6,3) if tiny else (4.6,3.8) if small else (8.5,6.5),
               -a.t*.12 if hero or tiny else -a.rotY*.35)
    elif mode == Mic.REVOKING:
        circle(r,"#f5ba54",.78,1.8,(3,3.5) if small else (5,5),-a.rotY*1.4)
    elif mode == Mic.CLOSING:
        circle(r,"#9acedc",.56,1.3,(2,4) if small else (3,6))
    elif mode == Mic.ERROR:
        circle(r,"#ef6363",.78,1.8)
    elif mode == Mic.UNKNOWN:
        circle(r+1.5,"#f8ac3a",.85*(.75+.25*sin(a.t*4.2)),2.1)
        circle(r-2.4,"#ef6363",.82,1.3,(3,3) if small else (4.5,4.5))
    if hero and mode in (Mic.COMMAND,Mic.INTERRUPT,Mic.OFF,Mic.ADDRESS):
        microphone(p,r,mode)
    elif not (tiny and mode == Mic.INTERRUPT):
        br = 12.5 if hero else 4.9 if tiny else (5.5 if side in (42,44) else 6.4 if small else 8.5)
        badge(p,r,mode,br)
    p.restore()


def warning(p,side):
    # Own channel outside the core and away from the microphone medallion.
    d = {38:5.2,42:5.5,44:5.7,56:6.5,78:7.6,84:8.,96:8.7,102:9.,270:14.}.get(
        side, max(4.8, min(14., side*.085+2.)))
    anchor = min(side/2-d-1,side*.353)
    p.save()
    p.translate(-anchor,-anchor)
    p.scale(d,d)
    stroke(p,ink("#080d13"),.20)
    p.setBrush(ink("#ffc35f"))
    p.drawPolygon(QPolygonF([Pt(0,-1),Pt(.99,.78),Pt(-.99,.78)]))
    stroke(p,ink("#261505"),.225,rounded=True)
    p.drawLine(Pt(0,-.32),Pt(0,.12))
    dot(p,Pt(0,.46),.13,ink("#261505"))
    p.restore()
