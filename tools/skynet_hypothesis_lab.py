"""One bounded Task for testing static witnesses. It never executes the inspected program."""
import ast
from dataclasses import dataclass
import re

import skynet_investigate as loop
import skynet_observation_goal as goals
import skynet_route_research as route

host, args, facts = loop.host, route.arguments, route.facts
POLICIES = ("first","sequential","breadth","discriminate")
KINDS = ("site","condition","caller","transfer","compatible","excluded","runtime")


def intent(text):
    body = goals.QUOTES.sub(" ",text).lower()
    if re.search(r"вчера|реально|фактически|сколько раз|при последнем запуске",body):
        return "runtime"
    if re.search(r"все\b|всех\b|единственн|всегда|гарантир|почему упал",body):
        return None
    if re.search(r"опровер|исключ[её]|несовмест|противореч",body):
        return "excluded"
    if re.search(r"параметр|аргумент",body) and re.search(r"переда|переда[нч]|доходит|попадает",body):
        return "transfer"
    if re.search(r"маршрут|цепоч|совместим|путь|путей",body):
        return "compatible"
    if re.search(r"кто вызыва|вызывающ|прямой вызов",body):
        return "caller"
    if re.search(r"услови|когда|ветв",body):
        return "condition"
    if re.search(r"где|строк|мест[ое]",body):
        return "site"
    return None


def parts(question):
    # Punctuation inside quoted source text does not split obligations.
    masked = goals.QUOTES.sub(lambda m: "х"*len(m[0]),question)
    starts = [0]+[m.end() for m in re.finditer(r"[?;!]+",masked)]
    return [question[a:b].strip() for a,b in zip(starts,starts[1:]+[len(question)]) if question[a:b].strip()]


def slot(text, catalog, search):
    quotes=goals.quoted(text)
    body=goals.QUOTES.sub(" ",text)
    param=re.search(r"\bпараметр(?:а|у)?\s+`?([a-zA-Z_]\w*)",body)
    names=list(dict.fromkeys(re.findall(r"\b[A-Za-z_]\w*\b",body)))
    origins=[n for n in names if not param or n!=param[1]]
    label=quotes[0] if len(quotes)==1 else None
    matches=[c for c in catalog if label and c.label.casefold()==label.casefold()]
    return dict(text=text,kind=intent(text),labels=[label] if label else [],hits=matches,
                origin=origins[0] if len(origins)==1 and search.unique(origins[0]) else None,
                bad_origin=bool(origins) and (len(origins)!=1 or not search.unique(origins[0])),
                formal=param[1] if param else None)


def address(effect):
    return [effect.fn.path,effect.fn.node.name,effect.expr.lineno,effect.expr.col_offset]


def coordinate(fn, stmt):
    return fn.path, stmt.lineno, stmt.col_offset, stmt.end_lineno, stmt.end_col_offset


@dataclass
class Candidate:
    number: int
    effect: object
    path: tuple
    record: dict
    pending: bool = True


