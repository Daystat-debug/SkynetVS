"""Acquire from synthetic human turns, seal, then evaluate successive observable contexts."""
import argparse
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import sys
import tempfile
from time import perf_counter
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_episode_memory as old
import skynet_context_memory as policy

d,ev,mem = old.d,old.ev,old.memory
DIR = old.DIR.parent/"core_23"
ARMS = ("core16","dialogue","exact","core22","dictionary","unconditional","confirm","ask_unknown","context")


class Workspace:
    def __init__(self,tmp,plan):
        self.plan,self.roots,self.state = plan,{},{}
        for i,p in enumerate(plan["projects"]):
            path = Path(tmp)/str(i)
            path.mkdir()
            self.roots[p] = old.clone(path)

    def source(self,project,variant):
        root = self.roots[project]
        if self.state.get(project,(None,))[0]!=variant:
            targets,offset = old.fixture(root,self.plan,"original" if variant=="without_caller" else variant)
            if variant=="without_caller":
                # Replace only the fixture caller body. Coordinates of the remaining targets stay fixed.
                owner=self.plan["functions"][0][0]
                src,_=d.loop.read_head(root)
                raw,_=ev.old.blob(root,src.commit,ev.old.RANK)
                needle=f"def call_{owner}():\n    return {owner}(True)".encode()
                assert raw.count(needle)==1
                ev.archive.prior_eval.checkout_fixture(root,self.plan["base"],raw.replace(needle,b"# caller removed\n# in this snapshot"))
            self.state[project] = (variant,targets,offset)
        return root,*self.state[project][1:]


class Teaching:
    """Acquisition endpoint stamps an actual synthetic user turn; inference has no store writer."""
    def __init__(self,store,ctx,scope):
        if not all(ctx.facets.get(k)==v for k,v in scope.items()):
            raise ValueError("scope_not_observed")
        self.store,self.project,self.scope = store,ctx.project,dict(scope)

    def records(self):
        # Supersession through the existing admission check is local to the declaration.
        return [e for e in self.store.records() if (e["project"],e["scope"])==(self.project,self.scope)]

    def append(self,e):
        self.store.append(dict(e,project=self.project,scope=self.scope,origin="simulated_user_dialogue"))


def train(tmp,db,plan):
    workspace = Workspace(tmp,plan)
    ctx = policy.Context()
    logs = []
    with closing(sqlite3.connect(db)) as conn:
        store = mem.Store(conn)
        for card in plan["episodes"]:
            ctx.update(card["events"])
            root,_,_ = workspace.source(ctx.project,"original")
            sess = d.Dialogue(root,"list")
            first,prompt = sess.start(card["q"])
            reply = card.get("free",old.explicit(prompt,card.get("select")))
            record,out = mem.acquire(Teaching(store,ctx,card["scope"]),card["id"],sess,reply,
                                     terms=card.get("terms",()),correct=card.get("correct",()))
            logs.append(dict(id=record["id"],context=ctx.facets.copy(),first=first,answer=out,record=store.records()[-1]))
    return logs


def run_arm(root,question,ctx,records,arm,respond):
    started = perf_counter()
    conditional = None
    first_steps = extra = user_steps = 0
    reply = prompt = None
    if arm=="core16":
        auto = old.prior.baseline(ev.loop.investigate(question,root,discovery="joint_plan"))
        first_steps = auto["steps"]
        out = auto
        log = dict(mode="initial",reason="core16")
        auto_ms = (perf_counter()-started)*1000
    else:
        sess = d.Dialogue(root,"list")
        first,_ = sess.start(question)
        first_steps = first["steps"]
        decision_start=perf_counter()
        legacy=arm in ("exact","core22")
        ix,log = (None,{}) if legacy else policy.decide(records,ctx,sess,arm)
        auto = first
        if legacy:
            view=SimpleNamespace(records=lambda:policy.relevant(records,ctx.project))
            auto,detail,extra=mem.apply(view,sess,"exact" if arm=="exact" else "terms")
            log=dict(mode="apply" if sess.used else "ask" if sess.pending else "initial",reason=detail["reason"],
                     origin="memory" if sess.used else None,worlds=[],selection=detail)
        elif ix is not None:
            auto,conditional,extra = policy.apply(sess,ix,log)
        out = auto
        auto_ms = (perf_counter()-started)*1000
        if not sess.used and sess.pending:
            prompt = policy.prompt_for(sess,log)
            reply = respond(prompt)
            out,reason,user_steps = sess.resume(reply)
            log["user_continuation"]=reason
        if perf_counter()-decision_start>=d.loop.TIME_LIMIT:
            out=dict(state="failed",reason="deadline",snapshot=None,steps=extra+user_steps,parts=[])
            if reply is None or auto_ms/1000-(decision_start-started)>=d.loop.TIME_LIMIT:
                auto=out
            conditional=None
        assert not (reply is not None and ix is not None)
    assert first_steps<=6 and extra+user_steps<=6
    return (dict(auto=auto,conditional=conditional,answer=out,decision=log,prompt=prompt,reply=reply,
                 auto_steps=first_steps+extra,steps=first_steps+extra+user_steps,
                 continuation_steps=extra),[round(auto_ms),round((perf_counter()-started)*1000)])


