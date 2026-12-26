"""
Centralized visual theme, typography, and vector drawing primitives for the
ALFRED — DIMISI TECHNOLOGIES PVT LTD desktop interface.

Uses the exact black-and-gold palette from the ALFRED visual specification.
Legacy token names (NAVY_DEEP, CRIMSON, CYAN, etc.) remain mapped to the
ALFRED palette so secondary overlays and existing plugins stay cohesive
without breaking any imports.
"""

from __future__ import annotations

import colorsys
import math
import platform
from pathlib import Path

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QLinearGradient, QPainter,
    QPainterPath, QPen, QPolygonF, QRadialGradient,
)

_OS = platform.system()
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
ALFRED_ASSETS_DIR = ASSETS_DIR / "alfred"
FONTS_DIR = ASSETS_DIR / "fonts"


class Theme:
    """ALFRED black-and-gold visual tokens (Section 3 of ALFRED specification)."""
    # ── Canonical ALFRED tokens ──────────────────────────────────────────────
    BG_WINDOW      = "#050607"   # Window black
    BG_PANEL       = "#09090B"   # Side panel
    BG_CARD        = "#0B0D0F"   # Card black
    BG_INPUT       = "#08090A"   # Recessed input
    OUTLINE_MUTED  = "#554936"   # Muted outline (cards, inactive borders)
    DIVIDER_MAIN   = "#8A714A"   # Main divider (header, footer, column rules)
    BRASS          = "#B59165"   # Bright brass
    GOLD_RAIL      = "#F0B73C"   # Gold rail (heading ticks, icons, active accents)
    CHART_STROKE   = "#F2C635"   # Sparkline stroke
    WAVE_GOLD      = "#F8CC4A"   # Waveform bars
    WAVE_HI        = "#FFDC55"   # Waveform center peak highlight
    HEADING_IVORY  = "#FBF7EB"   # Ivory headings
    TEXT_BODY      = "#F5F5E9"   # Primary text
    TEXT_SECONDARY = "#C6BDAA"   # Secondary text
    TEXT_MUTED     = "#AFA692"   # Muted text
    FOCUS_RING     = "#FFD76B"   # Keyboard focus ring
    INTR_FILL      = "#160606"   # Interrupt fill (dark oxblood)
    INTR_BORDER    = "#D85C42"   # Interrupt border
    MIC_FILL       = "#101609"   # Mic active fill (near-black olive)
    MIC_BORDER     = "#A6BA54"   # Mic active border

    # ── Backward-compatible aliases (mapped to ALFRED palette) ───────────────
    NAVY_DEEP    = BG_WINDOW     # #050607
    OBSIDIAN     = BG_WINDOW     # #050607
    PANEL_GLASS  = BG_PANEL      # #09090B
    PANEL_INNER  = BG_CARD       # #0B0D0F
    PANEL_HDR    = BG_WINDOW     # #050607

    CRIMSON      = BRASS         # #B59165
    ELECTRIC_RED = INTR_BORDER   # #D85C42
    CRIMSON_DARK = OUTLINE_MUTED # #554936
    CRIMSON_MUTE = DIVIDER_MAIN  # #8A714A

    CYAN         = GOLD_RAIL     # #F0B73C
    CYAN_DIM     = DIVIDER_MAIN  # #8A714A
    CYAN_GHOST   = "#1C170F"
    ROYAL_BLUE   = BRASS         # #B59165

    SAFFRON      = GOLD_RAIL     # #F0B73C
    GOLD         = GOLD_RAIL     # #F0B73C
    GOLD_BRIGHT  = WAVE_HI       # #FFDC55

    GREEN        = MIC_BORDER    # #A6BA54
    GREEN_DIM    = "#6B7836"
    PURPLE       = BRASS         # #B59165
    AMBER        = GOLD_RAIL     # #F0B73C
    ERROR_RED    = INTR_BORDER   # #D85C42

    TEXT_PRIMARY = TEXT_BODY      # #F5F5E9
    TEXT_MED     = TEXT_SECONDARY # #C6BDAA
    TEXT_DIM     = TEXT_MUTED     # #AFA692
    BORDER_SOFT  = OUTLINE_MUTED  # #554936
    BAR_BG       = BG_INPUT       # #08090A


