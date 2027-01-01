"""Monochrome vector QPainter icons for SkynetVS Desktop UI 3.0 (zero external files, zero color emoji)."""
from __future__ import annotations

from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

_DPR = 2.0
_PIXMAP_CACHE: dict[tuple[str, int, str, bool], QPixmap] = {}
_ICON_CACHE: dict[tuple[str, int, str, bool], QIcon] = {}

SUPPORTED_ICONS: frozenset[str] = frozenset(
    {
        "mic",
        "mic_off",
        "stop",
        "speaker_all",
        "speaker_voice",
        "speaker_off",
        "send",
        "drawer",
        "sections",
        "settings",
        "sphere",
        "timer",
        "close",
        "edit",
        "trash",
        "undo",
        "check",
        "expand",
        "chevron_down",
        "chevron_right",
        "help",
        "chat",
        "spark",
        "video",
        "globe",
        "activity",
        "minus",
        "plus",
        "sidebar",
        "brain",
        "copy",
    }
)


def _pen(color: QColor, width: float = 1.85) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _draw_mic_base(p: QPainter, col: QColor) -> None:
    p.setPen(_pen(col, 1.85))
    p.setBrush(Qt.NoBrush)
    # Capsule head
    p.drawRoundedRect(QRectF(9.0, 2.8, 6.0, 10.6), 3.0, 3.0)
    # U-shaped cradle arc (Qt angles in 1/16 degree, counter-clockwise from 3 o'clock)
    p.drawArc(QRectF(5.5, 6.2, 13.0, 10.4), 180 * 16, 180 * 16)
    # Stem and base
    p.drawLine(QPointF(12.0, 16.6), QPointF(12.0, 20.6))
    p.drawLine(QPointF(8.4, 20.6), QPointF(15.6, 20.6))


def _draw_speaker_body(p: QPainter, col: QColor) -> None:
    p.setPen(_pen(col, 1.8))
    fill = QColor(col)
    fill.setAlpha(38)
    p.setBrush(fill)
    poly = QPolygonF(
        [
            QPointF(3.5, 9.2),
            QPointF(7.6, 9.2),
            QPointF(12.2, 5.2),
            QPointF(12.2, 18.8),
            QPointF(7.6, 14.8),
            QPointF(3.5, 14.8),
        ]
    )
    p.drawPolygon(poly)


def _draw_slash(p: QPainter, col: QColor, x1: float = 4.0, y1: float = 4.0, x2: float = 20.0, y2: float = 20.0) -> None:
    # Subtle gap behind the diagonal slash so monochrome strokes stay crisp at 14-16 px
    p.save()
    p.setCompositionMode(QPainter.CompositionMode_Clear)
    clear_pen = QPen(Qt.transparent, 3.6)
    clear_pen.setCapStyle(Qt.RoundCap)
    p.setPen(clear_pen)
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.restore()
    p.setPen(_pen(col, 1.9))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _draw_settings_gear(p: QPainter, col: QColor) -> None:
    cx, cy = 12.0, 12.0
    teeth = 8
    r_outer = 9.3
    r_inner = 6.9
    step = (2.0 * pi) / teeth
    path = QPainterPath()
    pts: list[QPointF] = []
    for i in range(teeth):
        a0 = i * step - pi / 2.0
        for ang, rad in (
            (a0 - step * 0.28, r_inner),
            (a0 - step * 0.16, r_outer),
            (a0 + step * 0.16, r_outer),
            (a0 + step * 0.28, r_inner),
        ):
            pts.append(QPointF(cx + rad * cos(ang), cy + rad * sin(ang)))
    path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()

    p.setPen(_pen(col, 1.65))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.drawEllipse(QPointF(cx, cy), 2.9, 2.9)


