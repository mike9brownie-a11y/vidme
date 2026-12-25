import os
import shutil
import sys
import tempfile
import threading

import certifi
import yt_dlp
from PySide6.QtCore import QObject, QPointF, QRectF, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import (QApplication, QGraphicsDropShadowEffect, QLabel,
                               QLineEdit, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

os.environ.setdefault("SSL_CERT_FILE", certifi.where())

SAVE_DIR = "/storage/emulated/0/DCIM/vidme"

SCALE = 1.0


def px(n):
    """Convert a size measured on the 1040px wide design to this screen."""
    return max(1, round(n * SCALE))


def font(size, weight=QFont.Normal):
    f = QFont("Roboto")
    f.setPixelSize(px(size))
    f.setWeight(weight)
    return f


def glow(widget, alpha, radius):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setColor(QColor(30, 130, 255, alpha))
    effect.setBlurRadius(px(radius))
    effect.setOffset(0, 0)
    widget.setGraphicsEffect(effect)


class Logo(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(px(100), px(98))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width() / 100, self.height() / 98)
        p.setPen(QPen(QColor("#333a45"), 1.5))
        p.setBrush(QColor("#0c0f15"))
        p.drawRoundedRect(QRectF(1, 1, 98, 96), 20, 20)

        blue = QLinearGradient(15, 15, 80, 80)
        blue.setColorAt(0, QColor("#22b2ff"))
        blue.setColorAt(1, QColor("#1238d8"))
        p.setPen(QPen(blue, 13, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(QPolygonF([QPointF(24, 20), QPointF(76, 47), QPointF(24, 74)]))

        p.setPen(QPen(QColor("white"), 9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(53, 50), QPointF(53, 80))
        p.drawPolyline(QPolygonF([QPointF(42, 71), QPointF(53, 83), QPointF(64, 71)]))

        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#22e85a"))
        p.drawEllipse(QPointF(82, 81), 6, 6)


class Accent(QWidget):
    """The thin blue-to-green line under the title."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(px(170), px(8))

    def paintEvent(self, _):
        g = QLinearGradient(0, 0, self.width(), 0)
        for stop, color in ((0, "#00000000"), (0.3, "#1e6bff"),
                            (0.7, "#22d36a"), (1, "#00000000")):
            g.setColorAt(stop, QColor(color))
        p = QPainter(self)
        p.fillRect(QRectF(0, self.height() / 2 - px(2), self.width(), px(4)), g)


class PillBar(QProgressBar):
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.fillPath(path, QColor("#14161d"))

        # A small green edge stays visible at 0%, like the design
        width = max(px(18), r.width() * self.value() / 100)
        p.save()
        p.setClipPath(path)
        p.fillRect(QRectF(r.left(), r.top(), width, r.height()), QColor("#22e85a"))
        p.restore()

        p.setPen(QPen(QColor("#252b3a"), px(2)))
        p.drawPath(path)
        p.setPen(QColor("white"))
        p.setFont(font(36, QFont.Medium))
        p.drawText(r, Qt.AlignCenter, f"{max(self.value(), 0)}%")


class Status(QLabel):
    """Status text with a moving green stroke while a download runs."""

    def __init__(self, text):
        super().__init__(text)
        self.pos_x = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.step)

    def set_busy(self, busy):
        if busy:
            self.timer.start(30)
        else:
            self.timer.stop()
        self.update()

    def step(self):
        self.pos_x = (self.pos_x + 0.012) % 1
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.timer.isActive():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#22e85a"), px(5), Qt.SolidLine, Qt.RoundCap))
        text_width = min(self.fontMetrics().horizontalAdvance(self.text()), self.width())
        x = (self.width() - text_width) / 2 + self.pos_x * (text_width - px(48))
        y = self.height() / 2 + px(24)
        p.drawLine(QPointF(x, y), QPointF(x + px(48), y))


class Signals(QObject):
    status = Signal(str)
    progress = Signal(int)
    done = Signal()


class Vidme(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VIDME")
        self.signals = Signals()

        title = QLabel("DOWNLOAD WITH VIDME")
        title_font = font(44, QFont.DemiBold)
        # Shrink the title if this phone's font is wider than expected
        while (QFontMetrics(title_font).horizontalAdvance(title.text()) > px(560)
               and title_font.pixelSize() > 10):
            title_font.setPixelSize(title_font.pixelSize() - 1)
        title.setFont(title_font)
        title.setStyleSheet("color: #ffffff;")
        title.setFixedHeight(px(60))

        subtitle = QLabel("Paste Your Video Link")
        subtitle.setFont(font(29))
        subtitle.setStyleSheet("color: #6680a6;")
        subtitle.setFixedHeight(px(40))

        self.url = QLineEdit()
        self.url.setPlaceholderText("https://")
        self.url.setFont(font(37))
        self.url.setFixedSize(px(878), px(100))
        self.url.setStyleSheet(f"""
            QLineEdit {{
                color: #9ccbff; background: #0a1020;
                border: {px(3)}px solid #24508f; border-radius: {px(32)}px;
                padding: 0 {px(28)}px;
                selection-background-color: #1e6bd6;
            }}""")
        glow(self.url, 150, 45)

        paste = QPushButton("Paste")
        self.button = QPushButton("Download")
        for b in (paste, self.button):
            b.setFont(font(39, QFont.Bold))
            b.setFixedSize(px(812), px(92))
            b.setFocusPolicy(Qt.NoFocus)

        paste.setStyleSheet(f"""
            QPushButton {{
                color: white; border: none; border-radius: {px(46)}px;
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #3a90f0, stop:1 #0656b8);
            }}
            QPushButton:pressed {{ background: #0656b8; }}""")
        glow(paste, 130, 50)

        self.button.setStyleSheet(f"""
            QPushButton {{
                color: #8fbcf5; background: #111b31;
                border: {px(2)}px solid #243655; border-radius: {px(46)}px;
            }}
            QPushButton:pressed {{ background: #1a2a4a; }}
            QPushButton:disabled {{ color: #34517d; border-color: #1b2740; }}""")

        self.bar = PillBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setFixedSize(px(812), px(74))

        self.status = Status("Ready")
        self.status.setFont(font(35))
        self.status.setStyleSheet("color: #b9bcc4;")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setFixedWidth(px(900))
        self.status.setMinimumHeight(px(90))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addStretch(61)
        for widget, gap in ((Logo(), 0), (title, 32), (Accent(), 0),
                            (subtitle, 6), (self.url, 28), (paste, 54),
                            (self.button, 33), (self.bar, 38), (self.status, 8)):
            layout.addSpacing(px(gap))
            layout.addWidget(widget, 0, Qt.AlignHCenter)
        layout.addStretch(55)

        footer = QLabel("Made by Young Po")
        footer.setFont(font(38))
        footer.setStyleSheet("color: #77797f;")
        footer.setFixedHeight(px(48))
        layout.addWidget(footer, 0, Qt.AlignHCenter)
        layout.addSpacing(px(28))

        paste.clicked.connect(
            lambda: self.url.setText(QApplication.clipboard().text().strip()))
        self.button.clicked.connect(self.start)
        self.signals.status.connect(self.status.setText)
        self.signals.progress.connect(self.bar.setValue)
        self.signals.done.connect(self.finish)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#010206"))
        g = QRadialGradient(self.width() / 2, self.height() * 0.1, self.width() * 0.8)
        g.setColorAt(0, QColor("#0b1a36"))
        g.setColorAt(1, QColor(11, 26, 54, 0))
        p.fillRect(self.rect(), g)

    def start(self):
        url = self.url.text().strip()
        if not url:
            self.status.setText("Please enter a video link.")
            return
        self.url.clearFocus()
        self.button.setEnabled(False)
        self.bar.setValue(0)
        self.status.setText("VIDME is processing your download...")
        self.status.set_busy(True)
        cache = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
        threading.Thread(target=self.download, args=(url, cache),
                         daemon=True).start()

    def finish(self):
        self.button.setEnabled(True)
        self.status.set_busy(False)

    def hook(self, d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d["status"] == "downloading" and total:
            percent = int(d["downloaded_bytes"] * 100 / total)
            self.signals.progress.emit(min(percent, 100))

    def download(self, url, cache):
        try:
            os.makedirs(cache, exist_ok=True)
            os.makedirs(SAVE_DIR, exist_ok=True)
            # Android blocks .part files in DCIM, so download privately first
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                opts = {
                    "outtmpl": os.path.join(tmp, "%(title).80B [%(id).40B].%(ext)s"),
                    "format": "best[ext=mp4]/best",
                    "noplaylist": True,
                    "windowsfilenames": True,
                    "no_color": True,
                    "progress_hooks": [self.hook],
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([url])
                files = os.listdir(tmp)
                if not files:
                    raise RuntimeError("No file was downloaded")
                for name in files:
                    shutil.copyfile(os.path.join(tmp, name),
                                    os.path.join(SAVE_DIR, name))
            self.signals.progress.emit(100)
            self.signals.status.emit("Download completed! Saved in DCIM/vidme")
        except Exception as e:
            self.signals.status.emit(f"Download failed: {e}")
        finally:
            self.signals.done.emit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    android = hasattr(sys, "getandroidapilevel") or "ANDROID_ARGUMENT" in os.environ
    width = app.primaryScreen().availableGeometry().width() if android else 390
    SCALE = width / 1040
    window = Vidme()
    if android:
        window.showMaximized()
    else:
        window.resize(390, 800)
        window.show()
    sys.exit(app.exec())
