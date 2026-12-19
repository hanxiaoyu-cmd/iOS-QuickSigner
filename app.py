"""iOS 极速续签助手 - Windows 桌面程序入口。"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.paths import get_resource_path
from ui.main_window import MainWindow
from ui.theme import APP_STYLE


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("iOS 极速签发助手")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    ico = get_resource_path("ui", "assets", "app.ico")
    if ico.is_file():
        app.setWindowIcon(QIcon(str(ico)))
    app.setStyleSheet(APP_STYLE)

    window = MainWindow()
    window.show()

    # 支持直接把 .ipa 拖拽到脚本/快捷方式上启动并自动加载
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".ipa") and Path(sys.argv[1]).is_file():
        window.load_ipa(sys.argv[1])

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
