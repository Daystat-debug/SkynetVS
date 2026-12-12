"""Single-use grants, durable reservations, independent readback, no retry."""
from contextlib import closing
from dataclasses import dataclass
import json
from time import monotonic, monotonic_ns

from .clockwork import Reader
from .kernel.action_broker import ExecutorRegistration, compose_action_boundary
from .kernel.action_contract import (
    ActionEffectClass, ActionRequest, ActionRiskClass, ActionSpec, ActionVerification,
    ExecutorOutcome, ExecutorStatus, ParameterRule, VerificationStatus, parameters_from_dict)
from .kernel.coordinator import digest
from .kernel.journal import encode
from .profile import connect, transaction, check
from .workspace import SKILLS, empty, reminders, transition


@dataclass(frozen=True)
class Notice:
    uid: str
    deadline: int
    body: str
    status: str
    timer: bool = False


def registry(skills):
    return {name:ActionSpec(name,1,"lab.workspace","local-1",ActionRiskClass.REVERSIBLE,
            ActionEffectClass.MEMORY,(ParameterRule("before","string",max_bytes=64),
            ParameterRule("expires","integer",minimum=1),ParameterRule("next","string",max_bytes=64)))
            for name in skills}


class Workspace:
    skills = consent = SKILLS
    transition = staticmethod(transition)

    def __init__(self,profile,clock,step):
        self.p = profile
        self.reader = Reader(profile)
        self.clock,self.step = clock,step
        self.specs = registry(self.skills)

    def snapshot(self):
        rev,op,state = self.reader.query("SELECT revision,op,state FROM world WHERE scope=?",(self.p.scope,))
        return rev,op,(json.loads(state) if rev else empty())

    def pending(self):
        return self.p.db.execute("SELECT * FROM certainty WHERE status IN ('ARMED','UNKNOWN')").fetchone()

    def reconcile(self):
        item = self.pending()
        if item is None:
            return None
        observed = self.snapshot()
        status = "SUCCEEDED" if (observed[1]==item["id"] and
                 digest(observed)==item["ticket"]) else "UNKNOWN"
        with transaction(self.p.db) as db:
            db.execute("UPDATE certainty SET status=? WHERE id=?",(status,item["id"]))
        return status

    def _review_basis(self):
        """One unknown tail on top of the last verified local queue, or pristine state."""
        db = self.p.db
        check(self.p.desktop and type(self) is Workspace,"not_desktop_queue")
        item = self.pending()
        check(item is not None and item["status"]=="UNKNOWN" and item["skill"] in SKILLS,
              "not_unknown")
        op = item["id"]
        check(db.execute("SELECT id FROM certainty ORDER BY rowid DESC LIMIT 1").fetchone()[0]==op
              and not db.execute("SELECT 1 FROM certainty WHERE id<>? AND status NOT IN "
                                 "('SUCCEEDED','REVIEWED_UNCHANGED')",(op,)).fetchone()
              and not db.execute("SELECT 1 FROM certainty WHERE status IS NULL").fetchone(),
              "ambiguous_journal")
        check(db.execute("SELECT 1 FROM events WHERE id=? AND outcome='consumed'",(op,)).fetchone()
              and [r[0] for r in db.execute("SELECT scope FROM meta")]==[self.p.scope],
              "missing_event")
        previous = db.execute("SELECT id,ticket FROM certainty WHERE status='SUCCEEDED' "
                              "ORDER BY rowid DESC LIMIT 1").fetchone()
        count = db.execute("SELECT count(*) FROM certainty WHERE status='SUCCEEDED'").fetchone()[0]
        scope,revision,prior,raw = self.reader.query("SELECT scope,revision,op,state FROM world",())
        check(scope==self.p.scope and revision==count and prior!=op and
              self.reader.query("SELECT count(*) FROM world",())[0]==1,"queue_revision")
        snapshot = (revision,prior,json.loads(raw) if revision else empty())
        signature = digest(snapshot)
        if previous is None:
            check((revision,prior,raw)==(0,"","{}") and item["skill"]=="CREATE_REMINDER","not_initial")
        else:
            check(previous["id"]==prior and previous["ticket"]==signature and
                  db.execute("SELECT 1 FROM events WHERE id=? AND outcome='consumed'",(prior,)).fetchone(),
                  "unverified_history")
        check(type(item["ticket"]) is str and len(item["ticket"])==64 and item["ticket"]!=signature and
              all(c in "0123456789abcdef" for c in item["ticket"]),"ticket")
        entries = tuple((r["deadline"],r["body"]) for r in reminders(snapshot[2]))
        return (op,item["skill"],revision,signature,item["ticket"]),entries

    def _finish_review(self,basis,version,issued,start):
        # Keep the world reserved for the whole control commit. No write to the queue.
        with closing(connect(self.reader.path)) as world, transaction(world),transaction(self.p.db) as db:
            check(self._review_basis()[0]==basis and self.p.version==version,"changed_queue")
            now = self.clock()
            check(issued<=now<issued+60 and monotonic()-start<60,"expired_review")
            op,skill,revision,signature,ticket = basis
            db.execute("CREATE TABLE IF NOT EXISTS queue_reviews("
                       "id TEXT PRIMARY KEY, skill TEXT, revision INTEGER, observed TEXT, "
                       "expected TEXT, prior_status TEXT, reviewed_at INTEGER)")
            db.execute("INSERT INTO queue_reviews VALUES(?,?,?,?,?,'UNKNOWN',?)",
                       (op,skill,revision,signature,ticket,now))
            check(db.execute("UPDATE certainty SET status='REVIEWED_UNCHANGED' "
                             "WHERE id=? AND status='UNKNOWN' AND ticket=?",(op,ticket)).rowcount==1,
                  "not_pending")
            self.p.bump()
            self.step("review_staged")
        self.step("review_committed")

    def execute(self,skill,value,op,before,expires):
        now = self.clock()
        check(now<expires and not self.pending(),"expired_or_unresolved")
        check(skill in self.skills,"outside_workspace")
        after = self.transition(before[2],skill,value,now,op)
        if "reminders" in after:
            self.p.enable_queue()
        expected = (before[0]+1,op,after)
        spec,host = self.specs[skill],self
        params = dict(before=digest(before),expires=expires,next=digest(expected))
        request = ActionRequest(op,self.p.scope,skill,1,parameters_from_dict(params))
        spec.check_request(request)
        with transaction(self.p.db) as db:
            db.execute("INSERT INTO certainty VALUES(?,?,?,'ARMED')",(op,skill,params["next"]))
        self.step("armed")

        class Device:
            def execute(self,req,*,deadline_ns):
                host.step("dispatch")
                with closing(connect(host.reader.path)) as db, transaction(db):
                    check(req==request and host.snapshot()==before and now<=host.clock()<expires
                          and monotonic_ns()<deadline_ns,"changed_target")
                    db.execute("UPDATE world SET revision=revision+1,op=?,state=? WHERE scope=?",
                               (op,encode(after),host.p.scope))
                host.step("written")
                return ExecutorOutcome(ExecutorStatus.SUCCEEDED)

            def verify(self,req,outcome):
                observed = host.snapshot()
                valid = observed==expected and digest(observed)==dict(req.parameters)["next"]
                return ActionVerification(req.fingerprint(),spec.fingerprint(),outcome.fingerprint(),
                        VerificationStatus.VERIFIED if valid else VerificationStatus.REJECTED)

        device = Device()
        authority,broker = compose_action_boundary((ExecutorRegistration(spec,device,device),))
        try:
            grant = authority.issue(request,ttl_ms=1000)
            result = broker.execute(request,grant)
        finally:
            authority.close()
        status = result.status.value
        if status=="SUCCEEDED" and self.snapshot()!=expected:
            status = "UNKNOWN"
        with transaction(self.p.db) as db:
            db.execute("UPDATE certainty SET status=? WHERE id=?",(status,op))
        return dict(status=status,skill=skill,operation=op,revision=expected[0] if status=="SUCCEEDED"
                    else None,code=result.code)

    def _notices(self,db):
        """One snapshot of both queues and their receipts. A receipt is not a deletion."""
        now = self.clock()
        scope = (self.p.scope,)
        rev,raw = db.execute("SELECT revision,state FROM world WHERE scope=?",scope).fetchone()
        entries = reminders(json.loads(raw) if rev else empty())
        state,deadline,op = db.execute(
            "SELECT state,deadline,operation FROM timer WHERE scope=?",scope).fetchone()
        def received(uid):
            return db.execute("SELECT 1 FROM delivered WHERE id=?",(uid,)).fetchone() is not None
        rows = []
        if state=="active" and deadline<=now and not received(op):
            rows.append(Notice(op,deadline,"Таймер истёк","due",True))
        for r in sorted(entries,key=lambda r:r["deadline"]):
            status = "read" if received(r["id"]) else "due" if r["deadline"]<=now else "waiting"
            rows.append(Notice(r["id"],r["deadline"],r["body"],status))
        return tuple(rows)

    def notices(self):
        with closing(connect(self.reader.path)) as db:
            db.execute("BEGIN")
            return self._notices(db)

    def alerts(self):
        return [(r.uid,r.body) for r in self.notices() if r.status=="due"]

    def acknowledge(self,rows):
        # The visible subset is frozen before taking the write lock. Never include a new arrival.
        with closing(connect(self.reader.path)) as db, transaction(db):
            due = {r for r in self._notices(db) if r.status=="due"}
            check(rows and len(set(rows))==len(rows) and due.issuperset(rows),"not_due")
            saved = db.executemany("INSERT INTO delivered VALUES(?)",[(r.uid,) for r in rows])
            check(saved.rowcount==len(rows),"receipts_incomplete")
            self.step("receipts_staged")
        self.step("receipts_committed")
        with closing(connect(self.reader.path)) as db:
            if not all(db.execute("SELECT 1 FROM delivered WHERE id=?",(r.uid,)).fetchone() for r in rows):
                raise OSError("receipt verification failed")
