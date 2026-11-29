"""Bounded, static inquiry over typed local effects and backwards value dependencies."""
import ast
from collections import Counter
from dataclasses import dataclass
from math import log
import re

import skynet_real_inquiry as previous

core, loop, host = previous.core, previous.loop, previous.host
flow = loop.host.lab.cli.flow
UNKNOWN = object()


def integer(expr, environment):
    """Only exact small integers; no calls, coercion, Python eval or overloaded operators."""
    if isinstance(expr, ast.Name):
        n = environment.get(expr.id)
        return n if type(n) is int and abs(n) < 2**32 else UNKNOWN
    if isinstance(expr, ast.Constant) and type(expr.value) is int and abs(expr.value) < 2**32:
        return expr.value
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Add, ast.Sub, ast.Mult)):
        a, b = integer(expr.left, environment), integer(expr.right, environment)
        if UNKNOWN not in (a,b):
            result = a+b if isinstance(expr.op,ast.Add) else a-b if isinstance(expr.op,ast.Sub) else a*b
            return result if abs(result)<2**32 else UNKNOWN
    return UNKNOWN


def linear_environment(body, stop, initial):
    """Evaluate straight-line local integer assignments; unsupported flow invalidates the prefix."""
    env=dict(initial)
    for stmt in body:
        if stmt is stop:
            return env
        if isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name):
            env[stmt.targets[0].id]=integer(stmt.value,env)
        elif isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Constant):
            continue
        else:
            return {}
    return {}


def comparison(expr,env):
    if not isinstance(expr,ast.Compare) or len(expr.ops)!=1:
        return UNKNOWN
    left,right=integer(expr.left,env),integer(expr.comparators[0],env)
    if UNKNOWN in (left,right):
        return UNKNOWN
    op=expr.ops[0]
    if isinstance(op,ast.Gt):
        return left>right
    if isinstance(op,ast.Lt):
        return left<right
    if isinstance(op,ast.Eq):
        return left==right
    return UNKNOWN


# General code vocabulary for retrieval. No function names, error codes, line numbers or answers.
GLOSS = {
    "байт":"byte bytes size", "размер":"size length bytes", "файл":"file files path", "пут":"path",
    "отчет":"report", "квитанц":"receipt", "источник":"source sources", "частич":"partial",
    "пропущ":"skipped", "пропуск":"skip skipped", "двоич":"binary", "бинар":"binary",
    "кодиров":"decode encode utf8", "текст":"text str", "нулев":"binary null", "бюджет":"budget limit",
    "слишком":"too large", "больш":"large", "кандидат":"candidate candidates", "функци":"function functions",
    "модул":"module modules", "символ":"symbol symbols", "окн":"window windows", "запрос":"query title",
    "заголов":"title", "добав":"append additions", "спис":"list", "очеред":"queue", "пуст":"empty",
    "границ":"limit range", "лимит":"limit", "числ":"count total len", "колич":"count len",
    "сортир":"sort sorted", "поряд":"sort order", "оцен":"score", "вес":"score weight",
    "имя":"name", "имен":"name", "содерж":"content body", "повтор":"duplicate", "копи":"copy worktree",
    "строк":"line lines str", "хеш":"sha sha256 digest", "провер":"check", "разбор":"parse",
    "предупреж":"warning", "ошиб":"error invalid", "выход":"output", "вывод":"output display",
    "закры":"close", "срок":"timeout", "ожидан":"wait timeout", "вершин":"head",
    "метадан":"metadata", "токен":"token tokens", "совпад":"match matching", "словар":"dict",
    "перв":"first", "послед":"last", "ключ":"key", "исклю":"exclude", "папк":"directory dirs",
    "каталог":"directory dirs", "порог":"limit", "формат":"format", "печат":"print", "уверен":"confidence",
}


def words(text):
    raw=re.findall(r"[a-z]+|[а-яё]+|[0-9]+",text.casefold().replace("ё","е"))
    return {w[:5] if re.search("[а-я]",w) else w for w in raw if len(w)>1}


def query_words(q):
    terms=words(q)
    for stem,values in GLOSS.items():
        if stem in q.casefold().replace("ё","е"):
            terms.update(values.split())
    return terms


