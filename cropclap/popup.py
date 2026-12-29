"""The short flash and the small preview after a screenshot was saved."""
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

SHOW_MS = 5000


def reveal(path: Path):
    """Opens the folder, with the file selected on Windows."""
    import subprocess
    import sys
    if sys.platform == "win32" and Path(path).is_file():
        subprocess.Popen(f'explorer /select,"{path}"')
    else:
        folder = path if Path(path).is_dir() else Path(path).parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class Flash(QWidget):
    def __init__(self, screen):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet("background: white")
        self.setGeometry(screen.geometry())
        self.setWindowOpacity(0.55)
        self.fade = QPropertyAnimation(self, b"windowOpacity", self, duration=280, startValue=0.55, endValue=0.0)
        self.fade.finished.connect(self.close)
        self.show()
        self.fade.start()


class SavedPopup(QWidget):
    copy_wanted = Signal(object)

    def __init__(self, image, path, screen, note="Saved and copied"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.note = note
        for a in (Qt.WA_ShowWithoutActivating, Qt.WA_DeleteOnClose, Qt.WA_TranslucentBackground):
            self.setAttribute(a)
        self.path, self.thumb = path, image.scaled(600, 340, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.resize(324, 284)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 232, 14, 14)
        row.setSpacing(8)
        for text, action in (("Open", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))),
                             ("Copy", lambda: self.copy_wanted.emit(path)), ("Show in folder", lambda: reveal(path))):
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton{background:rgba(255,255,255,22);color:#eef2f6;border:0;border-radius:9px;padding:8px 10px;"
                            "font:13px 'Segoe UI'}QPushButton:hover{background:rgba(255,255,255,48)}")
            b.clicked.connect(action)
            b.clicked.connect(self.close)
            row.addWidget(b)
        area = screen.availableGeometry()
        end = QPoint(area.right() - self.width() - 16, area.bottom() - self.height() - 16)
        self.move(end)
        self.slide = QPropertyAnimation(self, b"pos", self, duration=260, startValue=end + QPoint(0, 40), endValue=end,
                                        easingCurve=QEasingCurve.OutCubic)
        self.slide.start()
        self.life = QTimer(self, singleShot=True, interval=SHOW_MS)
        self.life.timeout.connect(self.close)
        self.life.start()

    def enterEvent(self, _):
        self.life.stop()

    def leaveEvent(self, _):
        self.life.start(1500)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(20, 24, 31, 246))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 16, 16)
        box = QRectF(14, 46, self.width() - 28, 154)
        s = min(box.width() / self.thumb.width(), box.height() / self.thumb.height())
        r = QRectF(0, 0, self.thumb.width() * s, self.thumb.height() * s)
        r.moveCenter(box.center())
        path = QPainterPath()
        path.addRoundedRect(r, 7, 7)
        p.save()
        p.setClipPath(path)
        p.drawImage(r, self.thumb)
        p.restore()
        f = self.font()
        f.setFamilies(["Segoe UI Variable", "Segoe UI", "Inter", "DejaVu Sans"])
        f.setPixelSize(17)
        f.setBold(True)
        p.setFont(f)
        text, y = "Screenshot taken", 24
        left = (self.width() - p.fontMetrics().horizontalAdvance(text) - 28) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#34d399"))
        p.drawEllipse(QRectF(left, y - 10, 20, 20))
        p.setPen(QPen(QColor("#06201d"), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline([QPointF(left + 5.5, y), QPointF(left + 9, y + 4), QPointF(left + 14.5, y - 4)])
        p.setPen(QColor("#f2f5f8"))
        p.drawText(QRectF(left + 28, y - 14, self.width(), 28), Qt.AlignVCenter | Qt.AlignLeft, text)
        f.setPixelSize(12)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#aeb8c3"))
        p.drawText(QRectF(14, 206, self.width() - 28, 20), Qt.AlignCenter, self.note)