# ── Font Loading ─────────────────────────────────────────────────────────────

_FONTS_LOADED = False
_HEADING_FAMILY = "Segoe UI" if _OS == "Windows" else ("SF Pro Display" if _OS == "Darwin" else "Inter")
_UI_FAMILY      = "Segoe UI" if _OS == "Windows" else ("SF Pro Text" if _OS == "Darwin" else "Inter")
_MONO_FAMILY    = "Consolas" if _OS == "Windows" else ("Menlo" if _OS == "Darwin" else "DejaVu Sans Mono")
_LOGO_FAMILY    = "Segoe UI" if _OS == "Windows" else ("SF Pro Display" if _OS == "Darwin" else "Inter")


def load_bundled_fonts() -> None:
    """Register any bundled TTF/OTF fonts in `assets/fonts/` and select crisp,
    locally available families matching the ALFRED target without network fonts."""
    global _FONTS_LOADED, _HEADING_FAMILY, _UI_FAMILY, _MONO_FAMILY, _LOGO_FAMILY
    if _FONTS_LOADED:
        return
    _FONTS_LOADED = True

    if FONTS_DIR.is_dir():
        for ext in ("*.ttf", "*.otf"):
            for fp in sorted(FONTS_DIR.glob(ext)):
                try:
                    QFontDatabase.addApplicationFont(str(fp))
                except Exception:
                    pass

    available = set(QFontDatabase.families())

    def _pick(candidates: list[str], fallback: str) -> str:
        for name in candidates:
            if name in available:
                return name
        return fallback

    _UI_FAMILY = _pick(
        ["Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", "Inter", "SF Pro Text"],
        _UI_FAMILY,
    )
    _HEADING_FAMILY = _pick(
        ["Segoe UI Variable Display", "Segoe UI", "Inter", "Bahnschrift", "SF Pro Display"],
        _HEADING_FAMILY,
    )
    _LOGO_FAMILY = _pick(
        ["Segoe UI Variable Display", "Segoe UI", "Inter", "Bahnschrift", "SF Pro Display"],
        _LOGO_FAMILY,
    )
    _MONO_FAMILY = _pick(
        ["Consolas", "Cascadia Mono", "JetBrains Mono", "Menlo", "DejaVu Sans Mono"],
        _MONO_FAMILY,
    )


def _px_font(family: str, px: float, weight: QFont.Weight,
             letter_spacing: float = 0.0) -> QFont:
    load_bundled_fonts()
    f = QFont(family)
    f.setPixelSize(max(7, int(round(px))))
    f.setWeight(weight)
    if letter_spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, letter_spacing)
    return f


def heading_font(size: int, bold: bool = True, letter_spacing: float = 1.5) -> QFont:
    """Keep point-size compatibility for existing callers while crisp on Windows."""
    load_bundled_fonts()
    f = QFont(_HEADING_FAMILY, size)
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
    if letter_spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, letter_spacing)
    return f


def heading_px(px: float, bold: bool = True, letter_spacing: float = 1.6) -> QFont:
    return _px_font(
        _HEADING_FAMILY, px,
        QFont.Weight.Bold if bold else QFont.Weight.DemiBold,
        letter_spacing=letter_spacing,
    )


def logo_font(size: int) -> QFont:
    load_bundled_fonts()
    f = QFont(_LOGO_FAMILY, size)
    f.setWeight(QFont.Weight.Bold)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 8.0)
    return f


def logo_px(px: float, letter_spacing: float = 9.0) -> QFont:
    return _px_font(_LOGO_FAMILY, px, QFont.Weight.Bold, letter_spacing=letter_spacing)


def ui_font(size: int, bold: bool = False) -> QFont:
    load_bundled_fonts()
    f = QFont(_UI_FAMILY, size)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def ui_px(px: float, weight: QFont.Weight = QFont.Weight.Normal,
          letter_spacing: float = 0.0) -> QFont:
    return _px_font(_UI_FAMILY, px, weight, letter_spacing=letter_spacing)


