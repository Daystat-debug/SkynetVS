"""Two-turn lab host. Obligations survive wording changes; facts stay keyed to source identity."""
from copy import deepcopy
import re
from time import monotonic

import skynet_context_memory as context

d = context.mem.dialog
loop = d.loop
KINDS = tuple(d.OPS)


def identity(obj):
    return tuple(obj[k] for k in ("commit","path","owner","line","column","end","end_column"))


def interpret(part):
    text = part["text"]
    relation = part["relation"]["kind"]
    refs = list(d.goals.QUOTES.finditer(text))
    masked = d.goals.QUOTES.sub("объект",text)
    # A trailing qualifier cannot be silently removed by compilation of a quoted subject.
    residual = text[refs[-1].end():].strip(" ?.!,;") if refs else ""
    if relation=="runtime" or loop.host.lab.cli.auto_reader.EVENT.search(text):
        return "runtime","source_limit",None
    explicit,_ = context.mem.subject(masked)
    grammatical = {"where":"site","when":"condition"}.get(d.goals.action(text))
    if explicit or grammatical:
        return explicit or grammatical,"original_request",residual or None
    if relation in ("runtime","external","unsupported"):
        return relation,"interpreter",residual or None
    # A predicted result category alone is insufficient to assert that the goal was understood.
    return None,"unknown",residual or None


