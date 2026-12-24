"""Local owner facade. Control verbs never come from the language parser."""
from dataclasses import asdict
import time

from .profile import check
from .voice import Voice


def describe(r,*,ergonomic=False):
    status = r["status"]
    if status=="SUCCEEDED":
        if r.get("action")=="SET_TIMER":
            return "Таймер установлен до "+time.strftime("%d.%m %H:%M:%S",time.localtime(r["deadline"]))
        if r.get("action")=="CANCEL_TIMER":
            return "Таймер отменён."
        if r.get("native"):
            return r.get("value") or "Результат проверен · "+r["skill"]
        if r.get("created_reminder"):
            info = r["created_reminder"]
            return f"Напоминание сохранено: {info['local']} · {info['body']}."
        if r.get("deleted_reminder"):
            info = r["deleted_reminder"]
            return f"Напоминание отменено: {info['local']} · {info['body']}."
        return "Изменено в лабораторном профиле · "+r["skill"]+" · версия "+str(r["revision"])
    if status=="WAITING":
        waiting = {
            "launch_lookup": "Проверяю программу…",
            "launch_busy": "Запускаю программу…",
            "media_lookup": "Проверяю проигрыватель…",
            "media_busy": "Выполняю команду проигрывателя…",
            "yandex_music_launch": "Запускаю Яндекс Музыку…",
            "window_lookup": "Проверяю активное окно…",
            "close_lookup": "Сверяю окно и программу…",
            "close_busy": "Проверяю закрытие окна…",
            "capture_start": "Запускаю запись…",
            "recording_busy": "Завершаю запись…",
            "copy_busy": "Сохраняю копию записи…",
            "audio_busy": "Проверяю остановку звука…",
        }
        return waiting.get(r.get("code"),"Жду ответ сервиса. До завершения запроса новые действия приостановлены.")
    if status=="SUBMITTED":
        if ergonomic:
            from .responses import submitted_reply
            natural = submitted_reply(r)
            if natural:
                return natural
        return "Запрос передан Windows. Конечный результат не подтверждён."
    if status=="ASK" and r["code"]=="windows":
        if ergonomic:
            from .responses import windows_ask_reply
            return windows_ask_reply(r)
        return "Разрешить действие Windows?"
    if status=="ASK":
        if r["code"]=="ask_target":
            return r["preview"]["prompt"]
        if r["code"]=="ask_provider":
            names = "» или «".join(r["preview"]["providers"])
            if ergonomic:
                return f"Где искать «{r['preview']['query']}»? Ответьте «{names}»."
            return f"Где искать «{r['preview']['query']}»? Ответьте «{names}». Перед отправкой я попрошу подтверждение."
        if r["code"]=="ask_search":
            return f"Что найти в {r['preview']['provider']}? Скажите «запрос» и текст для поиска."
        return {"ask_unit":"В каких единицах?", "ask_duration":"На какое время?",
                "ask_reminder":"Какое напоминание отменить?",
                "ask_window":"Какое окно закрыть?",
                "replace":"Заменить текущий таймер?", "learn":"Сохранить привязку?",
                "queue_example":"Добавить пример?", "withdraw_example":"Удалить пример?",
                "use_example":"Применить как личную фразу?", "action":"Подтвердить операцию?"}[r["code"]]
    if status=="ANSWER":
        if r.get("skill")=="LIST_REMINDERS" and isinstance(r["value"],list):
            return "\n".join(time.strftime("%d.%m %H:%M:%S",time.localtime(item["deadline"]))+" · "+item["body"]
                             for item in r["value"]) or "Напоминаний нет."
        return str(r["value"])
    if status=="QUEUED":
        return "Пример сохранён в очереди. Личная фраза не включена. Модель не изменена."
    if status=="WITHDRAWN":
        return "Пример удалён из очереди."
    if status=="LEARNED":
        return "Привязка сохранена."
    if status=="REPLAY":
        return "Событие уже принято."
    if status=="UNKNOWN":
        return "Результат не подтверждён. Повтор не выполнялся."
    if status=="CLARIFY":
        return r.get("message") or "Уточните дату, время или поправку."
    if status=="SAME":
        return "Время осталось прежним. Проверьте карточку."
    if status=="CANCELLED":
        return "Предложение отменено."
    if status=="CAPTURED":
        return "Поправка принята на проверку."
    return "Отклонено · "+r["code"]