def _draw_icon_vector(p: QPainter, kind: str, col: QColor) -> None:
    if kind == "mic":
        _draw_mic_base(p, col)
    elif kind == "mic_off":
        _draw_mic_base(p, col)
        _draw_slash(p, col, 4.2, 4.2, 19.8, 19.8)
    elif kind == "stop":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(5.8, 5.8, 12.4, 12.4), 2.8, 2.8)
    elif kind == "speaker_all":
        _draw_speaker_body(p, col)
        p.setPen(_pen(col, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(11.6, 8.2, 5.8, 7.6), -48 * 16, 96 * 16)
        p.drawArc(QRectF(12.2, 5.2, 8.8, 13.6), -48 * 16, 96 * 16)
    elif kind == "speaker_voice":
        _draw_speaker_body(p, col)
        p.setPen(_pen(col, 1.85))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(12.2, 7.6, 6.4, 8.8), -48 * 16, 96 * 16)
    elif kind == "speaker_off":
        _draw_speaker_body(p, col)
        _draw_slash(p, col, 4.4, 4.2, 19.8, 19.8)
    elif kind == "send":
        p.setPen(_pen(col, 1.4))
        p.setBrush(col)
        poly = QPolygonF(
            [
                QPointF(4.8, 4.8),
                QPointF(19.8, 12.0),
                QPointF(4.8, 19.2),
                QPointF(7.8, 12.0),
            ]
        )
        p.drawPolygon(poly)
    elif kind == "drawer":
        p.setPen(_pen(col, 1.95))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(4.2, 6.6), QPointF(19.8, 6.6))
        p.drawLine(QPointF(4.2, 12.0), QPointF(19.8, 12.0))
        p.drawLine(QPointF(4.2, 17.4), QPointF(14.6, 17.4))
    elif kind == "sections":
        p.setPen(_pen(col, 1.75))
        fill = QColor(col)
        fill.setAlpha(30)
        p.setBrush(fill)
        for rx, ry in ((4.2, 4.2), (13.6, 4.2), (4.2, 13.6), (13.6, 13.6)):
            p.drawRoundedRect(QRectF(rx, ry, 6.2, 6.2), 1.7, 1.7)
    elif kind == "settings":
        _draw_settings_gear(p, col)
    elif kind == "sphere":
        # Concentric glowing core + outer ring + tilted orbital arc
        p.setPen(_pen(col, 1.55))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(12.0, 12.0), 7.6, 7.6)
        p.save()
        p.translate(12.0, 12.0)
        p.rotate(-28.0)
        orbit_col = QColor(col)
        orbit_col.setAlpha(185)
        p.setPen(_pen(orbit_col, 1.35))
        p.drawEllipse(QPointF(0.0, 0.0), 10.2, 3.8)
        p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(12.0, 12.0), 3.1, 3.1)
    elif kind == "timer":
        p.setPen(_pen(col, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(9.5, 3.2), QPointF(14.5, 3.2))
        p.drawLine(QPointF(12.0, 3.2), QPointF(12.0, 5.4))
        p.drawEllipse(QPointF(12.0, 13.2), 7.4, 7.4)
        p.drawLine(QPointF(12.0, 13.2), QPointF(15.4, 9.8))
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(12.0, 13.2), 1.25, 1.25)
    elif kind == "close":
        p.setPen(_pen(col, 1.95))
        p.drawLine(QPointF(6.2, 6.2), QPointF(17.8, 17.8))
        p.drawLine(QPointF(17.8, 6.2), QPointF(6.2, 17.8))
    elif kind == "edit":
        p.setPen(_pen(col, 1.8))
        p.setBrush(Qt.NoBrush)
        poly = QPolygonF(
            [
                QPointF(4.4, 19.6),
                QPointF(5.6, 15.0),
                QPointF(15.4, 5.2),
                QPointF(18.8, 8.6),
                QPointF(9.0, 18.4),
            ]
        )
        p.drawPolygon(poly)
        p.drawLine(QPointF(13.4, 7.2), QPointF(16.8, 10.6))
    elif kind == "trash":
        p.setPen(_pen(col, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(4.8, 6.8), QPointF(19.2, 6.8))
        p.drawRoundedRect(QRectF(9.4, 4.0, 5.2, 2.8), 1.1, 1.1)
        p.drawRoundedRect(QRectF(6.6, 6.8, 10.8, 13.0), 1.8, 1.8)
        p.drawLine(QPointF(10.2, 10.2), QPointF(10.2, 16.4))
        p.drawLine(QPointF(13.8, 10.2), QPointF(13.8, 16.4))
    elif kind == "undo":
        p.setPen(_pen(col, 1.9))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(5.2, 9.2), QPointF(8.8, 5.6))
        p.drawLine(QPointF(5.2, 9.2), QPointF(8.8, 12.8))
        path = QPainterPath()
        path.moveTo(5.4, 9.2)
        path.lineTo(14.4, 9.2)
        path.arcTo(QRectF(10.0, 9.2, 8.8, 8.6), 90.0, -180.0)
        path.lineTo(9.2, 17.8)
        p.drawPath(path)
    elif kind == "check":
        p.setPen(_pen(col, 2.15))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(5.0, 12.6)
        path.lineTo(9.8, 17.4)
        path.lineTo(19.2, 7.2)
        p.drawPath(path)
    elif kind == "expand":
        p.setPen(_pen(col, 1.9))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(7.2, 16.8), QPointF(17.6, 6.4))
        p.drawLine(QPointF(11.4, 6.4), QPointF(17.6, 6.4))
        p.drawLine(QPointF(17.6, 6.4), QPointF(17.6, 12.6))
        p.drawLine(QPointF(6.2, 13.0), QPointF(6.2, 17.8))
        p.drawLine(QPointF(6.2, 17.8), QPointF(11.0, 17.8))
    elif kind == "chevron_down":
        p.setPen(_pen(col, 2.05))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(6.2, 9.4)
        path.lineTo(12.0, 15.2)
        path.lineTo(17.8, 9.4)
        p.drawPath(path)
    elif kind == "chevron_right":
        p.setPen(_pen(col, 2.0))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(9.4, 6.2)
        path.lineTo(15.2, 12.0)
        path.lineTo(9.4, 17.8)
        p.drawPath(path)
    elif kind == "help":
        p.setPen(_pen(col, 1.7))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(12.0, 12.0), 8.6, 8.6)
        path = QPainterPath()
        path.moveTo(9.3, 9.1)
        path.cubicTo(9.4, 7.1, 14.8, 6.9, 14.6, 9.4)
        path.cubicTo(14.5, 11.2, 12.0, 11.4, 12.0, 13.4)
        p.setPen(_pen(col, 1.85))
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(12.0, 16.6), 1.25, 1.25)
    elif kind == "chat":
        p.setPen(_pen(col, 1.75))
        fill = QColor(col)
        fill.setAlpha(26)
        p.setBrush(fill)
        path = QPainterPath()
        path.moveTo(7.0, 4.4)
        path.lineTo(17.0, 4.4)
        path.quadTo(20.4, 4.4, 20.4, 7.8)
        path.lineTo(20.4, 13.4)
        path.quadTo(20.4, 16.8, 17.0, 16.8)
        path.lineTo(9.4, 16.8)
        path.lineTo(4.6, 20.2)
        path.lineTo(5.6, 16.5)
        path.quadTo(3.6, 15.6, 3.6, 13.4)
        path.lineTo(3.6, 7.8)
        path.quadTo(3.6, 4.4, 7.0, 4.4)
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(col, 1.65))
        p.drawLine(QPointF(7.8, 9.2), QPointF(16.2, 9.2))
        p.drawLine(QPointF(7.8, 12.6), QPointF(13.4, 12.6))
    elif kind == "spark":
        p.setPen(_pen(col, 1.65))
        fill = QColor(col)
        fill.setAlpha(34)
        p.setBrush(fill)
        star = QPainterPath()
        star.moveTo(10.8, 3.6)
        star.cubicTo(11.3, 9.0, 13.4, 11.1, 18.8, 11.8)
        star.cubicTo(13.4, 12.5, 11.3, 14.6, 10.8, 20.0)
        star.cubicTo(10.3, 14.6, 8.2, 12.5, 2.8, 11.8)
        star.cubicTo(8.2, 11.1, 10.3, 9.0, 10.8, 3.6)
        star.closeSubpath()
        p.drawPath(star)
        p.setPen(_pen(col, 1.55))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(18.4, 3.8), QPointF(18.4, 7.6))
        p.drawLine(QPointF(16.5, 5.7), QPointF(20.3, 5.7))
    elif kind == "video":
        p.setPen(_pen(col, 1.75))
        fill = QColor(col)
        fill.setAlpha(28)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(3.2, 6.4, 12.4, 11.2), 2.5, 2.5)
        lens = QPolygonF(
            [
                QPointF(15.6, 10.1),
                QPointF(20.6, 7.4),
                QPointF(20.6, 16.6),
                QPointF(15.6, 13.9),
            ]
        )
        p.drawPolygon(lens)
    elif kind == "globe":
        p.setPen(_pen(col, 1.7))
        fill = QColor(col)
        fill.setAlpha(22)
        p.setBrush(fill)
        p.drawEllipse(QPointF(12.0, 12.0), 8.4, 8.4)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(col, 1.45))
        p.drawEllipse(QPointF(12.0, 12.0), 3.9, 8.4)
        p.drawLine(QPointF(3.8, 12.0), QPointF(20.2, 12.0))
        p.drawArc(QRectF(4.6, 5.6, 14.8, 5.2), 200 * 16, 140 * 16)
        p.drawArc(QRectF(4.6, 13.2, 14.8, 5.2), 20 * 16, 140 * 16)
    elif kind == "activity":
        p.setPen(_pen(col, 1.85))
        p.setBrush(Qt.NoBrush)
        wave = QPolygonF(
            [
                QPointF(3.0, 12.4),
                QPointF(6.8, 12.4),
                QPointF(9.5, 5.2),
                QPointF(13.5, 18.8),
                QPointF(16.4, 10.8),
                QPointF(18.0, 12.4),
                QPointF(21.0, 12.4),
            ]
        )
        p.drawPolyline(wave)
    elif kind == "minus":
        p.setPen(_pen(col, 2.0))
        p.drawLine(QPointF(6.0, 12.0), QPointF(18.0, 12.0))
    elif kind == "plus":
        p.setPen(_pen(col, 2.0))
        p.drawLine(QPointF(6.0, 12.0), QPointF(18.0, 12.0))
        p.drawLine(QPointF(12.0, 6.0), QPointF(12.0, 18.0))
    elif kind == "sidebar":
        p.setPen(_pen(col, 1.75))
        fill = QColor(col)
        fill.setAlpha(26)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(3.6, 4.4, 16.8, 15.2), 2.6, 2.6)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(9.2, 4.6), QPointF(9.2, 19.4))
        p.setPen(_pen(col, 1.5))
        p.drawLine(QPointF(5.5, 8.2), QPointF(7.4, 8.2))
        p.drawLine(QPointF(5.5, 11.8), QPointF(7.4, 11.8))
    elif kind == "brain":
        p.setPen(_pen(col, 1.65))
        fill = QColor(col)
        fill.setAlpha(28)
        p.setBrush(fill)
        p.drawEllipse(QPointF(12.0, 12.0), 7.8, 7.8)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(col, 1.5))
        p.drawLine(QPointF(12.0, 5.2), QPointF(12.0, 18.8))
        p.drawArc(QRectF(5.6, 6.8, 6.4, 5.2), 40 * 16, 170 * 16)
        p.drawArc(QRectF(12.0, 6.8, 6.4, 5.2), -30 * 16, 170 * 16)
        p.drawArc(QRectF(6.0, 12.0, 6.0, 5.4), 150 * 16, 170 * 16)
        p.drawArc(QRectF(12.0, 12.0, 6.0, 5.4), -140 * 16, 170 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(12.0, 12.0), 1.6, 1.6)
    elif kind == "copy":
        p.setPen(_pen(col, 1.75))
        p.setBrush(Qt.NoBrush)
        back = QPainterPath()
        back.moveTo(15.2, 7.6)
        back.lineTo(15.2, 5.8)
        back.quadTo(15.2, 4.0, 13.4, 4.0)
        back.lineTo(6.2, 4.0)
        back.quadTo(4.4, 4.0, 4.4, 5.8)
        back.lineTo(4.4, 14.8)
        back.quadTo(4.4, 16.6, 6.2, 16.6)
        back.lineTo(8.4, 16.6)
        p.drawPath(back)
        fill = QColor(col)
        fill.setAlpha(28)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(8.6, 7.6, 11.0, 12.4), 2.0, 2.0)
    else:
        raise ValueError(f"Unsupported icon kind: {kind!r}")


