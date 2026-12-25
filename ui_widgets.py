"""
Reusable custom PyQt6 widgets for the ALFRED — DIMISI TECHNOLOGIES PVT LTD
desktop interface. Every widget is vector-rendered or composited from the
isolated ALFRED artwork assets — zero screenshots as static UI surfaces.
"""

from __future__ import annotations

import collections
import math
from pathlib import Path

from PyQt6.QtCore import (
    QLineF, QPointF, QRectF, QSize, Qt, QTimer,
)
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QPolygonF, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ui_theme import (
    ALFRED_ASSETS_DIR, ASSETS_DIR, Theme, chamfer_path, draw_alfred_icon,
    draw_angular_panel, draw_bat_emblem, get_bat_emblem,
    heading_font, heading_px, logo_font, logo_px, mono_font, mono_px,
    qcol, ui_font, ui_px,
)


def _load_pixmap(name: str) -> QPixmap | None:
    for base in (ALFRED_ASSETS_DIR, ASSETS_DIR):
        path = base / name
        if path.is_file():
            pm = QPixmap(str(path))
            if not pm.isNull():
                return pm
    return None


def draw_vector_icon(p: QPainter, kind: str, rect: QRectF, color: QColor) -> None:
    """Backward-compatible wrapper around ALFRED line icons."""
    mapping = {
        "core": "power",
        "layers": "pulse",
        "clock": "info",
        "os": "check_circle",
    }
    draw_alfred_icon(p, mapping.get(kind, kind), rect, color)


# ── Section Header (4×14 px Gold Vertical Bar + Ivory Uppercase Heading) ─────

