"""Show VPN: клиент для публичных серверов VPN Gate и своих .ovpn."""
import ctypes
import math
import sys
import urllib.request

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPixmap, QRadialGradient)
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

import servers as srv
from vpn import Tunnel

APP_NAME = "Show VPN"

# цвета состояний: (начало градиента, конец)
PAL = {
    "off": ("#8b5cf6", "#ec4899"),
    "busy": ("#f59e0b", "#fb7185"),
    "on": ("#10b981", "#22d3ee"),
    "err": ("#ef4444", "#f43f5e"),
}
TEXT_COLOR = {"off": "#d8d3ff", "busy": "#fbbf24", "on": "#34d399", "err": "#fb7185"}

STYLE = """
* { font-family: 'Segoe UI Variable Display','Segoe UI',sans-serif; }
QWidget { background: transparent; color: #eceaff; font-size: 13px; }
QLineEdit { background: rgba(255,255,255,7%); border: 1px solid rgba(255,255,255,10%);
            border-radius: 19px; padding: 9px 18px; selection-background-color: #7c3aed; }
QLineEdit:focus { border: 1px solid #a855f7; }
QPushButton#pill { background: rgba(255,255,255,7%); border: 1px solid rgba(255,255,255,8%);
                   border-radius: 15px; padding: 6px 16px; color: #c9c4ee; }
QPushButton#pill:hover { background: rgba(255,255,255,13%); }
QPushButton#pill:checked { color: white; border: 0;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #7c3aed, stop:1 #ec4899); }
QPushButton#ghost { background: rgba(255,255,255,7%); border: 1px solid rgba(255,255,255,10%);
                    border-radius: 19px; padding: 9px 18px; color: #e9e6ff; }
QPushButton#ghost:hover { background: rgba(255,255,255,14%); }
QListWidget { background: transparent; border: 0; outline: 0; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 0; }
QScrollBar::handle:vertical { background: rgba(255,255,255,18%); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QPlainTextEdit { background: rgba(0,0,0,35%); border: 1px solid rgba(255,255,255,8%);
                 border-radius: 12px; font-family: Consolas,monospace; font-size: 11px; color: #b9b4e0; }
QLabel#muted { color: #8d86b8; font-size: 12px; }
QToolTip { background: #1b1140; color: white; border: 1px solid #7c3aed; }
"""


