"""Explicit laboratory entry point for retrieving connected static witnesses."""
import ast
from collections import Counter
from dataclasses import dataclass
from math import log
import re

import skynet_relation_inquiry as prior

loop, host = prior.loop, prior.host

# Syntactic operations, independent of the project's function names and rubric.
OPERATIONS = {
    ast.Raise: "ошибка отказ исключение прерывает raise reject error exception fail",
    ast.Return: "возвращает результат return output",
    ast.Continue: "пропускает продолжает следующий skip continue next",
    ast.Break: "останавливает цикл break stop",
    ast.AugAssign: "накапливает изменяет increment accumulate update",
    ast.Subscript: "элемент индекс поле item index field",
    ast.Slice: "срез ограничение обрезает slice truncate limit",
    ast.NotEq: "различается несовпадение отличается different mismatch differs unequal",
    ast.Gt: "превышает больше over exceed greater larger",
    ast.Lt: "меньше ниже less smaller",
    ast.Not: "отсутствует пустой missing absent empty",
}
STOP = set(("что как это где при или для кто она они код его уже был чем над под так после если когда "
            "произойдет будет какой какая какие каким почему можно будет ли каков случае должен "
            "the and are how what which with when where does would from that happens will into "
            "should there then this can each about any than before after").split())


def tokens(text):
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text).casefold().replace("ё", "е")
    result = set()
    for w in re.findall(r"[а-я]+|[a-z]+|\d+", text):
        if w in STOP or (len(w) < 3 and not w.isdigit()):
            continue
        if w.isascii():
            if len(w) > 4 and w.endswith("s"):
                w = w[:-1]
        else:
            w = w[:5]
        result.add(w)
    return result


def concepts(text):
    """One vote per original term; a glossary expansion cannot manufacture several votes."""
    terms = {w: {w} for w in tokens(text)}
    for stem, synonyms in prior.GLOSS.items():
        for word in terms:
            if word.startswith(stem[:5]):
                terms[word].update(tokens(synonyms))
    return list(terms.values())


def signature(nodes):
    result = set()
    for node in nodes:
        result.update(tokens(ast.unparse(node)))
        for typ in {type(n) for n in ast.walk(node)}:
            result.update(tokens(OPERATIONS.get(typ, "")))
    return result


@dataclass
class Witness:
    fn: object
    kind: str
    trigger: ast.AST
    effects: tuple
    previous: object
    exhaustive: bool

    def identity(self):
        return [self.fn.path, self.fn.node.name, self.kind, self.trigger.lineno, self.trigger.col_offset]


def catalog(trees):
    """Keep suites in their lexical owner, including methods and nested functions."""
    rows = []
    def visit(fn, suite):
        previous = None
        for stmt in suite:
            if isinstance(stmt, ast.If):
                direct = []
                for child in stmt.body:
                    if not isinstance(child, (ast.Assign, ast.AugAssign, ast.Expr, ast.Return, ast.Raise,
                                              ast.Continue, ast.Break)):
                        break
                    direct.append(child)
                    if isinstance(child, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
                        break
                if direct:
                    rows.append(Witness(fn, "branch", stmt.test, tuple(direct), previous,
                                        len(direct)==len(stmt.body) and not stmt.orelse))
            elif isinstance(stmt, ast.Try):
                for handler in stmt.handlers:
                    if handler.type and handler.body and all(isinstance(n,(ast.Expr,ast.Assign,ast.AugAssign,
                            ast.Return,ast.Continue,ast.Break,ast.Raise)) for n in handler.body):
                        body=[]
                        for n in handler.body:
                            body.append(n)
                            if isinstance(n,(ast.Return,ast.Raise,ast.Continue,ast.Break)):
                                break
                        rows.append(Witness(fn,"handler",handler.type,tuple(body),None,True))
                    visit(fn, handler.body)
            elif isinstance(stmt, ast.Return):
                for key,(pin,value) in prior.flow.fields(fn,stmt.value).items():
                    rows.append(Witness(fn,"field",pin,(value,),previous,True))
            elif isinstance(stmt, ast.Assign):
                if len(stmt.targets)==1 and isinstance(stmt.value,(ast.Call,ast.BinOp,ast.Subscript,ast.ListComp)):
                    rows.append(Witness(fn,"assignment",stmt.targets[0],(stmt.value,),previous,True))
            elif isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Call):
                call=stmt.value
                if isinstance(call.func,ast.Attribute):
                    rows.append(Witness(fn,"method",call.func,(call,),previous,True))
            if not isinstance(stmt,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                for field in ("body","orelse","finalbody"):
                    visit(fn,getattr(stmt,field,[]))
            previous=stmt
    for path,tree in sorted(trees.items()):
        for node in ast.walk(tree):
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                visit(prior.flow.Function(path,tree,node),node.body)
    return rows


def views(w):
    left=signature([w.trigger])
    right=signature(w.effects)
    owner=tokens(w.fn.node.name)
    # Adjacent reaching definitions contribute only if the assigned name is read.
    prev=w.previous
    if isinstance(prev,ast.Assign) and len(prev.targets)==1 and isinstance(prev.targets[0],ast.Name):
        name=prev.targets[0].id
        if any(isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load) and n.id==name
               for root in (w.trigger,*w.effects) for n in ast.walk(root)):
            owner |= signature([prev.value])
    return left,right,owner


