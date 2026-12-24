"""One sequencer and explicit, single-use local consent. No external plugins."""
from dataclasses import dataclass, asdict, replace
import json
import re
import sqlite3
import threading
import time

from .clockwork import Reader, TimerWriter
from .effects import Notice,Workspace
from .intents import Intent, QUESTIONS, ReminderQuery
from .kernel.coordinator import Coordinator, Turn, digest
from .kernel.journal import Journal, encode
from .knowledge import Lesson, CONTEXTS, PHRASE_READS, PHRASE_ACTIONS, phrase_key,phrase_label
from .memory import Memory
from .music import ACTIONS as MUSIC_ACTIONS
from .nlu.context_v2 import DialogueContextV2
from .profile import Profile, token, transaction, check
from . import reminder_edit
from .workspace import matching, reminders, select_reminder

TIMERS = {"SET_TIMER","CANCEL_TIMER"}
READS = {"GREET","TIMER_STATUS","LIST_REMINDERS"}
MUSIC_SKILLS = frozenset(MUSIC_ACTIONS)
_ERGONOMIC_NONBLOCKING_UNKNOWN = frozenset(
    MUSIC_SKILLS | {"OPEN_APP","OPEN_TASK_MANAGER","OPEN_FOLDER","OPEN_URL",
                    "SEARCH_WEB","SEARCH_YOUTUBE","WEATHER","SHOW_IP","SCREENSHOT"}
)
ERGONOMIC_AUTO_PLATFORM = frozenset({
    # Tier 0
    "WEATHER","SHOW_IP","STOP_TALKING","STOP_LISTEN","STOP_RECORDING","START_LEARNING",
    # Tier 1 Audio / Output
    "VOLUME_UP","VOLUME_DOWN","SET_VOLUME","MUTE","UNMUTE",
    "AUDIO_OUTPUT_TOGGLE","AUDIO_OUTPUT_HEADPHONES","AUDIO_OUTPUT_SPEAKERS",
    # Tier 1 Music
    "MUSIC_PLAY","MUSIC_PAUSE","MUSIC_NEXT","MUSIC_PREV","MUSIC_RESTART",
    # Tier 1 Open / Search / Modes / Free Dictation / Recording
    "OPEN_APP","OPEN_TASK_MANAGER","OPEN_FOLDER","OPEN_SETTINGS","OPEN_URL",
    "SEARCH_WEB","SEARCH_YOUTUBE","SCREENSHOT","DICTATION_MODE_ON","DICTATION_MODE_OFF",
    "APPEND_DRAFT","PRESS_ENTER","PRESS_TAB","PRESS_BACKSPACE",
    "START_AUDIO_RECORDING","START_SCREEN_RECORDING","EXPORT_RECORDING",
})


@dataclass(frozen=True)
class _ReminderRevision:
    offer: tuple
    origin: object
    context: str
    scope: str
    generation: int
    plan: reminder_edit.Plan
    literal: str
    number: int = 1
    offset: int | None = None


