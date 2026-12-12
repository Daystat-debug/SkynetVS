"""One sequencer and explicit, single-use local consent. No external plugins."""
from dataclasses import dataclass, asdict
import re
import sqlite3
import threading
import time

from .clockwork import Reader, TimerWriter
from .effects import Workspace
from .intents import interpret, Intent, QUESTIONS
from .kernel.coordinator import Coordinator, Turn, digest
from .kernel.journal import Journal
from .knowledge import Lesson, CONTEXTS, PHRASE_READS, phrase_key,phrase_label
from .memory import Memory
from .profile import Profile, token, transaction, check
from .workspace import SKILLS, CONSENT, reminders, select_reminder

TIMERS = {"SET_TIMER","CANCEL_TIMER"}
READS = {"GREET","TIMER_STATUS","LIST_REMINDERS","ACTIVE_WINDOW_INFO","STOP_TALKING","STOP_LISTEN"}


@dataclass(frozen=True)
class Event:
    session: str
    epoch: int
    id: str
    expires: int
    text: str
    reply: str = ""


def refuse(reason):
    return dict(status="DENIED",code=reason)


class Host:
    def __init__(self,name,create=False,*,clock=lambda:int(time.time()),step=lambda point:None,platform=None):
        self.platform = platform
        self.lock = threading.RLock()
        self.closed = False
        self.clock = clock
        self.session = token()
        self.epoch = 0
        self.context = "home"
        self.pending = None
        self.profile = p = Profile(name,create,desktop=platform is not None)
        try:
            if platform:
                platform.attach(p)
            self.memory = Memory(p)
            self.world = Workspace(p,clock,step)
            self.timer = Coordinator(Journal(p.path/"timer.db",p.scope),self.session,
                TimerWriter(p,clock),Reader(p),clock,lambda _:None)
            self.recovery = [self.timer.reconcile(),self.world.reconcile()]
        except BaseException:
            self.close()
            raise

    def close(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                self.cancel()
                if hasattr(self,"timer"):
                    self.timer.journal.close()
                self.profile.close()

    def cancel(self):
        with self.lock:
            self.epoch += 1
            self.pending = None

    def ready(self):
        check(not self.closed,"retired")
        now = self.clock()
        check(self.profile.db.execute("SELECT watermark FROM meta").fetchone()[0]<=now,"clock_reversed")
        return now

    def event(self,text,reply="",uid=None):
        with self.lock:
            return Event(self.session,self.epoch,uid or token(),self.ready()+15,text,reply)

    def admin(self,verb,value=None):
        """Owner UI only. Never called by language, speech or memory."""
        with self.lock:
            self.ready()
            self.cancel()
            p = self.profile
            if verb=="context":
                check(value in CONTEXTS,"context")
                self.context = value
            elif verb in ("disable","enable"):
                check(value in SKILLS|TIMERS or self.platform and value in self.platform.skills,"skill")
                with transaction(p.db) as db:
                    p.bump()
                    if verb=="disable":
                        db.execute("INSERT OR IGNORE INTO disabled VALUES(?)",(value,))
                    else:
                        db.execute("DELETE FROM disabled WHERE skill=?",(value,))
            elif verb=="reviewed" and self.platform:
                self.platform.reviewed(value)
            elif verb in ("erase","revoke"):
                self.memory.remove(value,verb=="erase")
            elif verb=="save":
                self.memory.checkpoint()
            elif verb=="restore":
                self.memory.restore()
            elif verb=="ack":
                with transaction(p.db):
                    p.bump()
                self.world.acknowledge(value)
            else:
                raise ValueError("admin")

    def draft(self,kind,name,value):
        with self.lock:
            self.ready()
            self.cancel()
            if kind=="phrase":
                from .language import parse
                name = phrase_key(name)
                check(self.platform and not self.dictating() and parse(name,self.ready()).skill=="DENY",
                      "reserved_phrase")
                check(self.memory.resolve("phrase",self.context,name).state=="missing","already_bound")
            lesson = Lesson(kind,self.context,name.lower().replace("ё","е"),value)
            check(lesson.valid(),"invalid_lesson")
            return self.ask("learn",lesson,asdict(lesson))

    def personal(self,text):
        """Called only for complete out-of-grammar input, never for a pending answer."""
        return self.memory.resolve("phrase",self.context,phrase_key(text))

    def dictating(self):
        if self.platform:
            return self.platform.dictation is not None
        return self.world.snapshot()[2]["dictation"]

    def stamp(self):
        return digest([self.world.snapshot(),asdict(self.world.reader.read())])

    def ask(self,kind,payload,preview,expires=None,stamp=None):
        nonce = token()
        until = self.clock()+15
        if expires is not None:
            until = min(expires,until)
        self.pending = (nonce,until,kind,payload,self.profile.version,stamp or self.stamp())
        return dict(status="ASK",code=kind,nonce=nonce,until=until,preview=preview)

    def confirm(self,nonce):
        with self.lock:
            current = self.pending
            self.cancel()
            if not current or current[0]!=nonce or self.closed:
                return refuse("stale")
            _,expires,kind,payload,revision,generation = current
            try:
                now = self.ready()
                if now>=expires or revision!=self.profile.version or generation!=self.stamp():
                    return refuse("changed")
                if kind=="learn":
                    uid = self.memory.activate(payload,nonce,now)
                    return dict(status="LEARNED",id=uid)
                if kind=="windows":
                    return self._perform(*payload[:4],confirmed=True,stamp=generation,plan=payload[4])
                if kind=="action":
                    return self._perform(*payload,confirmed=True,stamp=generation)
                if kind=="replace":
                    return self._submit(Event(self.session,self.epoch,token(),expires,"да",nonce),current,True)
                return refuse("not_confirmation")
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")
            except ValueError as exc:
                return refuse(str(exc))

    def submit(self,event):
        with self.lock:
            if self.closed:
                return refuse("retired")
            try:
                return self._submit(event,self.pending,False)
            except ValueError as exc:
                self.cancel()
                return refuse(str(exc))
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")

    def _submit(self,event,pending,owner):
        if (type(event) is not Event or type(event.session) is not str
            or event.session!=self.session or type(event.epoch) is not int
            or type(event.expires) is not int or type(event.id) is not str
            or not re.fullmatch("[a-z0-9_-]{1,64}",event.id) or type(event.reply) is not str
            or type(event.text) is not str or len(event.text)>256 or not event.text.isprintable()):
            return refuse("invalid")
        p = self.profile
        now = self.ready()
        op = digest([p.scope,event.id])[:32]
        binding = digest(asdict(event))
        with transaction(p.db) as db:
            prior = db.execute("SELECT hash FROM events WHERE id=?",(op,)).fetchone()
            if prior:
                return dict(status="REPLAY" if prior[0]==binding else "DENIED",code="consumed")
            if event.epoch!=self.epoch or not now<event.expires<=now+15:
                return refuse("late")
            db.execute("INSERT INTO events VALUES(?,?,'consumed')",(op,binding))
            db.execute("UPDATE meta SET watermark=?",(now,))
            p.bump()
        self.cancel()
        if event.reply:
            if (not pending or pending[0]!=event.reply or now>=pending[1]
                    or pending[4]+1!=p.version or pending[5]!=self.stamp()
                    or pending[2] not in QUESTIONS|{"replace"}
                    or (pending[2]=="replace" and not owner)):
                return refuse("expired_or_untrusted")
            if pending[2] in {"ask_duration","ask_unit","replace"}:
                reply = event.text
                if self.platform and pending[2]=="ask_duration":
                    from .temporal import timer_reply
                    reply = timer_reply(reply)
                return self._perform(event,Intent("SET_TIMER",reply),None,pending[3],confirmed=True)
        platform = self.platform
        if event.reply:
            slot = pending[3]
            if not platform or self.dictating() or platform.generation!=slot.generation:
                return refuse("stale_target")
            intent = slot.fill(event.text)
            if not intent or intent.skill!=slot.skill or not intent.value:
                return refuse("search_reply" if pending[2]=="ask_search" else "target_reply")
        elif self.dictating():
            if platform:
                from .language import parse
                literal = re.fullmatch(r"буквально +(.+)",event.text,re.I)
                command = Intent("APPEND_DRAFT",literal[1]) if literal else parse(event.text)
                intent = (command if literal or command.skill in {"DICTATION_MODE_OFF","PRESS_ENTER","PRESS_TAB",
                          "PRESS_BACKSPACE","STOP_TALKING","STOP_LISTEN","STOP_RECORDING"}
                          else Intent("APPEND_DRAFT",event.text))
            elif event.text.lower().strip()=="выключи диктовку":
                intent = Intent("DICTATION_MODE_OFF")
            else:
                intent = Intent("APPEND_DRAFT",event.text)
        else:
            intent = platform.language.read(event.text,now) if platform else interpret(event.text)
        if platform and intent.skill=="DENY":
            evidence = self.personal(event.text)
            if evidence.state=="unique":
                name = phrase_key(event.text)
                if not self.memory.verify(evidence,"phrase",self.context,name):
                    return refuse("evidence")
                if evidence.value in PHRASE_READS:
                    return dict(self.read(evidence.value),evidence=evidence.ids)
                intent = Intent("SET_TIMER",name,"phrase")
            elif evidence.state!="missing":
                return refuse(evidence.state)
        external = platform and intent.skill in platform.skills
        if platform and intent.skill in platform.reads:
            try:
                return dict(status="ANSWER",skill=intent.skill,value=platform.read(intent.skill))
            except Exception:
                return refuse("no_observation")
        if not external and intent.skill in READS:
            return self.read(intent.skill)
        if not external and intent.skill not in TIMERS|SKILLS:
            r = refuse("unsupported")
            if platform:
                r["suggestion"] = platform.language.suggestion(event.text)
            return r
        fact = None
        if intent.lookup:
            fact = self.memory.resolve(intent.lookup,self.context,intent.value)
            if fact.state!="unique":
                return dict(status="DENIED",code=fact.state,evidence=fact.ids)
        payload = (event,intent,fact,"")
        if external:
            if self.blocked(intent.skill):
                return refuse("disabled_or_unresolved")
            from .dialogue import missing
            try:
                if question:=missing(intent,platform):
                    return self.ask(*question,expires=event.expires)
                plan = platform.plan(intent.skill,fact.value if fact else intent.value,op)
            except ValueError as exc:
                return refuse(str(exc))
            except Exception:
                return refuse("device_unavailable")
            preview = dict(skill=intent.skill,target=plan.caption,context=self.context,
                           evidence=fact.ids if fact else ())
            return self.ask("windows",(*payload,plan),preview,event.expires)
        if fact or intent.skill in CONSENT:
            snapshot = self.world.snapshot()
            stamp = digest([snapshot,asdict(self.world.reader.read())])
            before = snapshot[2]
            target = fact.value if fact else intent.value
            if intent.lookup=="phrase":
                if self.blocked(intent.skill):
                    return refuse("disabled_or_unresolved")
                target = intent.value+" → "+phrase_label(fact.value)
            if intent.skill=="CLOSE_ACTIVE_WINDOW":
                target = before["windows"][-1] if before["windows"] else None
            if intent.skill=="CANCEL_REMINDER":
                if platform:
                    target = select_reminder(before,intent.value)
                    payload = (event,Intent(intent.skill,"id:"+target["id"]),fact,"")
                else:
                    target = before["reminder"]
            if platform and intent.skill in ("CANCEL_REMINDER","CREATE_REMINDER"):
                import time
                if intent.skill=="CREATE_REMINDER":
                    when,body = intent.value.split(" ",1)
                    target = dict(deadline=int(when[1:]),body=body)
                target = dict(target,local=time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(target["deadline"])))
            preview = dict(skill=intent.skill,target=target,context=self.context,
                           evidence=fact.ids if fact else ())
            return self.ask("action",payload,preview,event.expires,stamp)
        return self._perform(*payload,confirmed=False)

    def read(self,skill):
        now = self.ready()
        state = self.world.snapshot()[2]
        t = self.world.reader.read()
        if self.platform and skill=="LIST_REMINDERS":
            return dict(status="ANSWER",skill=skill,value=sorted(reminders(state),key=lambda r:r["deadline"]))
        return dict(status="ANSWER",skill=skill,value={
            "GREET":"Здравствуйте!", "TIMER_STATUS":max(0,t.deadline-now) if t.active(now) else 0,
            "LIST_REMINDERS":state["reminder"],"ACTIVE_WINDOW_INFO":(state["windows"] or [None])[-1],
            "STOP_TALKING":"Текстовый режим","STOP_LISTEN":"Микрофон отключён"}[skill])

    def blocked(self,skill):
        return (self.timer.faulted or self.world.pending() or self.timer.journal.unresolved()
                or self.platform and self.platform.uncertain() and skill!="STOP_RECORDING"
                or self.profile.db.execute("SELECT 1 FROM disabled WHERE skill=?",(skill,)).fetchone())

    def _perform(self,event,intent,fact,question,*,confirmed,stamp=None,plan=None):
        now = self.ready()
        skill,value = intent.skill,intent.value
        if self.blocked(skill):
            return refuse("disabled_or_unresolved")
        if not now<event.expires or (skill in CONSENT or intent.lookup) and not confirmed:
            return refuse("permit")
        if intent.lookup:
            if not self.memory.verify(fact,intent.lookup,self.context,value):
                return refuse("evidence")
            value = fact.value
            if intent.lookup in ("duration","phrase"):
                value = "поставь таймер на "+value+" секунд"
        before = self.world.snapshot()
        timer = self.world.reader.read()
        if stamp and stamp!=digest([before,asdict(timer)]):
            return refuse("changed")
        if self.platform and skill in self.platform.skills:
            if not confirmed or plan is None or plan.skill!=skill:
                return refuse("windows_permit")
            op = digest([self.profile.scope,event.id])[:32]
            try:
                return self.platform.execute(plan,op,self.ready,event.expires)
            except ValueError:
                return refuse("stale_target")
            except Exception:
                self.close()
                return dict(status="UNKNOWN",code="device")
        if skill in TIMERS:
            if timer.operation in dict(self.world.alerts()):
                return refuse("ack_timer_first")
            t = Turn(event.id,self.session,self.timer.epoch,event.expires,value,question)
            answer = self.timer.handle(t)
            if answer["status"]=="ASK":
                return self.ask(answer["code"],answer["question"],answer,answer["until"])
            if answer.get("speech") in ("stale","unavailable"):
                return dict(status="UNKNOWN",code="stale_result")
            return answer
        op = digest([self.profile.scope,event.id])[:32]
        if self.platform and skill not in ("CREATE_REMINDER","CANCEL_REMINDER"):
            return refuse("no_native_effect")
        return self.world.execute(skill,value,op,before,min(event.expires,now+5))
