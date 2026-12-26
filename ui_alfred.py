"""
ALFRED-specific structured UI components and isolated development-only
reference fixture data (never loaded in normal production startup).
"""

from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QDragEnterEvent, QDropEvent, QFont, QPainter, QPen,
)
from PyQt6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ui_theme import (
    Theme, draw_alfred_icon, heading_px, mono_px, qcol, ui_px,
)

# ── Development-Only Deterministic Reference Fixture ─────────────────────────
# Used ONLY when launched with `--fixture`. Normal startup always uses live data.

FIXTURE_WAVE_HEIGHTS: list[int] = [
    2, 2, 4, 5, 9, 13, 15, 19, 24, 28, 21, 13, 9, 5, 5, 7, 13, 27, 40,
    48, 42, 31, 15, 7, 5, 5, 7, 11, 18, 24, 24, 18, 13, 9, 5, 4, 2, 2,
]

FIXTURE_CLOCK = "20:38:12"
FIXTURE_DATE = "Tue, 22 Dec 2026"

FIXTURE_METRICS = {
    "CPU":  ("58%",     [24, 30, 26, 36, 48, 42, 54, 46, 58, 52, 62, 50, 44, 52, 42, 46, 38, 48, 44, 56, 52, 58]),
    "MEM":  ("71%",     [42, 46, 44, 54, 62, 56, 68, 58, 72, 62, 52, 60, 46, 54, 48, 56, 44, 52, 58, 66, 64, 71]),
    "NET":  ("29 KB/s", [18, 24, 20, 32, 40, 30, 52, 38, 48, 34, 46, 30, 22, 34, 28, 36, 20, 30, 26, 32, 28, 29]),
    "GPU":  ("N/A",     [20, 24, 30, 26, 42, 36, 58, 48, 64, 42, 52, 38, 28, 36, 22, 30, 26, 34, 28, 40, 34, 36]),
    "TEMP": ("N/A",     [22, 26, 32, 28, 44, 38, 54, 46, 60, 40, 48, 36, 28, 34, 24, 32, 28, 36, 30, 38, 32, 35]),
}

FIXTURE_INFO = {
    "UP":   "07:57",
    "PROC": "319",
    "OS":   "WIN",
}

FIXTURE_BADGES = {
    "AI CORE":  ("ACTIVE",  Theme.GOLD_RAIL),
    "SECURITY": ("CLEARED", Theme.GOLD_RAIL),
    "PROTOCOL": ("ALFRED",  Theme.GOLD_RAIL),
}

FIXTURE_LOG_ROWS: list[tuple[str, str, str]] = [
    ("20:30:11", "power",        "SYS: ALFRED online."),
    ("20:31:02", "pulse",        "System monitor initialized."),
    ("20:32:27", "shield",       "Security scan completed. No threats."),
    ("20:34:15", "folder",       "File subsystem ready."),
    ("20:36:48", "mic",          "Voice interface active."),
    ("20:38:12", "check_circle", "All systems nominal."),
]


# ── Supported File Types (matching backend intake) ───────────────────────────

SUPPORTED_EXTS: set[str] = {
    # Images
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "tiff", "svg", "ico",
    # Video
    "mp4", "avi", "mov", "mkv", "wmv", "flv", "webm", "m4v",
    # Audio
    "mp3", "wav", "ogg", "m4a", "aac", "flac", "wma", "opus",
    # PDF / Docs
    "pdf", "doc", "docx", "xls", "xlsx", "ods", "ppt", "pptx", "txt", "md", "rst", "log",
    # Data
    "csv", "tsv", "json", "xml",
    # Code
    "py", "js", "ts", "jsx", "tsx", "html", "css", "java", "c", "cpp",
    "cs", "go", "rs", "rb", "php", "swift", "kt", "sh", "sql", "lua",
    # Archives
    "zip", "rar", "tar", "gz", "7z", "bz2", "xz",
}

MAX_FILE_BYTES = 200 * 1024 * 1024  # 200 MB soft UI guard


def _fmt_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 ** 2:
        return f"{size / 1024:.1f} KB"
    if size < 1024 ** 3:
        return f"{size / 1024 ** 2:.1f} MB"
    return f"{size / 1024 ** 3:.1f} GB"


# ── Structured Activity Log Widget ───────────────────────────────────────────