def rank(question, translation, rows):
    groups=concepts(question)
    if translation:
        groups.extend(concepts(translation))
    documents=[views(w) for w in rows]
    freq=Counter(t for left,right,ctx in documents for t in left|right|ctx)
    ranked=[]
    for w,(left,right,ctx) in zip(rows,documents):
        score=0
        matched=set()
        side=[set(),set()]
        for choices in groups:
            hits=choices & (left|right|ctx)
            if not hits:
                continue
            term=max(sorted(hits),key=lambda t:log((1+len(rows))/(1+freq[t]))*(1 if t in left|right else .36))
            if term not in matched:
                score+=(1 if term in left|right else .36)*log((1+len(rows))/(1+freq[term]))
                matched.add(term)
            for i,terms in enumerate((left,right)):
                side[i].update(choices & terms)
        # Two independently matched roles beat repeated mentions on only one side.
        separate=any(a!=b for a in side[0] for b in side[1])
        if separate:
            score+=1.5
        ranked.append((round(score,5),w,sorted(matched),separate))
    return sorted(ranked,key=lambda row:(-row[0],row[1].identity()))


def premise_supported(question, translation, w):
    """For an explicit premise, require grounding on the input side, even if the outcome matches."""
    left=signature([w.trigger])
    clauses=[]
    for text, marker in ((question,r"\bесли\b"),(translation,r"\bif\b")):
        parts=re.split(marker,text,maxsplit=1,flags=re.I)
        if len(parts)==2:
            clauses.append(re.split(r"[,;?]",parts[1],maxsplit=1)[0])
    if not clauses:
        return True
    if w.kind not in ("branch","handler"):
        return False
    # Translation may improve the lexical bridge but cannot override an opposed literal number.
    numbers=set(re.findall(r"\b\d+\b",clauses[0]))
    if numbers and not numbers<=left:
        return False
    return any(any(group & left for group in concepts(clause)) for clause in clauses)


def predicate(n):
    if isinstance(n,ast.Compare) and len(n.ops)==1:
        op={ast.Gt:"превышает",ast.Lt:"меньше",ast.Eq:"совпадает с",ast.NotEq:"отличается от",
            ast.NotIn:"отсутствует в",ast.In:"входит в"}.get(type(n.ops[0]))
        if op:
            return f"{ast.unparse(n.left)} {op} {ast.unparse(n.comparators[0])}"
    if isinstance(n,ast.BoolOp):
        join=" или " if isinstance(n.op,ast.Or) else " и "
        return join.join("("+predicate(child)+")" for child in n.values)
    return ast.unparse(n)


def describe_effect(n):
    code=ast.unparse(n)
    if isinstance(n,ast.Raise):
        return "возбуждается исключение "+ast.unparse(n.exc) if n.exc else "исключение возбуждается повторно"
    if isinstance(n,ast.Continue):
        return "обработка переходит к следующей итерации"
    if isinstance(n,ast.Break):
        return "текущий цикл прерывается"
    if isinstance(n,ast.Return):
        return "функция возвращает "+(ast.unparse(n.value) if n.value else "None")
    if isinstance(n,ast.AugAssign) and isinstance(n.op,ast.Add):
        return f"к {ast.unparse(n.target)} прибавляется {ast.unparse(n.value)}"
    if isinstance(n,ast.Assign):
        return "выполняется присваивание "+code
    return "выполняется "+code


