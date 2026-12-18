"""Local review of inactive greetings. No raw recording, model write or action synthesis."""
import sqlite3

from PySide6.QtWidgets import QApplication,QDialog,QListWidget,QVBoxLayout

from .profile import check,tts_cache_dir


def listen(view):
    """Offer one isolated sample, even after an addressed command in standby."""
    if view.worker or view.exiting or view.host.closed or view.host.pending or view.port.background:
        view.lesson_note.setText("Завершите ввод и повторите попытку.")
        return
    view.cancel()
    host = view.host
    try:
        check(not host.dictating() and not host.blocked("START_LEARNING"),"example_busy")
        stamp = view.reply_binding()
        opts = dict(view.options,finish_phrase=False,interrupt=False,network=False)
        if not view.confirm("Добавить пример приветствия? Дежурство отключено.\n"
                            "Разрешить один голосовой ввод до "+str(opts["seconds"])+" с? "
                            "После включения микрофона произнесите новое приветствие без обращения. "
                            "Перед сохранением текста я спрошу разрешение."):
            view.lesson_note.setText("Ввод примера отменён.")
            return
        check(not host.closed and not view.exiting and not view.worker and view.stack.currentIndex()==2
              and stamp==view.reply_binding() and not host.pending,"example_changed")
        if opts.get("voice")=="edge" and (view.modern_active or getattr(host,"policy","strict_lab")=="ergonomic"):
            opts["online_once"] = True
            opts["edge_direct"] = True
            opts["tts_cache_dir"] = tts_cache_dir(host.profile.path)
            if opts.get("spoken") and hasattr(view,"warm_edge_socket_if_ready"):
                view.warm_edge_socket_if_ready()
        speech = view.speech
        def collect(cancel):
            if opts["spoken"] and not speech.play("Назовите новое приветствие.",opts,cancel):
                return None
            if not cancel.is_set():
                return speech.hear(opts,cancel)
        view.lesson_note.setText("Одно приветствие для очереди. Нажмите «Остановить звук», чтобы отменить.")
        view.audio("example",collect)
    except (ValueError,OSError,sqlite3.Error):
        view.lesson_note.setText("Ввод недоступен. Проверьте режим, разрешения и состояние профиля.")


def complete(view,ticket,result):
    try:
        valid = view.stack.currentIndex()==2 and not QApplication.activeModalWidget() and not view.exiting
        proposal = view.client.voice.finish_sample(ticket,result if valid else None,example=True)
        if not proposal:
            view.lesson_note.setText("Пример не принят или время вышло. Текст не добавлен.")
            return
        answer = view.handle(proposal)
        view.lesson_note.setText(answer["message"] if answer else "Пример не сохранён.")
    except (OSError,ValueError,sqlite3.Error) as exc:
        view.host.cancel()
        view.lesson_note.setText({
            "example_duplicate":"Этот пример уже есть в очереди.",
            "example_limit":"В очереди 128 примеров. Сначала разберите их.",
            "example_invalid":"Нужна новая фраза из 2–16 русских слов без команд и отрицаний.",
            "reserved_phrase":"Это уже команда или личная фраза. Она не исполнялась.",
        }.get(str(exc),"Проверьте очередь и состояние профиля."))


def review(view):
    from .desk import button,label,row
    if view.worker or view.host.closed or view.host.pending or view.exiting or view.port.background:
        view.lesson_note.setText("Завершите ввод и повторите попытку.")
        return
    view.cancel()
    h = view.host
    try:
        items = h.memory.examples.rows(h.context)
        binding = view.reply_binding()
        dialog = QDialog(view)
        dialog.setWindowTitle("Примеры приветствий")
        dialog.setMinimumWidth(510)
        box = QVBoxLayout(dialog)
        box.addWidget(label("Очередь · "+view.context.currentText(),"brand"))
        box.addWidget(label("Эти примеры не меняют модель и не вызывают ответ. "
                            "Можно перенести один в личные фразы для точного совпадения."))
        entries = QListWidget()
        for item in items:
            entries.addItem(item.text)
        box.addWidget(entries)
        if not items:
            box.addWidget(label("В этом контексте очередь пуста."))
        activate = button("В личные фразы",dialog.accept,"primary")
        withdraw = button("Удалить",lambda:dialog.done(2))
        close = button("Закрыть",dialog.reject)
        for action in (activate,withdraw):
            action.setEnabled(False)
            action.setAutoDefault(False)
        close.setDefault(True)
        def select():
            selected = len(entries.selectedItems())==1
            activate.setEnabled(selected)
            withdraw.setEnabled(selected)
        entries.itemSelectionChanged.connect(select)
        close.setFocus()
        box.addLayout(row(activate,withdraw,close))
        choice = dialog.exec()
        index = entries.currentRow() if entries.selectedItems() else -1
        dialog.deleteLater()
        if choice not in (1,2) or not 0<=index<len(items):
            return
        check(binding==view.reply_binding() and not view.exiting and not h.closed,"example_changed")
        proposal = view.client.invoke("use_example" if choice==1 else "withdraw_example",items[index])
        result = view.handle(proposal)
        view.lesson_note.setText(result["message"] if result else "Отменено.")
    except (ValueError,OSError,sqlite3.Error):
        view.lesson_note.setText("Не удалось проверить пример. Проверьте профиль и текущие привязки.")
