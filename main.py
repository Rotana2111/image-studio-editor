"""Entry point for AI Image Studio v2.0 Windows Desktop Application."""

from __future__ import annotations

import importlib
import logging
import sys
import traceback


def _verify_runtime_dependencies() -> list[str]:
    required = [
        ("PySide6", "PySide6"),
        ("PIL", "Pillow"),
        ("cv2", "opencv-python"),
        ("numpy", "numpy"),
        ("onnxruntime", "onnxruntime"),
    ]
    missing = []
    for mod, pkg in required:
        try:
            importlib.import_module(mod)
        except Exception:
            missing.append(pkg)
    return missing


def _show_fatal_startup_error(title: str, message: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
    except Exception:
        print(f"[FATAL] {title}: {message}", file=sys.stderr)


def main() -> int:
    missing = _verify_runtime_dependencies()
    if missing:
        _show_fatal_startup_error(
            "AI Image Studio — Missing Dependencies",
            "The following required libraries are missing:\n  • "
            + "\n  • ".join(missing)
            + "\n\nRun: pip install -r requirements.txt",
        )
        return 1

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.config import APP_NAME, APP_ORG, APP_VERSION, get_app_data_dir
    from app.core.logging_utils import setup_logging
    from app.ui.main_window import MainWindow

    # Ensure structured AIImageStudio/ folders exist on startup
    get_app_data_dir()
    setup_logging(logging.INFO)
    logger = logging.getLogger("AIImageStudio")
    logger.info("Launching %s v%s", APP_NAME, APP_VERSION)

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ORG)
    app.setApplicationVersion(APP_VERSION)

    def _handle_exception(exc_type, exc_val, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_val, exc_tb)
            return
        details = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        logger.critical("Unhandled exception:\n%s", details)
        QMessageBox.critical(
            None,
            f"{APP_NAME} — Unexpected Error",
            f"An unexpected error occurred:\n{exc_val}\n\nDetails were written to the application log.",
        )

    sys.excepthook = _handle_exception

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
