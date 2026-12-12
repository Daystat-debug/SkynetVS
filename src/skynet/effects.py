"""Single-use grants, durable reservations, independent readback, no retry."""
from contextlib import closing
import json
from time import monotonic_ns

from .clockwork import Reader
from .kernel.action_broker import ExecutorRegistration, compose_action_boundary
from .kernel.action_contract import (
    ActionEffectClass, ActionRequest, ActionRiskClass, ActionSpec, ActionVerification,
    ExecutorOutcome, ExecutorStatus, ParameterRule, VerificationStatus, parameters_from_dict)
from .kernel.coordinator import digest
from .kernel.journal import encode
from .profile import connect, transaction, check
from .workspace import SKILLS, empty, reminders, transition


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

    def alerts(self):
        # Durable inbox: no claim of human delivery. Only the local UI can acknowledge.
        t = self.reader.read()
        entries = reminders(self.snapshot()[2])
        due = []
        if t.state=="active" and t.deadline<=self.clock():
            due.append((t.operation,"Таймер истёк"))
        for reminder in sorted(entries,key=lambda r:r["deadline"]):
            if reminder["deadline"]<=self.clock():
                due.append((reminder["id"],reminder["body"]))
        with closing(connect(self.reader.path)) as db:
            return [(k,v) for k,v in due if not db.execute("SELECT 1 FROM delivered WHERE id=?",(k,)).fetchone()]

    def acknowledge(self,uid):
        check(uid in dict(self.alerts()),"not_due")
        with closing(connect(self.reader.path)) as db:
            db.execute("INSERT INTO delivered VALUES(?)",(uid,))
