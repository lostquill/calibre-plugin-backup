#!/usr/bin/env python
# Draws images/icon.png (solid blue background, white drawing: visible in dark and light themes).
#   "C:\Program Files\Calibre2\calibre-debug.exe" -e tools\make_icon.py
import os

from qt.core import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPointF, QRectF, Qt

SIZE = 256
img = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32)
img.fill(Qt.GlobalColor.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)

# background: blue rounded square, thin white outline to stand out on any background
p.setPen(QPen(QColor('#ffffff'), 8))
p.setBrush(QBrush(QColor('#1976d2')))
p.drawRoundedRect(QRectF(10, 10, SIZE - 20, SIZE - 20), 46, 46)

white = QColor('#ffffff')
p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QBrush(white))

# down arrow
arrow = QPainterPath()
arrow.moveTo(QPointF(108, 44))
arrow.lineTo(QPointF(148, 44))
arrow.lineTo(QPointF(148, 104))
arrow.lineTo(QPointF(182, 104))
arrow.lineTo(QPointF(128, 160))
arrow.lineTo(QPointF(74, 104))
arrow.lineTo(QPointF(108, 104))
arrow.closeSubpath()
p.drawPath(arrow)

# external drive: white case with a blue light
p.drawRoundedRect(QRectF(46, 172, 164, 44), 12, 12)
p.setBrush(QBrush(QColor('#1976d2')))
p.drawEllipse(QPointF(182, 194), 9, 9)
p.drawRoundedRect(QRectF(64, 189, 70, 10), 5, 5)
p.end()

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(here, 'images'), exist_ok=True)
dest = os.path.join(here, 'images', 'icon.png')
img.scaled(128, 128, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation).save(dest)
print('icône écrite :', dest)