def mono_font(size: int, bold: bool = False) -> QFont:
    load_bundled_fonts()
    f = QFont(_MONO_FAMILY, size)
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Medium)
    return f


def mono_px(px: float, bold: bool = False, letter_spacing: float = 0.0) -> QFont:
    return _px_font(
        _MONO_FAMILY, px,
        QFont.Weight.Bold if bold else QFont.Weight.Normal,
        letter_spacing=letter_spacing,
    )


def qcol(hex_str: str, alpha: int = 255) -> QColor:
    c = QColor(hex_str)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def mix_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red()   + (c2.red()   - c1.red())   * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue()  + (c2.blue()  - c1.blue())  * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


def shift_hue(hex_str: str, delta_h: float) -> str:
    c = QColor(hex_str)
    h, s, v = colorsys.rgb_to_hsv(c.redF(), c.greenF(), c.blueF())
    r, g, b = colorsys.hsv_to_rgb((h + delta_h) % 1.0, s, v)
    return "#{:02x}{:02x}{:02x}".format(
        int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5)
    )


# ── Rounded / Chamfered Panel Geometry ───────────────────────────────────────

def chamfer_path(rect: QRectF, cut: float = 7.0,
                 tl: bool = True, tr: bool = True,
                 br: bool = True, bl: bool = True) -> QPainterPath:
    """Subtle rounded card path matching ALFRED's 6-9 px corner geometry."""
    path = QPainterPath()
    r = max(0.0, min(cut, min(rect.width(), rect.height()) * 0.25))
    path.addRoundedRect(rect, r, r)
    return path


def draw_angular_panel(p: QPainter, rect: QRectF, cut: float = 8.0,
                       bg_top: QColor | None = None,
                       bg_bot: QColor | None = None,
                       border_color: QColor | None = None,
                       glow_color: QColor | None = None,
                       accent_corners: bool = False,
                       reduced_effects: bool = False) -> None:
    """Clean ALFRED dark card with crisp 1 px muted brass border (no neon halos)."""
    if bg_top is None:
        bg_top = qcol(Theme.BG_CARD, 245)
    if bg_bot is None:
        bg_bot = qcol(Theme.BG_WINDOW, 250)
    if border_color is None:
        border_color = qcol(Theme.OUTLINE_MUTED, 235)

    inner = rect.adjusted(0.5, 0.5, -0.5, -0.5)
    r = max(2.0, min(cut, 9.0))
    grad = QLinearGradient(inner.left(), inner.top(), inner.left(), inner.bottom())
    grad.setColorAt(0.0, bg_top)
    grad.setColorAt(1.0, bg_bot)
    p.setBrush(QBrush(grad))
    p.setPen(QPen(border_color, 1.0))
    p.drawRoundedRect(inner, r, r)


# ── Clean Gold Vector Line Icons (ALFRED) ────────────────────────────────────

