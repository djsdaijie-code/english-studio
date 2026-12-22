"""Shared line icons for the sidebar, shortcuts and current activity."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


_SHAPES = {
    "refresh": '<path d="M20 10a8 8 0 1 0-.5 6M20 4v6h-6"/>',
    "chip": '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M8 2v3M12 2v3M16 2v3M8 19v3M12 19v3M16 19v3M2 8h3M2 12h3M2 16h3M19 8h3M19 12h3M19 16h3"/>',
    "car": '<path d="M4 10 6.2 5.5Q6.5 5 8 5H16Q17.5 5 17.8 5.5L20 10M4 10H20L22 13V18H2V13ZM4 18V20H6V18M18 18V20H20V18M5 14H8M16 14H19M2 9 4 10M22 9 20 10"/>',
    "blocks": '<path d="M12 2 17 5V11L12 14 7 11V5ZM7 11 2 14V20L7 23 12 20V14M17 11 22 14V20L17 23 12 20"/>',
    "search": '<circle cx="10" cy="10" r="7"/><path d="M15 15 21 21"/>',
    "chevron-up": '<path d="M5 15 12 8 19 15"/>',
    "chevron-down": '<path d="M5 9 12 16 19 9"/>',
    "chevron-right": '<path d="M9 5 16 12 9 19"/>',
    "home": '<path d="M3 10 12 3 21 10V21H15V14H9V21H3Z"/>',
    "reading": '<path d="M12 6Q8 3 2 5V19Q8 17 12 20Q16 17 22 19V5Q16 3 12 6V20"/>',
    "typing": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.2M10 9h.2M14 9h.2M18 9h.2M6 12h.2M10 12h.2M14 12h.2M18 12h.2M8 15h8"/>',
    "course": '<path d="M2 9 12 4 22 9 12 14ZM6 11V17Q12 22 18 17V11M22 9V16"/>',
    "practice": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    "words": '<path d="M6 3H20V21H6Q3 21 3 18V6Q3 3 6 3ZM3 18Q3 15 6 15H20M9 3V11L12 9L15 11V3"/>',
    "history": '<path d="M3 10A9 9 0 1 1 5 18M3 5V10H8M12 7V12L16 14"/>',
    "stats": '<path d="M3 3V21H21M8 16V12M13 16V5M18 16V9"/>',
    "settings": '<path d="M3 7H7M13 7H21M3 17H12M18 17H21"/><circle cx="10" cy="7" r="3"/><circle cx="15" cy="17" r="3"/>',
    "article": '<path d="M5 3H14L19 8V21H5ZM14 3V8H19M9 12H15M9 16H14"/>',
}


def navigation_icon(name: str, color: str = "#5485d8", size: int = 20) -> QIcon:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        f'{_SHAPES[name]}</svg>'
    )
    image = QPixmap(size * 3, size * 3)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    image.setDevicePixelRatio(3)
    return QIcon(image)