class Console:
    def __init__(self,host):
        self.host = host
        self.voice = Voice(host)

    def invoke(self,verb,*args):
        h = self.host
        if verb=="text" and 1<=len(args)<=3:
            if len(args)==1 or not args[1]:
                h.expire_own_reminder()
            r = h.submit(h.event(*args))
        elif verb=="capture_edit" and len(args)==3:
            return h.capture_edit(*args)
        elif verb=="apply_edit" and len(args)==1:
            r = h.apply_edit(*args)
            if r.get("status") in ("SAME","CANCELLED","CLARIFY"):
                return dict(r,message=r.get("message") or describe(r))
        elif verb=="approve" and len(args)==1:
            r = h.confirm(*args)
        elif verb in ("reject","dismiss") and len(args)==1:
            r = h.decline(args[0],question=verb=="dismiss")
            if r["status"]=="CANCELLED":
                return r
        elif verb=="teach" and len(args)==3:
            r = h.draft(*args)
        elif verb=="teach_direct" and len(args)==3:
            r = h.draft(*args,direct_owner=True)
        elif verb in ("use_example","withdraw_example") and len(args)==1:
            r = h.review_example(args[0],withdraw=verb=="withdraw_example")
        elif verb=="inspect" and not args:
            h.ready()
            return dict(status="STATE",context=h.context,epoch=h.epoch,scope=h.profile.scope,
                        format=h.profile.inspect(),knowledge=h.memory.records(),
                        workspace=h.world.snapshot(),timer=asdict(h.world.reader.read()),
                        disabled=[row[0] for row in h.profile.db.execute("SELECT skill FROM disabled")],
                        alerts=h.world.alerts())
        elif verb=="collect_recording" and not args:
            r = h.collect_recording()
            if r is None:
                return None
        elif verb=="collect_background" and not args:
            r = h.collect_background()
            if r is None:
                return None
        elif verb=="cancel_reminder_id" and len(args)==1:
            r = h.cancel_reminder_by_id(args[0])
        elif verb=="restore_reminder" and len(args)==2:
            r = h.restore_reminder(args[0],args[1])
        elif verb=="start_recording_direct" and len(args)==1:
            r = h.start_recording_direct(args[0])
        elif verb=="cancel" and not args:
            h.stop_background()
            self.voice.reset()
            return dict(status="CANCELLED")
        elif verb in ("listen","standby") and not args:
            return asdict(self.voice.open(wake=verb=="standby"))
        elif verb=="final" and len(args)==2:
            return self.voice.receive(*args,final=True) or dict(status="IGNORED")
        elif verb=="stream_field" and len(args)==3:
            return self.voice.stream_field(*args)
        elif verb=="rollback_stream_field" and len(args)<=1:
            return self.voice.rollback_stream_field(args[0] if args else "")
        elif verb=="review_field" and len(args)==3:
            r = self.voice.accept_field(*args) or dict(status="DENIED",code="late_voice")
        elif verb=="review_answer" and len(args)==2 and type(args[1]) is str:
            r = self.voice.accept_local(args[0],answer=args[1]) or dict(status="DENIED",code="late_voice")
        elif verb=="review" and len(args)==1:
            r = self.voice.accept_local(*args) or dict(status="DENIED",code="late_voice")
        elif verb in ("save","restore","context","revoke","erase","disable","enable","ack","reviewed","program"):
            check(len(args)==int(verb not in ("save","restore")),"arity")
            h.admin(verb,*args)
            return dict(status="UPDATED")
        else:
            raise ValueError("unsupported_control")
        ergonomic = getattr(h,"policy","strict_lab")=="ergonomic"
        response = describe(r,ergonomic=ergonomic)
        from .responses import message
        response = message(r,response,ergonomic=ergonomic)
        return dict(r,message=response)
