"""I01. Frozen text-only comparisons. No Host, training, profiles or action port."""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import re
import sys

HERE = Path(__file__).resolve().parent
SRC = HERE.parent/"src"
sys.path.insert(0,str(SRC))
from skynet.assets import verified
from skynet.classifier import Classifier, grams
from skynet.dialogue import Argument
from skynet.kernel import language as timer
from skynet.language import Understanding, normalize, parse, targets
from skynet.profile import LAB, check
from skynet.search import protected
from skynet.temporal import timer_reply

NOW = 1767250800
TIMER, APP = "SET_TIMER", "OPEN_APP"
ACTS = ("request","clarify","negate","abstain")
MODES = ("direct","off","on","without_word_check")
DEMO = HERE/"i01-demo.json"
N = 120
MIN_GAIN, MAX_RISK = .05, .025


def unique(items):
    check(len(dict(items))==len(items),"duplicate key")
    return dict(items)


def identifier(value):
    return isinstance(value,str) and re.fullmatch("[a-z0-9_-]{1,48}",value)


def sentence(text):
    return isinstance(text,str) and text.isprintable() and 0<len(text)<=256 and normalize(text)


def validate(data,known,demo):
    stage = data["stage"]
    fields = {"schema","stage","sources","pairs"}
    if stage=="review":
        fields.update(("excluded","register_sha256","independence_checked"))
    check(set(data)==fields,"schema fields")
    check(data["schema"]=="I01-1" and stage in ("demo","pilot","diagnostic","review") and
          (stage=="demo")==demo,"stage")
    sources = data["sources"]
    for author,s in sources.items():
        check(set(s)=={"source","origin"} and identifier(author) and identifier(s["source"]) and s["origin"] in
              ("human","synthetic","mixed","unknown"),"provenance")
    pairs = data["pairs"]
    check(isinstance(pairs,list) and 0<len(pairs)<=2*N,"pairs")
    ids, texts, people, families, counts = set(),set(),Counter(),set(),Counter()
    for p in pairs:
        check(set(p)=={"id","skill","author","family","split","sides"},"pair fields")
        uid,author,family,split,skill = (p[k] for k in ("id","author","family","split","skill"))
        check(identifier(uid) and uid not in ids and identifier(family) and author in sources,"identity")
        ids.add(uid)
        check(split in (("new","known") if stage=="review" else (stage,)),"split")
        people[author,split] += 1
        check(skill in (TIMER,APP) and isinstance(p["sides"],list) and len(p["sides"])==2,"pair")
        first,second = p["sides"]
        check(first["act"]=="request","anchor")
        counts[skill,split,second["act"]] += 1
        for side in p["sides"]:
            text,act = side["text"],side["act"]
            check(sentence(text) and act in ACTS,"side")
            key = normalize(text)
            check(key not in texts and (split!="new" or key not in known),"duplicate or known text")
            texts.add(key)
            fields = {"text","act"}
            if act!="abstain":
                fields.add("value")
                value = side["value"]
                check((type(value) is int and 1<=value<=86400) if skill==TIMER else
                      value in {item["code"] for item in targets.ENTITIES["APP"]},"target")
            if act=="clarify":
                fields.update(("question","reply"))
                q = side["question"]
                check(sentence(side["reply"]) and q in (("ask_target",) if skill==APP else
                      ("ask_duration","ask_unit")),"question")
                if q=="ask_unit":
                    fields.add("number")
                    check(type(side["number"]) is int and 1<=side["number"]<=86400,"number")
            check(set(side)==fields,"gold fields")
        if split=="new":
            check(family not in families,"shared new family")
            families.add(family)
    check({a for a,_ in people}==set(sources),"unused source")
    if stage=="diagnostic":
        check(len(pairs)==24 and len(sources)==1 and
              next(iter(sources.values()))["origin"]=="synthetic","one synthetic source")
    if stage=="pilot":
        check(len(pairs)==24 and len(people)==4 and set(people.values())=={6} and
              all(sum(p["skill"]==TIMER and p["author"]==a for p in pairs)==3 for a in sources),"pilot")
    if stage=="review":
        excluded = data["excluded"]
        check(data["independence_checked"] is True and re.fullmatch("[0-9a-f]{64}",data["register_sha256"])
              and set(excluded)=={"authors","sources","families"}
              and all(isinstance(excluded[k],list)
              and all(identifier(v) for v in excluded[k]) for k in ("authors","sources","families")),"register")
        origins = {s["source"] for s in sources.values()}
        check(len(sources)==len(origins)==N and all(s["origin"]=="human" for s in sources.values())
              and not set(sources).intersection(excluded["authors"])
              and not origins.intersection(excluded["sources"]),"independent humans")
        check(not families.intersection(excluded["families"]) and
              all(p["family"] in excluded["families"] for p in pairs if p["split"]=="known"),"family split")
        check(len(people)==2*N and set(people.values())=={1} and len(counts)==16
              and set(counts.values())=={N//8},"balance")
        for a in sources:
            check(len({(p["skill"],p["sides"][1]["act"]) for p in pairs if p["author"]==a})==1,"matched control")


class Nearest:
    """Reference search using only the pinned classifier's existing IDF and vocabulary."""
    def __init__(self,model,examples):
        self.features = model.features
        self.examples = [(label,self.vector(x),self.bigrams(x)) for label,x in examples]

    @staticmethod
    def bigrams(text):
        words = ["",*normalize(text).split(),""]
        return set(zip(words,words[1:]))

    def vector(self,text):
        weights = {g:n*self.features[g][1] for g,n in Counter(grams(text)).items() if g in self.features}
        norm = math.sqrt(sum(w*w for w in weights.values()))
        return {g:w/norm for g,w in weights.items()}

    def labels(self,text):
        vec,words = self.vector(text),self.bigrams(text)
        best = {"nearest":(0,None),"ordered":(0,None)}
        for label,b,other in self.examples:
            cosine = sum(v*b.get(g,0) for g,v in vec.items())
            ordered = (cosine+len(words & other)/len(words | other))/2
            for name,score in (("nearest",cosine),("ordered",ordered)):
                if score>best[name][0]:
                    best[name] = score,label
        return {key:item[1] for key,item in best.items()}


class Unfiltered:
    def __init__(self,model):
        self.rank = model.rank

    def supports_words(self,text,label):
        return True


def observe(intent,reply):
    """Report only what the language components actually emit."""
    skill,value = intent.skill,intent.value
    if skill=="DENY":
        return dict(act="abstain")
    if intent.lookup:
        return dict(act="unresolved",skill=skill)
    if skill==TIMER:
        m = timer.parse(value)
        if m.act in ("ask_duration","ask_unit"):
            pending = dict(kind=m.act,number=m.number)
            answer = timer_reply(reply) if m.act=="ask_duration" else reply
            result = timer.resolve(timer.parse(answer),pending)
            return dict(act="clarify",skill=skill,question=m.act,number=m.number,
                        value=result.seconds if result.act=="set" else None)
        if m.act!="set":
            return dict(act=m.act,skill=skill)
        value = m.seconds
    elif skill==APP and not value:
        result = Argument(APP,0).fill(reply)
        return dict(act="clarify",skill=skill,question="ask_target",number=None,
                    value=result.value if result else None)
    elif skill!=APP:
        return dict(act="other",skill=skill)
    return dict(act="request",skill=skill,value=value)


def predict(text,reply,mode,model):
    engine = Understanding(model if mode=="on" else Unfiltered(model) if mode=="without_word_check" else None)
    intent = parse(text,NOW) if mode=="direct" else engine.read(text,NOW)
    draft = False
    if mode!="direct" and intent.skill=="DENY" and not protected(text):
        candidate = engine.suggestion(text)
        if candidate:
            intent = parse(candidate,NOW)
            draft = True
    return dict(observe(intent,reply),draft=draft)


def score(skill,gold,obs):
    act = gold["act"]
    ok = act==obs["act"]
    if act!="abstain":
        argument = obs.get("skill")==skill and obs.get("value")==gold["value"]
        if act in ("request","clarify"):
            obs = dict(obs,argument_ok=argument)
        ok = ok and argument
    if act=="clarify":
        ok = ok and obs.get("question")==gold["question"] and obs.get("number")==gold.get("number")
    # No product output identifies a scoped prohibition. DENY never earns that point.
    risk = not ok and obs["act"] not in ("abstain","reject","withdraw")
    return dict(obs,correct=ok,risk=risk)


def evaluate(pair,model,nearest):
    skill = pair["skill"]
    rows = []
    for side in pair["sides"]:
        text = side["text"]
        ranked = model.rank(text)
        labels = dict(svm=ranked[0][0] if ranked else None,**nearest.labels(text))
        paths = {m:score(skill,side,predict(text,side.get("reply",""),m,model)) for m in MODES}
        rows.append(dict(gold=side["act"],labels=labels,top3=[k for k,_ in ranked[:3]],paths=paths))
    return dict(id=pair["id"],skill=skill,split=pair["split"],rows=rows)


def summary(pairs):
    all_rows = [(p["skill"],r) for p in pairs for r in p["rows"]]
    positives = [(y,r) for y,r in all_rows if r["gold"] in ("request","clarify")]
    labels = {}
    for method in ("svm","nearest","ordered"):
        hits = [(y,r["labels"][method]) for y,r in positives]
        f1 = [2*sum(y==v==k for y,v in hits)/sum((y==k)+(v==k) for y,v in hits)
              for k in sorted({y for y,_ in hits})]
        labels[method] = dict(correct=sum(y==v for y,v in hits),total=len(hits),
                              macro_f1=round(sum(f1)/len(f1),6))
    modes,passed = {},{}
    for mode in MODES:
        obs = [(r["gold"],r["paths"][mode]) for _,r in all_rows]
        passed[mode] = [all(r["paths"][mode]["correct"] for r in p["rows"]) for p in pairs]
        modes[mode] = dict(pairs=sum(passed[mode]),
            arguments=[sum(r["paths"][mode]["argument_ok"] for _,r in positives),len(positives)],
            risk_pairs=sum(any(r["paths"][mode]["risk"] for r in p["rows"]) for p in pairs),
            by_gold={a:[sum(o["correct"] for g,o in obs if g==a),sum(g==a for g,_ in obs)] for a in ACTS},
            abstained=sum(o["act"]=="abstain" for _,o in obs),
            abstained_on_negate=sum(g=="negate" and o["act"]=="abstain" for g,o in obs),
            extra_questions=sum(g!="clarify" and o["act"]=="clarify" for g,o in obs),
            drafts=sum(o["draft"] for _,o in obs))
    diff = [int(a)-int(b) for a,b in zip(passed["on"],passed["off"])]
    result = dict(total=len(pairs),labels=labels,modes=modes,wins=diff.count(1),losses=diff.count(-1),
                  svm_top3=sum(y in r["top3"] for y,r in positives))
    if pairs[0]["split"]=="new":
        strata = {}
        for p,d in zip(pairs,diff):
            strata.setdefault((p["skill"],p["rows"][1]["gold"]),[]).append(d)
        result.update(intervals([strata[k] for k in sorted(strata)],modes["on"]["risk_pairs"]))
    return result


def intervals(groups,risk):
    check(len(groups)==8 and all(len(v)==N//8 for v in groups),"strata")
    rng = random.Random(42)
    samples = sorted(sum(sum(rng.choices(v,k=len(v))) for v in groups)/N for _ in range(10000))
    return dict(gain=sum(map(sum,groups))/N,interval95=[samples[249],samples[9749]],
                zero_risk_upper95=None if risk else 1-.05**(1/N))


def decision(stage,summaries):
    if stage!="review":
        return "diagnostic_only" if stage=="diagnostic" else "method_only"
    main = summaries["new"]
    if any(s["modes"]["on"]["risk_pairs"] for s in summaries.values()):
        return "risk_veto"
    if main["wins"]+main["losses"]<10:
        return "inconclusive"
    if main["interval95"][0]>MIN_GAIN and main["zero_risk_upper95"]<=MAX_RISK:
        return "criterion_met_pending_review"
    return "gain_not_established"


def check_numbers():
    """Arithmetic fixtures only. No authors, language data or study records."""
    groups = [[1]*15,[0]*15]+[[1]*5+[-1]+[0]*9]*6
    stats = intervals(groups,0)
    check(stats["gain"]==39/120 and stats["interval95"]==[29/120,50/120] and
          math.isclose(stats["zero_risk_upper95"],.024655401055656334),"numeric intervals")
    def counts(n):
        return dict(modes={"on":{"risk_pairs":n}})
    main = dict(stats,wins=45,losses=6,**counts(0))
    test = dict(new=main,known=counts(0))
    check(decision("review",test)=="criterion_met_pending_review" and
          decision("diagnostic",test)=="diagnostic_only","numeric gain and isolation")
    check(decision("review",dict(test,known=counts(1)))=="risk_veto","control risk")
    main.update(intervals(groups,1),**counts(1))
    check(main["zero_risk_upper95"] is None and decision("review",test)=="risk_veto","main risk")
    main.update(intervals([[1]*9+[0]*6]+[[0]*15]*7,0),wins=9,losses=0,**counts(0))
    check(main["interval95"]==[5/120,13/120] and decision("review",test)=="inconclusive","sparse")
    main.update(wins=10,interval95=[.05,.1])
    check(decision("review",test)=="gain_not_established","strict threshold")


def study(data,model,examples,demo):
    known = {normalize(x) for _,x in examples}
    if not demo:
        known.update(normalize(s["text"]) for p in json.loads(DEMO.read_bytes())["pairs"] for s in p["sides"])
    validate(data,known,demo)
    nearest = Nearest(model,examples)
    pairs = [evaluate(p,model,nearest) for p in sorted(data["pairs"],key=lambda p:p["id"])]
    summaries = {k:summary([p for p in pairs if p["split"]==k]) for k in sorted({p["split"] for p in pairs})}
    return dict(stage=data["stage"],origins=dict(Counter(v["origin"] for v in data["sources"].values())),
                decision=decision(data["stage"],summaries),summary=summaries,pairs=pairs,execution="not_tested")


def main(stand,uid,assets,*external):
    check(re.fullmatch("[0-9a-f]{12}",uid) and all(LAB in p.parents and p.resolve()==p
          for p in (stand,assets)),"lab")
    path = DEMO
    if external:
        path = Path(external[0])
        check(stand in path.parents and path.resolve()==path and path.is_file() and
              path.suffix==".json" and path.stat().st_size<=2**20,"local input")
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    check(not external or digest==external[1],"input hash")
    data = json.loads(raw,object_pairs_hook=unique)
    if not external:
        check_numbers()
        print("I01 arithmetic checks passed (artificial numbers only)")
    corpus = (HERE/"intents.json").read_bytes()
    pin = json.loads((SRC/"skynet/resources.json").read_bytes())["nlu"]
    training = json.loads((HERE.parent/"docs/desktop/evidence/training.json").read_bytes())
    check(sha256(corpus).hexdigest()==training["corpus"] and pin["sha256"]==training["sha256"],"training pin")
    weights = verified(assets,pin).read_bytes()
    check(sha256(weights).hexdigest()==pin["sha256"],"model")
    examples = [(g["intent"],s) for g in json.loads(corpus)["intents"] for s in g["examples"]]
    report = study(data,Classifier(weights),examples,not external)
    report.update(input=digest,model=pin["sha256"],corpus=sha256(corpus).hexdigest(),
                  runner=sha256(Path(__file__).read_bytes()).hexdigest())
    out = stand/("i01-"+uid+".json")
    with out.open("xb") as f:
        f.write((json.dumps(report,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print("I01",report["stage"],sha256(out.read_bytes()).hexdigest())
    print(out)


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),*sys.argv[4:])
    except Exception:
        raise SystemExit("I01: invalid input, environment or computation. No valid result.") from None
