"""Today's workspace and live audio controls."""
from collections import deque
from datetime import datetime
import math

from PySide6.QtCore import Qt, QTimer, QLocale, QDate, Signal, QPointF, QSize, QRect
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QListWidget, QListWidgetItem, QDialog, QStyledItemDelegate, QStyle)


class Wave(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(46)
        self.samples = deque([0]*160, maxlen=160)
        self.setMinimumWidth(90)

    def push(self, value):
        self.samples.append(value)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        count = min(self.width()//5, len(self.samples))
        for i, v in enumerate(list(self.samples)[-count:]):
            color = QColor("#62e0c1" if v else "#41516b")
            p.setPen(QPen(color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            h = max(1, v*.2)
            x = self.width() - 3 - 5*(count-i-1)
            p.drawLine(QPointF(x, 23-h), QPointF(x, 23+h))


class Conversation(QStyledItemDelegate):
    def sizeHint(self, option, index):
        width = max(120, self.parent().viewport().width()-60)
        h = option.fontMetrics.boundingRect(QRect(0, 0, width, 100000),
            Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere, index.data()).height()
        return QSize(200, 46+h)

    def paint(self, painter, option, index):
        painter.save()
        painter.setClipRect(option.rect)
        source = index.siblingAtColumn(2).data()
        stamp = index.siblingAtColumn(1).data()
        colors = ["#6ae2c8", "#b29afe", "#ffc378", "#82c5fc", "#fd9abc"]
        color = QColor(colors[self.parent().speakers.get(source, 0) % len(colors)])
        rect = option.rect.adjusted(8, 3, -8, -3)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        selected = option.state & QStyle.StateFlag.State_Selected
        painter.setBrush(QColor("#34365a" if selected else "#202a3f"))
        painter.drawRoundedRect(rect, 10, 10)
        painter.setBrush(color)
        painter.drawEllipse(rect.left()+12, rect.top()+11, 8, 8)
        painter.setPen(color)
        painter.drawText(rect.adjusted(28, 6, -12, 0), Qt.AlignmentFlag.AlignLeft, source)
        painter.setPen(QColor("#9daec6"))
        painter.drawText(rect.adjusted(0, 6, -14, 0), Qt.AlignmentFlag.AlignRight, stamp)
        painter.setPen(QColor("#ecf1ff"))
        painter.drawText(rect.adjusted(28, 27, -14, -3),
                         Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere, index.data())
        painter.restore()


class Mini(QDialog):
    def __init__(self, owner):
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowCloseButtonHint |
                         Qt.WindowType.WindowTitleHint)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle("СтеноГраф  ·  Мини-диктофон")
        row = QHBoxLayout(self)
        self.time = QLabel()
        self.wave = Wave()
        self.action = QPushButton()
        self.action.clicked.connect(self.toggle)
        self.pause = QPushButton("Пауза")
        self.pause.clicked.connect(owner.toggle_pause)
        expand = QPushButton("Развернуть")
        expand.clicked.connect(self.reject)
        for obj in [self.time, self.wave, self.pause, self.action, expand]:
            row.addWidget(obj)
        self.setFixedSize(600, 78)
        self.finished.connect(self.restore)

    def sync(self):
        w = self.owner
        active = w.record_epoch is not None
        self.pause.setEnabled(w.pause_button.isEnabled())
        self.pause.setText(w.pause_button.text())
        self.time.setText(w.elapsed.text() if active else "Готово")
        self.action.setText("■ Стоп" if active else "● Запись")
        self.action.setEnabled((w.stop_button if active else w.record_button).isEnabled())

    def toggle(self):
        w = self.owner
        (w.stop_button if w.record_epoch is not None else w.record_button).click()
        self.sync()

    def restore(self, *_):
        if not self.owner.quitting:
            self.owner.show()
            self.owner.raise_()
            self.owner.activateWindow()


class Banner(QWidget):
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0, QColor("#302d68"))
        grad.setColorAt(.55, QColor("#27306a"))
        grad.setColorAt(1, QColor("#124c60"))
        p.setBrush(grad)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(self.rect(), 18, 18)
        for i in range(98):
            t = i/97
            x = self.width()*(.52+.45*t)
            h = (6+58*math.sin(math.pi*t)**2)*(.48+.32*math.sin(19*t)+.19*math.sin(87*t))
            y = self.height()/2 + 11*math.sin(t*13)
            p.setPen(QPen(QColor.fromRgbF(.65-.31*t, .55+.38*t, 1-.16*t, .4+.6*t),
                          3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x, y-h), QPointF(x, y+h))


class Today(QWidget):
    meeting = Signal(int)
    task = Signal(int)

    def __init__(self, db):
        super().__init__()
        self.db = db
        layout = QVBoxLayout(self)
        layout.setSpacing(18)
        head = QHBoxLayout()
        head.addWidget(QLabel("Сегодня", objectName="heading"))
        head.addStretch()
        self.date = QLabel(objectName="muted")
        head.addWidget(self.date)
        layout.addLayout(head)
        hero = Banner()
        hero.setMinimumHeight(158)
        stack = QVBoxLayout(hero)
        stack.setContentsMargins(26, 19, 26, 19)
        stack.addWidget(QLabel("Диктофон", objectName="heroTitle"))
        self.state = QLabel("Запись с микрофона и звук онлайн-встречи", objectName="heroText")
        stack.addWidget(self.state)
        actions = QHBoxLayout()
        self.new = QPushButton("+  Новая встреча", objectName="primary")
        self.add = QPushButton("+  Задача")
        actions.addWidget(self.new)
        actions.addWidget(self.add)
        actions.addStretch()
        stack.addLayout(actions)
        layout.addWidget(hero)
        row = QHBoxLayout()
        self.counts = []
        for title, color in zip(("Срок сегодня", "Просрочено", "Черновики", "Встречи сегодня"),
                                ("#ae9aff", "#ff8e9e", "#ffcc82", "#69decd")):
            card = QWidget(objectName="card")
            col = QVBoxLayout(card)
            col.setContentsMargins(18, 13, 18, 13)
            col.addWidget(QLabel(title, objectName="muted"))
            n = QLabel()
            n.setStyleSheet(f"font-size:28px; font-weight:600; color:{color}; background:transparent")
            col.addWidget(n)
            self.counts.append(n)
            row.addWidget(card)
        layout.addLayout(row)
        lists = QHBoxLayout()
        self.tasks, self.meetings = QListWidget(), QListWidget()
        for title, box, signal in [("Ближайшие задачи", self.tasks, self.task),
                                   ("Последние встречи", self.meetings, self.meeting)]:
            col = QVBoxLayout()
            col.addWidget(QLabel(title, objectName="section"))
            box.itemActivated.connect(lambda item, s=signal: s.emit(item.data(Qt.ItemDataRole.UserRole)))
            col.addWidget(box)
            lists.addLayout(col)
        layout.addLayout(lists, 1)
        layout.addWidget(QLabel("Двойной щелчок открывает встречу или задачу.", objectName="muted"))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, event):
        self.refresh()
        self.timer.start(60000)

    def hideEvent(self, event):
        self.timer.stop()

    def refresh(self):
        now = datetime.now().astimezone()
        self.date.setText(QLocale("ru_RU").toString(QDate.currentDate(), "dddd, d MMMM yyyy").capitalize())
        self.tasks.clear()
        self.meetings.clear()
        rows = self.db.rows("SELECT id,title,due,owner,state FROM tasks WHERE state IN ('open','draft') "
                            "ORDER BY state='draft',due IS NULL,julianday(due),id DESC")
        counts = [0]*4
        for i, r in enumerate(rows):
            due = datetime.fromisoformat(r['due']).astimezone() if r['due'] else None
            color = "#c8d6ed"
            when = due.strftime("%d.%m  ·  %H:%M") if due else "Без срока"
            if r['state'] == "draft":
                counts[2] += 1
                when, color = "Черновик", "#ffcc82"
            elif due and due < now:
                counts[1] += 1
                when, color = "Просрочено  ·  " + when, "#ff92a7"
            elif due and due.date() == now.date():
                counts[0] += 1
                when, color = "Сегодня  ·  " + due.strftime("%H:%M"), "#b8aaff"
            if i < 20:
                self.entry(self.tasks, r, when + ("   /   "+r['owner'] if r['owner'] else ""), color)
        for i, r in enumerate(self.db.meetings()):
            dt = datetime.fromisoformat(r["created"]).astimezone()
            counts[3] += int(dt.date() == now.date())
            if i < 20:
                self.entry(self.meetings, r, dt.strftime("%d.%m.%Y   /   %H:%M"), "#87e2d4")
        for box, value in zip(self.counts, counts):
            box.setText(str(value))
        for widget, title in [(self.tasks, "Нет активных задач"), (self.meetings, "Создайте первую встречу")]:
            if not widget.count():
                QListWidgetItem(title, widget).setFlags(Qt.ItemFlag.NoItemFlags)

    @staticmethod
    def entry(widget, row, detail, color):
        item = QListWidgetItem(row["title"]+"\n"+detail, widget)
        item.setData(Qt.ItemDataRole.UserRole, row["id"])
        item.setForeground(QColor(color))
        item.setToolTip(row["title"])

