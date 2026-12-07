"""
gui.py
======
Entry point for the desktop interface.

    .venv-ui/bin/python gui.py
"""

from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from config.logging_config import configure_logging
from config.settings import DATABASE_PATH
from data.storage import get_connection, init_database
from ui import theme
from ui.main_window import MainWindow


def main() -> int:
    configure_logging()
    from ui.screens.logs import install as install_log_capture
    install_log_capture()
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(DATABASE_PATH)
    init_database(conn)
    conn.close()

    app = QApplication(sys.argv)
    app.setApplicationName("Indian Stock Screener")
    app.setStyle("Fusion")          # consistent base so the stylesheet renders predictably
    f = QFont()                     # default = system font (SF Pro on macOS)
    f.setPointSize(13)
    app.setFont(f)
    app.setStyleSheet(theme.STYLESHEET)

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