def draw_alfred_icon(p: QPainter, kind: str, rect: QRectF,
                     color: QColor | None = None, stroke: float = 1.45) -> None:
    """Locally rendered crisp vector line icons in muted/rail gold."""
    col = color or qcol(Theme.BRASS)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cx, cy = rect.center().x(), rect.center().y()
    s = min(rect.width(), rect.height()) * 0.42
    pen = QPen(col, stroke, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "gear":
        # Crisp 8-tooth outlined gear
        outer_r = s * 0.92
        inner_r = s * 0.66
        teeth = 8
        pts = []
        for i in range(teeth):
            base = i * (360.0 / teeth)
            for off, rad in ((-11.0, inner_r), (-8.5, outer_r), (8.5, outer_r), (11.0, inner_r)):
                a = math.radians(base + off)
                pts.append(QPointF(cx + math.cos(a) * rad, cy + math.sin(a) * rad))
        p.drawPolygon(QPolygonF(pts))
        p.drawEllipse(QPointF(cx, cy), s * 0.30, s * 0.30)

    elif kind == "power":
        box = QRectF(cx - s * 0.72, cy - s * 0.68, s * 1.44, s * 1.44)
        p.drawArc(box, 128 * 16, 284 * 16)
        p.drawLine(QPointF(cx, cy - s * 0.88), QPointF(cx, cy - s * 0.08))

    elif kind == "pulse":
        pts = [
            QPointF(cx - s * 0.92, cy + s * 0.04),
            QPointF(cx - s * 0.46, cy + s * 0.04),
            QPointF(cx - s * 0.22, cy - s * 0.54),
            QPointF(cx + s * 0.06, cy + s * 0.58),
            QPointF(cx + s * 0.34, cy - s * 0.28),
            QPointF(cx + s * 0.54, cy + s * 0.04),
            QPointF(cx + s * 0.92, cy + s * 0.04),
        ]
        p.drawPolyline(QPolygonF(pts))

    elif kind == "shield":
        sh = QPainterPath()
        sh.moveTo(cx, cy - s * 0.84)
        sh.lineTo(cx + s * 0.68, cy - s * 0.54)
        sh.lineTo(cx + s * 0.58, cy + s * 0.14)
        sh.quadTo(cx + s * 0.32, cy + s * 0.66, cx, cy + s * 0.88)
        sh.quadTo(cx - s * 0.32, cy + s * 0.66, cx - s * 0.58, cy + s * 0.14)
        sh.lineTo(cx - s * 0.68, cy - s * 0.54)
        sh.closeSubpath()
        p.drawPath(sh)
        # Subtle filled right/left sheen for shield detail
        half = QPainterPath()
        half.moveTo(cx, cy - s * 0.70)
        half.lineTo(cx + s * 0.52, cy - s * 0.45)
        half.lineTo(cx + s * 0.44, cy + s * 0.10)
        half.quadTo(cx + s * 0.24, cy + s * 0.52, cx, cy + s * 0.70)
        half.closeSubpath()
        p.setBrush(QBrush(qcol(col.name(), 65)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(half)

    elif kind == "folder":
        f = QPainterPath()
        f.moveTo(cx - s * 0.82, cy - s * 0.58)
        f.lineTo(cx - s * 0.18, cy - s * 0.58)
        f.lineTo(cx + s * 0.02, cy - s * 0.34)
        f.lineTo(cx + s * 0.82, cy - s * 0.34)
        f.lineTo(cx + s * 0.82, cy + s * 0.62)
        f.lineTo(cx - s * 0.82, cy + s * 0.62)
        f.closeSubpath()
        p.drawPath(f)

    elif kind in ("mic", "mic_fill"):
        cap = QRectF(cx - s * 0.34, cy - s * 0.86, s * 0.68, s * 1.04)
        if kind == "mic_fill":
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(cap, s * 0.34, s * 0.34)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
        else:
            p.drawRoundedRect(cap, s * 0.34, s * 0.34)
        p.drawArc(QRectF(cx - s * 0.62, cy - s * 0.36, s * 1.24, s * 0.94), 180 * 16, 180 * 16)
        p.drawLine(QPointF(cx, cy + s * 0.58), QPointF(cx, cy + s * 0.88))
        p.drawLine(QPointF(cx - s * 0.34, cy + s * 0.88), QPointF(cx + s * 0.34, cy + s * 0.88))

    elif kind == "mic_off":
        cap = QRectF(cx - s * 0.34, cy - s * 0.86, s * 0.68, s * 1.04)
        p.drawRoundedRect(cap, s * 0.34, s * 0.34)
        p.drawArc(QRectF(cx - s * 0.62, cy - s * 0.36, s * 1.24, s * 0.94), 180 * 16, 180 * 16)
        p.drawLine(QPointF(cx, cy + s * 0.58), QPointF(cx, cy + s * 0.88))
        p.drawLine(QPointF(cx - s * 0.34, cy + s * 0.88), QPointF(cx + s * 0.34, cy + s * 0.88))
        p.drawLine(QPointF(cx - s * 0.78, cy - s * 0.72), QPointF(cx + s * 0.78, cy + s * 0.72))

    elif kind == "check_circle":
        p.drawEllipse(QPointF(cx, cy), s * 0.80, s * 0.80)
        p.drawLine(QPointF(cx - s * 0.34, cy + s * 0.02), QPointF(cx - s * 0.08, cy + s * 0.30))
        p.drawLine(QPointF(cx - s * 0.08, cy + s * 0.30), QPointF(cx + s * 0.38, cy - s * 0.24))

    elif kind == "upload":
        # Open tray + upward arrow matching target FILE UPLOAD icon
        p.drawLine(QPointF(cx, cy + s * 0.28), QPointF(cx, cy - s * 0.72))
        p.drawLine(QPointF(cx - s * 0.42, cy - s * 0.28), QPointF(cx, cy - s * 0.72))
        p.drawLine(QPointF(cx + s * 0.42, cy - s * 0.28), QPointF(cx, cy - s * 0.72))
        tray = QPainterPath()
        tray.moveTo(cx - s * 0.82, cy + s * 0.16)
        tray.lineTo(cx - s * 0.82, cy + s * 0.68)
        tray.lineTo(cx + s * 0.82, cy + s * 0.68)
        tray.lineTo(cx + s * 0.82, cy + s * 0.16)
        p.drawPath(tray)

    elif kind == "send":
        # Crisp solid gold paper-plane send icon
        plane = QPolygonF([
            QPointF(cx - s * 0.86, cy - s * 0.68),
            QPointF(cx + s * 0.90, cy),
            QPointF(cx - s * 0.86, cy + s * 0.68),
            QPointF(cx - s * 0.42, cy),
        ])
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(plane)

    elif kind == "stop_octagon":
        pts = [
            QPointF(cx + s * 0.86 * math.cos(math.radians(45 * i + 22.5)),
                    cy + s * 0.86 * math.sin(math.radians(45 * i + 22.5)))
            for i in range(8)
        ]
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF(pts))

    elif kind == "alert":
        tri = QPolygonF([
            QPointF(cx, cy - s * 0.82),
            QPointF(cx + s * 0.82, cy + s * 0.70),
            QPointF(cx - s * 0.82, cy + s * 0.70),
        ])
        p.drawPolygon(tri)
        p.drawLine(QPointF(cx, cy - s * 0.24), QPointF(cx, cy + s * 0.22))
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(cx, cy + s * 0.44), s * 0.08, s * 0.08)

    else:  # info
        p.drawEllipse(QPointF(cx, cy), s * 0.76, s * 0.76)
        p.drawLine(QPointF(cx, cy - s * 0.06), QPointF(cx, cy + s * 0.42))
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(cx, cy - s * 0.34), s * 0.08, s * 0.08)

    p.restore()