class Inquiry:
    def __init__(self,search,parts_,policy,hints):
        self.s=search
        self.ctrl=route.Research(search,None,None)
        self.proofs={}
        self.policy=policy
        self.queue=[]
        self.answers=[]
        self.decisions=[]
        self.questions=[]
        self.closed=set()
        self.work=0
        self.ctrl.step("index_observations","Git HEAD").update(status="indexed")
        catalog=goals.effects(search)
        self.specs=[slot(t,catalog,search) for t in parts_]
        for i,s in enumerate(self.specs):
            if hints:
                labels=hints.get("objects")
                if labels:
                    # Unordered labels; do not assign several unknowns by ordinal.
                    subset=[c for c in catalog if (c.fn.node.name,c.label) in labels]
                    if len(labels)==1 or len(self.specs)==1 or not s["hits"]:
                        s["hits"]=subset
                        s["labels"]=sorted({c.label for c in subset})
                    else:
                        s["hits"]=[e for e in s["hits"] if e in subset]
                if "kinds" in hints:
                    s["kind"]=hints["kinds"][i]
                if "links" in hints:
                    owner,label,s["kind"]=hints["links"][i]
                    s["hits"]=[c for c in catalog if c.label==label and c.fn.node.name==owner]
                    s["labels"]=[label]
                if "alternatives" in hints:
                    alternatives=hints["alternatives"][i]
                    # Candidate statements, including distractors, supply no truth values.
                    s["hits"]=[c for c in catalog if (c.fn.node.name,c.label) in alternatives]
            k=s["kind"]
            reason=None
            if k=="runtime":
                reason="requires_execution_observation"
            elif s["origin"] and k in ("site","condition"):
                s["hits"]=[e for e in s["hits"] if e.fn.node.name==s["origin"]]
                if len(s["hits"])!=1:
                    reason="which_occurrence"
            elif not k or not s["hits"] or s["bad_origin"]:
                reason="unknown_requirement_or_object"
            elif k in ("compatible","excluded","transfer") and not s["origin"]:
                reason="which_entry_function"
            elif k=="transfer" and not s["formal"]:
                reason="which_formal_parameter"
            elif len({e.label for e in s["hits"]})!=1 or (len(s["hits"])>1 and k in ("site","condition","caller")):
                reason="which_occurrence"
            if reason:
                self.questions.append(dict(slot=i,reason=reason,options=[address(e) for e in s["hits"]][:8]))
            else:
                for e in s["hits"]:
                    self.add(i,e,())

    def add(self,i,e,path):
        if len(self.queue)>=48:
            raise args.Limit("frontier_budget")
        s=self.specs[i]
        statement=dict(origin=s["origin"],goal=s["kind"],object=address(e),label=e.label,
                       edges=[[n.caller.node.name,n.callee.node.name,n.call.lineno] for n in path])
        site=self.ctrl.anchor(e.fn,e.expr.lineno,e.expr.end_lineno)
        record=dict(slot=i,statement=statement,snapshot=self.s.src.commit,origin="candidate_from_static_catalog",
                    proposition="all_modelled_guards_true_on_this_specific_path" if s["kind"] in ("compatible","excluded") else s["kind"],
                    positive="verified_formal_substitution_and_true_guards" if s["kind"] in ("compatible","excluded") else "anchored_"+str(s["kind"]),
                    negative="literal_guard_conflict_on_same_path" if s["kind"] in ("compatible","excluded") else "different_endpoint_or_binding",
                    support_only=self.s.items[site["ref_id"]]["locator"],
                    assumption="normal evaluation within the supported static subset",history=["proposed","pending"],
                    observations=[],next=None)
        self.queue.append(Candidate(i,e,path,record))

    def fact(self,c,kind,claims,detail=None):
        spec=self.specs[c.number]
        refids=list(dict.fromkeys(a["ref_id"] for claim in claims for a in claim["anchors"]))
        if not refids:
            raise host.Rejected("empty_proof")
        record=dict(slot=c.number,kind=kind,label=c.effect.label,owner=c.effect.fn.node.name,site=address(c.effect),
                    origin=spec["origin"],edges=c.record["statement"]["edges"],detail=detail,
                    texts=[claim["text"] for claim in claims],refs=refids)
        if record not in self.answers:
            self.answers.append(record)
        c.record["observations"].append(dict(kind=kind,refs=refids))
        if spec["kind"]==kind:
            self.closed.add(c.number)

    def next_test(self,c):
        e,path=c.effect,c.path
        s=self.specs[c.number]
        fn=e.fn if not path else path[0].caller
        at_origin=bool(path) and (s["origin"]==fn.node.name or s["kind"]=="caller")
        if s["kind"] in ("site","condition") or at_origin:
            if s["kind"] in ("condition","compatible","excluded"):
                pairs=[(n.caller,facts.call_statement(n)) for n in path]+[(e.fn,e.stmt)]
                if self.policy=="discriminate" and self.contrast(e.fn):
                    pairs.reverse()
                for f,stmt in pairs:
                    if coordinate(f,stmt) not in self.proofs:
                        return ("guard",*coordinate(f,stmt)), (f,stmt)
            return ("evaluate",),None
        return ("calls",fn.node.name),fn

    def contrast(self,fn):
        # Rank tests by rival, already observed scalar bindings. This supplies no truth label.
        key=fn.node.name
        if key not in self.s.cache:
            return False
        envs=set()
        for n in self.s.cache[key]:
            try:
                _,env=facts.bind(n,{})
            except route.control.Gap:
                continue
            if env:
                envs.add(tuple((k,type(v).__name__,v) for k,v in env.items()))
        return len(envs)>1

    def complete(self,c):
        e,path=c.effect,c.path
        s=self.specs[c.number]
        site=self.ctrl.outcome(e.fn,e.stmt,f"В {e.fn.node.name} записано {e.label!r}.",
                               [(e.expr.lineno,e.expr.end_lineno)]).fact
        k=s["kind"]
        claims=[site]
        if k=="site":
            self.fact(c,k,claims)
        elif k=="condition":
            proof=self.proofs[coordinate(e.fn,e.stmt)]
            self.fact(c,k,claims+[proof],proof["control"]["condition"])
        else:
            env={}
            contradiction=False
            known=True
            bindings=[]
            for n in path:
                rows,child_env=facts.bind(n,env)
                if k in ("compatible","excluded"):
                    stmt=facts.call_statement(n)
                    pf=self.proofs[coordinate(n.caller,stmt)]
                    verdict=self.truth(n.caller,pf,env)
                    contradiction |= verdict is False
                    known &= verdict is True
                    claims.append(pf)
                claims.append(dict(text=f"Статический вызов {n.caller.node.name} → {n.callee.node.name}; привязки {rows!r}.",
                                   anchors=n.anchors))
                bindings.append(rows)
                env=child_env
            if k=="caller":
                if s["origin"] and path[0].caller.node.name!=s["origin"]:
                    return "unresolved","different_direct_caller"
                self.fact(c,k,claims)
            elif k=="transfer":
                formal=s["formal"]
                for n in reversed(path):
                    transfer=self.s.bind(n,formal,s["origin"])
                    if not transfer:
                        return "unresolved","parameter_dependency_unproved"
                    formal,claim=transfer
                    claims.append(claim)
                self.fact(c,k,claims,s["formal"])
            else:
                pf=self.proofs[coordinate(e.fn,e.stmt)]
                claims.append(pf)
                verdict=self.truth(e.fn,pf,env)
                contradiction |= verdict is False
                known &= verdict is True
                anchors=list({a["ref_id"]:a for claim in claims for a in claim["anchors"]}.values())
                claims.append(dict(text=("Для данного пути доказано противоречие с условием." if contradiction else
                                "Значение хотя бы одного условия по этому пути неизвестно." if not known else
                                "Для данного пути проверенные локальные условия истинны при статических привязках.")+
                                " Выполнение программы не наблюдалось.",anchors=anchors))
                if contradiction:
                    self.fact(c,"excluded",claims,bindings)
                    return "refuted","proved_guard_false_on_this_path"
                if not known:
                    self.fact(c,"chain",claims,bindings)
                    return "unresolved","unknown_predicate_value"
                self.fact(c,"compatible",claims,bindings)
        return "confirmed","direct_test_satisfied"

    @staticmethod
    def truth(fn,proof,env):
        tests={(n.test.lineno,ast.unparse(n.test)):n.test for n in ast.walk(fn.node) if isinstance(n,ast.If)}
        return facts.verdict(proof["control"]["condition"],fn,env,tests)

    def choose(self,options):
        def priority(option):
            c,key,_,cost=option
            if self.policy=="discriminate":
                sharing=sum(key==b[1] for b in options) if key[0]!="evaluate" else 1
                contrast=key[0]=="guard" and self.contrast(option[2][0])
                return cost,-int(contrast),-sharing, -int(key[0]=="guard"), len(c.path),c.number
            if self.policy=="breadth":
                return cost,len(c.path),c.number
            return c.number,len(c.path) if self.policy=="sequential" else -len(c.path)
        return options,min(options,key=priority)

    def run(self):
        while self.work<192:
            self.s.check_budget()
            options=[]
            for c in self.queue:
                if not c.pending or (c.number in self.closed and self.policy!="breadth"):
                    continue
                try:
                    key,payload=self.next_test(c)
                except route.control.Gap as exc:
                    self.stop(c,"untestable",str(exc))
                    continue
                c.record["next"]=list(key)
                cheap=key==("evaluate",) or key[0]=="calls" and key[1] in self.s.cache
                cost=int(not cheap)
                c.record["cost"]=cost
                if cost+len(self.s.trace)<=self.s.budget:
                    options.append((c,key,payload,cost))
            if not options:
                break
            options,(c,key,payload,cost)=self.choose(options)
            self.work+=1
            self.decisions.append(dict(slot=c.number,action=list(key),cost=cost,alternatives=len(options),
                                       already_satisfied=c.number in self.closed,
                                       contrasting_bindings=key[0]=="guard" and self.contrast(payload[0]),
                                       beneficiaries=sum(o[1]==key for o in options) if key[0]!="evaluate" else 1))
            try:
                if key[0]=="guard":
                    self.proofs[key[1:]]=self.ctrl.proof(*payload)
                elif key[0]=="calls":
                    sites=self.s.incoming(key[1])
                    self.stop(c,"unresolved","expanded_by_observed_edges" if sites else "no_witness_in_subset")
                    for n in sites:
                        if any(not isinstance(f.node,ast.FunctionDef) or f.node.decorator_list or
                               any(isinstance(x,(ast.Yield,ast.YieldFrom)) for x in ast.walk(f.node))
                               for f in (n.caller,n.callee)):
                            continue
                        if n.caller.node in {c.effect.fn.node,*(s.caller.node for s in c.path)}:
                            continue
                        if self.specs[c.number]["kind"]=="caller" and self.specs[c.number]["origin"] not in (None,n.caller.node.name):
                            continue
                        self.add(c.number,c.effect,(n,*c.path))
                else:
                    self.stop(c,*self.complete(c))
            except route.control.Gap as exc:
                self.stop(c,"untestable",str(exc))
        for c in self.queue:
            if c.pending:
                self.stop(c,"unresolved","witness_already_supplied" if c.number in self.closed else "budget_exhausted")

    @staticmethod
    def stop(c,state,reason):
        c.pending=False
        c.record["history"].append(state)
        c.record["reason"]=reason