def make_pixmap(
    kind: str,
    size: int = 16,
    color: str = "#d6ebe7",
    *,
    badge_dot: bool = False,
) -> QPixmap:
    """Render a crisp 2x devicePixelRatio monochrome vector icon QPixmap (cached)."""
    norm_size = max(10, int(size))
    norm_color = str(color).strip().lower()
    key = (str(kind), norm_size, norm_color, bool(badge_dot))
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached

    phys = max(20, int(round(norm_size * _DPR)))
    pix = QPixmap(phys, phys)
    pix.fill(Qt.transparent)
    pix.setDevicePixelRatio(_DPR)

    col = QColor(color)
    with QPainter(pix) as p:
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        scale = norm_size / 24.0
        p.scale(scale, scale)
        _draw_icon_vector(p, kind, col)
        if badge_dot:
            p.setPen(QPen(QColor(11, 18, 27, 230), 1.5))
            p.setBrush(QColor("#f5b84c"))
            p.drawEllipse(QPointF(19.4, 4.6), 3.1, 3.1)

    _PIXMAP_CACHE[key] = pix
    return pix


def make_icon(
    kind: str,
    size: int = 16,
    color: str = "#d6ebe7",
    *,
    badge_dot: bool = False,
) -> QIcon:
    """Return a cached crisp QIcon rendered via QPainter at 2.0 devicePixelRatio."""
    norm_size = max(10, int(size))
    norm_color = str(color).strip().lower()
    key = (str(kind), norm_size, norm_color, bool(badge_dot))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    icon = QIcon(make_pixmap(kind, norm_size, color, badge_dot=badge_dot))
    _ICON_CACHE[key] = icon
    return icon


def app_icon_path():
    """Return the path to the bundled multi-layer skynetvs.ico if available."""
    from pathlib import Path
    import sys

    candidates = [Path(__file__).resolve().with_name("skynetvs.ico")]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "skynet" / "ui" / "skynetvs.ico")
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


_APP_ICON_CACHE: QIcon | None = None


def load_app_icon() -> QIcon:
    """Return the branded multi-layer SkynetVS QIcon (with vector fallback)."""
    global _APP_ICON_CACHE
    if _APP_ICON_CACHE is not None and not _APP_ICON_CACHE.isNull():
        return _APP_ICON_CACHE
    ico = app_icon_path()
    if ico is not None:
        loaded = QIcon(str(ico))
        if not loaded.isNull():
            _APP_ICON_CACHE = loaded
            return loaded
    return make_icon("sphere", 32, "#38e8cb")
