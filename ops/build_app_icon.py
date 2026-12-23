"""Generate multi-layer branded Windows icon src/skynet/ui/skynetvs.ico (16..256 px RGBA).

Design: deep obsidian sphere, emerald-turquoise geodesic lattice with glowing nodes,
and a luminous plasma Skynet core — rendered with supersampled QPainter anti-aliasing
and crisp simplified geometry at 16x16 / 24x24 for system tray and titlebar legibility.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
LAYERS: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)


def _render_layer(size: int):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import (
        QColor,
        QImage,
        QPainter,
        QPainterPath,
        QPen,
        QRadialGradient,
    )

    supersample = 4 if size <= 64 else 2
    hi = size * supersample
    img = QImage(hi, hi, QImage.Format_ARGB32)
    img.fill(Qt.transparent)

    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)

    cx = hi * 0.5
    cy = hi * 0.5
    pad = hi * (0.045 if size <= 24 else 0.04)
    r = (hi * 0.5) - pad

    # 1. Outer emerald aura (subtle, contained inside canvas)
    aura = QRadialGradient(cx, cy, r * 1.06)
    aura.setColorAt(0.72, QColor(24, 214, 186, 0))
    aura.setColorAt(0.90, QColor(36, 238, 206, 85))
    aura.setColorAt(1.00, QColor(24, 214, 186, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(aura)
    p.drawEllipse(QPointF(cx, cy), r * 1.04, r * 1.04)

    # 2. Deep obsidian sphere body
    sphere_path = QPainterPath()
    sphere_path.addEllipse(QPointF(cx, cy), r, r)

    body = QRadialGradient(cx - r * 0.24, cy - r * 0.26, r * 1.38)
    body.setColorAt(0.00, QColor(21, 56, 68, 255))
    body.setColorAt(0.38, QColor(11, 29, 41, 255))
    body.setColorAt(0.76, QColor(6, 15, 24, 255))
    body.setColorAt(1.00, QColor(3, 8, 15, 255))
    p.setPen(Qt.NoPen)
    p.setBrush(body)
    p.drawPath(sphere_path)

    # 3. Geodesic lattice clipped inside sphere
    p.save()
    p.setClipPath(sphere_path)

    # Soft inner emerald core glow
    inner_glow = QRadialGradient(cx, cy, r * 0.85)
    inner_glow.setColorAt(0.00, QColor(98, 255, 232, 130))
    inner_glow.setColorAt(0.32, QColor(24, 208, 182, 68))
    inner_glow.setColorAt(0.72, QColor(14, 128, 122, 22))
    inner_glow.setColorAt(1.00, QColor(6, 20, 30, 0))
    p.setBrush(inner_glow)
    p.drawEllipse(QPointF(cx, cy), r, r)

    # Geodesic vertices: inner hexagon + outer ring + center
    small_mode = size <= 24
    ring1_r = r * (0.50 if small_mode else 0.46)
    ring2_r = r * (0.86 if small_mode else 0.82)
    ring1_n = 6
    ring2_n = 6 if small_mode else 12

    ring1: list[QPointF] = []
    for i in range(ring1_n):
        ang = math.radians(i * (360.0 / ring1_n) - 90.0)
        ring1.append(QPointF(cx + ring1_r * math.cos(ang), cy + ring1_r * math.sin(ang)))

    ring2: list[QPointF] = []
    for i in range(ring2_n):
        offset = -60.0 if small_mode else -75.0
        ang = math.radians(i * (360.0 / ring2_n) + offset)
        ring2.append(QPointF(cx + ring2_r * math.cos(ang), cy + ring2_r * math.sin(ang)))

    center_pt = QPointF(cx, cy)

    # Outer geodesic ellipses (longitude/latitude arcs) for >= 32 px
    if not small_mode:
        arc_pen = QPen(QColor(34, 218, 192, 85), max(1.0, hi * 0.011))
        arc_pen.setCapStyle(Qt.RoundCap)
        p.setPen(arc_pen)
        p.setBrush(Qt.NoBrush)
        for tilt in (-26.0, 26.0):
            p.save()
            p.translate(cx, cy)
            p.rotate(tilt)
            p.drawEllipse(QPointF(0.0, 0.0), r * 0.90, r * 0.40)
            p.restore()

    # Geodesic edges
    edge_w = hi * (0.042 if small_mode else 0.019)
    edge_pen = QPen(QColor(52, 238, 210, 210 if small_mode else 190), edge_w)
    edge_pen.setCapStyle(Qt.RoundCap)
    edge_pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(edge_pen)

    # Ring 1 polygon & spokes to center
    for i in range(ring1_n):
        p.drawLine(ring1[i], ring1[(i + 1) % ring1_n])
        p.drawLine(center_pt, ring1[i])

    # Ring 2 triangulation
    outer_edge_pen = QPen(QColor(28, 196, 176, 165 if small_mode else 145), edge_w * 0.85)
    outer_edge_pen.setCapStyle(Qt.RoundCap)
    p.setPen(outer_edge_pen)
    for i in range(ring2_n):
        p.drawLine(ring2[i], ring2[(i + 1) % ring2_n])
        if small_mode:
            p.drawLine(ring2[i], ring1[i])
            p.drawLine(ring2[i], ring1[(i + 1) % ring1_n])
        else:
            p.drawLine(ring2[i], ring1[(i // 2) % ring1_n])
            if i % 2 == 1:
                p.drawLine(ring2[i], ring1[((i // 2) + 1) % ring1_n])

    # Glowing lattice nodes
    node_r1 = r * (0.085 if small_mode else 0.056)
    node_r2 = r * (0.062 if small_mode else 0.040)
    p.setPen(Qt.NoPen)
    for pt in ring2:
        p.setBrush(QColor(72, 245, 220, 215))
        p.drawEllipse(pt, node_r2, node_r2)
    for pt in ring1:
        p.setBrush(QColor(115, 255, 236, 120))
        p.drawEllipse(pt, node_r1 * 1.65, node_r1 * 1.65)
        p.setBrush(QColor(175, 255, 244, 255))
        p.drawEllipse(pt, node_r1, node_r1)

    # 4. Luminous plasma Skynet core
    core_halo_r = r * (0.34 if small_mode else 0.28)
    core_halo = QRadialGradient(cx, cy, core_halo_r)
    core_halo.setColorAt(0.00, QColor(255, 255, 255, 255))
    core_halo.setColorAt(0.32, QColor(148, 255, 242, 245))
    core_halo.setColorAt(0.66, QColor(34, 232, 202, 165))
    core_halo.setColorAt(1.00, QColor(20, 195, 172, 0))
    p.setBrush(core_halo)
    p.drawEllipse(center_pt, core_halo_r, core_halo_r)

    core_r = r * (0.16 if small_mode else 0.125)
    p.setBrush(QColor(242, 255, 253, 255))
    p.drawEllipse(center_pt, core_r, core_r)

    # Top-left glass specular crescent for depth (larger icons)
    if not small_mode:
        spec = QRadialGradient(cx - r * 0.34, cy - r * 0.42, r * 0.62)
        spec.setColorAt(0.00, QColor(210, 255, 248, 64))
        spec.setColorAt(0.55, QColor(110, 245, 225, 16))
        spec.setColorAt(1.00, QColor(110, 245, 225, 0))
        p.setBrush(spec)
        p.drawEllipse(QPointF(cx - r * 0.28, cy - r * 0.36), r * 0.65, r * 0.46)

    p.restore()

    # 5. Crisp emerald-turquoise sphere rim
    rim_w = hi * (0.068 if small_mode else 0.036)
    rim_pen = QPen(QColor(68, 246, 220, 245), rim_w)
    p.setPen(rim_pen)
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), r - rim_w * 0.35, r - rim_w * 0.35)

    p.end()
    return img.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(
        QImage.Format_ARGB32
    )


def _qimage_to_bmp_dib_32(img) -> bytes:
    """Encode QImage (ARGB32) as ICO 32-bit BGRA DIB (BITMAPINFOHEADER + bottom-up BGRA + AND mask)."""
    w = img.width()
    h = img.height()
    # BITMAPINFOHEADER: size=40, width=w, height=h*2 (XOR+AND), planes=1, bitCount=32, compression=0
    xor_rows = bytearray()
    and_stride = ((w + 31) // 32) * 4
    and_rows = bytearray()
    for y in range(h - 1, -1, -1):
        row_mask = bytearray(and_stride)
        for x in range(w):
            argb = img.pixel(x, y)
            a = (argb >> 24) & 0xFF
            r = (argb >> 16) & 0xFF
            g = (argb >> 8) & 0xFF
            b = argb & 0xFF
            xor_rows.extend((b, g, r, a))
            if a == 0:
                row_mask[x >> 3] |= 0x80 >> (x & 7)
        and_rows.extend(row_mask)
    hdr = struct.pack(
        "<IIIHHIIIIII",
        40,
        w,
        h * 2,
        1,
        32,
        0,
        len(xor_rows) + len(and_rows),
        0,
        0,
        0,
        0,
    )
    return hdr + bytes(xor_rows) + bytes(and_rows)


def _qimage_to_png(img) -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice

    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    ok = img.save(buf, "PNG")
    buf.close()
    if not ok:
        raise RuntimeError("PNG save failed")
    return bytes(buf.data())


def build_ico(dest: Path) -> Path:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])
    _ = app

    payloads: list[tuple[int, bytes]] = []
    for sz in LAYERS:
        qimg = _render_layer(sz)
        blob = _qimage_to_png(qimg) if sz >= 256 else _qimage_to_bmp_dib_32(qimg)
        payloads.append((sz, blob))

    # Write ICONDIR + ICONDIRENTRY[] + image payloads
    count = len(payloads)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = bytearray()
    body = bytearray()
    for sz, blob in payloads:
        w_byte = 0 if sz >= 256 else sz
        h_byte = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", w_byte, h_byte, 0, 0, 1, 32, len(blob), offset))
        body.extend(blob)
        offset += len(blob)

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(header + bytes(entries) + bytes(body))
    return dest


if __name__ == "__main__":
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "src" / "skynet" / "ui" / "skynetvs.ico"
    result = build_ico(out_path)
    print(f"Generated {result} ({result.stat().st_size} bytes, layers={LAYERS})")