class SectionHeader(QWidget):
    def __init__(self, title: str, right_widget: QWidget | None = None,
                 accent_color: str = Theme.GOLD_RAIL, parent=None):
        super().__init__(parent)
        self._title = title.upper()
        self._accent = accent_color
        self.setFixedHeight(22)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 0, 0)
        lay.setSpacing(6)

        self._lbl = QLabel(self._title)
        self._lbl.setFont(heading_px(13.0, bold=True, letter_spacing=1.6))
        self._lbl.setStyleSheet(
            f"color: {Theme.HEADING_IVORY}; background: transparent; border: none;"
        )
        lay.addWidget(self._lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addStretch()
        if right_widget is not None:
            lay.addWidget(right_widget, 0, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.height() / 2.0
        p.setBrush(QBrush(qcol(self._accent)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(0.0, cy - 7.0, 4.0, 14.0))
        p.end()


# ── Minimal Dark Card Container ──────────────────────────────────────────────

class AngularCard(QWidget):
    """ALFRED dark neutral container with crisp 1 px muted brass border."""

    def __init__(self, parent=None, cut: float = 8.0,
                 bg_alpha: int = 248,
                 webs: bool = False,
                 skyline_asset: str | None = None,
                 border_color: str = Theme.OUTLINE_MUTED,
                 reduced_effects: bool = False):
        super().__init__(parent)
        self._cut = min(cut, 9.0)
        self._bg_alpha = bg_alpha
        self._border_color = border_color
        self._reduced = reduced_effects
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_reduced_effects(self, enabled: bool) -> None:
        self._reduced = bool(enabled)
        self.update()

    def set_logo_state(self, state: str, speaking: bool, energy: float, phase: float) -> None:
        """Subtle dynamic lighting feedback on the top Batman emblem."""
        self._logo_state = str(state or "READY").upper()
        self._logo_speaking = bool(speaking)
        self._logo_energy = max(0.0, min(1.0, float(energy)))
        self._logo_phase = float(phase)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_angular_panel(
            p, QRectF(self.rect()), cut=self._cut,
            bg_top=qcol(Theme.BG_CARD, self._bg_alpha),
            bg_bot=qcol(Theme.BG_WINDOW, min(255, self._bg_alpha)),
            border_color=qcol(self._border_color, 235),
            accent_corners=False,
            reduced_effects=self._reduced,
        )
        p.end()


# ── Vector-Icon Action Button (Gear, Send, Interrupt, Mic) ───────────────────

class AlfredIconButton(QPushButton):
    """Crisp bordered button with a locally rendered gold/semantic vector icon."""

    def __init__(self, text: str = "", icon_kind: str = "",
                 icon_color: str = Theme.GOLD_RAIL,
                 fill: str = Theme.BG_CARD,
                 border: str = Theme.OUTLINE_MUTED,
                 hover_fill: str = "#161410",
                 hover_border: str = Theme.BRASS,
                 text_color: str = Theme.HEADING_IVORY,
                 radius: float = 7.0,
                 icon_size: float = 18.0,
                 font_px: float = 13.0,
                 letter_spacing: float = 0.8,
                 parent=None):
        super().__init__(text, parent)
        self._icon_kind = icon_kind
        self._icon_color = icon_color
        self._fill = fill
        self._border = border
        self._hover_fill = hover_fill
        self._hover_border = hover_border
        self._text_color = text_color
        self._radius = radius
        self._icon_size = icon_size
        self._font_px = font_px
        self._letter_spacing = letter_spacing
        self._hovered = False
        self._pressed = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_theme_colors(self, *, text: str | None = None, icon_kind: str | None = None,
                         icon_color: str | None = None, fill: str | None = None,
                         border: str | None = None, hover_fill: str | None = None,
                         hover_border: str | None = None, text_color: str | None = None) -> None:
        if text is not None:
            self.setText(text)
        if icon_kind is not None:
            self._icon_kind = icon_kind
        if icon_color is not None:
            self._icon_color = icon_color
        if fill is not None:
            self._fill = fill
        if border is not None:
            self._border = border
        if hover_fill is not None:
            self._hover_fill = hover_fill
        if hover_border is not None:
            self._hover_border = hover_border
        if text_color is not None:
            self._text_color = text_color
        self.update()

    def enterEvent(self, e):
        self._hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._pressed = True
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)

        if not self.isEnabled():
            bg = qcol("#090A0B")
            bd = qcol(Theme.OUTLINE_MUTED, 140)
            tc = qcol(Theme.TEXT_MUTED, 140)
            ic = qcol(Theme.TEXT_MUTED, 140)
        elif self._pressed:
            bg = qcol(self._hover_fill).lighter(118)
            bd = qcol(Theme.FOCUS_RING)
            tc = qcol(self._text_color)
            ic = qcol(self._icon_color)
        elif self._hovered or self.isChecked():
            bg = qcol(self._hover_fill)
            bd = qcol(self._hover_border)
            tc = qcol(self._text_color)
            ic = qcol(self._icon_color)
        else:
            bg = qcol(self._fill)
            bd = qcol(self._border)
            tc = qcol(self._text_color)
            ic = qcol(self._icon_color)

        p.setBrush(QBrush(bg))
        p.setPen(QPen(bd, 1.35 if (self._hovered or self.hasFocus()) else 1.15))
        p.drawRoundedRect(r, self._radius, self._radius)

        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qcol(Theme.FOCUS_RING, 200), 1.0))
            p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5),
                              max(1.0, self._radius - 1.0), max(1.0, self._radius - 1.0))

        txt = self.text()
        if self._icon_kind and not txt:
            ir = QRectF(
                r.center().x() - self._icon_size / 2.0,
                r.center().y() - self._icon_size / 2.0,
                self._icon_size, self._icon_size,
            )
            draw_alfred_icon(p, self._icon_kind, ir, ic, stroke=1.6)
        elif self._icon_kind and txt:
            f = heading_px(self._font_px, bold=True, letter_spacing=self._letter_spacing)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(txt)
            gap = 9.0
            total = self._icon_size + gap + tw
            x0 = r.center().x() - total / 2.0
            ir = QRectF(x0, r.center().y() - self._icon_size / 2.0,
                        self._icon_size, self._icon_size)
            draw_alfred_icon(p, self._icon_kind, ir, ic, stroke=1.55)
            p.setPen(QPen(tc, 1))
            p.drawText(QRectF(x0 + self._icon_size + gap, r.top(), tw + 6.0, r.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
        else:
            f = heading_px(self._font_px, bold=True, letter_spacing=self._letter_spacing)
            p.setFont(f)
            p.setPen(QPen(tc, 1))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)

        p.end()


# ── System Monitor Sparkline Metric Card ─────────────────────────────────────

class SparklineMetricCard(QWidget):
    """ALFRED compact metric card (58 px at ref, 46 px compact):
    left gold tick, short label, translucent gold sparkline chart, right tabular value."""

    HISTORY_LEN = 26

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self._label = label.upper()
        self._text = "N/A"
        self._history: collections.deque[float] = collections.deque(maxlen=self.HISTORY_LEN)
        self._reduced = False
        self._scale_max = 100.0
        self.setFixedHeight(58)
        self.setMinimumWidth(180)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_reduced_effects(self, enabled: bool) -> None:
        self._reduced = bool(enabled)
        self.update()

    def set_logo_state(self, state: str, speaking: bool, energy: float, phase: float) -> None:
        """Subtle dynamic lighting feedback on the top Batman emblem."""
        self._logo_state = str(state or "READY").upper()
        self._logo_speaking = bool(speaking)
        self._logo_energy = max(0.0, min(1.0, float(energy)))
        self._logo_phase = float(phase)
        self.update()

    def set_compact(self, compact: bool) -> None:
        self.setFixedHeight(46 if compact else 58)
        self.update()

    def set_fixture_series(self, values: list[float], text: str, scale_max: float = 100.0) -> None:
        """Development-only deterministic fixture loader."""
        self._history = collections.deque([float(v) for v in values], maxlen=self.HISTORY_LEN)
        self._scale_max = max(1.0, float(scale_max))
        self._text = text
        self.update()

    def set_value(self, pct: float, text: str, record: bool = True) -> None:
        self._text = text
        if text in ("N/A", "--", ""):
            if record:
                self._history.clear()
        else:
            v = max(0.0, min(100.0, float(pct)))
            self._scale_max = 100.0
            if record:
                self._history.append(v)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        r = QRectF(0.5, 0.5, W - 1.0, H - 1.0)

        # Card black surface + fine dark bronze outline
        bg = QLinearGradient(0, 0, 0, H)
        bg.setColorAt(0.0, qcol(Theme.BG_CARD, 250))
        bg.setColorAt(1.0, qcol("#070809", 252))
        p.setBrush(QBrush(bg))
        p.setPen(QPen(qcol(Theme.OUTLINE_MUTED, 235), 1.0))
        p.drawRoundedRect(r, 6.5, 6.5)

        # Inset bright vertical gold bar on left (aligned near x=25 when card is at x=18)
        tick_h = max(24.0, H - 18.0)
        p.setBrush(QBrush(qcol(Theme.GOLD_RAIL)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(6.5, (H - tick_h) / 2.0, 3.2, tick_h), 1.6, 1.6)

        # Short label near top-left
        lbl_f = heading_px(13.0 if H >= 52 else 11.5, bold=True, letter_spacing=0.9)
        p.setFont(lbl_f)
        p.setPen(QPen(qcol(Theme.TEXT_BODY), 1))
        p.drawText(QRectF(20.0, 6.0 if H >= 52 else 4.0, 52.0, 22.0),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._label)

        # Tabular value right-aligned in upper half
        is_na = self._text in ("N/A", "--")
        val_f = ui_px(15.0 if H >= 52 else 13.0, QFont.Weight.DemiBold)
        p.setFont(val_f)
        p.setPen(QPen(qcol(Theme.HEADING_IVORY if not is_na else Theme.TEXT_SECONDARY), 1))
        p.drawText(QRectF(W - 102.0, 5.0 if H >= 52 else 3.0, 91.0, 22.0),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   self._text)

        # Sparkline chart in lower half (x=66 .. W-84, matches target x=85..201 in 270 px card)
        cx0 = 66.0
        cx1 = max(cx0 + 40.0, W - 84.0)
        cy_top = 18.0 if H >= 52 else 14.0
        cy_bot = H - (9.0 if H >= 52 else 7.0)
        cw = cx1 - cx0
        ch = max(10.0, cy_bot - cy_top)

        if len(self._history) >= 2:
            vals = list(self._history)
            n = len(vals)
            pts = []
            for i, v in enumerate(vals):
                nx = cx0 + (i / (n - 1)) * cw
                nv = max(0.0, min(1.0, v / self._scale_max))
                ny = cy_bot - nv * ch
                pts.append(QPointF(nx, ny))

            # Faint translucent gold fill falling to zero baseline
            fill_path = QPainterPath()
            fill_path.moveTo(cx0, cy_bot)
            for pt in pts:
                fill_path.lineTo(pt)
            fill_path.lineTo(cx1, cy_bot)
            fill_path.closeSubpath()

            fg = QLinearGradient(0, cy_top, 0, cy_bot)
            fg.setColorAt(0.0, qcol(Theme.CHART_STROKE, 62))
            fg.setColorAt(1.0, qcol(Theme.CHART_STROKE, 4))
            p.setBrush(QBrush(fg))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPath(fill_path)

            # Crisp 1.6 px gold sparkline stroke
            line_path = QPainterPath()
            line_path.moveTo(pts[0])
            for pt in pts[1:]:
                line_path.lineTo(pt)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qcol(Theme.CHART_STROKE, 235), 1.6,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(line_path)
        else:
            # Subtle empty baseline when sensor unavailable (no fabricated data)
            p.setPen(QPen(qcol(Theme.OUTLINE_MUTED, 110), 1.0))
            p.drawLine(QPointF(cx0, cy_bot), QPointF(cx1, cy_bot))

        p.end()


# ── Bottom-Left Outlined Status Badge ────────────────────────────────────────

class AlfredStatusBadge(QWidget):
    """[left gold tick | pale label   BOLD GOLD VALUE]"""

    def __init__(self, label: str, value: str, value_color: str = Theme.GOLD_RAIL, parent=None):
        super().__init__(parent)
        self._label = label.upper()
        self._value = value.upper()
        self._value_color = value_color
        self.setFixedHeight(36)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_value(self, value: str, color: str | None = None) -> None:
        self._value = (value or "").upper()
        if color:
            self._value_color = color
        self.update()

    def set_compact(self, compact: bool) -> None:
        self.setFixedHeight(30 if compact else 36)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        r = QRectF(0.5, 0.5, W - 1.0, H - 1.0)
        p.setBrush(QBrush(qcol(Theme.BG_CARD, 250)))
        p.setPen(QPen(qcol(Theme.OUTLINE_MUTED, 235), 1.0))
        p.drawRoundedRect(r, 6.0, 6.0)

        th = max(16.0, H - 16.0)
        p.setBrush(QBrush(qcol(Theme.GOLD_RAIL)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(6.5, (H - th) / 2.0, 3.0, th), 1.5, 1.5)

        p.setFont(heading_px(12.0 if H >= 34 else 11.0, bold=False, letter_spacing=0.8))
        p.setPen(QPen(qcol(Theme.TEXT_BODY), 1))
        p.drawText(QRectF(19.0, 0.0, W * 0.50, H),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._label)

        p.setFont(heading_px(12.0 if H >= 34 else 11.0, bold=True, letter_spacing=0.9))
        p.setPen(QPen(qcol(self._value_color), 1))
        p.drawText(QRectF(W * 0.42, 0.0, W * 0.58 - 14.0, H),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   self._value)
        p.end()


# ── Brand Header Banner ──────────────────────────────────────────────────────

class HeaderBanner(QWidget):
    """ALFRED black-and-gold top header matching [0, 25, 1628, 65] proportions:
    [gear] [DIMISI TECHNOLOGIES PVT LTD]   ─── [bat] | ALFRED ───   20:38:12 / date
    """

    def __init__(self, owner_name: str, assistant_name: str,
                 settings_btn: QPushButton, clock_lbl: QLabel,
                 date_lbl: QLabel, parent=None):
        super().__init__(parent)
        self.setObjectName("HeaderBanner")
        self.setFixedHeight(65)
        self._owner_name = owner_name
        self._assistant_name = (assistant_name or "ALFRED").strip().upper()
        self._reduced = False
        self._logo_state = "READY"
        self._logo_speaking = False
        self._logo_energy = 0.0
        self._logo_phase = 0.0
        self._settings_btn = settings_btn
        self._clock_lbl = clock_lbl
        self._date_lbl = date_lbl

        lay = QHBoxLayout(self)
        lay.setContentsMargins(15, 0, 19, 0)
        lay.setSpacing(0)

        # Left side: gear button + outlined company tag
        left_wrap = QWidget()
        left_wrap.setStyleSheet("background: transparent;")
        left_lay = QHBoxLayout(left_wrap)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(18)
        left_lay.addWidget(settings_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self._owner_tag = QLabel(self._owner_name)
        self._owner_tag.setFixedHeight(33)
        self._owner_tag.setFont(heading_px(11.0, bold=True, letter_spacing=0.6))
        self._owner_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._owner_tag.setStyleSheet(f"""
            QLabel {{
                color: {Theme.HEADING_IVORY};
                background: {Theme.BG_CARD};
                border: 1px solid {Theme.OUTLINE_MUTED};
                border-radius: 6px;
                padding: 0 12px;
            }}
        """)
        left_lay.addWidget(self._owner_tag, 0, Qt.AlignmentFlag.AlignVCenter)
        left_lay.addStretch()
        lay.addWidget(left_wrap, stretch=1)

        # Center placeholder keeps layout clear while paintEvent draws crisp emblem + wordmark
        self._mid_spacer = QWidget()
        self._mid_spacer.setMinimumWidth(330)
        self._mid_spacer.setStyleSheet("background: transparent;")
        lay.addWidget(self._mid_spacer, stretch=0)

        # Right digital clock column
        right_wrap = QWidget()
        right_wrap.setStyleSheet("background: transparent;")
        right_lay = QHBoxLayout(right_wrap)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.addStretch()
        rcol = QVBoxLayout()
        rcol.setContentsMargins(0, 2, 0, 0)
        rcol.setSpacing(0)
        rcol.addWidget(clock_lbl)
        rcol.addWidget(date_lbl)
        right_lay.addLayout(rcol)
        lay.addWidget(right_wrap, stretch=1)

    def set_compact(self, compact: bool) -> None:
        self.setFixedHeight(56 if compact else 65)
        self._owner_tag.setFixedHeight(28 if compact else 33)
        self.update()

    def set_assistant_name(self, name: str) -> None:
        self._assistant_name = (name or "ALFRED").strip().upper()
        self.update()

    def set_reduced_effects(self, enabled: bool) -> None:
        self._reduced = bool(enabled)
        self.update()

    def set_logo_state(self, state: str, speaking: bool, energy: float, phase: float) -> None:
        """Subtle dynamic lighting feedback on the top Batman emblem."""
        self._logo_state = str(state or "READY").upper()
        self._logo_speaking = bool(speaking)
        self._logo_energy = max(0.0, min(1.0, float(energy)))
        self._logo_phase = float(phase)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        cx = W * 0.50
        cy_line = H * 0.45

        # Solid dark window black header
        p.fillRect(self.rect(), qcol(Theme.BG_WINDOW))

        # Centered brand group metrics: [bat emblem 111x45] | [ALFRED / subtitle]
        emb_w = min(111.0, max(82.0, W * 0.068))
        emb_h = emb_w * (45.0 / 111.0)
        gap_sep = 20.0

        wf = logo_px(27.5 if H >= 60 else 23.0, letter_spacing=8.8)
        p.setFont(wf)
        name = self._assistant_name or "ALFRED"
        name_w = p.fontMetrics().horizontalAdvance(name)
        # Compensate Qt trailing letter-spacing so visual centering is exact
        name_ink_w = max(40.0, name_w - 8.8)

        group_w = emb_w + gap_sep + 1.0 + gap_sep + name_ink_w
        gx0 = cx - group_w / 2.0

        # Fine fading gold rules flanking the centered brand group (shorten gracefully on narrow windows)
        left_rule_end = gx0 - 28.0
        left_rule_start = max(315.0, left_rule_end - min(238.0, W * 0.146))
        if left_rule_end - left_rule_start > 26.0:
            lg = QLinearGradient(left_rule_start, 0, left_rule_end, 0)
            lg.setColorAt(0.0, qcol(Theme.DIVIDER_MAIN, 0))
            lg.setColorAt(0.35, qcol(Theme.DIVIDER_MAIN, 145))
            lg.setColorAt(1.0, qcol(Theme.BRASS, 225))
            p.setPen(QPen(QBrush(lg), 1.0))
            p.drawLine(QPointF(left_rule_start, cy_line), QPointF(left_rule_end, cy_line))

        right_rule_start = gx0 + group_w + 28.0
        right_rule_end = min(W - 180.0, right_rule_start + min(242.0, W * 0.149))
        if right_rule_end - right_rule_start > 26.0:
            rg = QLinearGradient(right_rule_start, 0, right_rule_end, 0)
            rg.setColorAt(0.0, qcol(Theme.BRASS, 225))
            rg.setColorAt(0.65, qcol(Theme.DIVIDER_MAIN, 145))
            rg.setColorAt(1.0, qcol(Theme.DIVIDER_MAIN, 0))
            p.setPen(QPen(QBrush(rg), 1.0))
            p.drawLine(QPointF(right_rule_start, cy_line), QPointF(right_rule_end, cy_line))

        # Bat emblem with subtle dynamic pulsing backlight (thinking / speaking feedback)
        emb_rect = QRectF(gx0, (H - emb_h) / 2.0 - 2.0, emb_w, emb_h)
        if not self._reduced:
            pulse = 0.5 + 0.5 * math.sin(self._logo_phase * (2.6 if self._logo_state in ("THINKING", "PROCESSING") else 1.2))
            if self._logo_speaking:
                aura_a = int(52 + 88 * self._logo_energy + 22 * pulse)
            elif self._logo_state in ("THINKING", "PROCESSING"):
                aura_a = int(28 + 54 * pulse)
            elif self._logo_state == "LISTENING":
                aura_a = int(22 + 24 * pulse)
            else:
                aura_a = int(14 + 14 * pulse)
            if aura_a > 0:
                ec = emb_rect.center()
                grad = QRadialGradient(ec.x(), ec.y(), emb_w * 0.62)
                grad.setColorAt(0.0, qcol(Theme.WAVE_GOLD, aura_a))
                grad.setColorAt(0.55, qcol(Theme.BRASS, aura_a // 2))
                grad.setColorAt(1.0, qcol(Theme.BG_WINDOW, 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(grad))
                p.drawEllipse(QPointF(ec.x(), ec.y()), emb_w * 0.62, emb_h * 0.95)
        draw_bat_emblem(p, emb_rect, qcol(Theme.BRASS))

        # Thin vertical gold separator between bat emblem and wordmark
        sep_x = gx0 + emb_w + gap_sep
        p.setPen(QPen(qcol(Theme.BRASS, 210), 1.15))
        p.drawLine(QPointF(sep_x, H * 0.18), QPointF(sep_x, H * 0.44))

        # ALFRED wordmark
        tx = sep_x + gap_sep
        p.setFont(wf)
        p.setPen(QPen(qcol(Theme.HEADING_IVORY), 1))
        p.drawText(QRectF(tx, H * 0.08, name_w + 16.0, H * 0.48),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   name)

        # PERSONAL AI ASSISTANT subtitle centered under wordmark (generous box prevents clipping)
        sf = heading_px(10.0 if H >= 60 else 9.0, bold=False, letter_spacing=2.6)
        p.setFont(sf)
        p.setPen(QPen(qcol(Theme.TEXT_SECONDARY, 235), 1))
        sub_cx = tx + name_ink_w / 2.0
        sub_w = max(name_ink_w + 100.0, 260.0)
        p.drawText(QRectF(sub_cx - sub_w / 2.0, H * 0.56, sub_w, H * 0.34),
                   Qt.AlignmentFlag.AlignCenter,
                   "PERSONAL AI ASSISTANT")

        # Full-width 1 px main brass header rule at bottom
        p.setPen(QPen(qcol(Theme.DIVIDER_MAIN, 255), 1.0))
        p.drawLine(QPointF(0.0, H - 0.5), QPointF(W, H - 0.5))
        p.end()


# ── Slim Dark Footer Banner ──────────────────────────────────────────────────

class FooterBanner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(48)
        self.setObjectName("FooterBanner")

    def set_compact(self, compact: bool) -> None:
        self.setFixedHeight(32 if compact else 48)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        W = float(self.width())
        p.fillRect(self.rect(), qcol(Theme.BG_WINDOW))
        p.setPen(QPen(qcol(Theme.DIVIDER_MAIN, 245), 2.0))
        p.drawLine(QPointF(0.0, 1.0), QPointF(W, 1.0))
        p.end()


# ── Legacy placeholder (sidebar hero removed in ALFRED spec) ─────────────────

class SidebarHeroWidget(QWidget):
    """Empty spacer widget preserving backward compatibility for imports."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)


# ── Minimal Gold Launch Splash (skipped in fixture / reduced-effects) ────────

class StartupSplash(QWidget):
    """Brief obsidian-and-gold launch fade overlay when ALFRED starts normally."""

    def __init__(self, assistant_name: str, owner_name: str, parent: QWidget):
        super().__init__(parent)
        self._name = (assistant_name or "ALFRED").upper()
        self._owner = owner_name
        self._progress = 0.0
        self._alpha = 1.0
        self._done = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(parent.rect())

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._tick)
        self._tmr.start(20)
        self.show()
        self.raise_()

    def _tick(self):
        self._progress += 0.04
        if self._progress < 0.65:
            self._alpha = 1.0
        else:
            t = (self._progress - 0.65) / 0.35
            self._alpha = max(0.0, 1.0 - t * t)
        self.update()
        if self._progress >= 1.0:
            self._tmr.stop()
            self._done = True
            self.hide()
            self.deleteLater()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        cx, cy = W / 2.0, H / 2.0
        p.setOpacity(self._alpha)
        p.fillRect(self.rect(), qcol(Theme.BG_WINDOW))

        # Subtle brass ring
        rad = 110.0 * (0.85 + 0.15 * min(1.0, self._progress / 0.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(Theme.DIVIDER_MAIN, 160), 1.2))
        p.drawEllipse(QPointF(cx, cy - 16), rad, rad)

        draw_bat_emblem(p, QRectF(cx - 72, cy - 48, 144, 58), qcol(Theme.BRASS))

        wf = logo_px(30.0, letter_spacing=9.0)
        p.setFont(wf)
        p.setPen(QPen(qcol(Theme.HEADING_IVORY), 1))
        p.drawText(QRectF(0, cy + 20, W, 42), Qt.AlignmentFlag.AlignCenter, self._name)

        sf = heading_px(10.5, bold=False, letter_spacing=2.8)
        p.setFont(sf)
        p.setPen(QPen(qcol(Theme.BRASS, 220), 1))
        p.drawText(QRectF(0, cy + 64, W, 24), Qt.AlignmentFlag.AlignCenter, self._owner)
        p.end()
