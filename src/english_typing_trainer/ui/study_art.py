"""Small scalable illustrations shared by the dashboard and word book."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

_DEFS = """
<defs>
 <linearGradient id="jade" x1="0" y1="0" x2=".8" y2="1">
  <stop stop-color="#73c781"/><stop offset=".54" stop-color="#21814e"/><stop offset="1" stop-color="#07532e"/>
 </linearGradient>
 <linearGradient id="leaf" x1="0" y1="0" x2=".8" y2="1">
  <stop stop-color="#b4ed9c"/><stop offset="1" stop-color="#4eb755"/>
 </linearGradient>
 <linearGradient id="white" x1="0" y1="0" x2=".8" y2="1">
  <stop stop-color="#ffffff"/><stop offset="1" stop-color="#e2f5e6"/>
 </linearGradient>
 <linearGradient id="blue" x1="0" y1="0" x2=".5" y2="1">
  <stop stop-color="#ffffff"/><stop offset="1" stop-color="#d9edff"/>
 </linearGradient>
</defs>
<ellipse cx="84" cy="108" rx="65" ry="5" fill="#197449" opacity=".08"/>
<ellipse cx="84" cy="107" rx="51" ry="3" fill="#197449" opacity=".11"/>
"""
_PICTURES = {
    "cards": """
<g transform="rotate(-17 65 56)">
 <rect x="15" y="12" width="108" height="79" rx="11" fill="#399654"/>
 <rect x="15" y="10" width="108" height="79" rx="11" fill="url(#leaf)" stroke="#76bf77"/>
</g>
<g transform="rotate(-10 84 66)">
 <rect x="37" y="29" width="107" height="77" rx="10" fill="#156333" opacity=".16"/>
 <rect x="37" y="25" width="107" height="77" rx="10" fill="url(#white)" stroke="#c2e3c3"/>
 <path fill="#12662c" fill-rule="evenodd" d="M62 83 L76 45 H86 L100 83 H91 L88 74 H74 L71 83Z M76 67 H86 L81 53Z"/>
 <path fill="#12662c" fill-rule="evenodd" d="M104 57 Q130 47 129 66 V83 H121 V80 C100 94 90 64 121 65 Q120 58 104 64Z M121 70 Q106 70 111 77 Q121 80 121 70Z"/>
</g>
<path d="M146 108Q146 91 138 83" stroke="#479d39" fill="none" stroke-width="3"/>
<path d="M145 95C124 97 115 80 121 78Q141 77 145 95 M145 94Q150 72 167 74Q170 91 145 94" fill="url(#leaf)" stroke="#90cd60"/>
""",
    "book": """
<g transform="rotate(-7 85 68)">
<path d="M8 31Q44 11 84 33Q121 10 161 31L158 96Q124 83 94 103Q84 111 74 103Q42 87 12 95Z" fill="#2077ba"/>
<path d="M8 27Q44 7 84 29Q121 6 161 27L158 91Q124 78 94 98Q84 106 74 98Q42 82 12 91Z" fill="#6fb8f2"/>
<path d="M14 25 Q49 9 84 29 Q119 6 154 24 L153 84 Q118 72 84 95 Q51 76 18 85Z" fill="url(#blue)" stroke="#afd8f8" stroke-width="2"/>
<path d="M84 29V94" stroke="#bfd9f1" stroke-width="2"/>
<path d="M27 37Q51 28 72 39 M28 48Q51 40 72 50 M28 59Q51 51 72 61 M29 70Q51 62 72 72 M96 38Q119 23 143 31 M96 49Q119 34 143 42 M96 60Q119 45 143 53 M96 71Q119 56 143 64" stroke="#b6d9f4" stroke-width="3" stroke-linecap="round" fill="none"/>
<path d="M111 83Q122 78 129 79L132 104L122 98L114 107Z" fill="url(#leaf)"/>
</g>""",
    "cover": """
<path d="M55 101Q17 106 13 77Q39 78 55 101 M116 103Q131 73 159 80Q146 106 116 103 M128 90Q129 65 146 59Q151 78 128 90" fill="url(#leaf)" opacity=".45"/>
<path d="M45 21L115 6Q123 5 124 12V91L54 110Q39 112 39 100V30Q39 23 45 21" fill="#14543c"/>
<path d="M45 24L116 9L122 14L52 31Q40 32 45 24" fill="#fafbed"/>
<path d="M52 31L122 14Q129 13 129 20V88Q129 94 123 95L53 110Z" fill="url(#jade)"/>
<path d="M53 32V109M41 44L51 48M41 84L51 88" stroke="#a0bb85" stroke-width="3" opacity=".7"/>
<path d="M79 56L68 70L79 78 M97 49L87 81 M105 48L116 56L105 69" fill="none" stroke="#fff5bb" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
""",
    "clock": """
<g stroke="#186c39" stroke-width="6" stroke-linecap="round"><path d="M58 94L51 106M113 94L120 106M62 33L48 19M110 33L122 19"/></g>
<g fill="url(#jade)" stroke="#186f39"><path d="M32 32Q25 15 42 9Q56 3 66 15Z M105 15Q115 2 130 9Q147 16 140 32Z"/>
<circle cx="86" cy="62" r="46"/></g>
<circle cx="86" cy="62" r="39" fill="#fffef6" stroke="#07532e" stroke-width="2"/>
<path d="M86 29V35M86 89V95M53 62H59M113 62H119M63 39L66 42M106 82L109 85M63 85L66 82M106 42L109 39" stroke="#257344" stroke-width="2.7" stroke-linecap="round"/>
<path d="M74 54L86 62L104 46" stroke="#f2ae15" stroke-width="4" stroke-linecap="round" fill="none"/>
<circle cx="86" cy="62" r="5" fill="#ffc724" stroke="#e5a100"/>
<path d="M140 8L143 2M148 14L155 7M153 22L161 20" stroke="#74c634" stroke-width="3" stroke-linecap="round"/>"""
}


class StudyArt(QWidget):
    def __init__(self, name, width, height):
        super().__init__()
        self.setFixedSize(width, height)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        data = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 172 116">' + _DEFS + _PICTURES[name] + '</svg>'
        self.renderer = QSvgRenderer(data.encode(), self)

    def paintEvent(self, event):
        s = min(self.width()/172, self.height()/116)
        with QPainter(self) as painter:
            self.renderer.render(painter, QRectF((self.width()-172*s)/2, (self.height()-116*s)/2, 172*s, 116*s))
