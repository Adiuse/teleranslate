# PyQtApp/ui_components/rounded_image_label.py

from PyQt6.QtWidgets import QLabel
from PyQt6.QtGui import QPixmap, QPainter, QBrush, QColor, QPainterPath, QFont, QPen
from PyQt6.QtCore import QSize, Qt, QRectF, QObject # QObject اضافه شد برای استفاده در eventFilter

class RoundedImageLabel(QLabel):
    """
    A QLabel subclass that draws a pixmap as a circle,
    handles border and fallback text.
    Also makes itself clickable.
    """
    def __init__(self, size: QSize, border_color=QColor("#E0E0E0"), border_width=1, parent=None):
        super().__init__(parent)
        self.setFixedSize(size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pixmap: QPixmap | None = None
        self._border_color = border_color
        self._border_width = border_width
        
        # Make the label accept mouse press events
        self.setMouseTracking(True) # Allow tracking even without buttons pressed (optional, but good practice)
        self.setCursor(Qt.CursorShape.PointingHandCursor) # Change cursor to hand to indicate clickability

    def setPixmap(self, pixmap: QPixmap | None):
        """Sets the pixmap to be displayed and triggers a repaint."""
        self._pixmap = pixmap
        self.update() # Schedule a repaint

    def pixmap(self) -> QPixmap | None:
        """Returns the currently set pixmap."""
        return self._pixmap

    def paintEvent(self, event):
        """Custom paint event to draw the pixmap as a circle."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        rect = QRectF(0, 0, self.width(), self.height())

        if self._pixmap and not self._pixmap.isNull():
            # Scale the pixmap to cover the target size, keeping aspect ratio
            scaled_pixmap = self._pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation
            )

            # Calculate source rectangle to center and crop the scaled pixmap
            source_rect = QRectF(
                (scaled_pixmap.width() - self.width()) / 2,
                (scaled_pixmap.height() - self.height()) / 2,
                self.width(),
                self.height()
            )

            # Create a circular clip path
            path = QPainterPath()
            path.addEllipse(rect)
            painter.setClipPath(path)

            # Draw the cropped and scaled pixmap within the circular clip
            painter.drawPixmap(rect, scaled_pixmap, source_rect)
            painter.setClipping(False) # Disable clipping after drawing pixmap

        else:
            # Fallback: draw background circle and "?" text
            painter.setBrush(QBrush(QColor("#F5F5F5"))) # Light gray background for fallback
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(rect)

            painter.setPen(QColor("#AAAAAA")) # Gray text color for fallback "?"
            font = painter.font()
            # Make "?" larger, scale based on widget size
            font_size = int(self.size().height() * 0.5) # Adjust factor as needed
            font.setPointSize(font_size)
            painter.setFont(font)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "?")

        # Draw border (always draw border regardless of pixmap existence)
        if self._border_width > 0:
            painter.setPen(QPen(self._border_color, self._border_width))
            # Draw border as an ellipse slightly inside the bounds
            border_rect = QRectF(
                self._border_width / 2, self._border_width / 2,
                self.width() - self._border_width, self.height() - self._border_width
            )
            painter.drawEllipse(border_rect)

        painter.end() # Important to call end()

    # Event handling for click detection is handled in ChatListItemWidget
    # via eventFilter, so no need to override mousePressEvent here unless
    # RoundedImageLabel should emit its own signal. Keeping it simple here
    # and letting the parent widget (ChatListItemWidget) handle the eventFilter.
    # If you want RoundedImageLabel to emit a signal:
    # from PyQt6.QtCore import pyqtSignal
    # clicked = pyqtSignal()
    # def mousePressEvent(self, event):
    #     if event.button() == Qt.MouseButton.LeftButton:
    #         self.clicked.emit()
    #     super().mousePressEvent(event)