def research(question,root,policy="discriminate",*,hints=None,steps=6,opener=loop.read_head,controller_factory=None):
    if policy not in POLICIES or not 0<=steps<=6:
        raise ValueError("invalid_strategy_or_budget")
    task=host.Task(question,loop.SOURCE,timeout=loop.TIME_LIMIT)
    trace=[]
    controller=src=None
    def retrieve(req):
        nonlocal controller,src
        src,ground=opener(root)
        if req.source_id!=loop.SOURCE or set(src.raw)!=host.lab.SCOPE:
            raise host.Rejected("snapshot_policy")
        loop.head_current(src)
        segments=parts(question)
        if not ground._text(question,600) or host.lab.cli.PY_PATH.search(question) or not 1<=len(segments)<=8:
            return loop.packet(req,src,reason="unsupported_input")
        s=args.Search(req,src,host.lab.cli.calls.lookup,trace,steps,task.deadline,loop.head_current,loop.site_anchors)
        try:
            controller=(controller_factory or Inquiry)(s,segments,policy,hints)
            controller.run()
        except (args.Limit,route.control.Gap) as exc:
            if not controller or len(s.items)>96:
                return loop.packet(req,src,reason=str(exc))
            for c in controller.queue:
                if c.pending:
                    controller.stop(c,"unresolved",str(exc))
        observations=[]
        items={}
        for f in controller.answers:
            refs=[s.items[k] for k in f["refs"]]
            items.update((i["ref_id"],i) for i in refs)
            observations.append(dict(text=" ".join(f["texts"]),anchors=[dict(ref_id=i["ref_id"],
                        lines=[i["locator"]["start"],i["locator"]["end"]]) for i in refs]))
        return loop.packet(req,src,observations,list(items.values()),None if observations else "unproven")
    def verify(req,evidence,proposal,delivered):
        result=host.verify_snapshot(src,req,evidence,proposal,delivered)
        loop.head_current(src)
        return result
    receipt=task.run(retrieve,host.propose,verify)
    out=dict(state=receipt["state"],reason=receipt.get("reason"),facts=[],hypotheses=[],actions=trace,
             decisions=[],gaps=[],slots=[],references={},snapshot=None,execution_observed=False)
    if receipt["state"] in ("failed","cancelled") or not controller:
        return out
    packet=receipt["evidence_set"]
    if packet["analysis"]["reason"] not in (None,"unproven"):
        out["reason"]=packet["analysis"]["reason"]
        return out
    refs={i["ref_id"]:i["locator"] for i in packet["items"]}
    published=[f for f in controller.answers if set(f["refs"])<=refs.keys()]
    out.update(state="answered" if len(controller.closed)==len(controller.specs) and published else
               "partial" if published else "insufficient",snapshot=src.commit,facts=published,
               references=refs,hypotheses=[c.record for c in controller.queue],decisions=controller.decisions,
               slots=[dict({k:v for k,v in s.items() if k!="hits"},candidates=[address(e) for e in s["hits"]])
                      for s in controller.specs],gaps=controller.questions)
    for i,s in enumerate(controller.specs):
        if i not in controller.closed and not any(q["slot"]==i for q in out["gaps"]):
            out["gaps"].append(dict(slot=i,reason="no_decisive_static_witness",options=[]))
    for gap in out["gaps"]:
        label=", ".join(controller.specs[gap["slot"]]["labels"])
        gap["question"]={"which_occurrence":f"Какое место с сообщением «{label}» вы имеете в виду?",
                         "which_entry_function":"От какой входной функции нужно проверить путь?",
                         "which_formal_parameter":"Как называется параметр, передачу которого нужно проверить?",
                         "unknown_requirement_or_object":"Какой объект и какое свойство нужно проверить?",
                         "no_decisive_static_witness":f"Какой вход или какое значение параметра уточняет проверку «{label}»?"
                         }.get(gap["reason"])
        if gap["reason"]=="requires_execution_observation":
            out["hypotheses"].append(dict(slot=gap["slot"],snapshot=src.commit,statement={"goal":"runtime"},
                history=["proposed","untestable"],observations=[],reason=gap["reason"],next="observation_outside_authority"))
    return out
