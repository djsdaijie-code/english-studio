"""Print the same local notebook with Qt's built-in PDF engine."""
from pathlib import Path

from PySide6.QtCore import QIODevice, QPointF, QRect, QSaveFile, Qt
from PySide6.QtGui import QColor, QPageSize, QPainter, QPdfWriter, QTextLayout, QTextOption

from english_typing_trainer.services.study_notebook import Page
from english_typing_trainer.ui.theme import build_app_font


def export_book(path: Path, title: str, pages: list[Page], *, label="课程草稿本") -> None:
    if not pages or path.suffix.lower() != ".pdf":
        raise ValueError("请选择 PDF 文件并确认已有可导出的内容。")
    target = QSaveFile(str(path))
    if not target.open(QIODevice.WriteOnly):
        raise OSError(target.errorString())
    font = build_app_font()
    writer = QPdfWriter(target)
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setResolution(144)
    writer.setTitle(title + " · " + label)
    painter = QPainter(writer)
    if not painter.isActive():
        raise OSError("无法创建 PDF")
    width, height = writer.width(), writer.height()
    sheet = 0
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)

    def header(page: Page, number: int) -> int:
        nonlocal sheet
        if sheet and not writer.newPage():
            raise OSError("无法添加 PDF 页面")
        sheet += 1
        painter.fillRect(QRect(0, 0, width, height), QColor("white"))
        painter.setPen(QColor("#173323"))
        font.setPixelSize(31)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(52, 65, painter.fontMetrics().elidedText(title, Qt.ElideRight, width - 104))
        font.setPixelSize(21)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor("#496555"))
        section = f"第 {number} 页" if label == "课程草稿本" else label
        info = f"{section}   ·   {page.created[:10]}   ·   {page.topic.subtitle}"
        painter.drawText(52, 113, painter.fontMetrics().elidedText(info, Qt.ElideRight, width - 104))
        painter.drawText(QRect(52, height - 60, width - 104, 38), Qt.AlignRight, f"拾句    /    {sheet}")
        painter.setPen(QColor("#98bf9d"))
        painter.drawLine(52, 138, width - 52, 138)
        font.setPixelSize(25)
        painter.setFont(font)
        return 164

    try:
        for number, page in enumerate(pages, 1):
            y = header(page, number)
            for text in page.text.split("\n"):
                # Start the next sentence on a fresh sheet when only a few
                # lines remain. Free-form scratch pages keep their own breaks.
                if label == "学习笔记" and text.startswith("第 ") and " 句 " in text and y + 7 * 46 > height - 85:
                    y = header(page, number)
                layout = QTextLayout(text or " ", font, writer)
                layout.setTextOption(option)
                layout.beginLayout()
                while True:
                    line = layout.createLine()
                    if not line.isValid():
                        break
                    line.setLineWidth(width - 104)
                    step = max(46, int(line.height()) + 8)
                    if y + step > height - 85:
                        y = header(page, number)
                    painter.setPen(QColor("#20392a"))
                    line.draw(painter, QPointF(52, y))
                    y += step
                    painter.setPen(QColor("#dde8e2"))
                    painter.drawLine(52, y - 5, width - 52, y - 5)
                layout.endLayout()
    finally:
        painter.end()
    del writer
    if not target.commit():
        raise OSError(target.errorString())
