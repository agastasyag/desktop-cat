"""Temporary non-activating test window: lets the cat climb on it, then moves and closes."""
import sys, time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel
import os
os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '0'
app = QApplication(sys.argv)
w = QLabel('cat climbing test window (closes by itself)')
w.setWindowTitle('Cat test window')
w.setAlignment(Qt.AlignmentFlag.AlignCenter)
w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
w.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus)
w.setGeometry(int(sys.argv[1]), int(sys.argv[2]), 700, 300)
w.show()
t0 = time.time()
def step():
    t = time.time() - t0
    if 14 < t < 17:
        w.move(int(sys.argv[1]) + int((t - 14) * 80), int(sys.argv[2]) - int((t - 14) * 40))
    if t > 24:
        app.quit()
tm = QTimer(); tm.timeout.connect(step); tm.start(16)
app.exec()
