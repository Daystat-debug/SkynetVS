"""Source-only research surfaces. No rubric access or model execution."""
import ast
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys
from types import MappingProxyType

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skynet_behavior_witness as witness
import skynet_dependency_closure as closure
from skynet_relation_view import public_view

BASE = "4636e2267f66a56abef64a1ddf177b8ee7075524"
DIR = Path(__file__).resolve().parents[1] / "docs/maintenance/core_48"


class Snapshot(closure.Snapshot):
    commit = expected_commit = BASE
    manifest = MappingProxyType({
        "modules/audio_output.py": "b70ca8e43f44f9144dfce651ad9d01609f283a26",
        "modules/duration_parser.py": "ed596f0387b9876224419026989e3112d4e5e737",
        "modules/timer_service.py": "371a1ea0462e295fd1f2a0fb1c70b3512d54527f",
        "modules/weather_service.py": "59a44ff26b995cf6f430113c08976043b2375074",
    })


def read(name):
    return json.loads((DIR/name).read_text(encoding="utf-8"))


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(compact(obj).encode()).hexdigest()


class Source:
    def __init__(self):
        self.src = Snapshot()
        self.trees = {p:ast.parse(b) for p,b in self.src.raw.items()}
        self.rows = closure.lab.candidates(self.trees)
        self.witnesses = witness.catalog(self.trees)

    def packet(self, coordinates):
        items = {}
        for key,(path,lo,hi) in coordinates.items():
            raw = self.src.span(path,lo,hi)
            loc = closure.lab.calls.with_url(self.src,raw["ref"],path,lo,hi)
            item = closure.lab.host.checked_item(self.src,loc)
            owners = [n for n in ast.walk(self.trees[path]) if isinstance(n,ast.FunctionDef)
                      and n.lineno<=lo<=hi<=n.end_lineno]
            fn = min(owners,key=lambda n:n.end_lineno-n.lineno,default=None)
            items[key] = dict(owner=fn.name if fn else "<module>", locator=item["locator"], text=item["text"])
        return items

    def auto(self,q):
        # Unmodified 0.30 retriever; build windows only from its ranked witnesses.
        bounds = []
        for _,w,_,_ in witness.rank(q,"",self.witnesses):
            lo = max(w.fn.node.lineno,w.trigger.lineno-4)
            hi = min(w.fn.node.end_lineno,max(n.end_lineno for n in (w.trigger,*w.effects))+8,lo+37)
            if any(path==w.fn.path and a<=hi and lo<=b for path,a,b in bounds):
                continue
            bounds.append((w.fn.path,lo,hi))
            if len(bounds)==4:
                break
        return {chr(65+i):r for i,r in enumerate(bounds)}

    def simple(self,q,items,structural):
        groups=witness.concepts(q)
        vectors={}
        sites={}
        for key,item in items.items():
            loc=item["locator"]
            words=witness.tokens(item["text"]+" "+item["owner"]+" "+loc["path"])
            nodes=[r for r in self.rows if r.fn.path==loc["path"] and
                   loc["start"]<=r.node.lineno<=r.node.end_lineno<=loc["end"]]
            choices=[]
            for row in nodes:
                left=witness.signature([row.operand])
                right=witness.signature(row.effects)
                hits=lambda bag:sum(bool(g & bag) for g in groups)
                strength=hits(left|right)+(min(hits(left),hits(right)) if structural else 0)
                choices.append((strength,-row.node.lineno,row.node.lineno))
            sites[key]=max(choices)[2] if choices else None
            vectors[key]=(words,max(choices)[0] if choices else 0)
        df=Counter(w for words,_ in vectors.values() for w in words)
        scores={}
        for key,(words,role) in vectors.items():
            lexical=sum(max((1+math.log((1+len(items))/(1+df[t])) for t in group&words),default=0) for group in groups)
            scores[key]=lexical+(role if structural else 0)
        ranked=sorted(scores,key=lambda k:(-scores[k],k))
        best=scores[ranked[0]]
        refs=[k for k in ranked if best>0 and scores[k]>=best*.72][:3]
        return dict(status="supported" if refs else "missing",refs=refs,
                    lines=[sites[k] for k in refs],scores=scores,
                    reading="\n".join(items[k]["owner"]+"\n"+items[k]["text"] for k in refs))

    def prove(self,items,proposal,structural):
        refs=proposal.get("refs")
        lines=proposal.get("lines")
        if (proposal.get("status")!="supported" or not isinstance(refs,list) or not refs
                or any(not isinstance(k,str) or k not in items for k in refs)
                or len(set(refs))!=len(refs) or not isinstance(lines,list) or len(lines)!=len(refs)):
            return dict(accepted=False, claims=[],attempts=[],reason="unbound_proposal")
        attempts=[]
        claims=[]
        for key,line in zip(refs,lines):
            loc=items[key]["locator"]
            rows=[r for r in self.rows if r.fn.path==loc["path"] and type(line) is int
                  and loc["start"]<=line==r.node.lineno<=r.node.end_lineno<=loc["end"]]
            if len(rows)!=1:
                attempts.append(dict(card=key,line=line,reason="no_supported_site"))
                continue
            row=rows[0]
            branch=row.kind=="guard"
            # This narrow question belongs to the proof tool; it only certifies a local fact.
            question="Что задано в достигнутой точке программы?"
            form={k:[v,"точке"] for k,v in dict(condition="reached",object="branch" if branch else "value",
                  direction="conditional" if branch else "compute",effect="consequence" if branch else "expression",
                  boundary="point").items()}
            trace=closure.run(self.src,question,row.subject,form,"obligation",12)
            ob=closure.old.Obligation.from_question(question,form)
            view=public_view(self.src,row.subject,ob,trace)
            # Never admit claims whose evidence escaped the packet shown to the reader.
            visible=all(any(i["locator"]["path"]==r["path"] and
                        i["locator"]["start"]<=r["start"]<=r["end"]<=i["locator"]["end"]
                        for i in items.values()) for claim in view["claims"] for r in claim["refs"])
            attempts.append(dict(card=key,line=line,subject=row.subject,closure=trace["closure"],
                                 state=view["state"],visible=visible,gaps=trace["gaps"],claims=view["claims"]))
            if visible:
                claims.extend(view["claims"])
        agreement=set(refs)==set(structural["refs"])
        accepted=(agreement and len(attempts)==len(refs) and bool(claims)
                  and all(a.get("visible") and a["state"]=="answered" for a in attempts))
        # A partial receipt is diagnostic. Only released claims count as public.
        return dict(accepted=accepted,claims=claims if accepted else [],attempts=attempts,
                    reason="admitted_local_facts" if accepted else "agreement_or_closure_missing")