class Investigation:
    def __init__(self,root,question):
        self.root,self.question=root,question
        self.dialog=d.Dialogue(root,"list")
        self.slots=[]
        self.bank={}
        self.objects={}
        self.history=[]
        self.receipts=[]
        self.used=False
        start=monotonic()
        raw=loop.investigate(question,root,discovery="dialog_ground",checked_catalog=self.dialog.catalog)
        self.first_steps=len(raw["steps"])
        self.second_steps=0
        self.snapshot=raw.get("snapshot")
        self.failure=None
        self.dialog.original=question
        self.dialog.first=self.dialog.view(raw)
        self.dialog.pending=self.dialog.question(self.dialog.first) if self.dialog.cards else None
        if raw["state"] in ("failed","cancelled") or not raw.get("parts"):
            self.failure=raw.get("reason","missing_task_parts")
        for i,p in enumerate(raw.get("parts",[])):
            kind,origin,residual=interpret(p)
            obj=p["binding"]["object"]
            label=None if p["binding"].get("tentative") else self.label(obj)
            parent=p["binding"].get("antecedent") if p["binding"]["via"]=="reference" else None
            self.slots.append(dict(id=i,text=p["text"],kind=kind,kind_origin=origin,label=label,
                                   object_origin=p["binding"]["via"],parent=parent,active=True,
                                   constraint=residual,issues=p["issues"].copy()))
            self.ingest(raw,p,i)
        for s,p in zip(self.slots,raw.get("parts",[])):
            relation=p["relation"]
            origins=relation.get("origins",[])
            if s["kind"] is None and relation.get("initial") is None and len(origins)==1:
                predicate=self.slots[origins[0]]
                if predicate["kind"] in KINDS and predicate["kind"]==relation["kind"]:
                    s.update(kind=predicate["kind"],kind_origin="shared_predicate",kind_from=origins[0])
        if monotonic()-start>=loop.TIME_LIMIT:
            self.failure="deadline"

    def label(self,obj):
        if obj:
            hits=[c[0] for c in self.dialog.cards if c[1:]==(obj["owner"],obj["path"],obj["line"])]
            if len(hits)==1 and self.unique(hits[0]):
                return hits[0]
        return None

    def unique(self,label):
        return isinstance(label,str) and sum(c[0]==label for c in self.dialog.cards)==1

    def ingest(self,raw,p,slot):
        obj=p["binding"]["object"]
        label=self.label(obj)
        if not label or obj["commit"]!=self.snapshot or p["binding"].get("tentative"):
            return
        self.objects[label]=obj
        facts=self.bank.setdefault(identity(obj),[])
        for j in p["claims"]:
            claim=raw["claims"][j]
            if claim not in facts:
                facts.append(claim)
            self.receipts.append(dict(turn=2 if self.used else 1,slot=slot,object=obj,kind=claim["kind"],
                                      refs=[r["id"] for r in claim["refs"]]))

    def target(self,s):
        while s["parent"] is not None:
            s=self.slots[s["parent"]]
        return s["label"]

    def answer(self):
        if self.failure:
            return dict(state="failed",reason=self.failure,parts=[],snapshot=None,steps=self.second_steps)
        parts=[]
        for s in self.slots:
            if not s["active"]:
                continue
            label=self.target(s)
            obj=self.objects.get(label)
            facts=self.bank.get(identity(obj),[]) if obj else []
            direct=[f for f in facts if f["kind"]==s["kind"]] if not s["constraint"] else []
            gap=(None if direct else "unresolved_constraint" if s["constraint"] else
                 "unavailable_information" if s["kind"] in ("runtime","external","unsupported") else
                 "requirement_gap" if s["kind"] is None else "object_gap" if not label else "missing_evidence")
            # Publish support explicitly even when this obligation's completion test fails.
            claims=[f for f in facts if f in direct or f["kind"]=="site"]
            parts.append(dict(id=s["id"],text=s["text"],kind=s["kind"],object=obj,label=label,
                              gap=gap,claims=claims,direct=direct,issues=[] if not gap else [gap]))
        state=("answered" if parts and all(p["direct"] for p in parts) else
               "partial" if any(p["claims"] for p in parts) else "insufficient")
        return deepcopy(dict(state=state,parts=parts,snapshot=self.snapshot,steps=self.second_steps))

    def offers(self,slot):
        ids=self.dialog.pools.get(slot["id"],())
        quotes=d.goals.quoted(slot["text"])
        if len(quotes)==1:
            ids=[j for j,c in enumerate(self.dialog.cards) if quotes[0].casefold() in c[0].casefold()][:16]
        return [self.dialog.cards[j][0] for j in ids]

    def prompt(self):
        if self.failure:
            return None
        for s in self.slots:
            if not s["active"] or s["constraint"] or s["kind"] in ("runtime","external","unsupported"):
                continue
            if not s["kind"]:
                return dict(part=s["id"],axis="requirement",options=list(d.KINDS))
            if not self.target(s) and self.offers(s):
                return dict(part=s["id"],axis="object",options=self.offers(s))
        return None

    def change(self,event):
        op,i,value=event
        if type(i) is not int or not 0<=i<len(self.slots) or not self.slots[i]["active"]:
            raise ValueError("unknown_obligation")
        s=self.slots[i]
        if op=="cancel":
            s["active"]=False
        elif op=="add" and value in KINDS and len(self.slots)<8:
            self.slots.append(dict(id=len(self.slots),text=d.OPS[value]+" (тот же объект)",kind=value,
                kind_origin="user_add",label=None,object_origin="reference",parent=i,active=True,constraint=None,issues=[]))
        elif op in ("clarify_kind","change_kind","correct_kind") and value in KINDS:
            if op=="clarify_kind" and s["kind"] not in (None,value):
                raise ValueError("clarification_conflicts")
            s.update(kind=value,kind_origin=op)
        elif op in ("clarify_object","change_object","correct_object","memory_object") and self.unique(value):
            if op in ("clarify_object","memory_object") and self.target(s) not in (None,value):
                raise ValueError("clarification_conflicts")
            s.update(label=value,parent=None,object_origin=op)
        else:
            raise ValueError("unsupported_revision")
        self.history.append(list(event))

    def hints(self,mode,values):
        # Only in diagnostic arms. An unordered object set contains no clause assignment.
        if mode=="objects":
            for s in self.slots:
                options=[v for v in values if self.unique(v)]
                if self.target(s) not in options and len(options)==1:
                    s.update(parent=None,label=options[0],object_origin="diagnostic_object_set")
                elif not self.target(s):
                    hits=set(options)&set(self.offers(s))
                    if len(hits)==1:
                        s.update(parent=None,label=hits.pop(),object_origin="diagnostic_object_set")
        else:
            for s,v in zip(self.slots,values,strict=True):
                s.update(kind=v if mode=="kinds" else v[1],kind_origin="diagnostic_requirement")
                if mode=="links" and self.unique(v[0]):
                    s.update(label=v[0],parent=None,object_origin="diagnostic_binding")

    def continue_task(self,event=None,*,strategy="ledger",hints=None):
        if self.used:
            raise ValueError("continuation_exhausted")
        self.used=True
        start=monotonic()
        def fresh(src):
            loop.head_current(src)
            if self.snapshot!=src.commit:
                raise loop.host.Rejected("stale_snapshot")
            if monotonic()-start>=loop.TIME_LIMIT:
                raise loop.host.Rejected("deadline")
        try:
            src,ground=loop.read_head(self.root)
            fresh(src)
            for facts in self.bank.values():
                for f in facts:
                    for ref in f["refs"]:
                        loop.host.checked_item(src,ref)
            if self.failure:
                return self.answer()
            if event:
                try:
                    self.change(event)
                except ValueError as exc:
                    self.history.append(["rejected",str(exc)])
                    fresh(src)
                    return self.answer()
            if hints:
                self.hints(*hints)
            prior=self.answer()
            needed={p["id"] for p in prior["parts"] if not p["direct"]}
            query=[]
            ids=[]
            for s in self.slots:
                if not s["active"] or (strategy=="ledger" and s["id"] not in needed):
                    continue
                label=self.target(s)
                literal=(self.unique(label) and not re.search('[«»"“”\r\n]',label) and
                         sum(label.casefold() in c[0].casefold() for c in self.dialog.cards)==1)
                if literal and s["kind"] in KINDS and not s["constraint"]:
                    query.append(d.OPS[s["kind"]]+" «"+label+"»?")
                    ids.append(s["id"])
                elif strategy=="rebuild":
                    query.append(s["text"].strip().rstrip(" ?.!;")+"?")
                    ids.append(s["id"])
            if query and ground._text(" ".join(query),600):
                raw=loop.investigate(" ".join(query),self.root,opener=lambda _:(src,ground),discovery="dialog_ground")
                self.second_steps=len(raw["steps"])
                if raw["state"] in ("failed","cancelled") or raw.get("snapshot")!=self.snapshot:
                    raise loop.host.Rejected(raw.get("reason","second_task_failed"))
                if strategy=="rebuild":
                    self.bank.clear()
                parts=raw.get("parts",[])
                if len(parts)==len(ids):
                    for i,p in zip(ids,parts):
                        if self.label(p["binding"]["object"])==self.target(self.slots[i]):
                            self.slots[i]["issues"]=p["issues"].copy()
                            self.ingest(raw,p,i)
            fresh(src)
        except (loop.host.Rejected,OSError,ValueError) as exc:
            self.failure=str(exc) if isinstance(exc,loop.host.Rejected) else "invalid_revision_or_source"
        return self.answer()