class Worker(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:
            self.failed.emit(str(e))


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True


def shield_path(x, y, w, h) -> QPainterPath:
    p = QPainterPath()
    p.moveTo(x + w / 2, y)
    p.lineTo(x + w, y + h * 0.18)
    p.lineTo(x + w, y + h * 0.52)
    p.quadTo(x + w, y + h * 0.86, x + w / 2, y + h)
    p.quadTo(x, y + h * 0.86, x, y + h * 0.52)
    p.lineTo(x, y + h * 0.18)
    p.closeSubpath()
    return p


def draw_logo_mark(p: QPainter, x, y, w, h):
    g = QLinearGradient(x, y, x + w, y + h)
    g.setColorAt(0, QColor("#a855f7"))
    g.setColorAt(1, QColor("#ec4899"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawPath(shield_path(x, y, w, h))
    tri = QPainterPath()                      # «play» внутри щита
    cx, cy, s = x + w / 2 + 1.5, y + h * 0.48, h * 0.2
    tri.moveTo(cx - s * 0.8, cy - s)
    tri.lineTo(cx + s, cy)
    tri.lineTo(cx - s * 0.8, cy + s)
    tri.closeSubpath()
    p.setBrush(QColor("white"))
    p.drawPath(tri)


def make_icon(size=256) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    bg = QLinearGradient(0, 0, size, size)
    bg.setColorAt(0, QColor("#1a0b3a"))
    bg.setColorAt(1, QColor("#0a1330"))
    p.setBrush(QBrush(bg))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
    draw_logo_mark(p, size * 0.22, size * 0.16, size * 0.56, size * 0.68)
    p.end()
    return QIcon(pm)


class Bg(QWidget):
    """Фон: тёмный градиент и цветные размытые «пятна»."""
    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor("#0a0620"))
        g.setColorAt(0.5, QColor("#150a33"))
        g.setColorAt(1, QColor("#07142b"))
        p.fillRect(self.rect(), QBrush(g))
        for fx, fy, r, col, a in [(0.10, 0.05, 460, "#c026d3", 85), (0.92, 0.98, 520, "#06b6d4", 75),
                                  (0.30, 0.62, 300, "#6d28d9", 60)]:
            rg = QRadialGradient(w * fx, h * fy, r)
            c = QColor(col)
            c.setAlpha(a)
            rg.setColorAt(0, c)
            c.setAlpha(0)
            rg.setColorAt(1, c)
            p.fillRect(self.rect(), QBrush(rg))


class Logo(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(230, 46)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_logo_mark(p, 0, 3, 32, 38)
        font = QFont("Segoe UI", 21)
        font.setWeight(QFont.Weight.Black)
        p.setFont(font)
        base, x = 33, 44
        p.setPen(QColor("white"))
        p.drawText(QPointF(x, base), "Show")
        x += p.fontMetrics().horizontalAdvance("Show ")
        path = QPainterPath()
        path.addText(QPointF(x, base), font, "VPN")
        g = QLinearGradient(x, 0, x + 70, 0)
        g.setColorAt(0, QColor("#22d3ee"))
        g.setColorAt(1, QColor("#c084fc"))
        p.fillPath(path, QBrush(g))


class PowerButton(QWidget):
    """Большая светящаяся кнопка питания."""
    clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setFixedSize(270, 270)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.state, self.t, self.hover = "off", 0.0, False
        timer = QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(33)

    def set_state(self, s):
        self.state = s
        self.update()

    def _tick(self):
        self.t += 0.033
        self.update()

    def enterEvent(self, e):
        self.hover = True

    def leaveEvent(self, e):
        self.hover = False

    def mouseReleaseEvent(self, e):
        c = QPointF(self.width() / 2, self.height() / 2)
        d = e.position() - c
        if e.button() == Qt.MouseButton.LeftButton and math.hypot(d.x(), d.y()) <= 100:
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c1, c2 = QColor(PAL[self.state][0]), QColor(PAL[self.state][1])
        cx, cy = self.width() / 2, self.height() / 2
        R = 80 + (3 if self.hover else 0)
        k = (math.sin(self.t * (4.5 if self.state == "busy" else 2.0)) + 1) / 2

        reach = R + 52 + 8 * k                                       # мягкое свечение
        glow = QRadialGradient(cx, cy, reach)
        inner_stop = (R - 6) / reach
        for pos, alpha in [(0.0, 0), (inner_stop, int(95 * (0.55 + 0.7 * k))),
                           (inner_stop + (1 - inner_stop) * 0.35, int(40 * (0.55 + 0.7 * k))), (1.0, 0)]:
            col = QColor(c1)
            col.setAlpha(min(255, alpha))
            glow.setColorAt(pos, col)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), reach, reach)

        ring = QLinearGradient(cx - R, cy - R, cx + R, cy + R)
        ring.setColorAt(0, c1)
        ring.setColorAt(1, c2)
        p.setPen(QPen(QBrush(ring), 6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), R, R)

        inner = QRadialGradient(cx, cy - 26, R)
        top = QColor(c1)
        top.setAlpha(95)
        inner.setColorAt(0, top)
        inner.setColorAt(1, QColor(14, 9, 38, 240))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(inner))
        p.drawEllipse(QPointF(cx, cy), R - 8, R - 8)

        if self.state == "busy":                                     # бегущая дуга
            p.setPen(QPen(QColor("white"), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(cx - R, cy - R, 2 * R, 2 * R), int(-self.t * 330 * 16), 80 * 16)

        icon = QLinearGradient(cx - 30, cy - 30, cx + 30, cy + 30)   # значок питания
        icon.setColorAt(0, QColor("white"))
        icon.setColorAt(1, c2.lighter(140))
        p.setPen(QPen(QBrush(icon), 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        r = 27
        p.drawArc(QRectF(cx - r, cy - r + 4, 2 * r, 2 * r), 130 * 16, 280 * 16)
        p.drawLine(QPointF(cx, cy - r - 8), QPointF(cx, cy + 2))


class ServerDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(0, 70)

    def paint(self, p, option, index):
        s = index.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect.adjusted(2, 4, -2, -4))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        card = QPainterPath()
        card.addRoundedRect(r, 16, 16)
        if selected:
            g = QLinearGradient(r.left(), 0, r.right(), 0)
            g.setColorAt(0, QColor(124, 58, 237, 120))
            g.setColorAt(1, QColor(236, 72, 153, 95))
            p.fillPath(card, QBrush(g))
            p.setPen(QPen(QColor(192, 132, 252, 200), 1.5))
            p.drawPath(card)
        else:
            p.fillPath(card, QColor(255, 255, 255, 18 if hover else 10))

        chip = QRectF(r.left() + 12, r.top() + 11, 48, 48)           # чип с кодом страны
        hue = (sum(map(ord, s.country_code)) * 47) % 360
        cg = QLinearGradient(chip.topLeft(), chip.bottomRight())
        cg.setColorAt(0, QColor.fromHsv(hue, 190, 245))
        cg.setColorAt(1, QColor.fromHsv((hue + 50) % 360, 220, 190))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(cg))
        p.drawRoundedRect(chip, 14, 14)
        f = QFont("Segoe UI", 12)
        f.setWeight(QFont.Weight.Black)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, s.country_code.upper())

        left = chip.right() + 14
        right_w = 190
        f1 = QFont("Segoe UI", 11)
        f1.setWeight(QFont.Weight.Bold)
        p.setFont(f1)
        p.setPen(QColor("white"))
        name_rect = QRectF(left, r.top() + 10, r.right() - left - right_w, 26)
        title = s.country + ("   ★ свой" if s.own else "")
        p.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(name_rect.width())))
        f2 = QFont("Segoe UI", 9)
        p.setFont(f2)
        p.setPen(QColor(150, 143, 195))
        sub_rect = QRectF(left, r.top() + 36, r.right() - left - right_w, 22)
        p.drawText(sub_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(s.host or s.ip, Qt.TextElideMode.ElideRight, int(sub_rect.width())))

        if s.speed_mbps:                                               # скорость
            p.setFont(f1)
            p.setPen(QColor(226, 222, 255))
            p.drawText(QRectF(r.right() - 190, r.top() + 10, 100, 26),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{s.speed_mbps:g}")
            p.setFont(f2)
            p.setPen(QColor(150, 143, 195))
            p.drawText(QRectF(r.right() - 190, r.top() + 36, 100, 22),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "Мбит/с")

        pill = QRectF(r.right() - 76, r.top() + 20, 64, 30)           # пинг
        if not s.ping:
            col = QColor(150, 143, 195)
        elif s.ping <= 60:
            col = QColor("#34d399")
        elif s.ping <= 150:
            col = QColor("#fbbf24")
        else:
            col = QColor("#fb7185")
        bgc = QColor(col)
        bgc.setAlpha(38)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bgc)
        p.drawRoundedRect(pill, 15, 15)
        p.setFont(f2)
        p.setPen(col)
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, f"{s.ping} мс" if s.ping else "—")
        p.restore()


