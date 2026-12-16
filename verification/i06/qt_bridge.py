"""Opt-in I06 text experiment. Only inside a disposable replacement.session.
No production imports of verification modules. No operating system or voice port.
"""
from skynet.indication import Core, Mic, VoiceState
from skynet.ui import DesktopShellCoordinator, HostCommandService, VoiceSourceAdapter
from .replacement import ReminderConsole


class ReminderWindow(DesktopShellCoordinator):
    """This isolated view accepts only a reminder and its own calendar edits."""

    def __init__(self, client, workarea):
        if not isinstance(client, ReminderConsole):
            raise TypeError("disposable I06 session required")
        self.binding = None
        super().__init__(HostCommandService(client),
                         VoiceSourceAdapter(lambda: VoiceState(Core.IDLE, Mic.OFF, False)),
                         orb_backend="cpu", animated=False, workarea=workarea)
        self.expanded.setWindowTitle("I06 · Одноразовая проверка напоминаний")
        self.expanded.voice_sub.setText("Только напоминания · данные будут удалены при выходе")
        for view in (self.expanded, self.compact):
            view.btn_voice.setEnabled(False)

    def _explain(self, text, message):
        self.state.last_result_text = message
        self.state.draft_text = text
        self._apply_all()

    def approve_decision(self, card_id):
        # A failed or still-unsubmitted correction must never execute the previous time.
        if self.state.draft_text.strip() and card_id == self.state.card_id():
            self._explain(self.state.draft_text, "Сначала отправьте поправку или очистите строку и проверьте прежнее время.")
            return
        super().approve_decision(card_id)

    def submit_command(self, text, card_id=None):
        state = self.state
        if not text.strip() or card_id is None or card_id != state.card_id():
            return
        if self._expire_stale_pending() or self._draft_after_expiry:
            self._draft_after_expiry = ""
            return self._explain(text, "Срок истёк. Текст сохранён. Начните заново с полной команды.")
        invoke = self.commands.client.invoke
        old = state.pending_decision
        if old is not None:
            if not self.binding or card_id != self.binding[0]:
                return self._explain(text, "Карточка изменилась. Текст сохранён.")
            result = invoke("capture_edit", *self.binding, text)
            if result["status"] == "CAPTURED":
                result = invoke("apply_edit", result["ticket"])
        else:
            result = invoke("begin_reminder", text)
        if old is not state.pending_decision or card_id != state.card_id():
            return
        status = result["status"]
        if status == "ASK" and result.get("version") and result["preview"]["skill"] == "CREATE_REMINDER":
            out = self.commands._interpret(text, result)
            dec = out.decision
            self.binding = dec.nonce, result["version"]
            if old is not None:
                old.resolved = True
            dec.params_text = f"Вариант {result['version']}. Проверьте дату и время."
            # Keep both the literal input and the actual normalized storage target.
            out.message = f"Вы ввели «{result['literal']}». Подтвердите время на карточке."
            state.last_user_text = text
            state.draft_text = ""
            state.blocked_second_request = None
            self._consume_outcome(text, out)
            return
        if status == "SAME":
            return self._explain("", "Время осталось прежним. Проверьте карточку.")
        if status == "CANCELLED":
            self.binding = state.pending_decision = None
            if result.get("reason") == "switch":
                return self._explain(text, "Предложение отменено. Другая задача не запущена.")
            return self._explain("", "Предложение отменено. Напоминание не создано.")
        if status == "CLARIFY" or result.get("code") == "not_edit":
            message = ("Уточните поправку. Время в карточке не менялось." if old else
                       "Введите полную команду с днём, временем и темой.")
            return self._explain(text, message)
        if old and result.get("code") in ("stale", "changed"):
            self.binding = state.pending_decision = None
        self._explain(text, "Проверьте состояние и срок предложения. Текст сохранён.")
