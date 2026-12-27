"""Dedicated AI Model Manager page: Installed models, compatibility, licenses, confirmed downloads & memory unload."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.ai.model_manager import get_model_manager
from app.config import get_models_dir, save_storage_preferences
from app.core.hardware import detect_hardware, get_disk_free_gb
from app.ui.app_state import AppState


class ModelManagerPage(QWidget):
    """Full AI Model lifecycle manager with explicit user download confirmation and license visibility."""

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("AI Model Manager")
        t.setObjectName("PageTitle")
        s = QLabel("Manage local AI ONNX weights, check GPU/CPU compatibility, review licenses, and free GPU/RAM caches.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        self.disk_badge = QLabel("")
        self.disk_badge.setObjectName("BadgeAccent")
        hdr.addWidget(self.disk_badge)
        root.addLayout(hdr)

        # Storage directory bar
        dir_card = QFrame()
        dir_card.setObjectName("Card")
        dl = QHBoxLayout(dir_card)
        dl.setContentsMargins(14, 10, 14, 10)
        self.dir_lbl = QLabel("")
        self.dir_lbl.setWordWrap(True)
        dl.addWidget(self.dir_lbl, 1)

        ch_dir_btn = QPushButton("Change Models Folder...")
        ch_dir_btn.clicked.connect(self._change_models_dir)
        unload_all_btn = QPushButton("🧹 Unload All Models (Free RAM/VRAM)")
        unload_all_btn.clicked.connect(self._unload_all)
        dl.addWidget(ch_dir_btn)
        dl.addWidget(unload_all_btn)
        root.addWidget(dir_card)

        # Model Table
        tbl_card = QFrame()
        tbl_card.setObjectName("Card")
        tl = QVBoxLayout(tbl_card)
        tl.setContentsMargins(12, 12, 12, 12)
        tl.setSpacing(10)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Model ID", "Name", "Category", "Version", "Size", "License", "Compatibility", "Status"]
        )
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (0, 2, 3, 4, 5, 6, 7):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.currentCellChanged.connect(self._on_row_selected)
        tl.addWidget(self.table, 1)

        self.detail_lbl = QLabel("Select a model to inspect description, license terms, and storage path.")
        self.detail_lbl.setObjectName("MutedLabel")
        self.detail_lbl.setWordWrap(True)
        tl.addWidget(self.detail_lbl)

        self.dl_bar = QProgressBar()
        self.dl_bar.setVisible(False)
        tl.addWidget(self.dl_bar)

        btns = QHBoxLayout()
        self.dl_btn = QPushButton("⬇  Download Selected Model")
        self.dl_btn.setObjectName("PrimaryButton")
        self.dl_btn.clicked.connect(self._download_selected)

        inst_btn = QPushButton("📂  Install Local .onnx File...")
        inst_btn.clicked.connect(self._install_local)

        load_btn = QPushButton("⚡  Preload into Memory")
        load_btn.clicked.connect(self._preload_selected)

        rem_btn = QPushButton("🗑  Remove Downloaded Model")
        rem_btn.setObjectName("DangerButton")
        rem_btn.clicked.connect(self._remove_selected)

        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self.refresh)

        for b in (self.dl_btn, inst_btn, load_btn, rem_btn, ref_btn):
            btns.addWidget(b)
        btns.addStretch()
        tl.addLayout(btns)
        root.addWidget(tbl_card, 1)

    def refresh(self) -> None:
        mm = get_model_manager()
        mdir = get_models_dir()
        free_gb = get_disk_free_gb(mdir)
        hw = detect_hardware()
        self.dir_lbl.setText(f"Models Directory: {mdir}")
        self.disk_badge.setText(f"Free Disk: {free_gb:.1f} GB  •  {hw.acceleration_label}")

        self._rows = mm.get_model_status_list()
        self.table.setRowCount(len(self._rows))
        for r, info in enumerate(self._rows):
            status = "Loaded in RAM/GPU" if info["loaded"] else ("Installed (Ready)" if info["installed"] else "Not Installed")
            vals = [
                str(info["model_id"]),
                str(info["name"]),
                str(info["category"]).title(),
                str(info["version"]),
                f"{info['size_mb']:.1f} MB",
                str(info["license"]),
                str(info["compatibility_text"]),
                status,
            ]
            for c, v in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(v))

    def _selected_info(self) -> Optional[dict]:
        row = self.table.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def _on_row_selected(self, row: int, _c, _pr, _pc) -> None:
        if 0 <= row < len(self._rows):
            info = self._rows[row]
            self.detail_lbl.setText(
                f"{info['description']}  |  License: {info['license']} ({info['license_note']})  |  "
                f"Path: {info['path'] or 'Not downloaded'}"
            )

    def _download_selected(self) -> None:
        info = self._selected_info()
        if not info:
            QMessageBox.information(self, "Select Model", "Select a model row first.")
            return
        mid = str(info["model_id"])
        mm = get_model_manager()
        ok_space, free_gb, req_gb = mm.check_disk_space(mid)
        if not ok_space:
            QMessageBox.critical(
                self, "Insufficient Disk Space", f"Only {free_gb:.2f} GB free; need at least {req_gb:.2f} GB."
            )
            return

        # Mandatory explicit user confirmation before downloading large weights
        reply = QMessageBox.question(
            self,
            "Confirm AI Model Download",
            f"Download '{info['name']}' (~{info['size_mb']:.1f} MB)?\n\n"
            f"License: {info['license']} — {info['license_note']}\n"
            f"Destination: {get_models_dir()}\n"
            f"Available disk space: {free_gb:.1f} GB",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.dl_btn.setEnabled(False)
        self.dl_bar.setVisible(True)
        self.dl_bar.setValue(0)

        def _work(prog, cancel):
            dest = mm.download_model(
                mid,
                progress_cb=lambda cur, tot: prog(int(round(cur * 100 / max(1, tot))), f"Downloading {mid}..."),
                cancel_event=cancel,
            )
            return str(dest)

        def _done(dest):
            self.dl_btn.setEnabled(True)
            self.dl_bar.setVisible(False)
            self.refresh()
            QMessageBox.information(self, "Model Installed", f"Successfully installed model to:\n{dest}")

        def _err(err):
            self.dl_btn.setEnabled(True)
            self.dl_bar.setVisible(False)
            QMessageBox.warning(self, "Download Failed", f"Could not download model:\n{err}")

        self.state.job_queue.submit(f"Download {mid}", "Model Manager", _work, on_complete=_done, on_error=_err)

    def _install_local(self) -> None:
        info = self._selected_info()
        target_id = str(info["model_id"]) if info else None
        path, _ = QFileDialog.getOpenFileName(self, "Select Local ONNX Model File", str(Path.home()), "ONNX Model (*.onnx)")
        if not path:
            return
        try:
            dest = get_model_manager().install_local_model(path, target_model_id=target_id)
            self.refresh()
            QMessageBox.information(self, "Model Installed", f"Installed local model to:\n{dest}")
        except Exception as exc:
            QMessageBox.critical(self, "Install Error", str(exc))

    def _preload_selected(self) -> None:
        info = self._selected_info()
        if not info or not info["installed"]:
            QMessageBox.information(self, "Not Installed", "Download or install the model first.")
            return
        mid = str(info["model_id"])

        def _work(prog, _cancel):
            prog(40, f"Loading {mid} into ONNX Runtime...")
            sess = get_model_manager().get_onnx_session(mid, use_gpu=True)
            if sess is None:
                raise RuntimeError("Failed to initialize ONNX session.")
            return mid

        self.state.job_queue.submit(
            f"Preload {mid}",
            "Model Manager",
            _work,
            on_complete=lambda _m: self.refresh(),
            on_error=lambda e: QMessageBox.critical(self, "Load Error", e),
        )

    def _remove_selected(self) -> None:
        info = self._selected_info()
        if not info:
            return
        mid = str(info["model_id"])
        if info["bundled"]:
            QMessageBox.information(self, "Bundled Model", "u2netp is bundled with the app and cannot be deleted from app assets.")
            return
        if QMessageBox.question(self, "Remove Model", f"Delete downloaded weights for '{info['name']}'?") != QMessageBox.StandardButton.Yes:
            return
        removed = get_model_manager().remove_model(mid)
        self.refresh()
        if not removed:
            QMessageBox.information(self, "Not Found", "No user-downloaded file found to remove.")

    def _unload_all(self) -> None:
        get_model_manager().unload_all()
        self.refresh()
        QMessageBox.information(self, "Memory Released", "All cached AI model sessions unloaded from RAM/VRAM.")

    def _change_models_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Custom AI Models Directory", str(get_models_dir()))
        if folder:
            save_storage_preferences(custom_models_dir=folder)
            self.refresh()
            QMessageBox.information(self, "Models Folder Updated", f"AI models will now be stored in:\n{folder}")