def intent(q):
    s=q.casefold()
    if re.search("вчера|фактически|реально |последнем запуске|сейчас на",s):
        return "runtime"
    if re.search("если|когда|услови|ветв|почему|что произойд|что случ|в каком случае|обрабатыва",s):
        return "branch"
    if re.search("показ|отображ|печата|вывод|видит|увидит",s):
        return "display"
    if re.search("переда|параметр|вызыва|цепочк",s):
        return "route"
    if re.search("откуда|формиру|получа|запис|счита|вычисл|состав|возвра|попад|сохраня|преобраз",s):
        return "value"
    return "unknown"


def structure(q,kind):
    plan={"branch":["test","effect"],"value":["produce","write"],"display":["read","format"],
          "route":["call","bind"],"runtime":[],"unknown":[]}[kind].copy()
    if kind in ("branch","display") and re.search("откуда|до этого|происхож|сначала|преобраз",q,re.I):
        plan.insert(0,"produce")
    if kind=="value" and re.search("между функц|через|из другой функц",q,re.I):
        plan.insert(0,"upstream")
    return plan


@dataclass
class Card:
    fn: object
    kind: str
    name: str
    node: object
    value: object
    context: str

    def identity(self):
        return [self.fn.path,self.fn.node.name,self.kind,self.node.lineno,self.node.col_offset,self.name]


def expression(node):
    return ast.unparse(node)


def catalogue(search):
    cards=[]
    for fn in search.index.functions:
        if fn.node.decorator_list or not search.unique(fn.node.name):
            continue
        for stmt in fn.node.body:
            for n in flow.local_nodes(stmt):
                if isinstance(n,ast.If):
                    body=" ".join(expression(s).split("\n")[0][:150] for s in n.body[:4])
                    cards.append(Card(fn,"branch",expression(n.test),n,n.test,body))
                elif isinstance(n,ast.Return):
                    for key,(pin,value) in flow.fields(fn,n.value).items():
                        cards.append(Card(fn,"value",key,pin,value,expression(value)))
                elif isinstance(n,ast.JoinedStr):
                    prefix=""
                    for v in n.values:
                        if isinstance(v,ast.Constant):
                            prefix=str(v.value)
                        elif isinstance(v,ast.FormattedValue):
                            cards.append(Card(fn,"display",expression(v.value),v.value,v.value,prefix))
                            prefix=""
                elif isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and search.unique(n.func.id):
                    cards.append(Card(fn,"route",n.func.id,n,n,expression(n)))
    return cards


def rank_cards(q,cards,kind,hints):
    terms=query_words(q)
    # Known intermediate names are only available in the labelled diagnostic intervention.
    for operation,operand in hints.get("intermediate",[]):
        terms.update(words(operand))
    if hints.get("owner"):
        cards=[c for c in cards if c.fn.node.name==hints["owner"]]
    pool=[c for c in cards if c.kind==kind]
    if hints.get("object"):
        pool=[c for c in pool if c.name==hints["object"]]
    docs=[words(c.name+" "+c.context) for c in pool]
    df=Counter(w for doc in docs for w in doc)
    scored=[]
    for c,doc in zip(pool,docs):
        score=sum(log(1+(len(pool)+1)/(1+df[w])) for w in sorted(terms & doc))
        score+=0.6*len(terms & words(c.fn.node.name))
        if c.name.casefold() in q.casefold() and len(c.name)>3:
            score+=5
        if hints.get("object"):
            score+=5
        for operation,operand in hints.get("intermediate",[]):
            nodes={"read":ast.Subscript,"transform":ast.Call,"mutate":ast.AugAssign,"assign":ast.Assign,
                   "bind":ast.Call,"format":ast.FormattedValue}.get(operation)
            if nodes and any(isinstance(x,nodes) and words(operand)&words(expression(x)) for x in ast.walk(c.node)):
                score+=2
        scored.append((round(score,5),c))
    return sorted(scored,key=lambda p:(-p[0],p[1].identity()))


