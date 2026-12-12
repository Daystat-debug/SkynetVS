"""Owner view of durable reminders and unread timer signals. Text is always data."""
import time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout,QLabel,QLineEdit,QListWidget,QPushButton

from .responses import preview


class Inbox:
    def __init__(self,view,layout):
        self.view = view
        self.rows = None
        self.summary = QLabel()
        self.query = QLineEdit(placeholderText="Найти по тексту или дате…")
        self.query.setClearButtonEnabled(True)
        self.items = QListWidget()
        self.items.setWordWrap(True)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        self.read = QPushButton("Прочитано")
        self.remove = QPushButton("Отменить напоминание…")
        for widget in (self.summary,self.query,self.items,self.note):
            layout.addWidget(widget)
        controls = QHBoxLayout()
        controls.addWidget(self.read)
        controls.addWidget(self.remove)
        layout.addLayout(controls)
        self.items.currentRowChanged.connect(self.selection)
        self.query.textChanged.connect(self.filter)
        self.read.clicked.connect(self.mark_one)
        self.remove.clicked.connect(self.remove_one)
        self.selection()

    def current(self):
        item = self.items.currentItem()
        return item.data(Qt.UserRole) if item and not item.isHidden() else None

    def selection(self):
        row = self.current()
        self.read.setEnabled(bool(row and row.status=="due"))
        self.remove.setEnabled(bool(row and not row.timer))

    def filter(self):
        text = self.query.text().casefold().strip()
        for i in range(self.items.count()):
            item = self.items.item(i)
            item.setHidden(text not in item.text().casefold())
        if not self.current():
            self.items.setCurrentRow(-1)
        self.selection()

    def refresh(self,rows):
        if rows==self.rows:
            return
        selected = self.current()
        self.rows = rows
        self.items.clear()
        labels = {"due":"Новое","waiting":"Запланировано","read":"Прочитано"}
        counts = dict.fromkeys(labels,0)
        for group in labels:
            for r in rows:
                if r.status!=group:
                    continue
                counts[group] += 1
                when = time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(r.deadline))
                title = "Таймер" if r.timer else labels[group]
                self.items.addItem(f"{title}   ·   {when}\n{r.body}")
                item = self.items.item(self.items.count()-1)
                item.setData(Qt.UserRole,r)
                if selected==r:
                    self.items.setCurrentItem(item)
        self.filter()
        n = counts["due"]
        self.view.buttons[5].setText("Напоминания"+(f"  ·  {n}" if n else ""))
        self.view.read_all.setEnabled(n>0)
        self.view.read_all.setText(f"Все прочитаны ({n})" if n else "Нет новых")
        self.summary.setText(f"Новых   {n}      Запланировано   {counts['waiting']}      Прочитано   {counts['read']}")

    def mark_one(self):
        row = self.current()
        if row and row.status=="due":
            self.mark((row,))

    def mark(self,rows):
        if not rows:
            return
        h = self.view.host
        try:
            h.mark_read(rows)
            self.refresh(h.world.notices())
            msg = f"Отмечено прочитанными — {len(rows)}."
            if h.pending and any(r.timer for r in rows):
                msg += " Сбросьте прежний вопрос и повторите команду целиком."
        except ValueError:
            msg = "Список изменился. Проверьте уведомления заново."
        except Exception:
            msg = "Прочтение не подтверждено. Проверьте список после перезапуска."
        self.note.setText(msg)
        self.view.write("Уведомления",msg)

    def remove_one(self):
        row = self.current()
        if not row or row.timer:
            return
        view = self.view
        h = view.host
        if view.worker or view.standby or h.pending or h.dictating():
            self.note.setText("Сначала завершите голосовой ввод, диктовку или текущий диалог.")
            return
        try:
            draft = h.draft_removal(row)
            if draft.get("code")!="action":
                self.note.setText("Не удалось подготовить отмену. Проверьте список и диагностику.")
                return
            if not view.confirm(preview(draft)):
                h.cancel()
                self.note.setText("Вы отказались от отмены.")
                return
            result = view.client.invoke("approve",draft["nonce"])
            self.note.setText(result["message"])
            view.write("Напоминания",result["message"])
            self.refresh(h.world.notices())
        except Exception:
            h.cancel()
            self.note.setText("Проверьте состояние списка и диагностику перед новым действием.")
