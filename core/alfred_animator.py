"""
Real-time ALFRED stage animation engine:
1. Cutout 2D mechanical lip & hexagonal chin plate articulation synced strictly
   to played output audio / visemes (exact unmodified face at rest!).
2. Subtle eye-slit & cheek-light brightness response on stressed syllables.
3. Animated gold glint sweeps traveling continuously along the existing brass
   dial arcs behind the helmet silhouette (occluded cleanly behind ears/jaw/neck).
4. Seamlessly looping Gotham volumetric cloud drift + faint parallax bat mist,
   occluded cleanly behind the cowl.

All coordinates live in `assets/alfred/alfred_rig_config.json` (897x823 stage
space) and transform with the exact same aspect-preserving scale and offset as
`alfred_stage.png`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap,
)

from ui_theme import ALFRED_ASSETS_DIR, Theme, qcol


class AlfredStageAnimator:
    """Lightweight, cached QPainter compositor for ALFRED's living face & atmosphere."""

    def __init__(self, assets_dir: Path | None = None) -> None:
        self._dir = assets_dir or ALFRED_ASSETS_DIR
        self._ready = False

        # Defaults (overridden by alfred_rig_config.json if present)
        self.stage_w = 897.0
        self.stage_h = 823.0
        self.patch_x0, self.patch_y0, self.patch_x1, self.patch_y1 = 396.0, 434.0, 566.0, 568.0
        self.l_corner = (422.0, 463.0)
        self.r_corner = (538.0, 462.0)
        self.seam_mid = (480.0, 464.0)

        # Tunable motion constants (reported to user at end)
        self.max_open_px = 15.0        # full "aa" opening in stage pixels
        self.upper_lip_share = 0.16    # 16% upward travel on upper lip
        self.lower_lip_share = 0.84    # 84% downward travel on lower lip
        self.chin_travel_px = 4.8      # rigid hexagonal chin plate travel at full open
        self.corner_spread_px = 3.0    # EE outward corner spread per side
        self.corner_round_px = 7.5     # OO/W inward corner rounding per side
        self.sync_offset_ms = 0.0      # audio-to-mouth offset in milliseconds

        # Dial arc geometry & revolution periods (seconds per full turn)
        self.dial_cx = 472.6
        self.dial_cy = 357.5
        self.dial_r_outer = 340.9
        self.dial_arcs_deg = [(192.0, 238.0), (142.0, 182.0), (20.0, 62.0), (312.0, 350.0)]
        self.arc_period_ready_s = 22.0
        self.arc_period_listening_s = 16.0
        self.arc_period_thinking_s = 12.0
        self.arc_period_speaking_s = 9.0

        # Smooth runtime state (continuous across state changes — never resets!)
        self._arc_phase_deg = 205.0
        self._arc_speed_dps = 360.0 / self.arc_period_ready_s
        self._cloud_offset_x = 0.0
        self._cloud_offset_x2 = 340.0
        self._bat_drift_t = 0.0

        # Cached bitmaps
        self._backing_pm: QPixmap | None = None
        self._upper_pm: QPixmap | None = None
        self._lower_pm: QPixmap | None = None
        self._chin_pm: QPixmap | None = None
        self._glow_pm: QPixmap | None = None
        self._clouds_pm: QPixmap | None = None
        self._occluder_img: QImage | None = None
        self._occluder_path_cache: QPainterPath | None = None
        self._bat_pm: QPixmap | None = None

        # Offscreen scratch buffer for compositing occluded clouds/arcs cleanly
        self._fx_img: QImage | None = None
        self._fx_mask_cache: tuple[int, int, QImage] | None = None

        self._load_assets()

    def _load_assets(self) -> None:
        cfg_path = self._dir / "alfred_rig_config.json"
        if cfg_path.is_file():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.stage_w, self.stage_h = float(cfg["stage_size"][0]), float(cfg["stage_size"][1])
                b = cfg["mouth_patch_bbox"]
                self.patch_x0, self.patch_y0, self.patch_x1, self.patch_y1 = map(float, b)
                self.l_corner = tuple(map(float, cfg["mouth_corners"][0]))
                self.r_corner = tuple(map(float, cfg["mouth_corners"][1]))
                self.seam_mid = tuple(map(float, cfg["seam_mid"]))
                self.max_open_px = float(cfg.get("max_open_px", self.max_open_px))
                self.upper_lip_share = float(cfg.get("upper_lip_share", self.upper_lip_share))
                self.lower_lip_share = float(cfg.get("lower_lip_share", self.lower_lip_share))
                self.chin_travel_px = float(cfg.get("chin_travel_px", self.chin_travel_px))
                self.corner_spread_px = float(cfg.get("corner_spread_px", self.corner_spread_px))
                self.corner_round_px = float(cfg.get("corner_round_px", self.corner_round_px))
                self.sync_offset_ms = float(cfg.get("sync_offset_ms", self.sync_offset_ms))
                if "dial_center" in cfg:
                    self.dial_cx, self.dial_cy = map(float, cfg["dial_center"])
                self.dial_r_outer = float(cfg.get("dial_r_outer", self.dial_r_outer))
                if "dial_arcs_deg" in cfg:
                    self.dial_arcs_deg = [(float(a), float(b)) for a, b in cfg["dial_arcs_deg"]]
                self.arc_period_ready_s = float(cfg.get("arc_period_ready_s", self.arc_period_ready_s))
                self.arc_period_listening_s = float(cfg.get("arc_period_listening_s", self.arc_period_listening_s))
                self.arc_period_thinking_s = float(cfg.get("arc_period_thinking_s", self.arc_period_thinking_s))
                self.arc_period_speaking_s = float(cfg.get("arc_period_speaking_s", self.arc_period_speaking_s))
            except Exception as e:
                print(f"[AlfredAnimator] config load warning: {e}")

        def _pm(name: str) -> QPixmap | None:
            fp = self._dir / name
            if fp.is_file():
                p = QPixmap(str(fp))
                return p if not p.isNull() else None
            return None

        self._backing_pm = _pm("mouth_backing.png")
        self._upper_pm   = _pm("mouth_upper_plate.png")
        self._lower_pm   = _pm("mouth_lower_plate.png")
        self._chin_pm    = _pm("mouth_chin_plate.png")
        self._glow_pm    = _pm("alfred_glow_mask.png")
        self._clouds_pm  = _pm("alfred_clouds_layer.png")
        self._bat_pm     = _pm("alfred_bat_emblem.png")

        occ_fp = self._dir / "alfred_bg_occluder.png"
        if occ_fp.is_file():
            qi = QImage(str(occ_fp))
            if not qi.isNull():
                self._occluder_img = qi.convertToFormat(QImage.Format.Format_Alpha8)

        self._ready = all(x is not None for x in (
            self._backing_pm, self._upper_pm, self._lower_pm, self._chin_pm
        ))

    @property
    def ready(self) -> bool:
        return self._ready

    def step(self, dt: float, state: str, speaking: bool, muted: bool,
             reduced_effects: bool = False) -> None:
        """Advance continuous arc phase & seamless cloud drift."""
        dt = max(0.0, min(0.1, float(dt)))
        if reduced_effects:
            return

        st = str(state or "READY").upper()
        if muted or st == "OFFLINE":
            target_period = 40.0
        elif speaking:
            target_period = self.arc_period_speaking_s
        elif st in ("THINKING", "PROCESSING"):
            target_period = self.arc_period_thinking_s
        elif st == "LISTENING":
            target_period = self.arc_period_listening_s
        else:
            target_period = self.arc_period_ready_s

        target_dps = 360.0 / max(2.0, target_period)
        # Smooth speed transition — preserves continuous angle phase!
        self._arc_speed_dps += (target_dps - self._arc_speed_dps) * min(1.0, dt * 3.5)
        self._arc_phase_deg = (self._arc_phase_deg + self._arc_speed_dps * dt) % 360.0

        # Seamless horizontal Gotham cloud drift (two parallax speeds, zero seam)
        if self._clouds_pm is not None:
            cw = float(self._clouds_pm.width())
            self._cloud_offset_x = (self._cloud_offset_x + 11.5 * dt) % cw
            self._cloud_offset_x2 = (self._cloud_offset_x2 + 6.0 * dt) % cw
        self._bat_drift_t = (self._bat_drift_t + dt) % 64.0

    def _get_fx_buffer_and_mask(self, w: int, h: int) -> tuple[QImage, QImage | None]:
        if self._fx_img is None or self._fx_img.width() != w or self._fx_img.height() != h:
            self._fx_img = QImage(max(1, w), max(1, h), QImage.Format.Format_ARGB32_Premultiplied)
        mask_q = None
        if self._occluder_img is not None:
            if self._fx_mask_cache is None or self._fx_mask_cache[0] != w or self._fx_mask_cache[1] != h:
                scaled_m = self._occluder_img.scaled(
                    max(1, w), max(1, h),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                # Convert grayscale luminance (255=bg, 0=head) -> Alpha8 mask directly
                src_m = QImage(str(self._dir / "alfred_bg_occluder.png")).convertToFormat(QImage.Format.Format_Grayscale8)
                src_m = src_m.scaled(max(1, w), max(1, h),
                                     Qt.AspectRatioMode.IgnoreAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                alpha_m = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
                alpha_m.fill(Qt.GlobalColor.transparent)
                # Pack grayscale into alpha channel via setAlphaChannel
                white = QImage(w, h, QImage.Format.Format_ARGB32)
                white.fill(Qt.GlobalColor.white)
                white.setAlphaChannel(src_m)
                mask_q = white.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                self._fx_mask_cache = (w, h, mask_q)
            else:
                mask_q = self._fx_mask_cache[2]
        return self._fx_img, mask_q

    def paint_atmosphere_and_arcs(self, p: QPainter, art_rect: QRectF,
                                  state: str, speaking: bool, muted: bool,
                                  energy: float, reduced_effects: bool = False) -> None:
        """Render drifting Gotham clouds, subtle drifting bat mist, and animated
        gold dial arc glints strictly BEHIND ALFRED's cowl/ears/jaw/neck."""
        if reduced_effects:
            return

        rw = max(1, int(round(art_rect.width())))
        rh = max(1, int(round(art_rect.height())))
        sx = rw / self.stage_w
        sy = rh / self.stage_h

        buf, mask_q = self._get_fx_buffer_and_mask(rw, rh)
        buf.fill(Qt.GlobalColor.transparent)

        bp = QPainter(buf)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing)
        bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        # ── Layer A: Seamlessly tiled Gotham volumetric cloud drift ──────────
        if self._clouds_pm is not None:
            cw = self._clouds_pm.width()
            ch = self._clouds_pm.height()
            # Primary mid-sky cloud band
            band_h = int(rh * 0.62)
            band_y = int(rh * 0.08)
            dx1 = int(self._cloud_offset_x)
            bp.setOpacity(0.50)
            self._draw_wrapped_clouds(bp, self._clouds_pm, -dx1 * (rw / cw), band_y, rw, band_h)
            # Secondary lower fog/mist parallax layer moving slower
            fog_h = int(rh * 0.44)
            fog_y = int(rh * 0.48)
            dx2 = int(self._cloud_offset_x2)
            bp.setOpacity(0.38)
            self._draw_wrapped_clouds(bp, self._clouds_pm, -dx2 * (rw / cw), fog_y, rw, fog_h)

            # Subtle drifting ghostly bat silhouette mist in deep upper sky
            if self._bat_pm is not None:
                bt = self._bat_drift_t / 64.0
                bx = -160.0 + bt * (rw + 320.0)
                by = rh * 0.19 + math.sin(bt * math.pi * 2.0) * 14.0 * sy
                bw = 175.0 * sx
                bh = bw * (self._bat_pm.height() / max(1, self._bat_pm.width()))
                bp.setOpacity(0.055 * math.sin(bt * math.pi))
                bp.drawPixmap(QRectF(bx, by, bw, bh), self._bat_pm,
                              QRectF(0, 0, self._bat_pm.width(), self._bat_pm.height()))
            bp.setOpacity(1.0)

        # ── Layer B: Animated gold glints traveling along existing dial arcs ─
        st = str(state or "READY").upper()
        if muted or st == "OFFLINE":
            bright = 0.25
        elif speaking:
            bright = 0.80 + 0.35 * max(0.0, min(1.0, energy))
        elif st in ("THINKING", "PROCESSING"):
            bright = 0.72
        elif st == "LISTENING":
            bright = 0.58
        else:
            bright = 0.42

        cx = self.dial_cx * sx
        cy = self.dial_cy * sy
        rad = self.dial_r_outer * ((sx + sy) * 0.5)
        tail_deg = 12.0 + (6.0 * energy if speaking else 0.0)

        # Two opposing highlights continuously sweeping around the brass dial
        box = QRectF(cx - rad, cy - rad, rad * 2.0, rad * 2.0)
        bp.setBrush(Qt.BrushStyle.NoBrush)
        for offset in (0.0, 180.0):
            head_deg = (self._arc_phase_deg + offset) % 360.0
            # Draw short fading tail in 10 smooth sub-segments (soft glow + crisp core)
            steps = 10
            for k in range(steps):
                frac = k / steps  # 0=tail tip, 1=bright head
                a0 = head_deg - tail_deg * (1.0 - frac)
                span = tail_deg / steps + 0.45
                # Fade cleanly across intentional dial gaps & below collar
                a_norm = (a0 % 360.0)
                if (62.0 < a_norm < 122.0) or (240.0 < a_norm < 298.0):
                    gap_k = 0.0
                else:
                    gap_k = 1.0
                if gap_k <= 0.0:
                    continue
                alpha_glow = int(min(255, (frac ** 1.7) * 95.0 * bright))
                alpha_core = int(min(255, (frac ** 1.5) * 235.0 * bright))
                # Soft 3.2 px outer gold glow
                bp.setPen(QPen(qcol(Theme.BRASS, alpha_glow), 3.4 * max(0.7, sx),
                               Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                bp.drawArc(box, int(-a0 * 16), int(-span * 16))
                # Crisp 1.5 px peak gold stroke
                core_col = Theme.WAVE_GOLD if frac > 0.65 else Theme.BRASS
                bp.setPen(QPen(qcol(core_col, alpha_core), 1.55 * max(0.7, sx),
                               Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                bp.drawArc(box, int(-a0 * 16), int(-span * 16))

        # Apply head/ears/jaw/neck silhouette occlusion mask (DestinationIn)
        if mask_q is not None:
            bp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            bp.drawImage(0, 0, mask_q)
        bp.end()

        # Composite strictly inside art_rect
        p.drawImage(art_rect.topLeft(), buf)

    @staticmethod
    def _draw_wrapped_clouds(p: QPainter, pm: QPixmap, offset_x: float,
                             y: float, target_w: float, target_h: float) -> None:
        """Tile `pm` seamlessly horizontally across `target_w`."""
        x = offset_x % target_w
        if x > 0:
            x -= target_w
        src_r = QRectF(0, 0, pm.width(), pm.height())
        while x < target_w:
            p.drawPixmap(QRectF(x, y, target_w, target_h), pm, src_r)
            x += target_w

    def paint_facial_illumination(self, p: QPainter, art_rect: QRectF,
                                  energy: float, reduced_effects: bool = False) -> None:
        """Subtle brightness accent strictly inside existing gold eye slits & cheek
        lights on stressed syllables. Zero geometry change, zero glow at rest."""
        if reduced_effects or self._glow_pm is None or energy <= 0.08:
            return
        alpha = min(0.28, (energy - 0.08) * 0.30)
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.setOpacity(alpha)
        p.drawPixmap(art_rect, self._glow_pm,
                     QRectF(0, 0, self._glow_pm.width(), self._glow_pm.height()))
        p.restore()

    def paint_mouth_and_jaw(self, p: QPainter, art_rect: QRectF,
                            openness: float, width: float = 0.0) -> None:
        """Local 2D mechanical cutout rig for ALFRED's metallic lips & hexagonal chin.

        At rest (openness <= 0.015 and |width| <= 0.03), draws NOTHING so the
        exact unmodified reference artwork pixels remain untouched!
        """
        if not self._ready:
            return
        op = max(0.0, min(1.0, float(openness)))
        wd = max(-1.0, min(1.0, float(width)))
        if op <= 0.015 and abs(wd) <= 0.03:
            return

        sx = art_rect.width() / self.stage_w
        sy = art_rect.height() / self.stage_h

        def to_dst(px: float, py: float) -> QPointF:
            return QPointF(art_rect.left() + px * sx, art_rect.top() + py * sy)

        patch_dst = QRectF(
            art_rect.left() + self.patch_x0 * sx,
            art_rect.top() + self.patch_y0 * sy,
            (self.patch_x1 - self.patch_x0) * sx,
            (self.patch_y1 - self.patch_y0) * sy,
        )
        src_full = QRectF(0, 0, self._backing_pm.width(), self._backing_pm.height())

        # Compute exact displacement in stage pixels
        total_open = op * self.max_open_px
        dy_upper = -total_open * self.upper_lip_share     # 16% upward
        dy_lower =  total_open * self.lower_lip_share     # 84% downward
        dy_chin  =  op * self.chin_travel_px              # rigid chin plate travel

        # Horizontal spread (+width = EE) / rounding (-width = OO/W)
        dx_corner = (wd * self.corner_spread_px) if wd >= 0 else (wd * self.corner_round_px)
        lx = self.l_corner[0] - dx_corner
        rx = self.r_corner[0] + dx_corner
        mx = self.seam_mid[0]
        my = self.seam_mid[1]

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        # Clip strictly inside the mouth/chin cutout patch
        p.setClipRect(patch_dst)

        # 1. Clean inpainted graphite backing (no baked seam or lower bevel!)
        p.drawPixmap(patch_dst, self._backing_pm, src_full)

        # 2. Tapered near-black inner mouth opening between moving lip edges
        #    (drawn slightly wider vertically over the upper seam edge so zero
        #     stale graphite line appears inside the open mechanical mouth!)
        if total_open > 0.35:
            mouth_path = QPainterPath()
            p_l = to_dst(lx + 1.0, my + dy_upper * 0.25 + dy_lower * 0.15)
            p_r = to_dst(rx - 1.0, my + dy_upper * 0.25 + dy_lower * 0.15)
            p_uc = to_dst(mx, my + dy_upper - 2.0)
            p_lc = to_dst(mx, my + dy_lower + 2.5)
            mouth_path.moveTo(p_l)
            mouth_path.quadTo(p_uc, p_r)
            mouth_path.quadTo(p_lc, p_l)
            mouth_path.closeSubpath()
            p.setBrush(QBrush(QColor(3, 4, 6, 255)))
            p.setPen(QPen(QColor(10, 12, 15, 220), max(1.0, 1.1 * sx)))
            p.drawPath(mouth_path)

        # 3. Rigid hexagonal armored chin plate (follows jaw down with less travel)
        chin_dst = patch_dst.translated(0.0, dy_chin * sy)
        p.drawPixmap(chin_dst, self._chin_pm, src_full)

        # 4. Lower metallic lip bevel (preserves bright highlight bevel + slight width scale)
        h_scale = 1.0 + (dx_corner / 60.0)
        h_scale = max(0.86, min(1.08, h_scale))
        mid_screen_x = art_rect.left() + mx * sx
        p.save()
        p.translate(mid_screen_x, patch_dst.top() + dy_lower * sy)
        p.scale(h_scale, 1.0)
        p.drawPixmap(
            QRectF(-((mx - self.patch_x0) * sx), 0.0, patch_dst.width(), patch_dst.height()),
            self._lower_pm, src_full,
        )
        p.restore()

        # 5. Upper metallic lip plate (small upward lift)
        p.save()
        p.translate(mid_screen_x, patch_dst.top() + dy_upper * sy)
        p.scale(h_scale, 1.0)
        p.drawPixmap(
            QRectF(-((mx - self.patch_x0) * sx), 0.0, patch_dst.width(), patch_dst.height()),
            self._upper_pm, src_full,
        )
        p.restore()

        # 6. Re-stroke inner cavity core softly so open aperture reads deep & clean
        if total_open > 1.8:
            inner_path = QPainterPath()
            il = to_dst(lx + 4.0, my + dy_upper * 0.30 + dy_lower * 0.25)
            ir = to_dst(rx - 4.0, my + dy_upper * 0.30 + dy_lower * 0.25)
            iuc = to_dst(mx, my + dy_upper + 1.0)
            ilc = to_dst(mx, my + dy_lower - 0.5)
            inner_path.moveTo(il)
            inner_path.quadTo(iuc, ir)
            inner_path.quadTo(ilc, il)
            inner_path.closeSubpath()
            p.setBrush(QBrush(QColor(2, 3, 5, 255)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPath(inner_path)

        p.restore()
