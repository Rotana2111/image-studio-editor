"""Settings page: Hardware Telemetry, Fast/Balanced/High-Quality Mode, Storage Paths, Generative Backend & Logs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.ai.generative_engine import (
    GenerativeBackendConfig,
    get_generative_engine,
    load_generative_config,
    save_generative_config,
)
from app.ai.model_manager import get_model_manager
from app.config import (
    PERFORMANCE_MODES,
    get_app_data_dir,
    get_models_dir,
    save_storage_preferences,
)
from app.core.hardware import detect_hardware, get_disk_free_gb, release_memory
from app.core.logging_utils import get_memory_log_handler
from app.ui.app_state import AppState


class SettingsPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self._load_settings()
        self._attach_log_stream()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        t = QLabel("Settings & Performance")
        t.setObjectName("PageTitle")
        s = QLabel("Configure GPU/CPU performance modes, storage locations, generative AI backends, and live diagnostics.")
        s.setObjectName("PageSubtitle")
        root.addWidget(t)
        root.addWidget(s)

        # 1. Hardware Telemetry
        hw_grp = QGroupBox("Detected Hardware & Auto-Recommendation")
        hw_form = QFormLayout(hw_grp)
        self.hw_cpu = QLabel()
        self.hw_ram = QLabel()
        self.hw_gpu = QLabel()
        self.hw_ort = QLabel()
        self.hw_rec = QLabel()
        hw_form.addRow("CPU:", self.hw_cpu)
        hw_form.addRow("System RAM:", self.hw_ram)
        hw_form.addRow("NVIDIA / GPU:", self.hw_gpu)
        hw_form.addRow("ONNX Providers:", self.hw_ort)
        hw_form.addRow("Recommended Mode:", self.hw_rec)

        hw_btns = QHBoxLayout()
        rescan_btn = QPushButton("Re-Scan Hardware")
        rescan_btn.clicked.connect(self._refresh_hardware)
        free_mem_btn = QPushButton("🧹 Free Unused RAM / VRAM")
        free_mem_btn.clicked.connect(self._free_memory)
        hw_btns.addWidget(rescan_btn)
        hw_btns.addWidget(free_mem_btn)
        hw_btns.addStretch()
        hw_form.addRow("", hw_btns)
        root.addWidget(hw_grp)

        # 2. Performance Modes & Concurrency
        perf_grp = QGroupBox("Performance Mode & Parallel Workers")
        pf = QFormLayout(perf_grp)

        self.mode_combo = QComboBox()
        for key, info in PERFORMANCE_MODES.items():
            self.mode_combo.addItem(f"{info['label']} — {info['description']}", key)
        pf.addRow("Quality / Speed Mode:", self.mode_combo)

        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(0, 16)
        self.workers_spin.setSpecialValueText("Auto (Hardware Recommended)")
        pf.addRow("Parallel Workers:", self.workers_spin)

        self.chunk_spin = QSpinBox()
        self.chunk_spin.setRange(4, 200)
        self.chunk_spin.setSuffix(" images / batch chunk")
        pf.addRow("Memory Chunk Size:", self.chunk_spin)

        save_perf = QPushButton("Save Performance Settings")
        save_perf.setObjectName("PrimaryButton")
        save_perf.clicked.connect(self._save_performance)
        pf.addRow("", save_perf)
        root.addWidget(perf_grp)

        # 3. Generative AI Backend (Local SD WebUI / Diffusers / External API)
        gen_grp = QGroupBox("Generative AI Backend (Text-to-Image & Prompt Img2Img)")
        gf = QFormLayout(gen_grp)

        self.gen_backend_combo = QComboBox()
        self.gen_backend_combo.addItem("Auto-Detect Connected Backend", "auto")
        self.gen_backend_combo.addItem("Local Stable Diffusion WebUI (Automatic1111 --api)", "a1111")
        self.gen_backend_combo.addItem("Local Diffusers Checkpoint Folder", "diffusers")
        self.gen_backend_combo.addItem("OpenAI-Compatible Image API", "openai_compat")
        gf.addRow("Backend:", self.gen_backend_combo)

        self.sd_url_edit = QLineEdit()
        self.sd_url_edit.setPlaceholderText("http://127.0.0.1:7860")
        gf.addRow("Local SD WebUI URL:", self.sd_url_edit)

        self.api_url_edit = QLineEdit()
        self.api_url_edit.setPlaceholderText("Optional: https://api.openai.com/v1")
        gf.addRow("API Base URL:", self.api_url_edit)

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Stored locally only (never committed to Git)")
        gf.addRow("API Key:", self.api_key_edit)

        self.api_model_edit = QLineEdit()
        self.api_model_edit.setPlaceholderText("dall-e-3 / gpt-image-1")
        gf.addRow("API Model:", self.api_model_edit)

        gen_btns = QHBoxLayout()
        save_gen = QPushButton("Save & Test Generative Backend")
        save_gen.setObjectName("PrimaryButton")
        save_gen.clicked.connect(self._save_gen_backend)
        gen_btns.addWidget(save_gen)
        gen_btns.addStretch()
        gf.addRow("", gen_btns)
        root.addWidget(gen_grp)

        # 4. Storage Locations (AIImageStudio/ Workspace)
        st_grp = QGroupBox("Workspace & Model Storage Directories")
        sf = QFormLayout(st_grp)

        root_row = QHBoxLayout()
        self.data_root_edit = QLineEdit(str(get_app_data_dir()))
        self.data_root_edit.setReadOnly(True)
        ch_root = QPushButton("Change...")
        ch_root.clicked.connect(self._change_data_root)
        root_row.addWidget(self.data_root_edit, 1)
        root_row.addWidget(ch_root)
        sf.addRow("AIImageStudio Root:", root_row)

        mod_row = QHBoxLayout()
        self.models_dir_edit = QLineEdit(str(get_models_dir()))
        self.models_dir_edit.setReadOnly(True)
        ch_mod = QPushButton("Change...")
        ch_mod.clicked.connect(self._change_models_dir)
        mod_row.addWidget(self.models_dir_edit, 1)
        mod_row.addWidget(ch_mod)
        sf.addRow("AI Models Folder:", mod_row)
        root.addWidget(st_grp)

        # 5. Live Diagnostics Log
        log_grp = QGroupBox("Live Application Diagnostics Log")
        ll = QVBoxLayout(log_grp)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(140)
        ll.addWidget(self.log_view)
        root.addWidget(log_grp)

        root.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self._refresh_hardware()

    def _refresh_hardware(self) -> None:
        hw = detect_hardware(force_refresh=True)
        self.hw_cpu.setText(f"{hw.cpu_name} ({hw.cpu_cores_physical}P / {hw.cpu_cores_logical}L cores)")
        self.hw_ram.setText(f"{hw.ram_available_gb:.1f} GB available / {hw.ram_total_gb:.1f} GB total")
        if hw.gpu_detected:
            vram = f" ({hw.gpu_vram_free_mb} / {hw.gpu_vram_mb} MB VRAM free, Driver {hw.gpu_driver})" if hw.gpu_vram_mb else ""
            self.hw_gpu.setText(f"{hw.gpu_name}{vram} — CUDA Active: {hw.cuda_available}, DirectML: {hw.dml_available}")
        else:
            self.hw_gpu.setText("No discrete GPU detected (Optimized multi-core CPU fallback active)")
        self.hw_ort.setText(", ".join(hw.onnx_providers) or "CPU")
        rec_label = PERFORMANCE_MODES[hw.recommended_mode]["label"]
        free_gb = get_disk_free_gb(get_app_data_dir())
        self.hw_rec.setText(f"{rec_label}  •  Recommended Workers: {hw.recommended_workers}  •  Disk Free: {free_gb:.1f} GB")

    def _load_settings(self) -> None:
        hw = detect_hardware()
        idx = self.mode_combo.findData(self.state.performance_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        w = int(self.state.db.get_setting("max_workers", "0") or 0)
        c = int(self.state.db.get_setting("batch_chunk_size", str(hw.recommended_chunk_size)) or hw.recommended_chunk_size)
        self.workers_spin.setValue(w)
        self.chunk_spin.setValue(c)

        gcfg = load_generative_config()
        gidx = self.gen_backend_combo.findData(gcfg.backend)
        if gidx >= 0:
            self.gen_backend_combo.setCurrentIndex(gidx)
        self.sd_url_edit.setText(gcfg.sd_webui_url)
        self.api_url_edit.setText(gcfg.api_base_url)
        self.api_key_edit.setText(gcfg.api_key)
        self.api_model_edit.setText(gcfg.api_model)

    def _save_performance(self) -> None:
        mode = self.mode_combo.currentData()
        self.state.set_performance_mode(mode)
        self.state.db.set_setting("max_workers", str(self.workers_spin.value()))
        self.state.db.set_setting("batch_chunk_size", str(self.chunk_spin.value()))
        QMessageBox.information(self, "Saved", f"Saved performance settings ({PERFORMANCE_MODES[mode]['label']}).")

    def _save_gen_backend(self) -> None:
        cfg = GenerativeBackendConfig(
            backend=self.gen_backend_combo.currentData(),
            sd_webui_url=self.sd_url_edit.text().strip(),
            api_base_url=self.api_url_edit.text().strip(),
            api_key=self.api_key_edit.text().strip(),
            api_model=self.api_model_edit.text().strip() or "dall-e-3",
        )
        save_generative_config(cfg)
        ready, _b, msg = get_generative_engine().get_status()
        QMessageBox.information(self, "Generative Backend Status", ("✓ Connected!\n\n" if ready else "ℹ Saved (Not yet connected):\n\n") + msg)

    def _free_memory(self) -> None:
        get_model_manager().unload_all()
        release_memory()
        self._refresh_hardware()
        QMessageBox.information(self, "Memory Cleaned", "Unloaded cached AI sessions and released unused RAM/VRAM.")

    def _change_data_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Custom AIImageStudio Root Folder", str(get_app_data_dir()))
        if folder:
            save_storage_preferences(custom_root=folder)
            self.data_root_edit.setText(folder)
            QMessageBox.information(self, "Storage Updated", "Restart AI Image Studio to use the new storage root.")

    def _change_models_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Custom AI Models Folder", str(get_models_dir()))
        if folder:
            save_storage_preferences(custom_models_dir=folder)
            self.models_dir_edit.setText(folder)

    def _attach_log_stream(self) -> None:
        handler = get_memory_log_handler()
        for line in handler.records:
            self.log_view.appendPlainText(line)
        handler.callbacks.append(self._append_log_safe)

    def _append_log_safe(self, msg: str) -> None:
        try:
            self.log_view.appendPlainText(msg)
        except RuntimeError:
            pass
