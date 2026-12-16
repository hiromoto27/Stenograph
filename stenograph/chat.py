"""Local chat page. Render only escaped text and references issued by the app."""
from dataclasses import replace
from html import escape
import json
from datetime import datetime

from PySide6.QtCore import Slot
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from .jobs import BackgroundCall
from .memory import ask, history, current


class Chat(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner, self.db, self.job = owner, owner.db, None
        self.links = []
        box = QVBoxLayout(self)
        box.addWidget(QLabel("Чат с базой знаний", objectName="heading"))
        box.addWidget(QLabel("Вопросы и ответы хранятся на этом компьютере. Нажмите на источник для проверки.", objectName="muted"))
        self.threads, self.left, self.right = QComboBox(), QComboBox(), QComboBox()
        for widget in (self.threads, self.left, self.right):
            widget.setMinimumContentsLength(12)
            widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.new = QPushButton("+ Новый диалог")
        self.remove = QPushButton("Удалить диалог")
        self.new.clicked.connect(lambda: self.threads.setCurrentIndex(0))
        self.remove.clicked.connect(self.delete)
        self.threads.currentIndexChanged.connect(self.render)
        self.left.currentIndexChanged.connect(self.scope_changed)
        self.semantic = QCheckBox("По смыслу · BGE-M3")
        self.quotes = QCheckBox("Только цитаты")
        self.transcript = QTextBrowser()
        self.transcript.setOpenLinks(False)
        self.transcript.anchorClicked.connect(self.open_link)
        self.input = QLineEdit()
        self.input.setMaxLength(600)
        self.input.setPlaceholderText("Что обещали заказчику по объекту 2326?")
        self.input.returnPressed.connect(self.send)
        self.send_button = QPushButton("Спросить", objectName="primary")
        self.send_button.clicked.connect(self.send)
        self.status = QLabel("", objectName="muted")
        self.status.setWordWrap(True)
        for group in [(self.threads, self.new, self.remove), (self.left, self.right),
                      (self.semantic, self.quotes), (self.transcript,), (self.status,), (self.input, self.send_button)]:
            row = QHBoxLayout()
            for widget in group:
                row.addWidget(widget, int(isinstance(widget, (QLineEdit, QComboBox, QTextBrowser))))
            box.addLayout(row, int(self.transcript in group))

    def busy(self):
        return self.job is not None

    def showEvent(self, event):
        if not self.busy():
            draft = self.input.text()
            scope = [self.left.currentData(), self.right.currentData()]
            self.refresh(self.threads.currentData())
            if not self.threads.currentData():
                for combo, mid in zip((self.left,self.right), scope):
                    combo.setCurrentIndex(max(0, combo.findData(mid)))
            self.input.setText(draft)

    def refresh(self, active=None):
        scope = [self.left.currentData(), self.right.currentData()]
        meetings = self.db.meetings()
        for combo, title, mid in zip((self.left,self.right), ("Вся база", "Сравнить с…"), scope):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(title, None)
            for m in meetings:
                combo.addItem(m["created"][:10]+"  ·  "+m["title"], m["id"])
            combo.setCurrentIndex(max(0, combo.findData(mid)))
            combo.blockSignals(False)
        self.threads.blockSignals(True)
        self.threads.clear()
        self.threads.addItem("Новый диалог", None)
        for r in self.db.rows("SELECT * FROM chats ORDER BY id DESC"):
            self.threads.addItem(r["title"], r["id"])
        self.threads.setCurrentIndex(max(0, self.threads.findData(active)))
        self.threads.blockSignals(False)
        self.render()

    def scope_changed(self):
        if not self.left.currentData():
            self.right.setCurrentIndex(0)
        self.right.setEnabled(bool(self.left.currentData()) and not self.threads.currentData() and not self.busy())

    def render(self):
        chat = self.threads.currentData()
        self.links.clear()
        self.remove.setEnabled(bool(chat))
        self.input.clear()
        self.left.setEnabled(not chat)
        if not chat:
            self.left.setCurrentIndex(0)
            self.scope_changed()
            self.transcript.setHtml("<h2>О чём договорились?</h2><p>Выберите одну встречу, две для сравнения "
                                    "или всю базу.</p><p>• Что решили по объекту 2326?</p>"
                                    "<p>• Кто отвечает за монтаж?</p><p>• Как изменились сроки?</p>")
            self.status.setText("Для ответа используется модель протоколов. Для цитат модель не нужна.")
            return
        scope = json.loads(self.db.rows("SELECT scope FROM chats WHERE id=?", (chat,))[0]["scope"])
        for box, mid in zip((self.left, self.right), scope+[None,None]):
            box.setCurrentIndex(max(0, box.findData(mid)))
        self.scope_changed()
        lines = []
        for turn in history(self.db, chat):
            when = datetime.fromisoformat(turn["created"]).astimezone().strftime("%d.%m.%Y %H:%M")
            lines.append(f'<p style="color:#94aaca">{when}</p><h3>{escape(turn["question"])}</h3>')
            answer = json.loads(turn["answer"])
            if answer["warning"]:
                lines.append("<p>"+escape(answer["warning"])+"</p>")
            for c in answer["claims"]:
                src = c["source"]
                self.links.append(src)
                lines.append(f'<p>{escape(c["text"])}</p><blockquote>{escape(c["quote"])}</blockquote>'
                             f'<a style="color:#9eaeff" href="ref:{len(self.links)-1}">{escape(src["label"])}</a>')
            lines.append("<hr>")
        self.transcript.setHtml("".join(lines))
        scroll = self.transcript.verticalScrollBar()
        scroll.setValue(scroll.maximum())
        self.status.setText("Последние 30 ответов на момент запроса. Для другой выборки начните новый диалог.")

    def open_link(self, url):
        if url.scheme() != "ref" or not url.path().isdecimal() or int(url.path()) >= len(self.links):
            return
        src = self.links[int(url.path())]
        if not current(self.db, src):
            return self.owner.info("Источник изменён или удалён. Повторите вопрос для актуального ответа.")
        self.owner.open_document(src)

    def delete(self):
        chat = self.threads.currentData()
        if chat and not self.busy() and QMessageBox.question(self, "Удалить диалог?",
                "Удалить вопросы и ответы? Материалы встреч сохранятся.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.db.execute("DELETE FROM chats WHERE id=?", (chat,))
            self.refresh()

    def send(self):
        question = self.input.text().strip()
        if not question or self.busy() or self.owner.quitting:
            return
        chat = self.threads.currentData()
        scope = [b.currentData() for b in (self.left,self.right) if b.currentData()]
        if len(scope) != len(set(scope)):
            return self.owner.info("Выберите две разные встречи.")
        semantic, quotes = self.semantic.isChecked(), self.quotes.isChecked()
        model = semantic or not quotes
        if model and (problem := self.owner.dispatch.admit("чат")):
            return self.owner.info(problem)
        settings = replace(self.owner.settings)
        self.job = BackgroundCall(lambda: ask(self.db, settings, chat, scope, question, semantic, quotes), self)
        self.job.completed.connect(self.done)
        self.job.error.connect(self.failed)
        self.job.finished.connect(self.finished)
        self.setEnabled(False)
        self.status.setText("Ищу источники…")
        if model:
            self.owner.dispatch.start("чат", self.job)
        else:
            self.job.start()

    @Slot(object)
    def done(self, chat):
        self.input.clear()
        self.refresh(chat)

    @Slot(str)
    def failed(self, reason):
        self.status.setText(reason)

    @Slot()
    def finished(self):
        self.job.deleteLater()
        self.job = None
        self.setEnabled(True)
        self.scope_changed()
        self.input.setFocus()
