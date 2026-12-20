"""Temporary full-screen test window (closes itself)."""
import sys, os
os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '0'
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel
app = QApplication(sys.argv)
w = QLabel('Full-screen test for the desktop cat - closes in a few seconds')
w.setAlignment(Qt.AlignmentFlag.AlignCenter)
w.setStyleSheet('background:#202030;color:#ddd;font-size:28px')
w.setWindowTitle('Cat fullscreen test')
w.showFullScreen(); w.raise_(); w.activateWindow()
QTimer.singleShot(int(float(sys.argv[1]) * 1000), app.quit)
app.exec()