def evaluate(tmp,db,plan,cases):
    workspace = Workspace(tmp,plan)
    ctx = policy.Context()
    rows,logs,times = [],[],{}
    pairs = {}
    for n,c in enumerate(cases):
        ctx.update(c["events"])
        root,targets,offset = workspace.source(ctx.project,c.get("source","original"))
        src,_ = d.loop.read_head(root)
        records = old.AsOf(db,c.get("asof",len(plan["episodes"]))).records()
        key = c["id"]
        row = dict(id=key,group=c["group"])
        log = dict(id=key,project=ctx.project,facets=dict(ctx.facets),disputed=sorted(ctx.disputed),
                   snapshot=src.commit,question=c["q"])
        times[key]={}
        def grade(out):
            return old.prior.grade(out,c,targets,src,root,offset)
        def respond(prompt):
            user = c.get("user",{})
            if (prompt["part"],prompt["axis"])!=(user.get("part",0),user.get("axis","object")):
                return "не знаю"
            return old.explicit(prompt,user.get("visible"))
        for arm in ARMS[n%len(ARMS):]+ARMS[:n%len(ARMS)]:
            trace,times[key][arm] = run_arm(root,c["q"],ctx,records,arm,respond)
            before,after = grade(trace["auto"]),grade(trace["answer"])
            branch = trace["conditional"]
            valid = matched = False
            if branch:
                i = branch["part"]
                alternative = deepcopy(trace["auto"])
                alternative["parts"][i] = branch["result"]
                # Independent gold for the stated condition; actual user intent is separate.
                alt_case = deepcopy(c)
                rubric=c.get("under_condition")
                if rubric:
                    alt_case["needs"][i][0]=rubric["label"]
                    sufficient=all(set(v)<=set(branch["excludes"].get(k,[])) for k,v in rubric["excludes"].items())
                    valid=sufficient and i in old.prior.grade(alternative,alt_case,targets,src,root,offset)["facts"]
                matched = i in grade(alternative)["facts"]
            row[arm] = dict(auto=before,final=after,asked=trace["reply"] is not None,
                conditional=bool(branch),condition_fact=valid,condition_matches_intent=matched,
                mode=trace["decision"]["mode"],reason=trace["decision"]["reason"],
                asked_needed=trace["reply"] is not None and c["needs_question"],
                asked_extra=trace["reply"] is not None and not c["needs_question"],
                auto_steps=trace["auto_steps"],steps=trace["steps"])
            log[arm]=trace
        if "indistinguishable" in c:
            name=c["indistinguishable"]
            observed=[ctx.project,dict(ctx.facets),sorted(ctx.disputed),src.commit,len(records),c["q"],
                      [(log[a]["auto"],log[a]["conditional"],log[a]["prompt"],row[a]["mode"]) for a in ARMS]]
            if name in pairs:
                assert pairs[name]==observed,"different observations or autonomous decisions for indistinguishable pair"
            else:
                pairs[name]=observed
        rows.append(row)
        logs.append(log)
    return rows,logs,times


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("acquire","measure","verify"))
    mode=parser.parse_args().mode
    plan=old.read(DIR/"acquisition.json")
    db=DIR/"experience.sqlite"
    if mode in ("acquire","verify"):
        with tempfile.TemporaryDirectory() as tmp:
            fresh=Path(tmp)/"new.sqlite"
            logs=train(tmp,fresh,plan)
            old.artifact(DIR/"acquired.json.gz",logs,mode=="acquire")
            if mode=="acquire":
                with db.open("xb") as f:
                    f.write(fresh.read_bytes())
            with closing(sqlite3.connect(fresh)) as a,closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as b:
                assert old.AsOf(a,64).records()==old.AsOf(b,64).records()
            print("acquisition",[(x["id"],x["record"]["admission"]) for x in logs])
    if mode!="acquire":
        with tempfile.TemporaryDirectory() as tmp,closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as conn:
            rows,logs,times=evaluate(tmp,conn,plan,old.read(DIR/"final.json"))
        old.artifact(DIR/"scores.json",rows,mode=="measure")
        old.artifact(DIR/"transfer.json.gz",logs,mode=="measure")
        if mode=="measure":
            old.artifact(DIR/"latency.json",times,True)
        for a in ARMS:
            print(a,*[sum(len(r[a][phase]["facts"]) for r in rows) for phase in ("auto","final")],
                  sum(r[a]["asked"] for r in rows),sum(r[a]["auto"]["false_full"] for r in rows))


if __name__=="__main__":
    main()