class Inquiry:
    def __init__(self,search):
        self.s=search
        self.tools=core.route.Research(search,None,None)
        self.links=[]
        self.gaps=[]

    def step(self,kind,target):
        self.tools.step(kind,str(target)[:180]).update(status="inspected")

    def emit(self,fn,node,kind,source,target,value,text,extra=()):
        anchor=self.tools.anchor(fn,node.lineno,node.end_lineno)
        anchors=[anchor,*extra]
        self.links.append(dict(source=source,target=target,kind=kind,expression=value,text=text,
                               snapshot=self.s.src.commit,owner=fn.node.name,path=fn.path,
                               anchors=list({a["ref_id"]:a for a in anchors}.values()),
                               confidence="static_at_site",limit="при достижении инструкции и нормальном вычислении"))

    def accumulation(self,fn,name,use,target):
        """Only an unaliased local list, initialized once, grown exclusively by append."""
        prior=fn.node.body
        starts=[s for s in prior if isinstance(s,ast.Assign) and len(s.targets)==1 and
                isinstance(s.targets[0],ast.Name) and s.targets[0].id==name and
                isinstance(s.value,ast.List) and not s.value.elts and s.end_lineno<use.lineno]
        if len(starts)!=1 or len(flow.sites.bindings(fn.node,name))!=1:
            return False
        start=starts[0]
        calls=[];uses=set()
        for stmt in prior:
            if stmt.lineno<=start.lineno or stmt.lineno>=use.lineno:
                continue
            for n in flow.local_nodes(stmt):
                if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=="append" and (
                    isinstance(n.func.value,ast.Name) and n.func.value.id==name and len(n.args)==1 and not n.keywords):
                    calls.append(n);uses.add(n.func.value)
        earlier=[n for n in ast.walk(fn.node) if isinstance(n,ast.Name) and n.id==name and
                 start.end_lineno<n.lineno<use.lineno]
        if not calls or set(earlier)!=uses:
            return False
        self.step("audit_collection_writes",name)
        value=self.vertex(fn,use,name)
        self.emit(fn,start,"initialize",self.vertex(fn,start,"[]"),value,"[]",
                  f"В {fn.node.name} список {name} начинается пустым.")
        for n in calls:
            self.emit(fn,n,"append",self.vertex(fn,n.args[0],expression(n.args[0])),value,expression(n),
                      f"При достижении {expression(n)} в список {name} добавляется один элемент.")
        self.emit(fn,use,"read",value,target,name,f"В {fn.node.name} используется накопленный список {name}.")
        self.gaps.append("iterations_and_payload_not_proved")
        return True

    def dependencies(self,fn,expr,target,depth=0):
        """Resolve a reaching local definition or a literal field of one verified callee return."""
        names={n.id:n for n in ast.walk(expr) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
        for name,n in names.items():
            if name in {"len","sum","str","dict","list","isinstance","int","bool"} and not flow.sites.bindings(fn.node,name) and flow.sites.unique_binding(fn.tree,name,None):
                continue
            assignment=flow.assigned(fn,name,n)
            if not assignment:
                if self.accumulation(fn,name,n,target):
                    continue
                self.gaps.append("input_or_unresolved_definition:"+name)
                continue
            stmt,position=assignment
            self.step("reaching_definition",name)
            rhs=stmt.value
            value=expression(rhs)
            dest=self.vertex(fn,n,name)
            self.emit(fn,stmt,"assign",self.vertex(fn,rhs,value),dest,value,
                      f"В {fn.node.name} присваивание {expression(stmt)} задаёт используемое здесь имя {name}.")
            self.emit(fn,n,"read",dest,target,name,f"В {fn.node.name} выражение читает {name}.")
            if position is not None:
                self.gaps.append("tuple_component_unknown")
                continue
            key=flow.literal_key(expr)
            if key and isinstance(rhs,ast.Call) and isinstance(rhs.func,ast.Name) and isinstance(expr.value,ast.Name) and expr.value.id==name:
                callee=self.s.unique(rhs.func.id)
                if callee:
                    sites=self.s.incoming(rhs.func.id)
                    site=next((s for s in sites if s.caller.path==fn.path and s.call is rhs),None)
                    exits=flow.returns(callee,lexical=True)
                    field=flow.fields(callee,exits[0][0].value).get(key) if len(exits)==1 else None
                    if site and field:
                        self.step("return_projection",key)
                        pin,val=field
                        self.emit(callee,val,"return_field",self.vertex(callee,val,expression(val)),self.vertex(fn,rhs,value),
                                  expression(val),f"Поле {key} результата вызова {callee.node.name} получает {expression(val)}.",
                                  site.anchors+[self.tools.anchor(callee,pin.lineno,pin.end_lineno)])
                        if depth<1:
                            self.dependencies(callee,val,self.vertex(callee,val,expression(val)),depth+1)
                        else:
                            self.gaps.append("upstream_boundary")
                        continue
            if isinstance(rhs,ast.Constant):
                continue
            if depth<1 and isinstance(rhs,(ast.BinOp,ast.Name)):
                self.dependencies(fn,rhs,self.vertex(fn,rhs,value),depth+1)
            else:
                self.gaps.append("expression_origin_unresolved")

    @staticmethod
    def vertex(fn,node,label):
        return [fn.path,fn.node.name,node.lineno,node.col_offset,label]

    def inspect(self,c,plan):
        fn,n,expr=c.fn,c.node,c.value
        self.step("inspect_"+c.kind,c.name)
        here=self.vertex(fn,n,c.kind+":"+c.name)
        val=expression(expr)
        if c.kind=="branch":
            test=self.vertex(fn,expr,val)
            self.emit(fn,expr,"test",test,here,val,f"В {fn.node.name} проверяется условие {val}.")
            env=linear_environment(fn.node.body,n,{})
            verdict=comparison(expr,env)
            if verdict is not UNKNOWN:
                # Cite every assignment in the short, proved prefix used for substitution.
                prefix=fn.node.body[:fn.node.body.index(n)] if n in fn.node.body else []
                self.emit(fn,expr,"fold",test,here,val,f"При статических привязках условие {val} даёт {verdict}.",
                          [self.tools.anchor(fn,s.lineno,s.end_lineno) for s in prefix if isinstance(s,ast.Assign)])
            if "produce" in plan:
                self.dependencies(fn,expr,test)
            for polarity,body in ((True,n.body),(False,n.orelse)):
                if not body:
                    continue
                self.step("inspect_branch",polarity)
                for stmt in body:
                    if not isinstance(stmt,(ast.Return,ast.Continue,ast.Break,ast.Raise,ast.Assign,ast.AugAssign,ast.Expr)):
                        self.gaps.append("nested_control"); break
                    code=expression(stmt)
                    effect={ast.Return:"return",ast.Continue:"continue",ast.Break:"break",ast.Raise:"raise",
                            ast.AugAssign:"mutate",ast.Assign:"assign",ast.Expr:"expression"}[type(stmt)]
                    detail={"continue":"управление переходит к следующей итерации","break":"цикл прерывается",
                            "raise":"возбуждается исключение","return":"функция возвращает результат",
                            "assign":"записывается значение","expression":"вычисляется выражение",
                            "mutate":"обновляется значение"}[effect]
                    self.emit(fn,stmt,effect,here,self.vertex(fn,stmt,code),code,
                              f"В {fn.node.name} при достижении этой ветви ({val} = {polarity}) {detail}: {code}.",
                              [self.tools.anchor(fn,expr.lineno,expr.end_lineno)])
                    if isinstance(stmt,(ast.Return,ast.Continue,ast.Break,ast.Raise)):
                        break
        elif c.kind=="route":
            sites=self.s.incoming(c.name)
            site=next((s for s in sites if s.caller.path==fn.path and s.call is n),None)
            if not site:
                self.gaps.append("call_unbound");return
            self.emit(fn,n,"call",here,self.vertex(site.callee,site.callee.node,c.name),val,
                      f"В {fn.node.name} есть статический вызов {val}.",site.anchors)
            self.step("bind_parameters",c.name)
            rows,_=core.facts.bind(site,{})
            for param,actual,default in rows:
                self.emit(fn,n,"bind",here,self.vertex(site.callee,site.callee.node,param),actual,
                          f"Параметр {c.name}.{param} получает выражение {actual}"+
                          (" по умолчанию." if default else "."),site.anchors)
        else:
            kind="format" if c.kind=="display" else "write"
            origin=self.vertex(fn,expr,val)
            if isinstance(expr,ast.Constant):
                self.emit(fn,expr,"literal",[fn.path,fn.node.name,"literal",repr(expr.value)],origin,val,
                          f"Исходное выражение — литерал {val}.")
            elif isinstance(expr,ast.Subscript):
                self.emit(fn,expr,"read",self.vertex(fn,expr.value,expression(expr.value)),origin,val,
                          f"Из {expression(expr.value)} читается элемент с индексом {expression(expr.slice)}.")
            else:
                self.emit(fn,expr,"transform",self.vertex(fn,expr,"operands"),origin,val,
                          f"В {fn.node.name} значение задаётся выражением {val}.")
            self.emit(fn,expr,kind,self.vertex(fn,expr,val),here,val,
                      f"В {fn.node.name} "+(f"форматируется {val} рядом с текстом {c.context!r}." if kind=="format"
                                          else f"возвращаемое поле {c.name} получает {val}."),
                      [self.tools.anchor(fn,n.lineno,n.end_lineno)])
            if "produce" in plan or "upstream" in plan:
                self.dependencies(fn,expr,self.vertex(fn,expr,val))


def investigate(root,q,hints=None,budget=6):
    hints=hints or {}
    if not 1<=budget<=6:
        raise ValueError("invalid_budget")
    task=host.Task(q,loop.SOURCE,timeout=loop.TIME_LIMIT)
    trace=[]; meta={}; src=None; engine=None
    def retrieve(req):
        nonlocal src,engine
        src,ground=loop.read_head(root)
        if src.commit!=previous.BASE or set(src.raw)!=host.lab.SCOPE or req.source_id!=loop.SOURCE:
            raise host.Rejected("snapshot_policy")
        if not ground._text(q,600) or host.lab.cli.PY_PATH.search(q):
            return loop.packet(req,src,reason="unsupported_input")
        s=loop.arguments.Search(req,src,host.lab.cli.calls.lookup,trace,budget,task.deadline,loop.head_current,loop.site_anchors)
        engine=Inquiry(s)
        shape=hints.get("structure",[])
        implied=next((k for end,k in (("effect","branch"),("format","display"),("bind","route"),("write","value"))
                      if end in shape),None)
        kind=hints.get("kind") or implied or intent(q)
        plan=hints.get("structure") or structure(q,kind)
        meta.update(kind=kind,plan=plan,candidates=[],selected=None)
        if kind in ("unknown","runtime"):
            return loop.packet(req,src,reason="observation_required" if kind=="runtime" else "unknown_goal")
        engine.step("index_sinks",kind)
        candidates=rank_cards(q,catalogue(s),kind,hints)
        meta["candidates"]=[[v,c.identity()] for v,c in candidates[:4]]
        if not candidates or candidates[0][0]<2 or len(candidates)>1 and candidates[0][0]-candidates[1][0]<0.8:
            return loop.packet(req,src,reason="ambiguous_endpoint")
        score,c=candidates[0]
        meta["selected"]=c.identity()
        try:
            engine.inspect(c,plan)
        except (loop.arguments.Limit,core.route.control.Gap) as exc:
            engine.gaps.append(str(exc))
        # Closure is narrow: simple local conditional, specific unambiguous reference,
        # all immediate branch effects established, no unresolved or compound request.
        direct=any(len(w)>3 and w in q.casefold() for w in (c.name.casefold(),c.context.casefold()))
        margin=score-(candidates[1][0] if len(candidates)>1 else 0)
        matching=query_words(q) & words(c.name+" "+c.context)
        unique=direct or (len(matching)>=3 and margin>=3) or bool(hints.get("object"))
        seen={r["kind"] for r in engine.links}
        covered={"test": "test" in seen,"effect":bool(seen & {"return","continue","break","raise","mutate","expression","assign"}),"read":"read" in seen,
                 "format":"format" in seen,"write":"write" in seen,"call":"call" in seen,"bind":"bind" in seen,
                 "produce":bool(seen & {"assign","literal","return_field"}),"upstream":"return_field" in seen}
        meta["obligations"]={k:covered.get(k,False) for k in plan}
        meta["closed"]=bool(unique and all(meta["obligations"].values()) and engine.links and not engine.gaps
                            and len(core.parts(q))==1 and not re.search("всегда|гаранти|далее| и |обе |оба ",q,re.I))
        refs={a["ref_id"] for link in engine.links for a in link["anchors"]}
        obs=[dict(text=x["text"],anchors=x["anchors"]) for x in engine.links]
        return loop.packet(req,src,obs,[s.items[k] for k in sorted(refs)],None if obs else "no_proof")
    def verify(req,p,d,delivered):
        checked=host.verify_snapshot(src,req,p,d,delivered)
        loop.head_current(src)
        return checked
    receipt=task.run(retrieve,host.propose,verify)
    packet=receipt.get("evidence_set",{})
    items={i["ref_id"]:i["locator"] for i in packet.get("items",[])}
    claims=[]; links=[]
    if receipt["state"]=="answered":
        for link in engine.links:
            refs=[items[a["ref_id"]] for a in link["anchors"]]
            claims.append(dict(text=link["text"],refs=refs,slot=None,kind=link["kind"]))
            links.append(dict(link,refs=[r["id"] for r in refs]))
    return dict(state="partial" if claims and not meta.get("closed") else receipt["state"],
                snapshot=packet.get("snapshot_id"),steps=len(trace),actions=trace,claims=claims,relations=links,
                interpretation=meta,gaps=engine.gaps if engine else [],asked=not claims and meta.get("kind")!="runtime",
                reason=packet.get("analysis",{}).get("reason") or receipt.get("reason"))