class _LogIconCell(QWidget):
    def __init__(self, kind: str, color: str, parent=None):
        super().__init__(parent)
        self._kind = kind
        self._color = color
        self.setFixedSize(20, 20)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        draw_alfred_icon(p, self._kind, QRectF(1.0, 1.0, 18.0, 18.0),
                         qcol(self._color), stroke=1.35)
        p.end()


class _ActivityRow(QWidget):
    def __init__(self, ts: str, icon_kind: str, text: str,
                 text_color: str = Theme.TEXT_BODY,
                 icon_color: str = Theme.BRASS,
                 parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 6, 10)
        lay.setSpacing(8)

        self._ts_lbl = QLabel(f"[{ts}]")
        self._ts_lbl.setFont(mono_px(11.5))
        self._ts_lbl.setFixedWidth(68)
        self._ts_lbl.setStyleSheet(
            f"color: {Theme.TEXT_MUTED}; background: transparent; border: none;"
        )
        lay.addWidget(self._ts_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        lay.addWidget(_LogIconCell(icon_kind, icon_color), 0, Qt.AlignmentFlag.AlignVCenter)

        self._msg_lbl = QLabel(text)
        self._msg_lbl.setFont(ui_px(12.2, QFont.Weight.Normal))
        self._msg_lbl.setWordWrap(True)
        self._msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._msg_lbl.setStyleSheet(
            f"color: {text_color}; background: transparent; border: none;"
        )
        lay.addWidget(self._msg_lbl, 1, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        # Subtle thin dark horizontal separator rule between rows
        p.setPen(QPen(qcol("#231E16", 200), 1.0))
        p.drawLine(QPointF(10.0, self.height() - 0.5),
                   QPointF(self.width() - 10.0, self.height() - 0.5))
        p.end()


def _classify_log(text: str) -> tuple[str, str, str]:
    """Map an incoming log line to (icon_kind, icon_color, text_color)."""
    tl = (text or "").lower()
    if ("online" in tl or "initialised" in tl or "initialized" in tl) and "sys:" in tl:
        return "power", Theme.BRASS, Theme.TEXT_BODY
    if "monitor" in tl:
        return "pulse", Theme.BRASS, Theme.TEXT_BODY
    if "security" in tl or "threat" in tl:
        return "shield", Theme.BRASS, Theme.TEXT_BODY
    if tl.startswith("file:") or "file subsystem" in tl or "uploaded" in tl:
        return "folder", Theme.BRASS, Theme.TEXT_BODY
    if "voice" in tl or "microphone" in tl or "mic" in tl or "listen" in tl:
        return "mic", Theme.BRASS, Theme.TEXT_BODY
    if "nominal" in tl or tl.startswith(("ok:", "success:")) or "ready" in tl:
        return "check_circle", Theme.BRASS, Theme.TEXT_BODY
    if tl.startswith(("err:", "error:")):
        return "alert", Theme.INTR_BORDER, Theme.INTR_BORDER
    if tl.startswith(("warn:", "warning:")):
        return "alert", Theme.GOLD_RAIL, Theme.GOLD_RAIL
    if tl.startswith("you:"):
        return "info", Theme.GOLD_RAIL, Theme.HEADING_IVORY
    if tl.startswith(("alfred:", "alfred:")):
        return "power", Theme.GOLD_RAIL, Theme.TEXT_BODY
    return "info", Theme.BRASS, Theme.TEXT_SECONDARY


class AlfredLogWidget(QScrollArea):
    """Structured ALFRED activity log inside a crisp bronze-bordered box.
    Preserves scroll position when the user is reviewing earlier entries.
    CLEAR clears only visible rows — never persistent history or memories."""

    MAX_ROWS = 600
    _sig = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AlfredLogBox")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(f"""
            QScrollArea#AlfredLogBox {{
                background: {Theme.BG_CARD};
                border: 1px solid {Theme.OUTLINE_MUTED};
                border-radius: 8px;
            }}
            QScrollArea#AlfredLogBox > QWidget > QWidget {{
                background: transparent;
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                margin: 4px 2px 4px 0;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {Theme.OUTLINE_MUTED};
                border-radius: 3px;
                min-height: 24px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {Theme.BRASS};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
        """)

        self._inner = QWidget()
        self._inner.setStyleSheet("background: transparent;")
        self._lay = QVBoxLayout(self._inner)
        self._lay.setContentsMargins(0, 4, 0, 4)
        self._lay.setSpacing(0)
        self._lay.addStretch(1)
        self.setWidget(self._inner)

        self._rows: list[_ActivityRow] = []
        self._ai_name_lc = "alfred"
        self._sig.connect(self._append_on_ui)

    def append_log(self, text: str) -> None:
        self._sig.emit(str(text))

    def _append_on_ui(self, text: str) -> None:
        # Preserve scroll position if user scrolled up to read earlier rows
        sb = self.verticalScrollBar()
        at_bottom = sb.value() >= max(0, sb.maximum() - 18)

        ts = time.strftime("%H:%M:%S")
        icon_kind, icon_col, txt_col = _classify_log(text)
        row = _ActivityRow(ts, icon_kind, text, text_color=txt_col, icon_color=icon_col)
        idx = self._lay.count() - 1  # insert before trailing stretch
        self._lay.insertWidget(idx, row)
        self._rows.append(row)

        while len(self._rows) > self.MAX_ROWS:
            old = self._rows.pop(0)
            self._lay.removeWidget(old)
            old.deleteLater()

        if at_bottom:
            QTimer.singleShot(0, lambda: sb.setValue(sb.maximum()))

    def load_fixture_rows(self, rows: list[tuple[str, str, str]]) -> None:
        """Development-only deterministic fixture loader."""
        self.clear()
        for ts, icon_kind, msg in rows:
            row = _ActivityRow(ts, icon_kind, msg,
                               text_color=Theme.TEXT_BODY, icon_color=Theme.BRASS)
            self._lay.insertWidget(self._lay.count() - 1, row)
            self._rows.append(row)

    def clear(self) -> None:
        """Clear only the visible log entries (preserves persistent history/memory)."""
        for row in self._rows:
            self._lay.removeWidget(row)
            row.deleteLater()
        self._rows.clear()

    def row_count(self) -> int:
        return len(self._rows)

    def plain_text(self) -> str:
        return "\n".join(r._msg_lbl.text() for r in self._rows)


# ── File Upload Drop Zone (ALFRED dashed brass box) ──────────────────────────

class AlfredDropZone(QWidget):
    """Dashed brass rounded drop zone with local upload vector icon.
    Supports click, keyboard Enter/Space, drag-and-drop, type/size validation,
    and removable attached file state. Never executes or auto-runs files."""

    file_selected = pyqtSignal(str)
    file_rejected = pyqtSignal(str)
    file_cleared  = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("File upload drop zone")
        self.setToolTip("Drop a file here, click, or press Enter to browse")
        self.setFixedHeight(108)
        self._current_file: str | None = None
        self._status_error: str = ""
        self._hovering = False
        self._drag_over = False

    def set_compact(self, compact: bool) -> None:
        self.setFixedHeight(88 if compact else 108)
        self.update()

    def current_file(self) -> str | None:
        return self._current_file

    def last_error(self) -> str:
        return self._status_error

    def clear_file(self) -> None:
        self._current_file = None
        self._status_error = ""
        self.update()
        self.file_cleared.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._browse()
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._current_file:
            self.clear_file()
            return
        super().keyPressEvent(e)

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True
            self.update()

    def dragLeaveEvent(self, _e):
        self._drag_over = False
        self.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            local = urls[0].toLocalFile()
            if local:
                self.validate_and_attach(local)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            if self._current_file and e.pos().x() >= self.width() - 36:
                self.clear_file()
            else:
                self._browse()

    def enterEvent(self, _e):
        self._hovering = True
        self.update()

    def leaveEvent(self, _e):
        self._hovering = False
        self.update()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for ALFRED", str(Path.home()),
            "Supported Files (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg "
            "*.mp4 *.avi *.mov *.mkv *.webm *.mp3 *.wav *.ogg *.m4a *.flac "
            "*.pdf *.doc *.docx *.txt *.md *.pptx *.csv *.xlsx *.json *.xml "
            "*.py *.js *.ts *.html *.css *.java *.c *.cpp *.go *.rs *.zip *.rar *.7z);;"
            "All Files (*.*)",
        )
        if path:
            self.validate_and_attach(path)

    def validate_and_attach(self, path: str) -> bool:
        """Validate existence, extension, and size before accepting an attachment."""
        p = Path(path)
        if not p.is_file():
            self._status_error = f"Not a valid file: {p.name}"
            self.file_rejected.emit(self._status_error)
            self.update()
            return False

        ext = p.suffix.lower().lstrip(".")
        if ext not in SUPPORTED_EXTS:
            self._status_error = f"Unsupported file type: .{ext or 'unknown'}"
            self.file_rejected.emit(self._status_error)
            self.update()
            return False

        try:
            size = p.stat().st_size
        except OSError:
            self._status_error = f"Cannot read file: {p.name}"
            self.file_rejected.emit(self._status_error)
            self.update()
            return False

        if size > MAX_FILE_BYTES:
            self._status_error = f"File too large ({_fmt_size(size)} > 200 MB)"
            self.file_rejected.emit(self._status_error)
            self.update()
            return False

        self._status_error = ""
        self._current_file = str(p)
        self.update()
        self.file_selected.emit(str(p))
        return True

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        r = QRectF(1.0, 1.0, W - 2.0, H - 2.0)

        bg_col = Theme.BG_INPUT
        if self._drag_over:
            bg_col = "#15120B"
        elif self._hovering:
            bg_col = "#0E0E0F"
        p.setBrush(QBrush(qcol(bg_col)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(r, 8.0, 8.0)

        if self._status_error:
            bd = qcol(Theme.INTR_BORDER, 220)
        elif self._current_file:
            bd = qcol(Theme.MIC_BORDER, 220)
        elif self._drag_over or self.hasFocus():
            bd = qcol(Theme.FOCUS_RING, 240)
        elif self._hovering:
            bd = qcol(Theme.BRASS, 220)
        else:
            bd = qcol(Theme.DIVIDER_MAIN, 185)

        pen = QPen(bd, 1.25, Qt.PenStyle.DashLine)
        pen.setDashPattern([5, 4])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 8.0, 8.0)

        cx, cy = W / 2.0, H / 2.0
        if self._current_file:
            fp = Path(self._current_file)
            try:
                sz = _fmt_size(fp.stat().st_size)
            except OSError:
                sz = "--"
            draw_alfred_icon(p, "folder", QRectF(18, cy - 15, 30, 30), qcol(Theme.GOLD_RAIL), stroke=1.6)
            fm = p.fontMetrics()
            p.setFont(ui_px(13.5, QFont.Weight.DemiBold))
            name = p.fontMetrics().elidedText(fp.name, Qt.TextElideMode.ElideMiddle, int(W - 102))
            p.setPen(QPen(qcol(Theme.HEADING_IVORY), 1))
            p.drawText(QRectF(56, cy - 19, W - 98, 22),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            p.setFont(mono_px(11.0))
            p.setPen(QPen(qcol(Theme.MIC_BORDER), 1))
            p.drawText(QRectF(56, cy + 3, W - 98, 18),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       f"{(fp.suffix.lstrip('.') or 'FILE').upper()} · {sz} · ATTACHED")
            # Clear 'x' button
            p.setPen(QPen(qcol(Theme.TEXT_SECONDARY), 1.6))
            xc, yc = W - 22.0, cy
            p.drawLine(QPointF(xc - 5, yc - 5), QPointF(xc + 5, yc + 5))
            p.drawLine(QPointF(xc + 5, yc - 5), QPointF(xc - 5, yc + 5))
        elif self._drag_over:
            draw_alfred_icon(p, "upload", QRectF(cx - 14, cy - 30, 28, 28),
                             qcol(Theme.GOLD_RAIL), stroke=1.8)
            p.setFont(ui_px(14.0, QFont.Weight.DemiBold))
            p.setPen(QPen(qcol(Theme.HEADING_IVORY), 1))
            p.drawText(QRectF(12, cy + 4, W - 24, 24),
                       Qt.AlignmentFlag.AlignCenter, "Release to attach file")
        else:
            draw_alfred_icon(p, "upload", QRectF(cx - 13, cy - 34 if H >= 100 else cy - 29, 26, 26),
                             qcol(Theme.GOLD_RAIL if self._hovering else Theme.BRASS), stroke=1.7)
            p.setFont(ui_px(14.0 if H >= 100 else 13.0, QFont.Weight.DemiBold))
            p.setPen(QPen(qcol(Theme.HEADING_IVORY), 1))
            p.drawText(QRectF(12, cy + 2, W - 24, 22),
                       Qt.AlignmentFlag.AlignCenter, "Drop file here or click to browse")
            p.setFont(ui_px(11.0))
            p.setPen(QPen(qcol(Theme.TEXT_MUTED), 1))
            p.drawText(QRectF(12, cy + 22, W - 24, 18),
                       Qt.AlignmentFlag.AlignCenter, "Images · Video · Audio · PDF · Docs · Code")

        p.end()