# ── Header Bat Emblem (isolated PNG with clean vector fallback) ──────────────

_BAT_EMBLEM_PM = None


def get_bat_emblem():
    global _BAT_EMBLEM_PM
    if _BAT_EMBLEM_PM is None:
        from PyQt6.QtGui import QPixmap
        fp = ALFRED_ASSETS_DIR / "alfred_bat_emblem.png"
        if fp.is_file():
            pm = QPixmap(str(fp))
            if not pm.isNull():
                _BAT_EMBLEM_PM = pm
    return _BAT_EMBLEM_PM


_BAT_EMBLEM_CACHE: dict[tuple[int, int], QPixmap] = {}


def draw_bat_emblem(p: QPainter, rect: QRectF, color: QColor | None = None) -> None:
    """Draw the angular gold bat emblem cleanly inside `rect` (cached per size)."""
    pm = get_bat_emblem()
    if pm is not None:
        key = (max(1, int(rect.width())), max(1, int(rect.height())))
        scaled = _BAT_EMBLEM_CACHE.get(key)
        if scaled is None:
            scaled = pm.scaled(
                key[0],
                key[1],
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            if len(_BAT_EMBLEM_CACHE) > 24:
                _BAT_EMBLEM_CACHE.clear()
            _BAT_EMBLEM_CACHE[key] = scaled
        dx = rect.left() + (rect.width() - scaled.width()) / 2.0
        dy = rect.top() + (rect.height() - scaled.height()) / 2.0
        p.drawPixmap(QPointF(dx, dy), scaled)
        return

    # Crisp angular vector fallback if PNG asset is unavailable
    col = color or qcol(Theme.BRASS)
    cx, cy = rect.center().x(), rect.center().y()
    w, h = rect.width() * 0.48, rect.height() * 0.46
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin))
    p.setBrush(QBrush(qcol(Theme.BG_WINDOW, 240)))
    outline = QPolygonF([
        QPointF(cx, cy + h * 0.92),
        QPointF(cx + w * 0.46, cy + h * 0.24),
        QPointF(cx + w * 0.98, cy - h * 0.24),
        QPointF(cx + w * 0.56, cy - h * 0.72),
        QPointF(cx + w * 0.26, cy - h * 0.22),
        QPointF(cx + w * 0.08, cy - h * 0.46),
        QPointF(cx, cy - h * 0.24),
        QPointF(cx - w * 0.08, cy - h * 0.46),
        QPointF(cx - w * 0.26, cy - h * 0.22),
        QPointF(cx - w * 0.56, cy - h * 0.72),
        QPointF(cx - w * 0.98, cy - h * 0.24),
        QPointF(cx - w * 0.46, cy + h * 0.24),
    ])
    p.drawPolygon(outline)
    p.restore()


