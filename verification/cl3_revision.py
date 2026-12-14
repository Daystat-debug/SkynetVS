"""Check a recorded acquisition against its observed replies, then evaluate live dependencies."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl3_course import check,digest,predict,proposal,record,request
from cl3_learner import replay


def verify(s,prefix):
    check(set(s)=={"course","name","teacher","mode","limit","prefix","seeds","turns","end",
                   "proposal","approval","card","pin"})
    check(s["pin"]==digest({k:v for k,v in s.items() if k!="pin"}))
    check(s["prefix"]==[x["pin"] for x in prefix])
    req = request(prefix,s["mode"],s["limit"],s["seeds"])
    turns,end = replay(req,[t["reply"] for t in s["turns"]])
    check(digest([turns,end])==digest([s["turns"],s["end"]]))
    if end["state"]!="offer":
        check(all(s[k] is None for k in ("approval","proposal","card")))
        return
    check(s["proposal"]==proposal(s))
    grant = s["approval"]
    check(set(grant)=={"teacher","proposal","consent"} and type(grant["consent"])==bool and
          grant["proposal"]==s["proposal"] and grant["teacher"]==s["teacher"])
    if grant["consent"]:
        bank = [x["card"] for x in prefix if x["card"]]
        expected = record(s["name"],s["proposal"],end["tree"],bank)
        check(s["card"]==expected and expected["value"]==end["value"])
    else:
        check(s["card"] is None)


class Journal:
    def __init__(self,course):
        self.course = course
        self.archive = {}
        self.live = {}
        self.events = []

    def eligible(self):
        names = {}
        for uid,s in self.live.items():
            names.setdefault(s["name"],[]).append(uid)
        valid = set()
        # Insertions are topological. A reference can only point to an earlier version.
        for uid,s in self.live.items():
            if len(names[s["name"]])==1 and valid.issuperset(s["card"]["deps"]):
                valid.add(uid)
        return names,valid

    def change(self,op,teacher,session=None,target=None):
        check(op in ("add","replace","revoke"))
        check((op=="add")== (target is None) and (op=="revoke")== (session is None))
        if target is not None:
            check(target in self.live and self.live[target]["teacher"]==teacher)
        if session is not None:
            s = deepcopy(session)
            check(s["course"]==self.course and s["teacher"]==teacher and s["mode"]=="memory")
            check(s["pin"] not in self.archive and s["card"] is not None)
            check(len(set(s["prefix"]))==len(s["prefix"]) and all(p in self.archive for p in s["prefix"]))
            prefix = [self.archive[p] for p in s["prefix"]]
            verify(s,prefix)
            uid = s["card"]["id"]
            _,valid = self.eligible()
            check(valid.difference({target}).issuperset(s["card"]["deps"]))
            if target:
                check(self.live[target]["name"]==s["name"])
        if target is not None:
            del self.live[target]
        if session is not None:
            self.archive[s["pin"]] = s
            self.live[uid] = s
        self.events.append(dict(op=op,teacher=teacher,session=session and session["pin"],target=target))

    def snapshot(self,names):
        ids,valid = self.eligible()
        lookup = {k:s["card"]["tree"] for k,s in self.live.items() if k in valid}
        views = {}
        for name in names:
            keys = ids.get(name,[])
            state = ("missing" if not keys else "conflict" if len(keys)>1 else
                     "blocked" if keys[0] not in valid else "unique")
            answers = predict(self.live[keys[0]],range(64),lookup) if state=="unique" else [None]*64
            views[name] = dict(state=state,versions=keys,answers=answers)
        return views
