"""Synchronized RGB, HSV, and alpha controls."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
)


def dialog_buttons(parent, affirmative="确认"):
    buttons = QDialogButtonBox(parent)
    buttons.addButton(affirmative, QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
    buttons.accepted.connect(parent.accept)
    buttons.rejected.connect(parent.reject)
    return buttons


def spin_box(minimum, maximum, value, parent=None):
    field = QSpinBox(parent)
    field.setRange(minimum, maximum)
    field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    field.setKeyboardTracking(False)
    field.setValue(value)
    return field


def checkerboard(painter, rect, size):
    painter.save()
    painter.setClipRect(rect)
    painter.fillRect(rect, QColor("#f7f7f4"))
    for top in range(0, int(rect.height()) + 1, size):
        for left in range(0, int(rect.width()) + 1, size):
            if (left // size + top // size) % 2 == 0:
                painter.fillRect(QRectF(rect.x() + left, rect.y() + top, size, size), QColor("#d5d5cf"))
    painter.restore()


class Swatch(QPushButton):
    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.color = color
        self.setMinimumSize(23, 22)

    def paintEvent(self, event):
        painter = QPainter(self)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        checkerboard(painter, rect, 5)
        painter.fillRect(rect, QColor(*self.color))
        active = self.isChecked() or self.hasFocus()
        painter.setPen(QPen(QColor("#93651b" if active else "#91918a"), 2 if active else 1))
        painter.drawRect(rect)
        painter.end()


class GradientSlider(QSlider):
    def __init__(self, maximum, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(0, maximum)
        self.setMinimumWidth(180)
        self.setMinimumHeight(22)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.stops = []
        self.alpha = False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(6, (self.height() - 12) / 2, self.width() - 12, 12)
        if self.alpha:
            checkerboard(painter, rect, 5)
        gradient = QLinearGradient(rect.left(), 0, rect.right(), 0)
        for position, color in self.stops:
            gradient.setColorAt(position, color)
        painter.fillRect(rect, gradient)
        painter.setPen(QPen(QColor("#909089"), 1))
        painter.drawRect(rect)
        painter.setPen(QPen(QColor("#93651b" if self.hasFocus() else "#2f302c"), 1.5))
        painter.setBrush(QColor("#fffefa"))
        position = rect.left() + self.value() * rect.width() / self.maximum()
        painter.drawRoundedRect(QRectF(position - 4, rect.top() - 3, 8, rect.height() + 6), 3, 3)
        painter.end()

    def update_at(self, position):
        fraction = (position.x() - 6) / max(1, self.width() - 12)
        self.setValue(round(fraction * self.maximum()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self.setSliderDown(True)
            self.update_at(event.position())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.update_at(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.update_at(event.position())
            self.setSliderDown(False)
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class ColorDialog(QDialog):
    def __init__(self, rgba, parent=None):
        super().__init__(parent)
        self.setWindowTitle("颜色")
        self.rgba = list(rgba)
        color = QColor(*rgba)
        self.hsv = [max(0, color.hsvHue()), round(color.hsvSaturationF() * 100), round(color.valueF() * 100)]
        self.fields = {}
        layout = QGridLayout(self)
        self.preview = Swatch(rgba, self)
        self.preview.setEnabled(False)
        self.preview.setFixedHeight(36)
        layout.addWidget(self.preview, 0, 0, 1, 3)
        labels = ("红", "绿", "蓝", "色相", "饱和度", "明度", "不透明度")
        for row, (key, label, maximum) in enumerate(zip("RGBHSVA", labels, (255, 255, 255, 359, 100, 100, 255)), 1):
            slider = GradientSlider(maximum, self)
            slider.alpha = key == "A"
            field = spin_box(0, maximum, 0, self)
            field.setFixedWidth(60)
            self.fields[key] = slider, field
            slider.valueChanged.connect(lambda value, key=key: self.adjust(key, value))
            field.valueChanged.connect(lambda value, key=key: self.adjust(key, value))
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(slider, row, 1)
            layout.addWidget(field, row, 2)
        layout.addWidget(dialog_buttons(self), 8, 0, 1, 3)
        self.update_fields()

    def adjust(self, key, value):
        if key in "RGB":
            self.rgba["RGB".index(key)] = value
            color = QColor(*self.rgba)
            if color.hsvHue() >= 0:
                self.hsv[0] = color.hsvHue()
            self.hsv[1:] = round(color.hsvSaturationF() * 100), round(color.valueF() * 100)
        elif key == "A":
            self.rgba[3] = value
        else:
            self.hsv["HSV".index(key)] = value
            hue, saturation, brightness = self.hsv
            color = QColor.fromHsvF(hue / 360, saturation / 100, brightness / 100)
            self.rgba[:3] = color.red(), color.green(), color.blue()
        self.update_fields()

    def update_fields(self):
        hue, saturation, brightness = self.hsv
        values = (*self.rgba[:3], hue, saturation, brightness, self.rgba[3])
        for index, (key, (slider, field)) in enumerate(self.fields.items()):
            for control in (slider, field):
                control.blockSignals(True)
                control.setValue(values[index])
                control.blockSignals(False)
            if key in "RGB":
                low, high = list(self.rgba[:3]), list(self.rgba[:3])
                low[index], high[index] = 0, 255
                stops = [(0, QColor(*low)), (1, QColor(*high))]
            elif key == "H":
                stops = [(min(1, angle / 359), QColor.fromHsv(angle, 255, 255)) for angle in (0, 60, 120, 180, 240, 300, 359)]
            elif key == "S":
                stops = [(level, QColor.fromHsvF(hue / 360, level, brightness / 100)) for level in (0, 1)]
            elif key == "V":
                stops = [(level, QColor.fromHsvF(hue / 360, saturation / 100, level)) for level in (0, 1)]
            else:
                stops = [(level, QColor(*self.rgba[:3], level * 255)) for level in (0, 1)]
            slider.stops = stops
            slider.update()
        self.preview.color = tuple(self.rgba)
        self.preview.update()