def pill_button(text, checked=False):
    b = QPushButton(text)
    b.setObjectName("pill")
    b.setCheckable(True)
    b.setChecked(checked)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_icon())
        self.resize(1040, 680)
        self.setMinimumSize(900, 600)
        self.tunnel = Tunnel()
        self.tunnel.log.connect(self.add_log)
        self.tunnel.state.connect(self.on_state)
        self.servers, self.shown, self._workers = [], [], []
        self.current = None
        self.seconds = 0

        root = Bg()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(28, 24, 28, 22)
        outer.setSpacing(28)

        # ---- левая панель ----
        left = QVBoxLayout()
        left.addWidget(Logo(), 0, Qt.AlignmentFlag.AlignLeft)
        left.addStretch(1)
        self.power = PowerButton()
        self.power.clicked.connect(self.toggle)
        left.addWidget(self.power, 0, Qt.AlignmentFlag.AlignHCenter)
        self.status = QLabel("Не защищено")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub = QLabel("Нажмите на кнопку, чтобы подключиться")
        self.sub.setObjectName("muted")
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub.setWordWrap(True)
        self.clock = QLabel("")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock.setStyleSheet("font-size:15px; color:#a5f3fc; font-weight:600;")
        for w in (self.status, self.sub, self.clock):
            left.addWidget(w)
        left.addStretch(1)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        self.log.setFixedHeight(130)
        self.log.hide()
        left.addWidget(self.log)
        self.logbtn = QPushButton("Показать лог")
        self.logbtn.setObjectName("ghost")
        self.logbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logbtn.clicked.connect(self.toggle_log)
        left.addWidget(self.logbtn)
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(320)
        outer.addWidget(lw)

        # ---- правая панель ----
        right = QVBoxLayout()
        right.setSpacing(12)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск: страна, хост, IP")
        self.search.textChanged.connect(self.refill)
        self.reload = QPushButton("⟳  Обновить")
        self.reload.setObjectName("ghost")
        self.reload.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reload.clicked.connect(self.load_online)
        top.addWidget(self.search, 1)
        top.addWidget(self.reload)
        right.addLayout(top)

        pills = QHBoxLayout()
        pills.setSpacing(8)
        self.kinds = QButtonGroup(self)
        self.sorts = QButtonGroup(self)
        for i, t in enumerate(["Все", "Публичные", "Свои"]):
            b = pill_button(t, i == 0)
            self.kinds.addButton(b, i)
            pills.addWidget(b)
        pills.addStretch(1)
        cap = QLabel("Сортировка")
        cap.setObjectName("muted")
        pills.addWidget(cap)
        for i, t in enumerate(["Скорость", "Пинг", "Страна"]):
            b = pill_button(t, i == 0)
            self.sorts.addButton(b, i)
            pills.addWidget(b)
        self.kinds.idClicked.connect(self.refill)
        self.sorts.idClicked.connect(self.refill)
        right.addLayout(pills)

        self.list = QListWidget()
        self.list.setItemDelegate(ServerDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setSpacing(0)
        self.list.itemSelectionChanged.connect(self.update_target)
        self.list.itemDoubleClicked.connect(lambda *_: self.toggle())
        right.addWidget(self.list, 1)

        self.info = QLabel("")
        self.info.setObjectName("muted")
        right.addWidget(self.info)
        warn = QLabel("Публичные серверы VPN Gate содержат волонтёры. Не вводите пароли от банков "
                      "и важных аккаунтов, пока подключены к ним.")
        warn.setObjectName("muted")
        warn.setWordWrap(True)
        right.addWidget(warn)
        outer.addLayout(right, 1)

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.tick_clock)
        self.set_status("Не защищено", "off")
        self.servers = srv.load_own() + srv.load_cache()
        self.refill()
        self.load_online()
        if not is_admin():
            self.add_log("Приложение запущено без прав администратора: подключение может не сработать.")

    # ---- список ----
    def load_online(self):
        self.reload.setEnabled(False)
        self.info.setText("Загружаю список и проверяю, какие серверы живы…")
        w = Worker(srv.fetch_alive)
        w.done.connect(self.on_list)
        w.failed.connect(self.on_list_failed)
        w.finished.connect(lambda: self.reload.setEnabled(True))
        self._workers.append(w)
        w.start()

    def on_list(self, res):
        public, total, tcp_ok = res
        self.servers = srv.load_own() + public
        self.info.setText(f"В списке {len(public)} из {total} · отвечают по TCP: {tcp_ok}")
        self.refill()

    def on_list_failed(self, msg):
        self.add_log(msg)
        n = len(self.servers)
        self.info.setText("Не удалось обновить список" + (f", показан сохранённый ({n})" if n else ""))

    def refill(self, *_):
        text = self.search.text().strip().lower()
        kind, sort = self.kinds.checkedId(), self.sorts.checkedId()
        keep = (self.current_key() if self.list.currentItem() else None)
        items = [s for s in self.servers
                 if (kind == 0 or (kind == 1 and not s.own) or (kind == 2 and s.own))
                 and (not text or text in f"{s.country} {s.host} {s.ip} {s.operator}".lower())]
        if sort == 0:
            items.sort(key=lambda s: (not s.own, -s.speed_mbps))
        elif sort == 1:
            items.sort(key=lambda s: (not s.own, s.ping or 9999))
        else:
            items.sort(key=lambda s: (not s.own, s.country, -s.speed_mbps))
        self.shown = items
        self.list.blockSignals(True)
        self.list.clear()
        row = 0
        for i, s in enumerate(items):
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, s)
            self.list.addItem(it)
            if keep and (s.ip, s.host) == keep:
                row = i
        self.list.blockSignals(False)
        if items:
            self.list.setCurrentRow(row)
        self.update_target()

    def current_key(self):
        it = self.list.currentItem()
        s = it.data(Qt.ItemDataRole.UserRole) if it else None
        return (s.ip, s.host) if s else None

    def selected(self):
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def update_target(self):
        if self.tunnel.active:
            return
        s = self.selected()
        self.sub.setText(f"Сервер: {s.country} · {s.host or s.ip}" if s
                         else "В списке нет серверов")

    # ---- подключение ----
    def toggle(self):
        if self.tunnel.active:
            self.tunnel.stop()
            return
        s = self.selected()
        if not s:
            QMessageBox.information(self, APP_NAME, "В списке нет серверов.")
            return
        self.current = s
        self.add_log(f"Подключаюсь к {s.host or s.ip} ({s.country})")
        self.tunnel.start(s.config)

    def set_status(self, text, state, sub=None):
        self.power.set_state(state)
        self.status.setText(text)
        self.status.setStyleSheet(f"font-size:27px; font-weight:800; color:{TEXT_COLOR[state]};")
        if sub is not None:
            self.sub.setText(sub)

    def tick_clock(self):
        self.seconds += 1
        h, rem = divmod(self.seconds, 3600)
        m, s = divmod(rem, 60)
        self.clock.setText(f"{h:02d}:{m:02d}:{s:02d}")

    def on_state(self, st):
        c = self.current
        name = f"{c.country} · {c.host or c.ip}" if c else ""
        if st != "connected":
            self.clock_timer.stop()
            self.clock.setText("")
        if st == "connecting":
            self.set_status("Подключение…", "busy", name)
        elif st == "connected":
            self.set_status("Защищено", "on", f"{name}\nузнаю внешний IP…")
            self.seconds = 0
            self.clock.setText("00:00:00")
            self.clock_timer.start(1000)
            w = Worker(lambda: urllib.request.urlopen("https://api.ipify.org", timeout=10).read().decode())
            w.done.connect(lambda ip: self.sub.setText(f"{name}\nваш IP: {ip}"))
            w.failed.connect(lambda _: self.sub.setText(name))
            self._workers.append(w)
            w.start()
        elif st == "disconnected":
            self.set_status("Не защищено", "off")
            self.update_target()
        elif st == "failed":
            self.set_status("Не удалось подключиться", "err",
                            "Попробуйте другой сервер: волонтёрские часто недоступны")
        elif st == "installing":
            self.set_status("Первый запуск", "busy", "Устанавливаю компонент VPN, это займёт до минуты…")
        elif st == "install_failed":
            self.set_status("Не удалось установить компонент", "err",
                            "Запустите программу от имени администратора и попробуйте снова")
        elif st == "no_openvpn":
            self.set_status("Нужен OpenVPN", "err", "Установите OpenVPN Community и перезапустите программу")
            QMessageBox.warning(self, APP_NAME,
                                "Не найден OpenVPN. Установите бесплатный OpenVPN Community "
                                "(openvpn.net/community-downloads) и запустите снова.")

    def toggle_log(self):
        self.log.setVisible(not self.log.isVisible())
        self.logbtn.setText("Скрыть лог" if self.log.isVisible() else "Показать лог")

    def add_log(self, line):
        self.log.appendPlainText(line)

    def closeEvent(self, e):
        self.tunnel.stop(wait=True)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(STYLE)
    w = Main()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
