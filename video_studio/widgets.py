from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import Qt, QRect, QPoint, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .core import display_name


# Edge hit tolerance in pixels
_EDGE_TOLERANCE = 10
_MIN_CROP_PCT = 5.0


class PreviewCanvas(QWidget):
    cropChanged = Signal(dict)
    cardCropChanged = Signal(str, dict)
    cropResetRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.main_image = QImage()
        self.replacement_image = QImage()
        # Default: replacement area at the BOTTOM of the video
        # y=31.7 means crop starts at 31.7% from top, covering bottom 68.3%
        self.crop = {"x": 0.0, "y": 31.7, "width": 100.0, "height": 68.3}
        self._global_crop = {"x": 0.0, "y": 31.7, "width": 100.0, "height": 68.3}
        self._has_custom_crop = False
        self._source_path = ""
        # Drag state
        self._dragging = None  # "top", "bottom", "left", "right"
        self._drag_start_pos = QPoint()
        self._drag_start_crop = {}
        self.setMouseTracking(True)
        self.setMinimumSize(150, 267)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return int(width * 16 / 9)

    def set_images(self, main_image: QImage | None, replacement_image: QImage | None) -> None:
        self.main_image = main_image if main_image is not None else QImage()
        self.replacement_image = replacement_image if replacement_image is not None else QImage()
        self.update()

    def set_crop(self, crop: dict[str, float]) -> None:
        if not self._has_custom_crop:
            self.crop = dict(self._normalize(crop))
            self.update()

    def set_global_crop(self, crop: dict[str, float]) -> None:
        self._global_crop = dict(self._normalize(crop))
        if not self._has_custom_crop:
            self.crop = dict(self._global_crop)
            self.update()

    def reset_crop(self) -> None:
        self._has_custom_crop = False
        self.crop = dict(self._global_crop)
        self.cropResetRequested.emit()
        self.update()

    def has_custom_crop(self) -> bool:
        return self._has_custom_crop

    @staticmethod
    def _normalize(crop: dict[str, float]) -> dict[str, float]:
        from .core import normalize_crop
        return normalize_crop(crop)

    def _preview_area(self) -> QRect:
        return self.rect().adjusted(5, 5, -5, -5)

    def _crop_rect(self) -> QRect:
        area = self._preview_area()
        x = area.x() + int(area.width() * self.crop.get("x", 0) / 100)
        y = area.y() + int(area.height() * self.crop.get("y", 0) / 100)
        w = max(1, int(area.width() * self.crop.get("width", 100) / 100))
        h = max(1, int(area.height() * self.crop.get("height", 68.3) / 100))
        return QRect(x, y, min(w, area.right() - x + 1), min(h, area.bottom() - y + 1))

    def _edge_at(self, pos: QPoint) -> str | None:
        """Return which edge (if any) is near the given widget position."""
        rect = self._crop_rect()
        edges = {
            "top":    rect.top(),
            "bottom": rect.bottom(),
            "left":   rect.left(),
            "right":  rect.right(),
        }
        for edge, value in edges.items():
            if edge in ("top", "bottom"):
                if abs(pos.y() - value) <= _EDGE_TOLERANCE:
                    return edge
            else:
                if abs(pos.x() - value) <= _EDGE_TOLERANCE:
                    return edge
        return None

    @staticmethod
    def _draw_cover(painter: QPainter, image: QImage, target: QRect) -> None:
        if image.isNull() or target.width() <= 0 or target.height() <= 0:
            return
        scaled = image.scaled(
            target.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (scaled.width() - target.width()) // 2)
        sy = max(0, (scaled.height() - target.height()) // 2)
        src = QRect(sx, sy, target.width(), target.height())
        painter.drawImage(target, scaled, src)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#111827"))
        area = self._preview_area()

        # Draw full main image
        if self.main_image.isNull():
            painter.setPen(QColor("#9ca3af"))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "در حال بارگذاری پیش‌نمایش…")
            painter.end()
            return
        self._draw_cover(painter, self.main_image, area)

        # Dim area OUTSIDE the crop (the top part that gets replaced)
        crop_rect = self._crop_rect()

        # Dim the area above the crop (the part that stays from original)
        top_dim = QRect(area.left(), area.top(), area.width(), crop_rect.top() - area.top())
        if top_dim.isValid() and top_dim.height() > 0:
            painter.fillRect(top_dim, QColor(0, 0, 0, 100))

        # Draw replacement image inside crop area
        if not self.replacement_image.isNull():
            self._draw_cover(painter, self.replacement_image, crop_rect)
        else:
            painter.fillRect(crop_rect, QColor(239, 68, 68, 58))
            painter.setPen(QColor("#fee2e2"))
            painter.drawText(
                crop_rect.adjusted(4, 4, -4, -4),
                Qt.AlignmentFlag.AlignCenter,
                "ناحیه جایگزینی",
            )

        # Draw crop border
        pen_color = QColor("#fbbf24") if self._has_custom_crop else QColor("#fb3f55")
        pen = QPen(pen_color, 2.5, Qt.PenStyle.SolidLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(crop_rect)

        # Draw "custom" badge
        if self._has_custom_crop:
            badge_rect = QRect(self.rect().right() - 55, 5, 50, 16)
            painter.fillRect(badge_rect, QColor(251, 191, 36, 60))
            painter.setPen(QColor("#fbbf24"))
            painter.drawText(badge_rect.adjusted(2, 0, -2, 0), Qt.AlignmentFlag.AlignCenter, "تخصصی")

        # Draw edge handles
        handle_size = 6
        painter.setPen(QColor("#fbbf24") if self._has_custom_crop else QColor("#fb3f55"))
        painter.setBrush(QColor("#fbbf24") if self._has_custom_crop else QColor("#fb3f55"))
        for edge in ("top", "bottom", "left", "right"):
            if edge == "top":
                h = QRect(crop_rect.center().x() - handle_size, crop_rect.top() - handle_size // 2,
                          handle_size * 2, handle_size)
            elif edge == "bottom":
                h = QRect(crop_rect.center().x() - handle_size, crop_rect.bottom() - handle_size // 2,
                          handle_size * 2, handle_size)
            elif edge == "left":
                h = QRect(crop_rect.left() - handle_size // 2, crop_rect.center().y() - handle_size,
                          handle_size, handle_size * 2)
            else:
                h = QRect(crop_rect.right() - handle_size // 2, crop_rect.center().y() - handle_size,
                          handle_size, handle_size * 2)
            painter.drawRect(h)

        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            # Ctrl+click resets crop
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.reset_crop()
                event.accept()
                return
            edge = self._edge_at(event.position().toPoint())
            if edge:
                self._dragging = edge
                self._drag_start_pos = event.position().toPoint()
                self._drag_start_crop = dict(self.crop)
                self.setCursor(self._cursor_for_edge(edge))
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging:
            area = self._preview_area()
            dx = (event.position().x() - self._drag_start_pos.x()) / max(area.width(), 1) * 100.0
            dy = (event.position().y() - self._drag_start_pos.y()) / max(area.height(), 1) * 100.0
            sc = self._drag_start_crop

            if self._dragging == "left":
                new_x = max(0.0, min(sc["x"] + sc["width"] - _MIN_CROP_PCT, sc["x"] + dx))
                self.crop["x"] = new_x
                self.crop["width"] = sc["x"] + sc["width"] - new_x
            elif self._dragging == "right":
                new_w = max(_MIN_CROP_PCT, min(100.0 - sc["x"], sc["width"] + dx))
                self.crop["width"] = new_w
            elif self._dragging == "top":
                new_y = max(0.0, min(sc["y"] + sc["height"] - _MIN_CROP_PCT, sc["y"] + dy))
                self.crop["y"] = new_y
                self.crop["height"] = sc["y"] + sc["height"] - new_y
            elif self._dragging == "bottom":
                new_h = max(_MIN_CROP_PCT, min(100.0 - sc["y"], sc["height"] + dy))
                self.crop["height"] = new_h

            self._has_custom_crop = True
            self.update()
            self.cardCropChanged.emit(self._source_path or "", dict(self.crop))
            self.cropChanged.emit(dict(self.crop))
            event.accept()
            return

        # Update cursor based on proximity to edges
        edge = self._edge_at(event.position().toPoint())
        if edge:
            self.setCursor(self._cursor_for_edge(edge))
            # Show tooltip
            h = self.crop.get("height", 68.3)
            y = self.crop.get("y", 31.7)
            QToolTip.showText(
                QCursor.pos(),
                f"کادر: Y={y:.1f}% ارتفاع={h:.1f}%  (Ctrl+Click = بازنشانی)",
                self,
            )
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    @staticmethod
    def _cursor_for_edge(edge: str):
        cursors = {
            "top": Qt.CursorShape.SizeVerCursor,
            "bottom": Qt.CursorShape.SizeVerCursor,
            "left": Qt.CursorShape.SizeHorCursor,
            "right": Qt.CursorShape.SizeHorCursor,
        }
        return cursors.get(edge, Qt.CursorShape.ArrowCursor)


class PreviewTile(QFrame):
    assignmentChanged = Signal(str, str)
    cropEdited = Signal(dict)
    cropCardEdited = Signal(str, dict)
    removeRequested = Signal(str)
    cropResetRequested = Signal()

    def __init__(self, source_path: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.source_path = source_path
        self._main_image = QImage()
        self._replacement_image = QImage()
        self._planned_path = ""
        self._custom_crop = None
        self.setObjectName("previewTile")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            "QFrame#previewTile { background:#182235; border:1px solid #34445f; border-radius:12px; }"
            "QLabel { color:#e5e7eb; }"
            "QComboBox { background:#0f172a; color:#e5e7eb; border:1px solid #475569; padding:6px; border-radius:6px; }"
            "QPushButton#removeTile { background:transparent; color:#fca5a5; border:0; font-size:16px; padding:0 5px; }"
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(9, 8, 9, 9)
        outer.setSpacing(7)

        head = QHBoxLayout()
        self.name_label = QLabel(display_name(source_path, 24))
        self.name_label.setToolTip(source_path)
        self.name_label.setStyleSheet("font-weight:600; color:#f8fafc;")
        self.name_label.setWordWrap(True)
        head.addWidget(self.name_label, 1)
        remove_button = QPushButton("×")
        remove_button.setObjectName("removeTile")
        remove_button.setFixedWidth(26)
        remove_button.clicked.connect(lambda: self.removeRequested.emit(self.source_path))
        head.addWidget(remove_button)
        outer.addLayout(head)

        self.canvas = PreviewCanvas()
        self.canvas.cropChanged.connect(self.cropEdited.emit)
        self.canvas.cardCropChanged.connect(self._on_card_crop_changed)
        self.canvas.cropResetRequested.connect(self.cropResetRequested.emit)
        outer.addWidget(self.canvas, 1)

        self.assignment_combo = QComboBox()
        self.assignment_combo.addItem("طبق روش تخصیص کلی", "")
        self.assignment_combo.currentIndexChanged.connect(self._on_assignment_changed)
        outer.addWidget(self.assignment_combo)

        self.planned_label = QLabel("جایگزین: در انتظار انتخاب")
        self.planned_label.setStyleSheet("color:#94a3b8; font-size:11px;")
        self.planned_label.setWordWrap(True)
        outer.addWidget(self.planned_label)

    def _on_assignment_changed(self, _index: int) -> None:
        self.assignmentChanged.emit(self.source_path, str(self.assignment_combo.currentData() or ""))

    def _on_card_crop_changed(self, source_path: str, crop: dict[str, float]) -> None:
        self._custom_crop = dict(crop)

    def set_replacements(self, replacements: Iterable[str], selected_path: str | None = None) -> None:
        current = selected_path if selected_path is not None else str(self.assignment_combo.currentData() or "")
        self.assignment_combo.blockSignals(True)
        self.assignment_combo.clear()
        self.assignment_combo.addItem("طبق روش تخصیص کلی", "")
        for path in replacements:
            self.assignment_combo.addItem(display_name(path, 34), path)
        index = self.assignment_combo.findData(current)
        self.assignment_combo.setCurrentIndex(index if index >= 0 else 0)
        self.assignment_combo.blockSignals(False)

    def manual_assignment(self) -> str:
        return str(self.assignment_combo.currentData() or "")

    def set_main_image(self, image: QImage) -> None:
        self._main_image = image
        self._refresh_canvas()

    def set_planned_assignment(self, path: str, image: QImage | None) -> None:
        self._planned_path = path
        self._replacement_image = image if image is not None else QImage()
        self.planned_label.setText(
            "جایگزین: " + (display_name(path, 38) if path else "هنوز تعیین نشده")
        )
        self.planned_label.setToolTip(path)
        self._refresh_canvas()

    def set_crop(self, crop: dict[str, float]) -> None:
        if self._custom_crop is None:
            self.canvas.set_global_crop(crop)

    def apply_custom_crop(self) -> dict[str, float] | None:
        return self._custom_crop

    def reset_custom_crop(self) -> None:
        self._custom_crop = None
        self.canvas.reset_crop()

    def _refresh_canvas(self) -> None:
        self.canvas.set_images(self._main_image, self._replacement_image)
