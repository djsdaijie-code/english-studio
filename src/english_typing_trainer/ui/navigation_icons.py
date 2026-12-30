"""Shared line icons for the sidebar, shortcuts and current activity."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


_SHAPES = {
    "folder": '<path d="M2 6Q2 4 4 4H9L12 7H20Q22 7 22 9V18Q22 20 20 20H4Q2 20 2 18Z"/>',
    "mistakes": '<path d="M10 21H5Q3 21 3 19V5Q3 3 5 3H18Q20 3 20 5V10M7 8H15M7 12H11"/><circle cx="17" cy="17" r="5"/><path d="M15 17L16 18L19 15"/>',
    "quote": '<path d="M3 6Q3 3 6 3H18Q21 3 21 6V15Q21 18 18 18H11L6 22V18Q3 18 3 15ZM8 9H10L9 12M14 9H16L15 12"/>',
    "display": '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M12 17V21M8 21H16"/>',
    "layers": '<path d="M2 7 12 2 22 7 12 12ZM2 12 12 17 22 12M2 17 12 22 22 17"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5"/>',
    "moon": '<path d="M20 15A9 9 0 0 1 9 3 9.3 9.3 0 1 0 20 15Z"/>',
    "coffee": '<path d="M3 9H17V13A7 7 0 0 1 3 13ZM17 10H19A3 3 0 0 1 19 16H17M3 22H19M7 6C9 4 5 4 7 2M12 6C14 4 10 4 12 2"/>',
    "bulb": '<path d="M9 18h6M10 21h4M9 15c0-3-4-3-4-7a7 7 0 0 1 14 0c0 4-4 4-4 7Z"/>',
    "headset": '<path d="M3 16v-4a9 9 0 0 1 18 0v4M3 13h4v7H5a2 2 0 0 1-2-2ZM21 13h-4v7h2a2 2 0 0 0 2-2Z"/>',
    "help": '<circle cx="12" cy="12" r="10"/><path d="M9 9a3 3 0 1 1 5 2.2q-2 1-2 3M12 17h.1"/>',
    "audio": '<path d="M3 9H7L13 4V20L7 15H3ZM16 8Q20 12 16 16M19 5Q25 12 19 19"/>',
    "enter": '<path d="M20 5v9H4m6-6-6 6 6 6"/>',
    "copy": '<rect x="3" y="7" width="13" height="14" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-3"/>',
    "return": '<path d="M8 3 3 8l5 5M3 8h11a6 6 0 0 1 0 12H6"/>',
    "upload": '<path d="M12 16V3M6 9L12 3L18 9M3 15V20H21V15"/>',
    "clipboard": '<path d="M8 5H5V21H19V5H16"/><rect x="8" y="2" width="8" height="5" rx="2"/>',
    "export": '<path d="M12 3v12M7 10l5 5 5-5M3 15v5h18v-5"/>',
    "check": '<path d="M4 12l5 5L20 6"/>',
    "refresh": '<path d="M20 10a8 8 0 1 0-.5 6M20 4v6h-6"/>',
    "chip": '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M8 2v3M12 2v3M16 2v3M8 19v3M12 19v3M16 19v3M2 8h3M2 12h3M2 16h3M19 8h3M19 12h3M19 16h3"/>',
    "car": '<path d="M4 10 6.2 5.5Q6.5 5 8 5H16Q17.5 5 17.8 5.5L20 10M4 10H20L22 13V18H2V13ZM4 18V20H6V18M18 18V20H20V18M5 14H8M16 14H19M2 9 4 10M22 9 20 10"/>',
    "blocks": '<path d="M12 2 17 5V11L12 14 7 11V5ZM7 11 2 14V20L7 23 12 20V14M17 11 22 14V20L17 23 12 20"/>',
    "pen": '<path d="M4 16 16 4Q18 2 20 4T20 8L8 20L3 21ZM14 6L18 10"/>',
    "location": '<path d="M20 10Q20 15 12 22Q4 15 4 10A8 8 0 0 1 20 10Z"/><circle cx="12" cy="10" r="3"/>',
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
    "lesson-clock": '<circle cx="12" cy="12" r="9.5"/><path d="M12 6v6l4 2.5"/>',
    "trophy": '<path d="M6 3h12v6a6 6 0 0 1-12 0ZM6 5H2v2q0 5 5 5M18 5h4v2q0 5-5 5M12 15v4M8 21h8M10 19h4"/>',
    "history": '<path d="M3 10A9 9 0 1 1 5 18M3 5V10H8M12 7V12L16 14"/>',
    "stats": '<path d="M3 3V21H21M8 16V12M13 16V5M18 16V9"/>',
    "settings": '<path d="M3 7H7M13 7H21M3 17H12M18 17H21"/><circle cx="10" cy="7" r="3"/><circle cx="15" cy="17" r="3"/>',
    "article": '<path d="M5 3H14L19 8V21H5ZM14 3V8H19M9 12H15M9 16H14"/>',
}


def navigation_icon(name: str, color: str = "#008e59", size: int = 20) -> QIcon:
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
