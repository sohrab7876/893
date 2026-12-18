from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .core import (
    VideoInfo,
    build_assignments,
    display_name,
    extract_thumbnail,
    ffmpeg_executable,
    is_video_file,
    normalize_crop,
    probe_video,
    safe_output_path,
)
from .widgets import PreviewTile
from .workers import ExportWorker


class ThumbnailSignals(QObject):
    loaded = Signal(str, object, object, str)


class ThumbnailTask(QRunnable):
    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self.signals = ThumbnailSignals()

    def run(self) -> None:
        try:
            info = probe_video(self.path)
            image = extract_thumbnail(self.path, info.duration)
            self.signals.loaded.emit(self.path, info, image, "")
        except Exception as exc:
            self.signals.loaded.emit(self.path, None, None, str(exc))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Batch Video Studio | تدوین گروهی ویدیو")
        self.resize(1500, 960)
        self.setMinimumSize(1120, 760)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAcceptDrops(True)

        self.sources: dict[str, dict[str, Any]] = {}
        self.replacements: list[str] = []
        self.secondaries: list[str] = []  # videos for side-by-side bottom
        self.replacement_thumbs: dict[str, Any] = {}
        self.secondary_thumbs: dict[str, Any] = {}
        self.planned_assignments: dict[str, str] = {}
        self.planned_secondaries: dict[str, str] = {}
        self.tiles: dict[str, PreviewTile] = {}
        self.thumbnail_tasks: list[ThumbnailTask] = []
        self.thumbnail_pool = QThreadPool.globalInstance()
        self.thumbnail_pool.setMaxThreadCount(max(2, min(6, self.thumbnail_pool.maxThreadCount())))
        self.worker: ExportWorker | None = None
        self.project_path: str | None = None
        self._setting_resolution = False
        self._global_crop: dict[str, float] = {
            "x": 0.0, "y": 31.7, "width": 100.0, "height": 68.3
        }
        self._side_by_side = False

        self._build_ui()
        self._apply_style()
        self._rebuild_assignments()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(12)

        # ─── Header ───────────────────────────────────────────
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("استودیوی جایگزینی گروهی ویدیو")
        title.setObjectName("mainTitle")
        subtitle = QLabel("یک کادر مشترک برای همه ویدیوها؛ پیش‌نمایش زنده، تخصیص کلیپ و خروجی جداگانه")
        subtitle.setObjectName("subtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)

        self.add_sources_button = QPushButton("＋ افزودن ویدیوهای اصلی")
        self.add_sources_button.setObjectName("primaryButton")
        self.add_sources_button.clicked.connect(self._add_sources)
        header.addWidget(self.add_sources_button)

        self.add_replacements_button = QPushButton("＋ افزودن کلیپ جایگزین")
        self.add_replacements_button.clicked.connect(self._add_replacements)
        header.addWidget(self.add_replacements_button)

        header_buttons = QHBoxLayout()
        self.open_project_button = QPushButton("📂 باز کردن پروژه")
        self.open_project_button.clicked.connect(self._load_project)
        header_buttons.addWidget(self.open_project_button)
        self.save_project_button = QPushButton("💾 ذخیره پروژه")
        self.save_project_button.clicked.connect(self._save_project)
        header_buttons.addWidget(self.save_project_button)
        header.addLayout(header_buttons)

        root.addLayout(header)

        # ─── Main Splitter ────────────────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        # ─── Sidebar ──────────────────────────────────────────
        sidebar_content = QWidget()
        sidebar = QVBoxLayout(sidebar_content)
        sidebar.setContentsMargins(0, 0, 8, 0)
        sidebar.setSpacing(10)

        # Sources group
        source_group = QGroupBox("ویدیوهای اصلی")
        source_layout = QVBoxLayout(source_group)
        self.source_count_label = QLabel("۰ ویدیو اضافه شده")
        self.source_count_label.setObjectName("mutedLabel")
        source_layout.addWidget(self.source_count_label)
        source_hint = QLabel("همه ویدیوهای این بخش در پنل پیش‌نمایش نمایش داده می‌شوند.")
        source_hint.setWordWrap(True)
        source_hint.setObjectName("hintLabel")
        source_layout.addWidget(source_hint)
        clear_sources_button = QPushButton("پاک کردن همه ویدیوهای اصلی")
        clear_sources_button.clicked.connect(self._clear_sources)
        source_layout.addWidget(clear_sources_button)
        sidebar.addWidget(source_group)

        # Replacements group
        replacement_group = QGroupBox("کتابخانه کلیپ‌های جایگزین")
        replacement_layout = QVBoxLayout(replacement_group)
        self.replacement_count_label = QLabel("۰ کلیپ جایگزین")
        self.replacement_count_label.setObjectName("mutedLabel")
        replacement_layout.addWidget(self.replacement_count_label)
        self.replacement_list = QListWidget()
        self.replacement_list.setMinimumHeight(100)
        replacement_layout.addWidget(self.replacement_list)
        replacement_buttons = QHBoxLayout()
        add_replacement_small = QPushButton("افزودن")
        add_replacement_small.clicked.connect(self._add_replacements)
        remove_replacement = QPushButton("حذف انتخاب‌شده")
        remove_replacement.clicked.connect(self._remove_replacement)
        replacement_buttons.addWidget(add_replacement_small)
        replacement_buttons.addWidget(remove_replacement)
        replacement_layout.addLayout(replacement_buttons)
        sidebar.addWidget(replacement_group)

        # ─── Side-by-side mode ────────────────────────────────
        self.side_by_side_checkbox = QCheckBox("🎬 کنار هم (بدون جایگزینی)")
        self.side_by_side_checkbox.setToolTip(
            "هر ویدیوی اصلی با یک ویدیو ثانویه در کنار هم قرار می‌گیرد. "
            "هیچ کادری جایگزین نمی‌شود."
        )
        self.side_by_side_checkbox.toggled.connect(self._on_side_by_side_toggled)
        sidebar.addWidget(self.side_by_side_checkbox)

        # Secondary videos (shown only in side-by-side mode)
        self.secondary_group = QGroupBox("ویدیوهای ثانویه (کنار اصلی)")
        secondary_layout = QVBoxLayout(self.secondary_group)
        self.secondary_count_label = QLabel("۰ ویدیو ثانویه")
        self.secondary_count_label.setObjectName("mutedLabel")
        secondary_layout.addWidget(self.secondary_count_label)
        secondary_hint = QLabel(
            "اگر ۱ ثانویه بدهید، همه اصلی‌ها با همان ویدیو کنار هم می‌روند. "
            "اگر چند ثانویه بدهید، به ترتیب چرخشی استفاده می‌شوند."
        )
        secondary_hint.setWordWrap(True)
        secondary_hint.setObjectName("hintLabel")
        secondary_layout.addWidget(secondary_hint)
        self.secondary_list = QListWidget()
        self.secondary_list.setMinimumHeight(70)
        secondary_layout.addWidget(self.secondary_list)
        secondary_buttons = QHBoxLayout()
        add_secondary_btn = QPushButton("افزودن")
        add_secondary_btn.clicked.connect(self._add_secondaries)
        remove_secondary_btn = QPushButton("حذف انتخاب‌شده")
        remove_secondary_btn.clicked.connect(self._remove_secondary)
        secondary_buttons.addWidget(add_secondary_btn)
        secondary_buttons.addWidget(remove_secondary_btn)
        secondary_layout.addLayout(secondary_buttons)
        self.secondary_group.setVisible(False)
        sidebar.addWidget(self.secondary_group)

        # Assignment mode
        assignment_group = QGroupBox("روش تخصیص کلیپ‌ها")
        assignment_layout = QVBoxLayout(assignment_group)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("تصادفی برای هر ویدیو", "random")
        self.mode_combo.addItem("به ترتیب چرخشی", "cycle")
        self.mode_combo.addItem("انتخاب دستی برای هر ویدیو", "manual")
        self.mode_combo.addItem("ترکیبی: دستی، سپس تصادفی", "mixed")
        self.mode_combo.currentIndexChanged.connect(self._rebuild_assignments)
        assignment_layout.addWidget(self.mode_combo)
        reroll_button = QPushButton("قرعه‌کشی / تخصیص دوباره")
        reroll_button.clicked.connect(self._rebuild_assignments)
        assignment_layout.addWidget(reroll_button)
        mode_hint = QLabel(
            "در حالت ترکیبی، اگر برای یک ویدیو کلیپ دستی انتخاب کنید همان استفاده می‌شود؛ "
            "بقیه به‌صورت تصادفی تخصیص می‌گیرند."
        )
        mode_hint.setWordWrap(True)
        mode_hint.setObjectName("hintLabel")
        assignment_layout.addWidget(mode_hint)
        sidebar.addWidget(assignment_group)

        # Crop group
        crop_group = QGroupBox("کادر جایگزینی مشترک")
        self.crop_group_ref = crop_group
        crop_layout = QVBoxLayout(crop_group)
        crop_hint = QLabel(
            "مقادیر درصدی هستند. برای تنظیم سریع، لبه‌های کادر را روی هر پیش‌نمایش بکشید. "
            "با Ctrl+Click روی هر کارت، کادر آن به حالت پیش‌فرض بازمی‌گردد."
        )
        crop_hint.setWordWrap(True)
        crop_hint.setObjectName("hintLabel")
        crop_layout.addWidget(crop_hint)
        self.crop_spins: dict[str, QDoubleSpinBox] = {}
        crop_grid = QGridLayout()
        crop_fields = [
            ("x", "شروع افقی (X)", 0.0),
            ("y", "شروع عمودی (Y)", 31.7),
            ("width", "عرض کادر", 100.0),
            ("height", "ارتفاع کادر", 68.3),
        ]
        for index, (key, label_text, default) in enumerate(crop_fields):
            label = QLabel(label_text)
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 100.0)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setSuffix("٪")
            spin.setValue(default)
            spin.valueChanged.connect(self._on_global_crop_changed)
            self.crop_spins[key] = spin
            row, col = divmod(index, 2)
            crop_grid.addWidget(label, row * 2, col)
            crop_grid.addWidget(spin, row * 2 + 1, col)
        crop_layout.addLayout(crop_grid)

        preset_row = QHBoxLayout()
        subtitle_preset = QPushButton("زیر متن · ۶۸٪")
        subtitle_preset.clicked.connect(lambda: self._set_global_crop(68.0))
        speaker_preset = QPushButton("مرز بالای شخص · ۶۸٫۵٪")
        speaker_preset.clicked.connect(lambda: self._set_global_crop(68.5))
        preset_row.addWidget(subtitle_preset)
        preset_row.addWidget(speaker_preset)
        crop_layout.addLayout(preset_row)

        reset_row = QHBoxLayout()
        reset_individual = QPushButton("🔄 بازنشانی کادر همه کارت‌ها")
        reset_individual.clicked.connect(self._reset_all_card_crops)
        reset_individual.setToolTip("همه ویدیوها به کادر مشترک بازمی‌گردند")
        reset_row.addWidget(reset_individual)
        crop_layout.addLayout(reset_row)
        sidebar.addWidget(crop_group)

        # Output group
        output_group = QGroupBox("تنظیمات خروجی")
        output_layout = QVBoxLayout(output_group)
        folder_row = QHBoxLayout()
        self.output_folder_edit = QLineEdit(str(Path.home() / "Videos" / "BatchVideoStudio_Output"))
        self.output_folder_edit.setPlaceholderText("مسیر ذخیره خروجی‌ها")
        folder_button = QPushButton("انتخاب")
        folder_button.clicked.connect(self._choose_output_folder)
        folder_row.addWidget(self.output_folder_edit, 1)
        folder_row.addWidget(folder_button)
        output_layout.addLayout(folder_row)

        resolution_label = QLabel("ابعاد یکسان همه خروجی‌ها")
        output_layout.addWidget(resolution_label)
        self.resolution_combo = QComboBox()
        self.resolution_combo.addItem("1080 × 1920 · عمودی Full HD", "1080x1920")
        self.resolution_combo.addItem("720 × 1280 · عمودی HD", "720x1280")
        self.resolution_combo.addItem("480 × 854 · اندازه نمونه‌ها", "480x854")
        self.resolution_combo.addItem("سفارشی", "custom")
        self.resolution_combo.currentIndexChanged.connect(self._on_resolution_changed)
        output_layout.addWidget(self.resolution_combo)
        size_row = QHBoxLayout()
        self.output_width_spin = QSpinBox()
        self.output_width_spin.setRange(240, 7680)
        self.output_width_spin.setSingleStep(2)
        self.output_width_spin.setValue(1080)
        self.output_height_spin = QSpinBox()
        self.output_height_spin.setRange(240, 7680)
        self.output_height_spin.setSingleStep(2)
        self.output_height_spin.setValue(1920)
        size_row.addWidget(QLabel("عرض"))
        size_row.addWidget(self.output_width_spin)
        size_row.addWidget(QLabel("ارتفاع"))
        size_row.addWidget(self.output_height_spin)
        output_layout.addLayout(size_row)

        fps_row = QHBoxLayout()
        fps_row.addWidget(QLabel("فریم بر ثانیه"))
        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 120)
        self.fps_spin.setValue(30)
        fps_row.addWidget(self.fps_spin)
        output_layout.addLayout(fps_row)

        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel("کیفیت و سرعت"))
        self.quality_combo = QComboBox()
        self.quality_combo.addItem("⚡ سریع‌تر (کیفیت متوسط)", ("veryfast", 23))
        self.quality_combo.addItem("⚖️ متعادل", ("medium", 20))
        self.quality_combo.addItem("💎 کیفیت بالاتر (آرام‌تر)", ("slow", 18))
        quality_row.addWidget(self.quality_combo, 1)
        output_layout.addLayout(quality_row)
        output_hint = QLabel("صدا از ویدیوی اصلی حفظ می‌شود.")
        output_hint.setWordWrap(True)
        output_hint.setObjectName("hintLabel")
        output_layout.addWidget(output_hint)
        sidebar.addWidget(output_group)
        sidebar.addStretch(1)

        sidebar_scroll = QScrollArea()
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sidebar_scroll.setMinimumWidth(340)
        sidebar_scroll.setMaximumWidth(420)
        sidebar_scroll.setWidget(sidebar_content)
        splitter.addWidget(sidebar_scroll)

        # ─── Preview Panel ────────────────────────────────────
        preview_panel = QWidget()
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(8, 0, 0, 0)
        preview_header = QHBoxLayout()
        preview_title = QLabel("پیش‌نمایش هم‌زمان همه ویدیوها")
        preview_title.setObjectName("sectionTitle")
        self.preview_count_label = QLabel("۰ پیش‌نمایش")
        self.preview_count_label.setObjectName("mutedLabel")
        preview_header.addWidget(preview_title)
        preview_header.addStretch(1)
        preview_header.addWidget(self.preview_count_label)
        preview_layout.addLayout(preview_header)

        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.preview_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.preview_container = QWidget()
        self.preview_grid = QGridLayout(self.preview_container)
        self.preview_grid.setContentsMargins(4, 4, 4, 4)
        self.preview_grid.setHorizontalSpacing(12)
        self.preview_grid.setVerticalSpacing(12)
        self.preview_grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.preview_scroll.setWidget(self.preview_container)
        preview_layout.addWidget(self.preview_scroll, 1)
        splitter.addWidget(preview_panel)
        splitter.setSizes([380, 1120])

        # ─── Footer ───────────────────────────────────────────
        footer = QVBoxLayout()
        progress_row = QHBoxLayout()
        self.progress_label = QLabel("آماده؛ ابتدا ویدیوهای اصلی و کلیپ‌های جایگزین را اضافه کنید.")
        self.progress_label.setObjectName("mutedLabel")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setMinimumWidth(220)
        progress_row.addWidget(self.progress_label, 1)
        progress_row.addWidget(self.progress_bar, 1)
        footer.addLayout(progress_row)

        action_row = QHBoxLayout()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(300)
        self.log_view.setPlaceholderText("گزارش عملیات و خروجی‌گیری در این قسمت نمایش داده می‌شود.")
        self.log_view.setMaximumHeight(95)
        action_row.addWidget(self.log_view, 1)
        action_buttons = QVBoxLayout()
        self.export_button = QPushButton("▶ شروع خروجی‌گیری گروهی")
        self.export_button.setObjectName("primaryButton")
        self.export_button.setMinimumHeight(46)
        self.export_button.clicked.connect(self._start_export)
        self.cancel_button = QPushButton("لغو عملیات")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_export)
        action_buttons.addWidget(self.export_button)
        action_buttons.addWidget(self.cancel_button)
        action_row.addLayout(action_buttons)
        footer.addLayout(action_row)
        root.addLayout(footer)

    def _apply_style(self) -> None:
        self.setStyleSheet(
            "QMainWindow, QWidget { background:#0b1220; color:#e5e7eb; }"
            "QLabel#mainTitle { font-size:22px; font-weight:700; color:#f8fafc; }"
            "QLabel#subtitle { color:#94a3b8; font-size:11px; }"
            "QLabel#sectionTitle { font-size:16px; font-weight:700; color:#f8fafc; }"
            "QLabel#mutedLabel { color:#94a3b8; }"
            "QLabel#hintLabel { color:#94a3b8; font-size:11px; }"
            "QGroupBox { border:1px solid #26364d; border-radius:10px; margin-top:10px; padding:10px; font-weight:700; color:#dbeafe; }"
            "QGroupBox::title { subcontrol-origin:margin; right:12px; padding:0 5px; }"
            "QPushButton { background:#243247; color:#e5e7eb; border:1px solid #40516b; border-radius:7px; padding:8px 11px; }"
            "QPushButton:hover { background:#33465f; }"
            "QPushButton:disabled { color:#64748b; background:#182235; border-color:#26364d; }"
            "QPushButton#primaryButton { background:#2563eb; color:white; border:1px solid #3b82f6; font-weight:700; }"
            "QPushButton#primaryButton:hover { background:#1d4ed8; }"
            "QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QPlainTextEdit { background:#111c2e; color:#e5e7eb; border:1px solid #35465f; border-radius:6px; padding:6px; selection-background-color:#2563eb; }"
            "QListWidget::item { padding:5px; }"
            "QScrollArea { background:transparent; }"
            "QProgressBar { background:#111c2e; color:#e5e7eb; border:1px solid #35465f; border-radius:6px; text-align:center; height:18px; }"
            "QProgressBar::chunk { background:#2563eb; border-radius:5px; }"
            "QSplitter::handle { background:#1e293b; width:5px; }"
            "QCheckBox { color:#e5e7eb; padding:4px; }"
            "QCheckBox::indicator { width:18px; height:18px; }"
        )

    # ─── Source / Replacement Management ─────────────────────

    def _add_sources(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "انتخاب ویدیوهای اصلی", "",
            "Video files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv *.ts);;All files (*.*)"
        )
        added = 0
        for path in paths:
            if not is_video_file(path) or path in self.sources:
                continue
            tile = PreviewTile(path)
            tile.set_replacements(self.replacements)
            tile.set_crop(self._global_crop)
            tile.canvas._global_crop = dict(self._global_crop)
            tile.assignmentChanged.connect(self._on_manual_assignment_changed)
            tile.cropEdited.connect(self._on_card_crop_edited)
            tile.cropResetRequested.connect(self._on_tile_reset)
            tile.removeRequested.connect(self._remove_source)
            self.sources[path] = {"info": None, "thumb": None}
            self.tiles[path] = tile
            self._schedule_thumbnail(path)
            added += 1
        if added:
            self._schedule_tile_layout()
            self._update_counts()
            self._rebuild_assignments()
            self._append_log(f"{added} ویدیوی اصلی اضافه شد.")

    def _add_replacements(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "انتخاب کلیپ‌های جایگزین", "",
            "Video files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv *.ts);;All files (*.*)"
        )
        if self._side_by_side:
            # In side-by-side mode, replacements go to secondary list
            self._add_secondaries_from_paths(paths)
            return
        added = 0
        for path in paths:
            if not is_video_file(path) or path in self.replacements:
                continue
            self.replacements.append(path)
            item = QListWidgetItem(display_name(path, 42))
            item.setToolTip(path)
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.replacement_list.addItem(item)
            self._schedule_thumbnail(path)
            added += 1
        if added:
            for tile in self.tiles.values():
                tile.set_replacements(self.replacements)
            self._update_counts()
            self._rebuild_assignments()
            self._append_log(f"{added} کلیپ جایگزین اضافه شد.")

    def _add_secondaries(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "انتخاب ویدیوهای ثانویه", "",
            "Video files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv *.ts);;All files (*.*)"
        )
        self._add_secondaries_from_paths(paths)

    def _add_secondaries_from_paths(self, paths: list[str]) -> None:
        added = 0
        for path in paths:
            if not is_video_file(path) or path in self.secondaries:
                continue
            self.secondaries.append(path)
            item = QListWidgetItem(display_name(path, 42))
            item.setToolTip(path)
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.secondary_list.addItem(item)
            self._schedule_thumbnail(path)
            added += 1
        if added:
            self._update_counts()
            self._rebuild_assignments()
            self._append_log(f"{added} ویدیوی ثانویه اضافه شد.")

    def _remove_replacement(self) -> None:
        item = self.replacement_list.currentItem()
        if not item:
            return
        path = str(item.data(Qt.ItemDataRole.UserRole))
        self.replacements = [p for p in self.replacements if p != path]
        self.replacement_thumbs.pop(path, None)
        self.replacement_list.takeItem(self.replacement_list.row(item))
        for tile in self.tiles.values():
            tile.set_replacements(self.replacements, "" if tile.manual_assignment() == path else None)
        self._update_counts()
        self._rebuild_assignments()
        self._append_log(f"کلیپ جایگزین حذف شد: {path}")

    def _remove_secondary(self) -> None:
        item = self.secondary_list.currentItem()
        if not item:
            return
        path = str(item.data(Qt.ItemDataRole.UserRole))
        self.secondaries = [p for p in self.secondaries if p != path]
        self.secondary_thumbs.pop(path, None)
        self.secondary_list.takeItem(self.secondary_list.row(item))
        self._update_counts()
        self._rebuild_assignments()
        self._append_log(f"ویدیوی ثانویه حذف شد: {path}")

    def _on_side_by_side_toggled(self, checked: bool) -> None:
        self._side_by_side = checked
        self.secondary_group.setVisible(checked)
        self.crop_group_ref.setVisible(not checked)
        self.add_replacements_button.setText("＋ افزودن ویدیو ثانویه" if checked else "＋ افزودن کلیپ جایگزین")
        self._rebuild_assignments()
        if checked:
            self._append_log("حالت کنار هم فعال شد.")
        else:
            self._append_log("حالت جایگزینی فعال شد.")

    def _clear_sources(self) -> None:
        if not self.sources:
            return
        answer = QMessageBox.question(self, "پاک کردن ویدیوها", "همه ویدیوهای اصلی از پروژه حذف شوند؟")
        if answer != QMessageBox.StandardButton.Yes:
            return
        for tile in self.tiles.values():
            tile.setParent(None)
            tile.deleteLater()
        self.sources.clear()
        self.tiles.clear()
        self.planned_assignments.clear()
        self.planned_secondaries.clear()
        self._schedule_tile_layout()
        self._update_counts()
        self._append_log("فهرست ویدیوهای اصلی پاک شد.")

    def _remove_source(self, path: str) -> None:
        tile = self.tiles.pop(path, None)
        if tile:
            tile.setParent(None)
            tile.deleteLater()
        self.sources.pop(path, None)
        self.planned_assignments.pop(path, None)
        self.planned_secondaries.pop(path, None)
        self._schedule_tile_layout()
        self._update_counts()
        self._rebuild_assignments()

    # ─── Tile Layout ─────────────────────────────────────────

    def _schedule_tile_layout(self) -> None:
        while self.preview_grid.count():
            item = self.preview_grid.takeAt(0)
            widget = item.widget()
            if widget and widget not in self.tiles.values():
                widget.setParent(None)
        for index, path in enumerate(self.sources):
            tile = self.tiles.get(path)
            if tile:
                self.preview_grid.addWidget(tile, index // 3, index % 3)
        self.preview_grid.setAlignment(Qt.AlignmentFlag.AlignTop)

    # ─── Thumbnails ──────────────────────────────────────────

    def _schedule_thumbnail(self, path: str) -> None:
        task = ThumbnailTask(path)
        task.signals.loaded.connect(self._on_thumbnail_loaded)
        self.thumbnail_tasks.append(task)
        self.thumbnail_pool.start(task)

    def _on_thumbnail_loaded(self, path: str, info: object, image: object, error: str) -> None:
        self.thumbnail_tasks = [task for task in self.thumbnail_tasks if task.path != path]
        if error:
            self._append_log(f"پیش‌نمایش بارگذاری نشد: {display_name(path)} — {error}")
            return
        if path in self.sources:
            self.sources[path]["info"] = info
            self.sources[path]["thumb"] = image
            tile = self.tiles.get(path)
            if tile:
                tile.set_main_image(image)
        if path in self.replacements:
            self.replacement_thumbs[path] = image
            self._refresh_all_tile_assignments()
        if path in self.secondaries:
            self.secondary_thumbs[path] = image
            self._refresh_all_tile_assignments()
        self._update_counts()

    # ─── Crop Management ─────────────────────────────────────

    def _on_global_crop_changed(self, _value: float) -> None:
        self._global_crop = normalize_crop({key: spin.value() for key, spin in self.crop_spins.items()})
        for tile in self.tiles.values():
            if tile.apply_custom_crop() is None:
                tile.set_crop(self._global_crop)

    def _on_card_crop_edited(self, crop: dict[str, float]) -> None:
        self._global_crop = normalize_crop(crop)
        for spin_key, spin in self.crop_spins.items():
            spin.blockSignals(True)
            spin.setValue(self._global_crop[spin_key])
            spin.blockSignals(False)

    def _set_global_crop(self, height: float) -> None:
        self.crop_spins["x"].setValue(0.0)
        self.crop_spins["y"].setValue(31.7)
        self.crop_spins["width"].setValue(100.0)
        self.crop_spins["height"].setValue(height)
        self._on_global_crop_changed(height)

    def _reset_all_card_crops(self) -> None:
        for tile in self.tiles.values():
            tile.reset_custom_crop()
        self._append_log("همه کادرهای تخصصی بازنشانی شدند.")

    def _on_tile_reset(self) -> None:
        """Handler for individual tile crop reset (Ctrl+click on canvas)."""
        self._global_crop = normalize_crop({k: self.crop_spins[k].value() for k in self.crop_spins})

    # ─── Assignments ─────────────────────────────────────────

    def _on_manual_assignment_changed(self, source_path: str, replacement_path: str) -> None:
        self._rebuild_assignments()

    def _rebuild_assignments(self, *_args) -> None:
        mode = str(self.mode_combo.currentData()) if hasattr(self, "mode_combo") else "random"
        manual = {path: tile.manual_assignment() for path, tile in self.tiles.items()}
        mode_arg = "side_by_side" if self._side_by_side else mode

        self.planned_assignments = build_assignments(
            list(self.sources.keys()),
            self.replacements,
            self.secondaries if self._side_by_side else [],
            mode_arg,
            manual,
        )
        # Also build secondary assignments for side-by-side
        if self._side_by_side and self.secondaries:
            self.planned_secondaries = build_assignments(
                list(self.sources.keys()),
                self.secondaries,
                [],
                mode_arg,
                manual,
            )
        else:
            self.planned_secondaries = {}
        self._refresh_all_tile_assignments()

    def _refresh_all_tile_assignments(self) -> None:
        for source_path, tile in self.tiles.items():
            if self._side_by_side:
                secondary = self.planned_secondaries.get(source_path, "")
                tile.set_planned_assignment(secondary, self.secondary_thumbs.get(secondary))
            else:
                replacement = self.planned_assignments.get(source_path, "")
                tile.set_planned_assignment(replacement, self.replacement_thumbs.get(replacement))

    # ─── Counts ──────────────────────────────────────────────

    def _update_counts(self) -> None:
        self.source_count_label.setText(f"{len(self.sources)} ویدیوی اصلی")
        self.replacement_count_label.setText(f"{len(self.replacements)} کلیپ جایگزین")
        self.secondary_count_label.setText(f"{len(self.secondaries)} ویدیو ثانویه")
        self.preview_count_label.setText(f"{len(self.sources)} پیش‌نمایش")

    # ─── Output Folder ───────────────────────────────────────

    def _choose_output_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "انتخاب پوشه خروجی", self.output_folder_edit.text())
        if folder:
            self.output_folder_edit.setText(folder)

    # ─── Resolution ──────────────────────────────────────────

    def _on_resolution_changed(self, _index: int) -> None:
        value = self.resolution_combo.currentData()
        if value == "custom":
            return
        width, height = (int(part) for part in str(value).split("x"))
        self._setting_resolution = True
        self.output_width_spin.setValue(width)
        self.output_height_spin.setValue(height)
        self._setting_resolution = False

    # ─── Settings ────────────────────────────────────────────

    def _settings(self) -> dict[str, Any]:
        preset, crf = self.quality_combo.currentData()
        return {
            "output_width": self.output_width_spin.value(),
            "output_height": self.output_height_spin.value(),
            "fps": self.fps_spin.value(),
            "preset": preset,
            "crf": crf,
            "crop": self._global_crop,
            "mode": "side_by_side" if self._side_by_side else str(self.mode_combo.currentData()),
        }

    # ─── Export ──────────────────────────────────────────────

    def _start_export(self) -> None:
        if not self.sources:
            QMessageBox.warning(self, "ویدیویی وجود ندارد", "ابتدا ویدیوهای اصلی را اضافه کنید.")
            return
        if not self._side_by_side and not self.replacements:
            QMessageBox.warning(self, "کلیپ جایگزین وجود ندارد", "ابتدا حداقل یک کلیپ جایگزین اضافه کنید.")
            return
        if self._side_by_side and not self.secondaries:
            QMessageBox.warning(self, "ویدیوی ثانویه وجود ندارد", "ابتدا حداقل یک ویدیوی ثانویه اضافه کنید.")
            return

        if self._side_by_side:
            missing = [p for p in self.planned_secondaries.values() if not p]
        else:
            missing = [path for path, replacement in self.planned_assignments.items() if not replacement]
        if missing:
            QMessageBox.warning(
                self,
                "تخصیص ناقص",
                "برای همه ویدیوها کلیپ جایگزین انتخاب نشده است.\n"
                "در حالت دستی، برای هر کارت یک کلیپ انتخاب کنید یا حالت ترکیبی/تصادفی را برگزینید.",
            )
            return

        output_folder = self.output_folder_edit.text().strip()
        if not output_folder:
            QMessageBox.warning(self, "مسیر خروجی", "پوشه ذخیره خروجی را انتخاب کنید.")
            return
        try:
            ffmpeg_path = ffmpeg_executable()
        except Exception as exc:
            QMessageBox.critical(self, "FFmpeg پیدا نشد", str(exc))
            return

        jobs = []
        reserved_outputs: set[str] = set()
        try:
            for source_path in self.sources:
                info = self.sources[source_path]["info"]
                if not isinstance(info, VideoInfo):
                    info = probe_video(source_path)

                tile = self.tiles.get(source_path)
                custom_crop = tile.apply_custom_crop() if tile else None
                crop_to_use = custom_crop if custom_crop is not None else self._global_crop

                if self._side_by_side:
                    secondary_path = self.planned_secondaries.get(source_path, "")
                    output = safe_output_path(output_folder, source_path, reserved_outputs)
                    job_settings = dict(self._settings())
                    job_settings["crop"] = normalize_crop(crop_to_use)
                    jobs.append({
                        "source": source_path,
                        "replacement": secondary_path,
                        "output": output,
                        "info": info,
                        "settings": job_settings,
                    })
                else:
                    replacement = self.planned_assignments[source_path]
                    output = safe_output_path(output_folder, source_path, reserved_outputs)
                    job_settings = dict(self._settings())
                    job_settings["crop"] = normalize_crop(crop_to_use)
                    job_settings["mode"] = "overlay"
                    jobs.append({
                        "source": source_path,
                        "replacement": replacement,
                        "output": output,
                        "info": info,
                        "settings": job_settings,
                    })
        except Exception as exc:
            QMessageBox.critical(self, "آماده‌سازی ناموفق", str(exc))
            return

        self.progress_bar.setValue(0)
        self.progress_label.setText("در حال آماده‌سازی خروجی‌ها…")
        self.export_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        mode_label = "کنار هم" if self._side_by_side else "جایگزینی"
        self._append_log(f"شروع خروجی‌گیری {len(jobs)} ویدیو ({mode_label}) در: {output_folder}")
        self.worker = ExportWorker(jobs, ffmpeg_path, self._settings())
        self.worker.progress.connect(self._on_export_progress)
        self.worker.log.connect(self._append_log)
        self.worker.completed.connect(self._on_export_completed)
        self.worker.start()

    def _on_export_progress(self, index: int, total: int, source: str, percent: float) -> None:
        overall = int(((index + percent / 100.0) / max(total, 1)) * 100)
        self.progress_bar.setValue(max(0, min(100, overall)))
        self.progress_label.setText(
            f"فایل {min(index + 1, total)} از {total}: {display_name(source, 36)} — {percent:.0f}٪"
        )

    def _on_export_completed(self, success: bool, message: str) -> None:
        self.export_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if success:
            self.progress_bar.setValue(100)
            self.progress_label.setText("تمام شد؛ همه خروجی‌ها ذخیره شدند.")
            QMessageBox.information(self, "خروجی‌گیری کامل شد", message)
        else:
            self.progress_label.setText("عملیات پایان یافت؛ گزارش را بررسی کنید.")
            QMessageBox.warning(self, "گزارش خروجی‌گیری", message)

    def _cancel_export(self) -> None:
        if self.worker and self.worker.isRunning():
            self.cancel_button.setEnabled(False)
            self.progress_label.setText("درخواست لغو ارسال شد…")
            self.worker.cancel()

    # ─── Logging ─────────────────────────────────────────────

    def _append_log(self, message: str) -> None:
        self.log_view.appendPlainText(message)

    # ─── Save / Load Project ─────────────────────────────────

    def _save_project(self) -> None:
        path = self.project_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "ذخیره پروژه", "batch_project.bvsproj",
                "Batch Video Studio (*.bvsproj)"
            )
            if not path:
                return
        manual = {source: tile.manual_assignment() for source, tile in self.tiles.items()}
        card_crops = {}
        for source, tile in self.tiles.items():
            custom = tile.apply_custom_crop()
            if custom is not None:
                card_crops[source] = custom
        payload = {
            "app_version": "1.2.0",
            "sources": list(self.sources.keys()),
            "replacements": list(self.replacements),
            "secondaries": list(self.secondaries),
            "manual_assignments": manual,
            "planned_assignments": self.planned_assignments,
            "planned_secondaries": self.planned_secondaries,
            "mode": self.mode_combo.currentData(),
            "crop": self._global_crop,
            "card_crops": card_crops,
            "side_by_side": self._side_by_side,
            "output_folder": self.output_folder_edit.text(),
            "output_width": self.output_width_spin.value(),
            "output_height": self.output_height_spin.value(),
            "fps": self.fps_spin.value(),
            "quality_index": self.quality_combo.currentIndex(),
            "resolution_index": self.resolution_combo.currentIndex(),
        }
        try:
            Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self.project_path = path
            self._append_log(f"پروژه ذخیره شد: {path}")
        except Exception as exc:
            QMessageBox.critical(self, "ذخیره پروژه ناموفق", str(exc))

    def _load_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "باز کردن پروژه", "", "Batch Video Studio (*.bvsproj);;JSON (*.json)"
        )
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:
            QMessageBox.critical(self, "پروژه قابل خواندن نیست", str(exc))
            return
        self._clear_state_for_load()

        for replacement in payload.get("replacements", []):
            if Path(replacement).is_file() and is_video_file(replacement):
                self.replacements.append(replacement)
                item = QListWidgetItem(display_name(replacement, 42))
                item.setToolTip(replacement)
                item.setData(Qt.ItemDataRole.UserRole, replacement)
                self.replacement_list.addItem(item)
                self._schedule_thumbnail(replacement)

        for secondary in payload.get("secondaries", []):
            if Path(secondary).is_file() and is_video_file(secondary):
                self.secondaries.append(secondary)
                item = QListWidgetItem(display_name(secondary, 42))
                item.setToolTip(secondary)
                item.setData(Qt.ItemDataRole.UserRole, secondary)
                self.secondary_list.addItem(item)
                self._schedule_thumbnail(secondary)

        if payload.get("side_by_side", False) and self.secondaries:
            self._side_by_side = True
            self.side_by_side_checkbox.setChecked(True)
            self.secondary_group.setVisible(True)
            self.crop_group_ref.setVisible(False)

        manual_assignments = payload.get("manual_assignments", {})
        card_crops = payload.get("card_crops", {})
        for source in payload.get("sources", []):
            if Path(source).is_file() and is_video_file(source):
                tile = PreviewTile(source)
                tile.set_replacements(self.replacements)
                if source in card_crops:
                    tile._custom_crop = dict(card_crops[source])
                else:
                    tile.set_crop(self._global_crop)
                tile.assignmentChanged.connect(self._on_manual_assignment_changed)
                tile.cropEdited.connect(self._on_card_crop_edited)
                tile.cropResetRequested.connect(self.cropResetRequested.emit)
                tile.removeRequested.connect(self._remove_source)
                self.sources[source] = {"info": None, "thumb": None}
                self.tiles[source] = tile
                self._schedule_thumbnail(source)

        crop = payload.get("crop", {})
        for key, spin in self.crop_spins.items():
            if key in crop:
                spin.setValue(float(crop[key]))
        self._global_crop = normalize_crop({k: self.crop_spins[k].value() for k in self.crop_spins})

        mode_index = self.mode_combo.findData(payload.get("mode", "random"))
        if mode_index >= 0:
            self.mode_combo.setCurrentIndex(mode_index)

        self.output_folder_edit.setText(payload.get("output_folder", self.output_folder_edit.text()))
        saved_width = int(payload.get("output_width", 1080))
        saved_height = int(payload.get("output_height", 1920))
        saved_resolution = f"{saved_width}x{saved_height}"
        saved_resolution_index = self.resolution_combo.findData(saved_resolution)
        if saved_resolution_index < 0:
            saved_resolution_index = self.resolution_combo.findData("custom")
        self.resolution_combo.setCurrentIndex(max(0, saved_resolution_index))
        self.output_width_spin.setValue(saved_width)
        self.output_height_spin.setValue(saved_height)
        self.fps_spin.setValue(int(payload.get("fps", 30)))
        self.quality_combo.setCurrentIndex(max(0, min(self.quality_combo.count() - 1, int(payload.get("quality_index", 0)))))
        self.project_path = path
        self._schedule_tile_layout()
        self._update_counts()
        self._rebuild_assignments()

        saved_plan = payload.get("planned_assignments", {})
        for source, replacement in saved_plan.items():
            if source in self.sources and replacement in self.replacements:
                self.planned_assignments[source] = replacement
        saved_sec = payload.get("planned_secondaries", {})
        for source, secondary in saved_sec.items():
            if source in self.sources and secondary in self.secondaries:
                self.planned_secondaries[source] = secondary
        self._refresh_all_tile_assignments()
        self._append_log(f"پروژه بارگذاری شد: {path}")

    def _clear_state_for_load(self) -> None:
        for tile in self.tiles.values():
            tile.setParent(None)
            tile.deleteLater()
        self.sources.clear()
        self.tiles.clear()
        self.replacements.clear()
        self.secondaries.clear()
        self.replacement_thumbs.clear()
        self.secondary_thumbs.clear()
        self.planned_assignments.clear()
        self.planned_secondaries.clear()
        self.replacement_list.clear()
        self.secondary_list.clear()
        self._schedule_tile_layout()

    # ─── Drag & Drop ─────────────────────────────────────────

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        dropped = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        added = 0
        for path in dropped:
            if not Path(path).is_file() or not is_video_file(path) or path in self.sources:
                continue
            tile = PreviewTile(path)
            tile.set_replacements(self.replacements)
            tile.set_crop(self._global_crop)
            tile.canvas._global_crop = dict(self._global_crop)
            tile.assignmentChanged.connect(self._on_manual_assignment_changed)
            tile.cropEdited.connect(self._on_card_crop_edited)
            tile.cropResetRequested.connect(self._on_tile_reset)
            tile.removeRequested.connect(self._remove_source)
            self.sources[path] = {"info": None, "thumb": None}
            self.tiles[path] = tile
            self._schedule_thumbnail(path)
            added += 1
        if added:
            self._schedule_tile_layout()
            self._update_counts()
            self._rebuild_assignments()
            self._append_log(f"{added} ویدیو از طریق کشیدن و رها کردن اضافه شد.")
        event.acceptProposedAction()

    # ─── Close Event ─────────────────────────────────────────

    def closeEvent(self, event) -> None:
        if self.worker and self.worker.isRunning():
            answer = QMessageBox.question(
                self,
                "خروج از برنامه",
                "خروجی‌گیری در حال انجام است. لغو و خروج انجام شود؟",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.worker.cancel()
            self.worker.wait()
        event.accept()