# ── Legacy helper functions kept as clean black-and-gold no-ops/equivalents ──

def draw_corner_web(p: QPainter, origin: QPointF, radius: float,
                    start_deg: float, span_deg: float,
                    color: QColor, spokes: int = 6, rings: int = 5,
                    line_width: float = 0.8) -> None:
    """No-op in ALFRED theme (spiderwebs removed for clean obsidian aesthetics)."""
    return


def draw_spider_emblem(p: QPainter, cx: float, cy: float, size: float,
                       fill: QColor, outline: QColor | None = None,
                       glow: QColor | None = None,
                       sharp_header_style: bool = False) -> None:
    """Maps legacy emblem calls cleanly to the ALFRED gold bat emblem."""
    draw_bat_emblem(p, QRectF(cx - size * 0.9, cy - size * 0.38, size * 1.8, size * 0.76), fill)


def draw_dimisi_logo(p: QPainter, rect: QRectF) -> None:
    draw_bat_emblem(p, rect)


def draw_diamond_marker(p: QPainter, cx: float, cy: float, r: float,
                        color: QColor | None = None) -> None:
    """ALFRED vertical gold rail heading marker (4 x 14 px proportions)."""
    col = color or qcol(Theme.GOLD_RAIL)
    p.save()
    p.setBrush(QBrush(col))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRect(QRectF(cx - 2.0, cy - 7.0, 4.0, 14.0))
    p.restore()


def draw_indian_mandala_arc(p: QPainter, cx: float, cy: float, radius: float,
                            start_deg: float, span_deg: float,
                            color: QColor, petals: int = 12) -> None:
    """No-op in ALFRED theme (kept for import compatibility)."""
    return


def apply_windows_dark_titlebar(hwnd: int) -> None:
    """Request native Windows 10/11 dark caption bar so there is ONE dark title bar."""
    if _OS != "Windows":
        return
    try:
        import ctypes
        val = ctypes.c_int(1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (fallback 19 on older Win10)
        for attr in (20, 19):
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val)
            )
            if res == 0:
                break
        # Windows 11 caption color (#050607 -> COLORREF 0x00070605) and text (#F5F5E9 -> 0x00E9F5F5)
        cap_col = ctypes.c_int(0x00070605)
        txt_col = ctypes.c_int(0x00E9F5F5)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 35, ctypes.byref(cap_col), ctypes.sizeof(cap_col)
        )
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 36, ctypes.byref(txt_col), ctypes.sizeof(txt_col)
        )
    except Exception:
        pass