def investigate(root, question, translator=None):
    return _investigate(root, question, translator, loop.read_head, prior.previous.BASE,
                        host.lab.SCOPE, loop.head_current)


def _investigate(root, question, translator, open_source, commit, scope, current, on_select=None):
    task=host.Task(question,loop.SOURCE,timeout=loop.TIME_LIMIT)
    trace=[]
    diagnostic={}
    src=None
    closed=False
    def retrieve(req):
        nonlocal src, closed
        src,ground=open_source(root)
        if src.commit!=commit or set(src.pages)!=scope or req.source_id!=loop.SOURCE:
            raise host.Rejected("snapshot_policy")
        if not ground._text(question,600) or host.lab.cli.PY_PATH.search(question):
            return loop.packet(req,src,reason="unsupported_input")
        if prior.intent(question)=="runtime":
            return loop.packet(req,src,reason="observation_required")
        search=loop.arguments.Search(req,src,host.lab.cli.calls.lookup,trace,6,task.deadline,current,loop.site_anchors)
        tools=prior.core.route.Research(search,None,None)
        translation=""
        if translator:
            tools.step("translate_question","en")
            translation=translator(question,task.deadline)
            search.check_budget()
        tools.step("index_local_witnesses","authorized Git blobs")
        rows=catalog(search.index.trees)
        tools.step("compare_roles","all candidates")
        choices=rank(question,translation,rows)
        diagnostic.update(scanned=len(rows),top=[[s,w.identity(),v,b] for s,w,v,b in choices[:4]])
        if len(choices)<2:
            return loop.packet(req,src,reason="no_candidates")
        score,w,terms,both=choices[0]
        tools.step("compare_competitor","different static site")
        rival=choices[1][0]
        if score<5 or len(terms)<2 or score-rival<1.25 or not both:
            return loop.packet(req,src,reason="insufficient_discrimination")
        if not premise_supported(question,translation,w):
            return loop.packet(req,src,reason="unproved_premise")
        if on_select is not None:
            on_select(w.identity())
        tools.step("verify_trigger",w.kind)
        def anchor(n):
            return tools.anchor(w.fn,n.lineno,n.end_lineno)
        source=anchor(w.trigger)
        tools.step("verify_consequences",w.kind)
        anchors=[source]+[anchor(n) for n in w.effects]
        expr=ast.unparse(w.trigger)
        effects="; затем ".join(describe_effect(n) for n in w.effects)
        if w.kind=="branch":
            text=f"При достижении проверки в {w.fn.node.name}, если {predicate(w.trigger)}, {effects}."
        elif w.kind=="handler":
            text=f"В {w.fn.node.name} при попадании в обработчик исключения {expr} {effects}."
        elif w.kind=="field":
            text=f"В возвращаемой структуре {w.fn.node.name} поле {expr} получает {ast.unparse(w.effects[0])}."
        elif w.kind=="assignment":
            text=f"В {w.fn.node.name} для {expr} вычисляется {ast.unparse(w.effects[0])}."
        else:
            text=f"В {w.fn.node.name} в этой точке {effects}."
        diagnostic["selected"]=w.identity()
        # An immediate local effect is insufficient for multi-stage or universal requests.
        broad=re.search(r"почему|откуда|всегда|гарант|через|дальше|затем|до конца|оба|обе| и (?:как|куда|что|где|почему)|\?.+\?",question,re.I)
        closed=w.exhaustive and not broad and len(terms)>=3 and score-rival>=2.5
        observations=[dict(text=text,anchors=list({a["ref_id"]:a for a in anchors}.values()))]
        return loop.packet(req,src,observations,list(search.items.values()))
    def verify(req,p,d,delivered):
        result=host.verify_snapshot(src,req,p,d,delivered)
        current(src)
        return result
    receipt=task.run(retrieve,host.propose,verify)
    packet=receipt.get("evidence_set",{})
    items={i["ref_id"]:i["locator"] for i in packet.get("items",[])}
    claims=[]
    if receipt["state"]=="answered":
        for obs in packet["analysis"]["observations"]:
            claims.append(dict(kind="witness",text=obs["text"],refs=[items[a["ref_id"]] for a in obs["anchors"]]))
    return dict(state="partial" if claims and not closed else receipt["state"],claims=claims,steps=len(trace),
                snapshot=packet.get("snapshot_id"),reason=receipt.get("reason") or packet.get("analysis",{}).get("reason"),
                actions=trace,search=diagnostic)
