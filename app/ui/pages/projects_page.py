"""Complete Project Management page: Create, Open, Save, Save As, Rename, Duplicate, Delete, Versions & Import/Export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import get_projects_dir
from app.ui.app_state import AppState
from app.ui.widgets.image_gallery import ImageGalleryWidget


class ProjectsPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self.state.project_changed.connect(self._sync_project_ui)
        self.state.images_changed.connect(self._sync_gallery)
        self._sync_project_ui()
        self._sync_gallery()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Projects & Image Workspace")
        t.setObjectName("PageTitle")
        s = QLabel("Full project lifecycle with Autosave, Save As, Duplicate, Version Restore, and portable .aisproj Import/Export.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        for label, obj_name, handler in [
            ("+ New", "PrimaryButton", self._create_project),
            ("Save", "SuccessButton", self._save_project),
            ("Save As...", "", self._save_as_project),
            ("Rename", "", self._rename_project),
            ("Duplicate", "", self._duplicate_project),
            ("Import .aisproj", "", self._import_archive),
            ("Export .aisproj", "", self._export_archive),
            ("Clear", "", self._clear_project),
            ("Delete", "DangerButton", self._delete_project),
        ]:
            btn = QPushButton(label)
            if obj_name:
                btn.setObjectName(obj_name)
            btn.clicked.connect(handler)
            hdr.addWidget(btn)
        root.addLayout(hdr)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left column
        left_widget = QWidget()
        left_lay = QVBoxLayout(left_widget)
        left_lay.setContentsMargins(0, 0, 8, 0)
        left_lay.setSpacing(10)

        # Saved Projects
        proj_card = QFrame()
        proj_card.setObjectName("Card")
        pl = QVBoxLayout(proj_card)
        pl.setContentsMargins(12, 12, 12, 12)
        pl.setSpacing(6)
        pl_lbl = QLabel("Saved Projects (Autosaves every 60s)")
        pl_lbl.setObjectName("SectionHeader")
        pl.addWidget(pl_lbl)

        self.project_list = QListWidget()
        self.project_list.setMinimumHeight(130)
        self.project_list.itemClicked.connect(self._on_project_clicked)
        pl.addWidget(self.project_list, 1)
        left_lay.addWidget(proj_card, 1)

        # Active Folders
        cfg_card = QFrame()
        cfg_card.setObjectName("Card")
        cl = QVBoxLayout(cfg_card)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(8)
        cl_lbl = QLabel("Project Folders")
        cl_lbl.setObjectName("SectionHeader")
        cl.addWidget(cl_lbl)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Project Name")
        cl.addWidget(self.name_edit)

        src_row = QHBoxLayout()
        self.src_edit = QLineEdit()
        self.src_edit.setPlaceholderText("Source image folder...")
        src_browse = QPushButton("Browse...")
        src_browse.clicked.connect(self._browse_source_folder)
        src_row.addWidget(self.src_edit, 1)
        src_row.addWidget(src_browse)
        cl.addLayout(src_row)

        self.nested_chk = QCheckBox("Include nested subfolders")
        cl.addWidget(self.nested_chk)

        imp_btn = QPushButton("Import / Rescan Source Folder")
        imp_btn.setObjectName("PrimaryButton")
        imp_btn.clicked.connect(self._import_folder)
        cl.addWidget(imp_btn)

        out_row = QHBoxLayout()
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("Output folder...")
        out_browse = QPushButton("Browse...")
        out_browse.clicked.connect(self._browse_output_folder)
        out_row.addWidget(self.out_edit, 1)
        out_row.addWidget(out_browse)
        cl.addLayout(out_row)
        left_lay.addWidget(cfg_card)

        # Version Snapshots & Restore
        ver_card = QFrame()
        ver_card.setObjectName("Card")
        vl = QVBoxLayout(ver_card)
        vl.setContentsMargins(12, 10, 12, 10)
        vl.setSpacing(6)
        vl_lbl = QLabel("Version Snapshots & Recovery")
        vl_lbl.setObjectName("SectionHeader")
        vl.addWidget(vl_lbl)

        self.ver_combo = QComboBox()
        vl.addWidget(self.ver_combo)

        v_btns = QHBoxLayout()
        snap_btn = QPushButton("+ Save Snapshot")
        snap_btn.clicked.connect(self._save_snapshot)
        rest_btn = QPushButton("Restore Selected")
        rest_btn.clicked.connect(self._restore_snapshot)
        v_btns.addWidget(snap_btn)
        v_btns.addWidget(rest_btn)
        vl.addLayout(v_btns)
        left_lay.addWidget(ver_card)

        splitter.addWidget(left_widget)

        # Right column: Thumbnail Gallery
        self.gallery = ImageGalleryWidget()
        self.gallery.current_image_changed.connect(self.state.set_current_preview_image)
        splitter.addWidget(self.gallery)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, 1)

    def _sync_project_ui(self) -> None:
        p = self.state.project
        self.name_edit.setText(p.name)
        self.src_edit.setText(p.source_folder)
        self.out_edit.setText(p.output_folder)
        self.nested_chk.setChecked(p.include_subfolders)

        self.project_list.blockSignals(True)
        self.project_list.clear()
        for proj in self.state.db.list_projects(limit=100):
            item = QListWidgetItem(f"{proj.name}  ({proj.total_images} imgs · {proj.completed_images} done)")
            item.setData(Qt.ItemDataRole.UserRole, proj.id)
            self.project_list.addItem(item)
            if proj.id == p.id:
                self.project_list.setCurrentItem(item)
        self.project_list.blockSignals(False)

        self._refresh_versions()

    def _refresh_versions(self) -> None:
        self.ver_combo.clear()
        if self.state.project.id is None:
            return
        versions = self.state.db.list_project_versions(self.state.project.id)
        if not versions:
            self.ver_combo.addItem("No snapshots saved yet", None)
            return
        for v in versions:
            self.ver_combo.addItem(f"{v['label']}  ({v['created_at']})", v["id"])

    def _sync_gallery(self) -> None:
        self.gallery.set_images(self.state.images)

    def _on_project_clicked(self, item: QListWidgetItem) -> None:
        pid = item.data(Qt.ItemDataRole.UserRole)
        if pid != self.state.project.id:
            self.state.load_project(pid)

    def _create_project(self) -> None:
        name, ok = QInputDialog.getText(self, "New Project", "Project Name:")
        if ok and name.strip():
            self.state.create_new_project(name=name.strip(), output_folder=self.state.db.get_setting("last_output_folder", ""))

    def _save_project(self) -> None:
        self.state.project.name = self.name_edit.text().strip() or "Untitled Project"
        self.state.project.source_folder = self.src_edit.text().strip()
        self.state.project.output_folder = self.out_edit.text().strip()
        self.state.project.include_subfolders = self.nested_chk.isChecked()
        self.state.pipeline.export.output_folder = self.state.project.output_folder
        self.state.save_current_project()
        QMessageBox.information(self, "Project Saved", f"Saved '{self.state.project.name}'.")

    def _save_as_project(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Project As", "New Project Name:", text=f"{self.state.project.name} v2")
        if ok and name.strip():
            self.state.save_project_as(name.strip())

    def _rename_project(self) -> None:
        name, ok = QInputDialog.getText(self, "Rename Project", "New Name:", text=self.state.project.name)
        if ok and name.strip():
            self.state.rename_current_project(name.strip())

    def _duplicate_project(self) -> None:
        dup = self.state.duplicate_current_project()
        if dup:
            QMessageBox.information(self, "Project Duplicated", f"Created duplicate project '{dup.name}'.")

    def _save_snapshot(self) -> None:
        label, ok = QInputDialog.getText(self, "Save Version Snapshot", "Snapshot Label:", text="Before Edit")
        if ok and label.strip():
            self.state.snapshot_project_version(label.strip())
            self._refresh_versions()

    def _restore_snapshot(self) -> None:
        vid = self.ver_combo.currentData()
        if vid is None:
            return
        if self.state.restore_project_version(int(vid)):
            QMessageBox.information(self, "Version Restored", "Project pipeline settings restored from snapshot.")

    def _export_archive(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self, "Export Portable Project Archive", str(get_projects_dir() / f"{self.state.project.name}.aisproj"), "AI Studio Project (*.aisproj)"
        )
        if not dest:
            return
        try:
            out = self.state.export_project_file(dest, include_images=True)
            QMessageBox.information(self, "Project Exported", f"Exported portable project archive to:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", str(exc))

    def _import_archive(self) -> None:
        src, _ = QFileDialog.getOpenFileName(
            self, "Import Project Archive", str(get_projects_dir()), "AI Studio Project (*.aisproj)"
        )
        if not src:
            return
        try:
            proj = self.state.import_project_file(src)
            QMessageBox.information(self, "Project Imported", f"Imported '{proj.name}' with {len(self.state.images)} image(s).")
        except Exception as exc:
            QMessageBox.critical(self, "Import Failed", str(exc))

    def _clear_project(self) -> None:
        if QMessageBox.question(self, "Clear Project", "Clear imported images and reset settings? (Originals on disk stay safe.)") == QMessageBox.StandardButton.Yes:
            self.state.clear_current_project()

    def _delete_project(self) -> None:
        p = self.state.project
        if p.id is None:
            return
        if QMessageBox.warning(self, "Delete Project", f"Permanently delete project '{p.name}'?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.state.delete_project(p.id)

    def _browse_source_folder(self) -> None:
        start = self.src_edit.text().strip() or self.state.db.get_setting("last_source_folder", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Select Source Image Folder", start)
        if folder:
            self.src_edit.setText(folder)
            self._import_folder()

    def _browse_output_folder(self) -> None:
        start = self.out_edit.text().strip() or self.state.db.get_setting("last_output_folder", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder", start)
        if folder:
            self.out_edit.setText(folder)
            self.state.set_output_folder(folder)

    def _import_folder(self) -> None:
        folder = self.src_edit.text().strip()
        if not folder or not Path(folder).exists():
            QMessageBox.warning(self, "Invalid Folder", "Please choose a valid folder.")
            return
        items, skipped = self.state.import_source_folder(folder, self.nested_chk.isChecked())
        msg = f"Imported {len(items)} image(s)."
        if skipped:
            msg += f"\nSkipped {len(skipped)} unsupported/corrupted file(s)."
        QMessageBox.information(self, "Folder Imported", msg)
