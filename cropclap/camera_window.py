"""You in the corner, like in AirShot: the camera picture with what the computer sees. Drag it anywhere."""
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

WIDTH, HEIGHT = 288, 162


def camera_place(settings, screen):
    """Where the camera picture is on a monitor, counted from its top left corner."""
    try:
        x, y = map(int, settings["camera_spot"].split(","))
    except ValueError:
        x, y = 16, 16
    size = screen.size()
    return QRectF(min(max(x, 0), size.width() - WIDTH), min(max(y, 0), size.height() - HEIGHT), WIDTH, HEIGHT)


class CameraWindow(QWidget):
    def __init__(self, control):
        # It never takes the keyboard, so shortcuts keep working while you use other programs.
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Camera")
        self.resize(WIDTH, HEIGHT)
        self.c, self.image, self.grip = control, None, None
        self.text = "Starting the camera…"
        control.picture.connect(self._picture)
        control.camera_status.connect(self._camera)

    def showEvent(self, e):
        super().showEvent(e)
        screen = getattr(self.c, "target", None) or self.c.screen()
        self.move(screen.geometry().topLeft() + camera_place(self.c.s, screen).topLeft().toPoint())

    def _picture(self, image):
        self.image = image
        if self.isVisible():
            self.update()

    def _camera(self, kind, text):
        if kind != "on":
            self.image, self.text = None, text
        self.update()

    def mousePressEvent(self, e):
        self.grip = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.grip is not None:
            self.move(e.globalPosition().toPoint() - self.grip)

    def mouseReleaseEvent(self, _):
        if self.grip is not None:
            self.grip = None
            screen = QGuiApplication.screenAt(self.geometry().center()) or self.screen()
            spot = self.pos() - screen.geometry().topLeft()
            self.c.s["camera_spot"] = f"{spot.x()},{spot.y()}"

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        p.fillPath(shape, QColor(15, 19, 24))
        p.setClipPath(shape)
        if self.image:                      # fill the space and cut off what is too much
            s = max(WIDTH / self.image.width(), HEIGHT / self.image.height())
            w, h = WIDTH / s, HEIGHT / s
            p.drawImage(QRectF(0, 0, WIDTH, HEIGHT), self.image,
                        QRectF((self.image.width() - w) / 2, (self.image.height() - h) / 2, w, h))
        f = self.font()
        f.setFamilies(["Segoe UI Variable", "Segoe UI", "Inter", "DejaVu Sans"])
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor("#eef2f6"))
        if not self.image:
            p.drawText(QRectF(24, 20, WIDTH - 48, HEIGHT - 30), Qt.AlignCenter | Qt.TextWordWrap, self.text)
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(self.c.s["accent"]), 1.5))
        p.drawPath(shape)