@dataclass(frozen=True)
class _ReminderInput:
    event: object
    version: int
    spoken: int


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
    workspace = Workspace

    def __init__(self,name,create=False,*,platform,clock=lambda:int(time.time()),step=lambda point:None,policy="strict_lab"):
        check(policy in ("strict_lab","ergonomic"),"policy")
        check(platform is not None,"missing_platform")
        groups = [READS,TIMERS,self.workspace.skills,platform.skills,platform.reads]
        check(sum(map(len,groups))==len(set().union(*groups)),"duplicate_owner")
        self.platform = platform
        self.policy = policy
        if hasattr(platform,"ergonomic"):
            platform.ergonomic = (policy=="ergonomic")
        self._pending_started = 0
        self.lock = threading.RLock()
        self.closed = False
        self.clock = clock
        self.session = token()
        self.epoch = 0
        self.context = "home"
        self.pending = self._review = self._recovered = self._lookup = None
        self._reminder_rev = None
        self._reminder_inputs = {}
        self.dialogue_context = DialogueContextV2()
        self._bg_context_meta = None
        self.profile = p = Profile(name,create,desktop=True)
        try:
            platform.attach(p)
            self.memory = Memory(p)
            self.world = self.workspace(p,clock,step)
            self.timer = Coordinator(Journal(p.path/"timer.db",p.scope),self.session,
                TimerWriter(p,clock),Reader(p),clock,lambda _:None)
            self.recovery = [self.timer.reconcile(),self.world.reconcile()]
            if self.recovery[1]=="UNKNOWN":
                self._recovered = tuple(self.world.pending())
        except BaseException:
            self.close()
            raise

    def close(self):
        with self.lock:
            if not self.closed:
                self.stop_background()
                ending = getattr(self.platform,"finalizing",None)
                if ending:
                    ending.stop()
                    ending.finalization.release()
                if hasattr(self.platform,"retire_capture"):
                    self.platform.retire_capture()
                self.closed = True
                self.dialogue_context.reset()
                self._bg_context_meta = None
                self.cancel()
                if hasattr(self,"timer"):
                    self.timer.journal.close()
                self.profile.close()

    def _window(self) -> int:
        return 60 if self.policy == "ergonomic" else 15

    def set_policy(self, policy: str) -> None:
        with self.lock:
            check(policy in ("strict_lab", "ergonomic"), "policy")
            self.policy = policy
            if policy != "ergonomic":
                self.dialogue_context.reset()
                self._bg_context_meta = None
            if hasattr(self.platform, "ergonomic"):
                self.platform.ergonomic = (policy == "ergonomic")

    def _record_dialogue_context(self, skill: str, value: object = "", *, app_label: str = "", now: float | None = None) -> None:
        if self.policy != "ergonomic" or self.closed:
            return
        try:
            ts = float(self.clock() if now is None else now)
            self.dialogue_context.update_from_turn(skill, value, app_label=app_label, now=ts)
        except Exception:
            pass

    def _extend_timer_pending_until(self, new_until: int) -> None:
        with self.timer.gate, self.timer.journal.transaction() as db:
            state = self.timer.journal.state()
            if not self.timer._active(state) or not state["pending"]:
                return
            pending = json.loads(state["pending"])
            if pending.get("until", 0) < new_until:
                pending["until"] = int(new_until)
                db.execute("UPDATE host SET pending=?", (encode(pending),))

    def extend_pending(self, extra: int = 15, cap: int = 120) -> int | None:
        with self.lock:
            if self.policy != "ergonomic" or self.closed or self.pending is None or self._reminder_rev is not None:
                return None
            now = self.ready()
            nonce, until, kind, payload, rev, stamp = self.pending
            if now >= until:
                return None
            max_until = (self._pending_started or now) + cap
            new_until = min(max_until, now + 60, max(until, now + max(extra, 15)))
            if new_until <= until:
                return until
            if kind in ("ask_duration", "ask_unit", "replace"):
                self._extend_timer_pending_until(new_until)
            if (kind in ("windows", "action") and isinstance(payload, tuple)
                    and len(payload) >= 1 and isinstance(payload[0], Event)):
                payload = (replace(payload[0], expires=max(payload[0].expires, new_until)), *payload[1:])
            self.pending = (nonce, new_until, kind, payload, rev, stamp)
            return new_until

    def cancel(self):
        with self.lock:
            self.epoch += 1
            self.pending = self._review = None
            self._pending_started = 0
            self._reminder_rev = None
            self._reminder_inputs.clear()

    def stop_background(self):
        with self.lock:
            self._bg_context_meta = None
            job = getattr(self.platform,"background",None)
            if job:
                return job.stop()

    def collect_recording(self):
        # A capture can be ended during an unrelated background operation.
        with self.lock:
            if self.closed or not getattr(self.platform,"finalizing",None):
                return None
            try:
                self.ready()
                return self.platform.finish_recording()
            except Exception:
                self.close()
                return dict(status="UNKNOWN",code="storage",skill="STOP_RECORDING")

    def collect_background(self):
        """Only the current owner can commit a completed background operation."""
        with self.lock:
            if self.closed or not getattr(self.platform,"background",None):
                return None
            try:
                now = self.ready()
                job = self.platform.background
                if getattr(job,"preparing",False):
                    if time.monotonic()>=job.deadline:
                        job.stop()
                    if not job.done.is_set():
                        return None
                    self.platform.background = None
                    saved,self._lookup = self._lookup,None
                    if job.cancelled.is_set() or not saved:
                        return refuse("window_cancelled" if job.skill in ("CLOSE_APP","ACTIVE_WINDOW_INFO") else
                                      "launch_cancelled" if job.launch else "media_cancelled")
                    owner,payload,version,epoch,context,stamp = saved
                    event,intent,fact,_ = payload
                    if (owner is not job or event.session!=self.session or self.epoch!=epoch or
                            self.profile.version!=version or self.context!=context or self.stamp()!=stamp
                            or job.skill!=intent.skill or self.pending or now>=event.expires
                            or (intent.skill!="ACTIVE_WINDOW_INFO" and self.blocked(intent.skill))):
                        return refuse("stale_target")
                    if intent.skill=="ACTIVE_WINDOW_INFO":
                        value = self.platform.observation(job)
                        if not value:
                            return refuse("no_observation")
                        ans = dict(status="ANSWER",skill=intent.skill,value=value)
                        if self.policy=="ergonomic":
                            lbl = getattr(self.platform,"_last_window_label",None)
                            if lbl:
                                ans["app_label"] = lbl
                            self._record_dialogue_context("ACTIVE_WINDOW_INFO",app_label=str(lbl or ""),now=now)
                        return ans
                    if job.result is None:
                        return refuse(job.error)
                    if intent.lookup and not self.memory.verify(fact,intent.lookup,context,intent.value):
                        return refuse("evidence")
                    plan = self.platform.prepared(job)
                    if not plan:
                        return refuse("stale_target")
                    if self.policy=="ergonomic" and intent.skill in ERGONOMIC_AUTO_PLATFORM:
                        wrapped = self._wrap_phrase_plan(payload,plan)
                        if wrapped is None:
                            return refuse("stale_target")
                        return self._perform(*payload,confirmed=True,stamp=stamp,plan=wrapped)
                    return self._offer(payload,plan)
                res = self.platform.finish_background()
                if isinstance(res,dict):
                    meta,self._bg_context_meta = self._bg_context_meta,None
                    if self.policy=="ergonomic" and res.get("status") in ("SUCCEEDED","ANSWER","SUBMITTED"):
                        sk = str(res.get("skill") or (meta[0] if meta else ""))
                        val = meta[1] if (meta and meta[0]==sk) else ""
                        if sk:
                            self._record_dialogue_context(sk,val,now=now)
                return res
            except Exception:
                self.close()
                return dict(status="UNKNOWN",code="storage")

    def ready(self):
        check(not self.closed,"retired")
        now = self.clock()
        check(self.profile.db.execute("SELECT watermark FROM meta").fetchone()[0]<=now,"clock_reversed")
        return now

    def event(self,text,reply="",uid=None):
        with self.lock:
            return Event(self.session,self.epoch,uid or token(),self.ready()+self._window(),text,reply)

    def admin(self,verb,value=None):
        """Owner UI only. Never called by language, speech or memory."""
        with self.lock:
            self.ready()
            if verb=="ack":
                rows = tuple(r for r in self.world.notices() if r.uid==value)
                check(len(rows)==1,"not_due")
                return self.mark_read(rows)
            self.cancel()
            p = self.profile
            job = getattr(self.platform,"background",None)
            if (verb in ("disable","context","restore") or
                    verb=="program" and job and job.window or
                    verb in ("erase","revoke") and job and job.guarded):
                self.stop_background()
            if verb in ("disable","context","restore") and getattr(self.platform,"finalizing",None):
                self.platform.finalizing.stop()
            if verb=="context":
                check(value in CONTEXTS,"context")
                if self.context != value:
                    self.dialogue_context.reset()
                    self._bg_context_meta = None
                self.context = value
            elif verb in ("disable","enable"):
                check(value in self.world.skills|TIMERS or value in self.platform.skills,"skill")
                with transaction(p.db) as db:
                    p.bump()
                    if verb=="disable":
                        db.execute("INSERT OR IGNORE INTO disabled VALUES(?)",(value,))
                    else:
                        db.execute("DELETE FROM disabled WHERE skill=?",(value,))
            elif verb=="program":
                self.platform.bind_program(value)
            elif verb=="reviewed":
                self.platform.reviewed(value)
            elif verb in ("erase","revoke"):
                self.memory.remove(value,verb=="erase")
            elif verb=="save":
                self.memory.checkpoint()
            elif verb=="restore":
                self.memory.restore()
            else:
                raise ValueError("admin")

    def mark_read(self,rows):
        """Local receipts can coexist with a language question, never with an approval."""
        with self.lock:
            self.ready()
            check(type(rows) is tuple and 1<=len(rows)<=257 and
                  all(type(r) is Notice and r.status=="due" for r in rows),"not_due")
            question = self.pending
            self._review = None
            if not question or question[2] not in QUESTIONS:
                self.cancel()
                question = None
            p = self.profile
            try:
                with transaction(p.db):
                    revision = p.version
                    p.bump()
                self.world.acknowledge(rows)
            except (OSError,sqlite3.Error):
                self.close()
                raise
            # Only one verified, unrelated receipt batch may advance the version.
            # A timer receipt can release an execution hold, so the old reply must fail.
            if (question and self.pending is question and not any(r.timer for r in rows)
                    and question[4]==revision and p.version==revision+1):
                self.pending = (*question[:4],revision+1,question[5])

    def review_queue(self):
        """Only for the owner's local diagnostic dialog. Not a pending language turn."""
        with self.lock:
            self._review = None
            check(not self.closed and not self.pending and not self.dictating(),"busy")
            basis,entries = self.world._review_basis()
            check((basis[0],basis[1],basis[4],"UNKNOWN")==self._recovered,"restart_required")
            now = self.ready()
            key = token()
            self._review = (key,self.profile.version,basis,now,time.monotonic())
            return dict(key=key,operation=basis[0],skill=basis[1],revision=basis[2],entries=entries)

    def close_queue_review(self,key):
        with self.lock:
            ticket = self._review
            self.cancel()
            if not ticket or self.closed or type(key) is not str or key!=ticket[0]:
                return False
            _,version,basis,issued,start = ticket
            now = self.ready()
            if (not issued<=now<issued+60 or time.monotonic()-start>=60
                    or version!=self.profile.version or self._recovered!=(basis[0],basis[1],basis[4],"UNKNOWN")):
                return False
            self.world._finish_review(basis,version,issued,start)
            self._recovered = None
            return True

    def draft(self,kind,name,value,*,direct_owner=False):
        with self.lock:
            now = self.ready()
            self.cancel()
            if kind=="phrase":
                from .language import interpret_request
                from .search import protected
                name = phrase_key(name)
                check(not self.dictating() and not protected(name) and interpret_request(name,now).skill=="DENY",
                      "reserved_phrase")
                check(self.memory.resolve("phrase",self.context,name).state=="missing","already_bound")
            lesson = Lesson(kind,self.context,name.lower().replace("ё","е"),value)
            check(lesson.valid(),"invalid_lesson")
            if direct_owner and self.policy=="ergonomic":
                uid = self.memory.activate(lesson,token(),now)
                return dict(status="LEARNED",id=uid,lesson=asdict(lesson))
            return self.ask("learn",lesson,asdict(lesson))

    def _example_ready(self,item):
        from .language import interpret_request
        from .search import protected
        check(item.context==self.context and not self.dictating() and not self.blocked("START_LEARNING"),
              "example_busy")
        check(not protected(item.text) and interpret_request(item.text,self.ready()).skill=="DENY"
              and self.personal(item.text).state=="missing","reserved_phrase")

    def _voice_example(self,item):
        """Called only by the isolated sample channel while holding this host's lock."""
        check(not self.pending,"example_busy")
        self.memory.examples.review(item)
        self._example_ready(item)
        return self.ask("queue_example",item,asdict(item))

    def review_example(self,item,*,withdraw=False):
        from .examples import Example,novel
        with self.lock:
            self.ready()
            check(not self.pending and type(item) is Example and item.context==self.context
                  and item in self.memory.examples.rows(self.context),"example_changed")
            self.cancel()
            if not withdraw:
                self._example_ready(item)
                check(novel(item.text),"example_invalid")
            return self.ask("withdraw_example" if withdraw else "use_example",item,asdict(item))

    def personal(self,text):
        """Called only for complete out-of-grammar input, never for a pending answer."""
        return self.memory.resolve("phrase",self.context,phrase_key(text))

    def dictating(self):
        return self.platform.dictation is not None

    def stream_dictation_preview(self, uid: str, seq: int, text: str) -> dict:
        """Authorized live free-dictation preview update under Host lock (final commit stays in Host.submit)."""
        with self.lock:
            if (
                self.closed
                or self.pending
                or self.policy != "ergonomic"
                or not self.dictating()
                or getattr(self.platform, "field", None) is not None
                or getattr(self.platform, "dictation", None) != ("ergonomic_free",)
            ):
                return dict(status="IGNORED", code="not_free_dictation", erased=0, typed=0, committed="")
            fn = getattr(self.platform, "apply_live_dictation_preview", None)
            if not callable(fn):
                return dict(status="IGNORED", code="unsupported", erased=0, typed=0, committed="")
            return fn(uid, seq, text)

    def rollback_dictation_preview(self, uid: str = "") -> dict:
        """Roll back any uncommitted live dictation preview characters under Host lock."""
        with self.lock:
            if self.closed:
                return dict(status="IGNORED", code="retired", erased=0)
            fn = getattr(self.platform, "rollback_live_dictation_preview", None)
            if not callable(fn):
                return dict(status="IGNORED", code="unsupported", erased=0)
            erased = int(fn(uid))
            return dict(status="ROLLED_BACK" if erased > 0 else "NOOP", erased=erased)

    def stamp(self):
        return digest([self.world.snapshot(),asdict(self.world.reader.read())])

    def ask(self,kind,payload,preview,expires=None,stamp=None):
        nonce = token()
        started = self.clock()
        until = started+self._window()
        if expires is not None:
            until = min(expires,until)
        self._reminder_rev = None
        self._reminder_inputs.clear()
        self._pending_started = started
        self.pending = (nonce,until,kind,payload,self.profile.version,stamp or self.stamp())
        return dict(status="ASK",code=kind,nonce=nonce,until=until,preview=preview)

    def _reminder_intent(self,plan):
        return Intent("CREATE_REMINDER",f"@{int(plan.due.timestamp())} {plan.topic}")

    def _current_reminder(self,nonce,version):
        r = self._reminder_rev
        if (r and not self.closed and self.pending is r.offer and type(nonce) is str
                and nonce==r.offer[0] and type(version) is int and version==r.number):
            return r

    def _valid_reminder(self,r,now):
        _,until,kind,payload,revision,stamp = r.offer
        event,intent,fact,question = payload
        return (self.pending is r.offer and kind=="action" and event is r.origin
                and event.session==self.session and event.epoch+1==self.epoch
                and not event.reply and not fact and not question and intent==self._reminder_intent(r.plan)
                and event.expires-self._window()<=now<until==event.expires and self.context==r.context
                and self.platform.generation==r.generation and not self.dictating()
                and self.profile.scope==r.scope and self.profile.version==revision
                and self.stamp()==stamp and not self.blocked("CREATE_REMINDER"))

    def _checked_reminder(self,r):
        """Retire an invalid current reminder offer, never a different offer."""
        try:
            now = self.ready()
            if self._valid_reminder(r,now):
                return now
        except ValueError:
            pass
        except (OSError,sqlite3.Error):
            self.close()
            return None
        if self.pending is r.offer:
            self.cancel()
        return None

    def expire_own_reminder(self):
        """Expire ONLY our own abandoned calendar reminder offer without touching another client's proposal."""
        with self.lock:
            r = self._reminder_rev
            if (not self.closed and r is not None and self.pending is r.offer
                    and self.ready()>=r.offer[1]):
                self.decline(r.offer[0],question=False)
                return True
            return False

    def _bind_reminder_edit(self,event,intent,offer):
        if (event.reply or self.dictating() or offer.get("status")!="ASK"
                or offer.get("code")!="action" or intent.skill!="CREATE_REMINDER"):
            return offer
        if not reminder_edit.PREFIX.match(event.text.strip()):
            return offer
        at = event.expires-self._window()
        try:
            now_dt = reminder_edit.local_datetime(at)
        except (OSError,OverflowError,ValueError):
            return offer
        parsed = reminder_edit.initial(event.text,now_dt)
        if parsed.plan is not None:
            literal = parsed.plan.topic
            plan = replace(parsed.plan,topic=literal.lower().replace("ё","е"))
            expected = self._reminder_intent(plan)
            target = offer["preview"]["target"]
            if (intent==expected and target["body"]==plan.topic
                    and target["deadline"]==int(plan.due.timestamp())):
                r = _ReminderRevision(self.pending,event,self.context,self.profile.scope,
                                      self.platform.generation,plan,literal)
                if self._checked_reminder(r) is None:
                    return refuse("changed")
                self._reminder_rev = r
                return dict(offer,version=1,literal=literal)
            self.decline(offer["nonce"],question=False)
            return dict(status="CLARIFY",code="no_agreement",utterance=event.text,
                        message="Уточните точную дату, время и тему напоминания.")
        if parsed.status=="clarify" and reminder_edit.PREFIX.match(event.text.strip()):
            self.decline(offer["nonce"],question=False)
            return dict(status="CLARIFY",code="calendar",utterance=event.text,
                        message=parsed.reason)
        return offer

    def capture_edit(self,nonce,version,text):
        """Issue an opaque one-use ticket for a pending calendar reminder edit."""
        with self.lock:
            r = self._current_reminder(nonce,version)
            if not r:
                return refuse("stale")
            if type(text) is not str or not text.isprintable() or not 1<=len(text)<=256:
                return refuse("invalid")
            now = self._checked_reminder(r)
            if now is None:
                return refuse("changed")
            event = Event(self.session,self.epoch,token(),r.offer[1],text,nonce)
            self._reminder_inputs[event.id] = _ReminderInput(event,version,now)
            return dict(status="CAPTURED",ticket=event.id)

    def apply_edit(self,ticket):
        """Atomically revise only the calendar deadline of the bound reminder offer before local consent."""
        with self.lock:
            item = self._reminder_inputs.pop(ticket,None) if type(ticket) is str else None
            if item is None:
                return refuse("stale")
            event = item.event
            r = self._current_reminder(event.reply,item.version)
            if (not r or event.session!=self.session or event.epoch!=self.epoch
                    or event.expires!=r.offer[1]):
                return refuse("stale")
            now = self._checked_reminder(r)
            if now is None or now<item.spoken:
                return refuse("changed")
            result = reminder_edit.revise(r.plan,event.text,reminder_edit.local_datetime(item.spoken))
            if result.status in ("switch","cancel"):
                return dict(self.decline(event.reply,question=False),reason=result.status)
            if result.status=="clarify":
                return dict(status="CLARIFY",code="calendar",utterance=event.text,message=result.reason)
            if not result.plan or result.plan.topic!=r.plan.topic:
                return dict(refuse("not_edit"),utterance=event.text)
            offset = result.change.offset_minutes
            if result.plan==r.plan or (offset is not None and offset==r.offset):
                return dict(status="SAME",version=r.number)
            due = result.plan.due
            at = self._checked_reminder(r)
            if at is None or at<now:
                return refuse("changed")
            if not reminder_edit.future(result.plan,reminder_edit.local_datetime(at)):
                return dict(status="CLARIFY",code="past",utterance=event.text,
                            message="Указанное время уже в прошлом или вне допустимого горизонта.")
            payload = (r.origin,self._reminder_intent(result.plan),None,"")
            target = dict(deadline=int(due.timestamp()),body=r.plan.topic,
                          local=due.strftime("%d.%m.%Y %H:%M:%S"))
            preview = dict(skill="CREATE_REMINDER",target=target,context=r.context,evidence=())
            try:
                offer = self.ask("action",payload,preview,r.offer[1],r.offer[5])
            except (OSError,sqlite3.Error):
                self.close()
                return refuse("storage")
            current = replace(r,offer=self.pending,plan=result.plan,number=r.number+1,offset=offset)
            if self._checked_reminder(current) is None:
                return refuse("changed")
            self._reminder_rev = current
            return dict(offer,version=current.number,literal=current.literal)

    def answer_slot(self,nonce):
        """Return only the current missing argument for a local review, never a permit."""
        with self.lock:
            p = self.pending
            if (not p or p[0]!=nonce or p[2] not in QUESTIONS or self.closed or self.ready()>=p[1]
                    or p[4]!=self.profile.version or p[5]!=self.stamp()):
                return None
            kind,slot = p[2:4]
            if kind in {"ask_duration","ask_unit"}:
                import json
                state = json.loads(self.timer.journal.state()["pending"] or "{}")
                if state.get("question")!=slot or state.get("kind")!=kind:
                    return None
                return kind,state.get("number")
            if self.platform.generation==slot.generation:
                return kind,slot

    def _take_pending(self,nonce,*,question=None):
        """Caller holds lock through the decision. A foreign ticket cannot advance the epoch."""
        current = self.pending
        if self.closed or not current or type(nonce) is not str or nonce!=current[0]:
            return None
        if question is not None and (current[2] in QUESTIONS)!=question:
            return None
        self.cancel()
        return current

    def decline(self,nonce,*,question):
        """Withdraw only the displayed offer or question. Never stop unrelated work."""
        with self.lock:
            self._review = None
            if type(question) is not bool:
                return refuse("invalid")
            current = self._take_pending(nonce,question=question)
            if not current:
                return refuse("stale")
            if self.clock()>=current[1]:
                return refuse("changed")
            return dict(status="CANCELLED")

    def confirm(self,nonce):
        with self.lock:
            self._review = None
            r = self._reminder_rev
            if r and self._current_reminder(nonce,r.number) and self._checked_reminder(r) is None:
                return refuse("changed")
            current = self._take_pending(nonce)
            if not current:
                return refuse("stale")
            _,expires,kind,payload,revision,generation = current
            try:
                now = self.ready()
                if now>=expires or revision!=self.profile.version or generation!=self.stamp():
                    return refuse("changed")
                if kind in ("queue_example","use_example","withdraw_example"):
                    check(payload.context==self.context,"example_changed")
                    if kind=="withdraw_example":
                        self.memory.examples.remove(payload)
                        return dict(status="WITHDRAWN",id=payload.uid)
                    self._example_ready(payload)
                    if kind=="queue_example":
                        self.memory.examples.add(payload,nonce,now)
                        return dict(status="QUEUED",id=payload.uid)
                    from .examples import novel
                    check(novel(payload.text),"example_invalid")
                    lesson = Lesson("phrase",self.context,payload.text,"GREET")
                    uid = self.memory.activate(lesson,nonce,now,example=payload)
                    return dict(status="LEARNED",id=uid)
                if kind=="learn":
                    uid = self.memory.activate(payload,nonce,now)
                    return dict(status="LEARNED",id=uid)
                if kind=="windows":
                    return self._perform(*payload[:4],confirmed=True,stamp=generation,plan=payload[4])
                if kind=="action":
                    return self._perform(*payload,confirmed=True,stamp=generation)
                if kind=="replace":
                    return self._submit(Event(self.session,self.epoch,token(),min(expires,now+self._window()),"да",nonce),current,True)
                return refuse("not_confirmation")
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")
            except ValueError as exc:
                return refuse(str(exc))

    def submit(self,event,*,focus=None,field_action=None):
        with self.lock:
            if self.closed:
                return refuse("retired")
            try:
                return self._submit(event,self.pending,False,focus=focus,field_action=field_action)
            except ValueError as exc:
                self.cancel()
                return refuse(str(exc))
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")

    def draft_import_reminder(self,deadline,body):
        """Decode a typed row in an unpublished profile. Text is data, never a command."""
        with self.lock:
            if (self.closed or self.pending or self.dictating() or
                    not re.fullmatch("foundation-import-[a-f0-9]{32}",self.profile.path.name)):
                return refuse("import_scope")
            now = self.ready()
            if (type(deadline) is not int or not now<deadline<=now+30*86400
                    or type(body) is not str or not body.isprintable() or not 1<=len(body)<=120
                    or body!=" ".join(body.split())):
                return refuse("import_row")
            return self._submit(self.event(f"@{deadline} {body}"),None,False,reminder=True)

    def draft_removal(self,row):
        """An explicit local selection fixes one identity. It grants no execution."""
        with self.lock:
            if self.closed or self.pending or self.dictating():
                return refuse("busy")
            if type(row) is not Notice or row.timer or row not in self.world.notices():
                return refuse("changed")
            try:
                return self._submit(self.event("cancel:"+row.uid),None,False,selection=row)
            except ValueError as exc:
                return refuse(str(exc))
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")

    def cancel_reminder_by_id(self,uid: str) -> dict:
        """Owner UI only: cancel a specific non-timer reminder by uid."""
        with self.lock:
            if self.closed:
                return refuse("retired")
            if type(uid) is not str or not uid:
                return refuse("no_reminder")
            try:
                self.ready()
                rows = [r for r in self.world.notices() if not r.timer and r.uid==uid]
            except ValueError as exc:
                return refuse(str(exc))
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")
            if not rows:
                return refuse("no_reminder")
            return self.draft_removal(rows[0])

    def restore_reminder(self,deadline: int,body: str) -> dict:
        """Owner UI only: restore a recently cancelled reminder through A2 Workspace."""
        with self.lock:
            if self.closed:
                return refuse("retired")
            if self.pending or self.dictating():
                return refuse("busy")
            try:
                now = self.ready()
            except ValueError as exc:
                return refuse(str(exc))
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")
            if type(deadline) is not int or deadline<=now:
                return refuse("duration")
            if type(body) is not str or not body.isprintable() or not 1<=len(body.strip())<=120:
                return refuse("invalid")
            clean_body = body.strip()
            try:
                event = self.event(f"@{deadline} {clean_body}")
                return self._submit(event,None,False,restore=True)
            except ValueError as exc:
                return refuse(str(exc))
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")

    def start_recording_direct(self,skill: str) -> dict:
        """Owner UI only: launch screen/audio recording directly with full A2 and capture guards."""
        with self.lock:
            if self.closed:
                return refuse("retired")
            if skill not in ("START_SCREEN_RECORDING","START_AUDIO_RECORDING"):
                return refuse("invalid")
            if self.dictating():
                return refuse("busy")
            if skill not in self.platform.skills:
                return refuse("no_native_effect")
            if getattr(self.platform,"finalizing",None):
                return refuse("recording_busy")
            if getattr(getattr(self.platform,"background",None),"capture",None):
                return refuse("capture_start")
            if getattr(self.platform,"background",None):
                bg = self.platform.background
                return refuse("audio_busy" if bg.audio else
                              "window_busy" if getattr(bg,"observing",False) else
                              "close_busy" if bg.closing else
                              "launch_busy" if bg.launch else
                              "media_busy" if bg.media else
                              "copy_busy" if bg.transfer else "network_busy")
            if self.blocked(skill):
                return refuse("disabled_or_unresolved")
            try:
                now = self.ready()
                event = Event(self.session,self.epoch,token(),now+self._window(),f"direct:{skill}","")
                p = self.profile
                op = digest([p.scope,event.id])[:32]
                binding = digest(asdict(event))
                with transaction(p.db) as db:
                    prior = db.execute("SELECT hash FROM events WHERE id=?",(op,)).fetchone()
                    if prior:
                        return dict(status="REPLAY" if prior[0]==binding else "DENIED",code="consumed")
                    db.execute("INSERT INTO events VALUES(?,?,'consumed')",(op,binding))
                    db.execute("UPDATE meta SET watermark=?",(now,))
                    p.bump()
                self.cancel()
                intent = Intent(skill,"")
                try:
                    plan = self.platform.plan(skill,"",op)
                except ValueError as exc:
                    return refuse(str(exc))
                except Exception:
                    return refuse("device_unavailable")
                return self._perform(event,intent,None,"",confirmed=True,plan=plan)
            except ValueError as exc:
                self.cancel()
                return refuse(str(exc))
            except (OSError,sqlite3.Error):
                self.close()
                return dict(status="UNKNOWN",code="storage")

    def _wrap_phrase_plan(self,payload,plan):
        event,intent,fact,_ = payload
        if plan.skill!=intent.skill:
            return None
        if intent.lookup=="phrase":
            original,context = plan,self.context
            def fresh():
                return (self.context==context and self.memory.verify(fact,"phrase",context,intent.value)
                        and original.fresh())
            plan = replace(original,fresh=fresh,state=[original.state,context,fact.ids],
                           caption=f"«{intent.value}» → {phrase_label(intent.skill)}\n"+original.caption)
        return plan

    def _offer(self,payload,plan):
        plan = self._wrap_phrase_plan(payload,plan)
        if plan is None:
            return refuse("stale_target")
        event,intent,fact,_ = payload
        preview = dict(skill=intent.skill,target=plan.caption,context=self.context,
                       evidence=fact.ids if fact else ())
        return self.ask("windows",(*payload,plan),preview,event.expires)

    def _submit(self,event,pending,owner,*,reminder=False,restore=False,selection=None,focus=None,field_action=None):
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
        if field_action is not None:
            from .language import FIELD_ACTIONS
            if (not self.dictating() or event.reply or pending or type(field_action) is not str
                    or field_action not in FIELD_ACTIONS or not event.text.strip()):
                return refuse("stale_target")
            binding = digest([binding,field_action])
        with transaction(p.db) as db:
            prior = db.execute("SELECT hash FROM events WHERE id=?",(op,)).fetchone()
            if prior:
                return dict(status="REPLAY" if prior[0]==binding else "DENIED",code="consumed")
            if event.epoch!=self.epoch or not now<event.expires<=now+self._window():
                return refuse("late")
            # A fresh event may still answer an old card. Reject it before reserving
            # its id, advancing the watermark/revision or revoking the current turn.
            if event.reply and (not pending or event.reply!=pending[0]):
                return refuse("expired_or_untrusted")
            db.execute("INSERT INTO events VALUES(?,?,'consumed')",(op,binding))
            db.execute("UPDATE meta SET watermark=?",(now,))
            p.bump()
        self.cancel()
        if event.reply:
            if (now>=pending[1]
                    or pending[4]+1!=p.version or pending[5]!=self.stamp()
                    or pending[2] not in QUESTIONS|{"replace"}
                    or (pending[2]=="replace" and not owner)):
                return refuse("expired_or_untrusted")
            if pending[2] in {"ask_duration","ask_unit","replace"}:
                reply = event.text
                if pending[2]=="ask_duration":
                    from .temporal import timer_reply
                    reply = timer_reply(reply)
                return self._perform(event,Intent("SET_TIMER",reply),None,pending[3],confirmed=True)
        platform = self.platform
        chosen_target = None
        if event.reply:
            slot = pending[3]
            if self.dictating() or platform.generation!=slot.generation:
                return refuse("stale_target")
            intent = slot.fill(event.text)
            if pending[2]=="ask_provider":
                from .dialogue import ProviderChoice
                from .search import PROVIDERS
                if (not isinstance(slot,ProviderChoice) or not intent or intent.skill not in PROVIDERS
                        or intent.skill not in slot.allowed or intent.value!=slot.query):
                    return refuse("provider_reply")
            elif pending[2]=="ask_window":
                from .dialogue import WindowChoice
                if (not isinstance(slot,WindowChoice) or not intent or intent.skill!="CLOSE_APP"
                        or not isinstance(intent.value,str) or not intent.value.startswith("choice:")):
                    return refuse("window_reply")
                raw_idx = intent.value.removeprefix("choice:")
                if not raw_idx.isdecimal():
                    return refuse("window_reply")
                idx = int(raw_idx)
                if not 0<=idx<len(slot.targets):
                    return refuse("window_reply")
                chosen_target = list(slot.targets[idx])
                intent = Intent("CLOSE_APP",slot.code)
            elif not intent or intent.skill!=slot.skill or not intent.value:
                if pending[2]=="ask_reminder":
                    return refuse("reminder_reply")
                return refuse("search_reply" if pending[2]=="ask_search" else "target_reply")
        elif selection is not None:
            intent = Intent("CANCEL_REMINDER","id:"+selection.uid)
        elif reminder or restore:
            intent = Intent("CREATE_REMINDER",event.text)
        elif field_action is not None:
            intent = Intent(field_action,event.text if field_action=="APPEND_DRAFT" else "")
        elif self.dictating():
            from .language import dictated
            intent = dictated(event.text)
        else:
            intent = platform.language.read(event.text,now)
            if self.policy=="ergonomic" and intent.skill=="DENY":
                from .nlu.app_atlas import parse_ergonomic_app_command
                dyn_intent = parse_ergonomic_app_command(event.text)
                if dyn_intent is not None:
                    intent = dyn_intent
        if intent.skill=="STOP_TALKING" and intent.value=="context":
            ui = getattr(platform,"ui",None)
            if ui is None:
                return refuse("no_audio")
            intent = Intent(ui.stop_target())
        if intent.skill=="ASK_PROVIDER":
            from .dialogue import ProviderChoice
            from .search import PROVIDERS,topic
            if (event.reply or not intent.value or topic(event.text)!=intent.value or self.dictating()):
                return refuse("unsupported")
            if not platform.options.get("network"):
                return refuse("network_disabled")
            allowed = tuple(k for k in PROVIDERS if k in platform.skills and not self.blocked(k))
            if not allowed:
                return refuse("disabled_or_unresolved")
            slot = ProviderChoice(platform.generation,intent.value,allowed)
            return self.ask("ask_provider",slot,dict(query=slot.query,providers=[PROVIDERS[k] for k in allowed]),
                            expires=event.expires)
        if intent.skill=="DENY":
            from .search import protected
            if protected(event.text):
                return refuse("unsupported")
            evidence = self.personal(event.text)
            if evidence.state=="unique":
                name = phrase_key(event.text)
                if not self.memory.verify(evidence,"phrase",self.context,name):
                    return refuse("evidence")
                if evidence.value in PHRASE_READS:
                    return dict(self.read(evidence.value),evidence=evidence.ids)
                if evidence.value in PHRASE_ACTIONS:
                    if evidence.value not in platform.skills:
                        return refuse("no_native_effect")
                    intent = Intent(evidence.value,name,"phrase")
                else:
                    intent = Intent("SET_TIMER",name,"phrase")
            elif evidence.state!="missing":
                return refuse(evidence.state)
        external = intent.skill in platform.skills
        if intent.skill in platform.reads:
            try:
                if intent.skill=="SYSTEM_STATUS":
                    return dict(status="ANSWER",skill=intent.skill,**self.health())
                if intent.skill=="ACTIVE_WINDOW_INFO":
                    if getattr(platform,"ui",None) is not None:
                        job = platform.observe_window(focus)
                        self._lookup = (job,(event,intent,None,""),p.version,self.epoch,self.context,self.stamp())
                        return dict(status="WAITING",code="window_lookup",skill=intent.skill)
                    value = platform.read(intent.skill,focus=focus)
                    ans = dict(status="ANSWER",skill=intent.skill,value=value)
                    if self.policy=="ergonomic":
                        lbl = getattr(platform,"_last_window_label",None)
                        if lbl:
                            ans["app_label"] = lbl
                        self._record_dialogue_context("ACTIVE_WINDOW_INFO",app_label=str(lbl or ""),now=now)
                    return ans
                return dict(status="ANSWER",skill=intent.skill,value=platform.read(intent.skill))
            except Exception:
                return refuse("no_observation")
        if not external and intent.skill in READS:
            return self.read(intent.skill,intent.value) if intent.skill=="LIST_REMINDERS" else self.read(intent.skill)
        if not external and intent.skill not in TIMERS|self.world.skills:
            r = refuse("unsupported")
            r["suggestion"] = platform.language.suggestion(event.text)
            return r
        if getattr(platform,"finalizing",None):
            return refuse("recording_busy")
        if getattr(getattr(platform,"background",None),"capture",None):
            return refuse("capture_start")
        if getattr(platform,"background",None) and intent.skill!="STOP_RECORDING":
            return refuse("audio_busy" if platform.background.audio else
                          "window_busy" if getattr(platform.background,"observing",False) else
                          "close_busy" if platform.background.closing else
                          "launch_busy" if platform.background.launch else
                          "media_busy" if platform.background.media else
                          "copy_busy" if platform.background.transfer else "network_busy")
        fact = None
        if intent.lookup:
            fact = self.memory.resolve(intent.lookup,self.context,intent.value)
            if fact.state!="unique":
                return dict(status="DENIED",code=fact.state,evidence=fact.ids)
        payload = (event,intent,fact,"")
        if external:
            if self.blocked(intent.skill):
                return refuse("disabled_or_unresolved")
            if (self.policy=="ergonomic" and intent.skill=="OPEN_APP"
                    and isinstance(intent.value,str) and intent.value.startswith("dyn:")):
                from .nlu.app_atlas import check_dynamic_app_installed
                is_installed,app_info = check_dynamic_app_installed(intent.value)
                if not is_installed:
                    return dict(
                        status="DENIED",
                        code="app_not_installed",
                        skill="OPEN_APP",
                        app_title=app_info["app_title"],
                        app_kind=app_info["app_kind"],
                        display_message=app_info["display_message"],
                        spoken_message=app_info["spoken_message"],
                    )
            from .dialogue import missing
            try:
                if question:=missing(intent,platform):
                    return self.ask(*question,expires=event.expires)
                if intent.lookup=="phrase" and (fact.value!=intent.skill or intent.skill not in PHRASE_ACTIONS):
                    return refuse("evidence")
                lookup = getattr(platform,"lookup",None)
                value = self._media_target(intent) if intent.skill in MUSIC_SKILLS else (fact.value if fact else intent.value)
                if lookup and (job:=(lookup(intent.skill,value,chosen_target=chosen_target)
                                     if chosen_target is not None else lookup(intent.skill,value))):
                    self._lookup = (job,payload,p.version,self.epoch,self.context,self.stamp())
                    return dict(status="WAITING",code="close_lookup" if job.closing else
                                "launch_lookup" if job.launch else "media_lookup",
                                skill=intent.skill)
                if intent.skill in MUSIC_SKILLS:
                    plan = platform.plan(intent.skill,value,op)
                elif intent.lookup=="phrase":
                    plan = platform.plan(intent.skill,"",op)
                elif intent.skill=="CLOSE_ACTIVE_WINDOW" and intent.value=="foreground":
                    plan = platform.plan(intent.skill,intent.value,op,focus=focus)
                elif chosen_target is not None:
                    plan = platform.plan(intent.skill,value,op,chosen_target=chosen_target)
                else:
                    plan = platform.plan(intent.skill,fact.value if fact else intent.value,op)
            except ValueError as exc:
                reason = str(exc)
                if (reason=="multiple_app_windows" and self.policy=="ergonomic" and chosen_target is None
                        and intent.skill=="CLOSE_APP" and getattr(platform,"target",None) is None
                        and not self.blocked("CLOSE_APP")):
                    close_candidates = getattr(platform,"close_candidates",None)
                    raw_val = fact.value if fact else intent.value
                    from . import applications as _apps
                    code = _apps.code_for(raw_val) if raw_val else ""
                    if (callable(close_candidates) and code and not code.startswith("pin:")
                            and not (getattr(platform,"last_open",None) and platform.last_open[0]==code)):
                        try:
                            matches = list(close_candidates(code))
                        except Exception:
                            matches = []
                        if 2<=len(matches)<=5:
                            from . import win32 as _win
                            from .dialogue import WindowChoice
                            targets_t = tuple(tuple(m) for m in matches)
                            titles_l = []
                            preview_items = []
                            for idx_w,m in enumerate(matches,1):
                                raw_title = ("" if str(m[3]).lower() in _win.EDIT_CLASSES
                                             else str(_win.title(m[0]) or "").strip())
                                display_title = raw_title or f"{m[4]} · #{m[0]:X}"
                                titles_l.append(raw_title)
                                preview_items.append(dict(
                                    index=idx_w,
                                    hwnd=int(m[0]),
                                    exe=str(m[4]),
                                    title=display_title,
                                ))
                            choice = WindowChoice(platform.generation,code,targets_t,tuple(titles_l))
                            denied = refuse("multiple_app_windows")
                            denied["followup"] = self.ask("ask_window",choice,preview_items,event.expires)
                            return denied
                return refuse(reason)
            except Exception:
                return refuse("device_unavailable")
            auto_platform = (
                self.policy=="ergonomic"
                and intent.skill in ERGONOMIC_AUTO_PLATFORM
                and not (
                    intent.skill in ("APPEND_DRAFT","PRESS_ENTER","PRESS_TAB","PRESS_BACKSPACE")
                    and getattr(platform,"field",None) is not None
                )
            )
            if auto_platform:
                wrapped = self._wrap_phrase_plan(payload,plan)
                if wrapped is None:
                    return refuse("stale_target")
                return self._perform(*payload,confirmed=True,plan=wrapped)
            return self._offer(payload,plan)
        if fact or intent.skill in self.world.consent:
            snapshot = self.world.snapshot()
            stamp = digest([snapshot,asdict(self.world.reader.read())])
            before = snapshot[2]
            target = fact.value if fact else intent.value
            if intent.lookup=="phrase":
                if self.blocked(intent.skill):
                    return refuse("disabled_or_unresolved")
                target = intent.value+" → "+phrase_label(fact.value)
            if self.policy=="ergonomic" and intent.skill=="SET_TIMER" and fact:
                return self._perform(*payload,confirmed=True,stamp=stamp)
            if intent.skill=="CANCEL_REMINDER":
                if event.reply and pending[5]!=stamp:
                    return refuse("changed")
                if isinstance(intent.value,ReminderQuery):
                    matches = matching(before,intent.value)
                    if not matches:
                        return refuse("no_reminder")
                    if len(matches)>1:
                        # Deny the ambiguous operation. The follow-up can only fill a slot.
                        denied = refuse("ambiguous_reminder")
                        if len(matches)<=3 and not self.blocked(intent.skill):
                            from .dialogue import reminder_choice
                            choice = reminder_choice(platform.generation,matches,now,event.expires)
                            options = [dict(deadline=r["deadline"],body=r["body"],day=day)
                                       for r,day in zip(matches,choice.days)]
                            denied["followup"] = self.ask("ask_reminder",choice,options,event.expires,stamp)
                        return denied
                    target = matches[0]
                else:
                    target = select_reminder(before,intent.value)
                if selection and (target["deadline"],target["body"])!=(selection.deadline,selection.body):
                    return refuse("changed")
                payload = (event,Intent(intent.skill,"id:"+target["id"]),fact,"")
            if intent.skill in ("CANCEL_REMINDER","CREATE_REMINDER"):
                import time
                if intent.skill=="CREATE_REMINDER":
                    when,body = intent.value.split(" ",1)
                    target = dict(deadline=int(when[1:]),body=body)
                target = dict(target,local=time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(target["deadline"])))
            if intent.skill=="CANCEL_REMINDER" and self.policy=="ergonomic":
                res = self._perform(*payload,confirmed=True,stamp=stamp)
                if res.get("status")=="SUCCEEDED":
                    res["deleted_reminder"] = dict(id=target["id"],deadline=target["deadline"],
                                                   body=target["body"],local=target["local"])
                return res
            if intent.skill=="CREATE_REMINDER" and (restore or (self.policy=="ergonomic" and not reminder)):
                literal = None
                if not restore and not fact and not event.reply and reminder_edit.PREFIX.match(event.text.strip()):
                    try:
                        now_dt = reminder_edit.local_datetime(now)
                    except (OSError,OverflowError,ValueError):
                        now_dt = None
                    if now_dt is not None:
                        parsed = reminder_edit.initial(event.text,now_dt)
                        if parsed.status=="clarify":
                            return dict(status="CLARIFY",code="calendar",utterance=event.text,message=parsed.reason)
                        if parsed.plan is not None:
                            literal = parsed.plan.topic
                            plan = replace(parsed.plan,topic=literal.lower().replace("ё","е"))
                            expected = self._reminder_intent(plan)
                            if (intent!=expected or target["body"]!=plan.topic
                                    or target["deadline"]!=int(plan.due.timestamp())):
                                return dict(status="CLARIFY",code="no_agreement",utterance=event.text,
                                            message="Уточните точную дату, время и тему напоминания.")
                if target["deadline"]<=now:
                    return dict(status="CLARIFY",code="past",utterance=event.text,
                                message="Указанное время уже в прошлом или вне допустимого горизонта.")
                res = self._perform(*payload,confirmed=True,stamp=stamp)
                if res.get("status")=="SUCCEEDED":
                    info = dict(id=res["operation"],deadline=target["deadline"],
                                body=target["body"],local=target["local"])
                    if literal is not None:
                        info["literal"] = literal
                    res["created_reminder"] = info
                return res
            preview = dict(skill=intent.skill,target=target,context=self.context,
                           evidence=fact.ids if fact else ())
            offer = self.ask("action",payload,preview,event.expires,stamp)
            if intent.skill=="CREATE_REMINDER" and not fact and not reminder and not event.reply:
                return self._bind_reminder_edit(event,intent,offer)
            return offer
        return self._perform(*payload,confirmed=False)

    def read(self,skill,query=None):
        now = self.ready()
        state = self.world.snapshot()[2]
        t = self.world.reader.read()
        if skill=="LIST_REMINDERS":
            if isinstance(query,ReminderQuery):
                res = dict(status="ANSWER",skill=skill,value=matching(state,query),filtered=True)
            else:
                res = dict(status="ANSWER",skill=skill,value=sorted(reminders(state),key=lambda r:r["deadline"]))
            if self.policy=="ergonomic":
                res["clock_now"] = now
            return res
        return dict(status="ANSWER",skill=skill,value={
            "GREET":"Здравствуйте!", "TIMER_STATUS":max(0,t.deadline-now) if t.active(now) else 0}[skill])

    def timer_hold(self):
        if self.timer.faulted:
            return "restart"
        row = self.timer.journal.unresolved()
        return row["phase"] if row else ""

    def health(self):
        """Read the policy inputs under the host lock. No recovery, replay or new permit."""
        with self.lock:
            now = self.ready()
            hold = self.timer_hold()
            queue = self.world.pending()
            external = len(self.platform.uncertain())
            disabled = self.profile.db.execute("SELECT COUNT(*) FROM disabled").fetchone()[0]
            timer = self.world.reader.read()
            count = len(reminders(self.world.snapshot()[2]))
            issues = []
            if hold in ("restart","armed"):
                issues.append("Сбой таймера. Перезапустите помощника для сверки.")
            elif hold:
                issues.append("Результат таймера не подтверждён. Ручное снятие блокировки недоступно.")
            if queue:
                issues.append("Проверьте напоминания в диагностике.")
            if getattr(self.platform,"finalizing",None):
                issues.append("Завершение и проверка записи.")
            if getattr(self.platform,"background",None):
                issues.append("Подготовка записи." if getattr(self.platform.background,"capture",None) else
                              "Ожидание остановки звука." if self.platform.background.audio else
                              "Определение окна." if getattr(self.platform.background,"observing",False) else
                              "Проверка закрытия окна." if self.platform.background.closing else
                              "Проверка запуска программы." if self.platform.background.launch else
                              "Ожидание проигрывателя." if self.platform.background.media else
                              "Сохранение копии ещё не завершено." if self.platform.background.transfer
                              else "Сетевой запрос ещё не завершён.")
            if external:
                if self._blocking_uncertain():
                    issues.append("Сверьте операции Windows в диагностике.")
            title = "Новые действия заблокированы. "+" ".join(issues) if issues else "Спорных операций нет."
            if not issues and external:
                title = "Есть неподтверждённые операции Windows (не блокируют работу). Сверьте операции в диагностике."
            if disabled:
                title += f" Отключено команд — {disabled}."
            state = ("активен" if timer.active(now) else "срок истёк" if timer.state=="active"
                     else "отменён" if timer.state=="cancelled" else "нет активного")
            details = {"Таймер":state,"Журнал таймера":hold or "нет открытых операций",
                       "Напоминания":f"прочитано {count}", "Спор по напоминанию":queue["status"] if queue else "нет",
                       "Непроверенных операций Windows":external}
            return self.platform.health(title,details)

    def _media_target(self,intent):
        if self.policy=="strict_lab":
            return "strict"
        if intent.lookup!="phrase" and intent.value=="browser":
            return "browser"
        opts = getattr(self.platform,"options",None)
        pref = opts.get("music_target","yandex_music") if isinstance(opts,dict) else "yandex_music"
        return pref if pref in ("yandex_music","non_browser") else "yandex_music"

    def _blocking_uncertain(self):
        if self.policy=="ergonomic":
            return []
        return self.platform.uncertain()

    def blocked(self,skill):
        return (self.timer_hold() or self.world.pending() or getattr(self.platform,"finalizing",None)
                or (getattr(self.platform,"background",None) or self._blocking_uncertain()) and skill!="STOP_RECORDING"
                or self.profile.db.execute("SELECT 1 FROM disabled WHERE skill=?",(skill,)).fetchone())

    def _perform(self,event,intent,fact,question,*,confirmed,stamp=None,plan=None):
        now = self.ready()
        skill,value = intent.skill,intent.value
        if self.blocked(skill):
            return refuse("disabled_or_unresolved")
        if not now<event.expires or (skill in self.world.consent or intent.lookup) and not confirmed:
            return refuse("permit")
        if intent.lookup:
            if not self.memory.verify(fact,intent.lookup,self.context,value):
                return refuse("evidence")
            value = fact.value
            if intent.lookup=="phrase" and value in PHRASE_ACTIONS:
                if value!=skill or skill not in self.platform.skills:
                    return refuse("evidence")
                value = ""
            elif intent.lookup in ("duration","phrase"):
                if skill!="SET_TIMER" or not value.isdecimal():
                    return refuse("evidence")
                value = "поставь таймер на "+value+" секунд"
        before = self.world.snapshot()
        timer = self.world.reader.read()
        if stamp and stamp!=digest([before,asdict(timer)]):
            return refuse("changed")
        if skill in self.platform.skills:
            if not confirmed or plan is None or plan.skill!=skill:
                return refuse("windows_permit")
            op = digest([self.profile.scope,event.id])[:32]
            try:
                if self.policy=="ergonomic":
                    res = self.platform.execute(
                        plan,op,self.ready,event.expires,wall=self.clock,ignore_nonblocking_unknown=True
                    )
                    if isinstance(res,dict):
                        if res.get("status")=="WAITING":
                            self._bg_context_meta = (skill,value)
                        elif res.get("status") in ("SUCCEEDED","ANSWER","SUBMITTED"):
                            self._bg_context_meta = None
                            self._record_dialogue_context(skill,value,now=now)
                    return res
                return self.platform.execute(plan,op,self.ready,event.expires,wall=self.clock)
            except ValueError:
                return refuse("stale_target")
            except Exception:
                self.close()
                return dict(status="UNKNOWN",code="device")
        if skill in TIMERS:
            if timer.operation in dict(self.world.alerts()):
                if self.policy!="ergonomic":
                    return refuse("ack_timer_first")
                due_timer = tuple(
                    r for r in self.world.notices()
                    if r.timer and r.uid==timer.operation and r.status=="due"
                )
                if due_timer:
                    with transaction(self.profile.db):
                        self.profile.bump()
                    self.world.acknowledge(due_timer)
            t = Turn(event.id,self.session,self.timer.epoch,event.expires,value,question)
            answer = self.timer.handle(t)
            if answer["status"]=="ASK":
                if self.policy=="ergonomic":
                    until = min(event.expires,now+self._window())
                    if until>answer["until"]:
                        self._extend_timer_pending_until(until)
                        answer = {**answer,"until":until}
                return self.ask(answer["code"],answer["question"],answer,answer["until"])
            if answer.get("speech") in ("stale","unavailable"):
                return dict(status="UNKNOWN",code="stale_result")
            if self.policy=="ergonomic" and answer.get("status") in ("SUCCEEDED","ANSWER"):
                self._record_dialogue_context(skill,value,now=now)
            return answer
        op = digest([self.profile.scope,event.id])[:32]
        if skill not in self.world.skills:
            return refuse("no_native_effect")
        result = self.world.execute(skill,value,op,before,min(event.expires,now+5))
        if self.policy=="ergonomic" and result.get("status")=="SUCCEEDED":
            self._record_dialogue_context(skill,value,now=now)
            if skill=="CREATE_REMINDER":
                when,body = value.split(" ",1)
                deadline = int(when[1:]) if when.startswith("@") else now+int(when)*60
                result["created_reminder"] = dict(
                    id=op,deadline=deadline,body=body,
                    local=time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(deadline)))
            elif skill=="CANCEL_REMINDER":
                removed = select_reminder(before[2],value)
                result["deleted_reminder"] = dict(
                    id=removed["id"],deadline=removed["deadline"],body=removed["body"],
                    local=time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(removed["deadline"])))
        return result
