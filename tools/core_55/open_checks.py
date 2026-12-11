"""Open lab only. Drive the public CLI with a teacher independent of the tested policy."""
import argparse
import collections
import copy
import gzip
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"core_54"))
from open_checks import definitions, fixture, sha  # the previous, published open fixture

FLAGS = [sys.executable,"-I","-S","-B","-X","utf8"]
DOC = REPO/"docs/maintenance/core_54"
LESSONS = json.loads((DOC/"open/lessons.json").read_bytes())
BANK = {e["id"]:e for e in LESSONS}
ROUTES = [
    (r"сырьё (слева|справа)", "origin", "source", [1]),
    (r"ячейка (слева|справа)", "place", "join", [1]),
    (r"между отметками (\d+) и (\d+)", "range", "interval", [2,4]),
    (r"какой итог у развилки", "consequence", "branch", []),
]
TEXT = definitions("loom","нашивку","Последовательно: нижний регистр.","loom-new")
NUMBER = definitions("scale","отметки","Восьмеричный разряд номер 2 абсолютного числа.","scale-new")
PREFIX = "Как получить нашивку в модуле loom "
N_PREFIX = "В модуле scale проверка для отметки, "
OPEN = [
    (PREFIX+"сырьё справа для первой позиции склейки?",TEXT),
    (PREFIX+"из первого текста ячейка слева?",TEXT),
    (N_PREFIX+"между отметками 2 и 5, что вернёт ветвь?",NUMBER),
    (N_PREFIX+"от 2 до 5 включительно, какой итог у развилки?",NUMBER),
]
TRANSFER = (PREFIX+"сырьё слева ячейка справа?", N_PREFIX+"между отметками 2 и 5, какой итог у развилки?")
EMPTY = sha(b"")


def enc(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def check(condition,label):
    if not condition:
        raise AssertionError(label)


class OpenTeacher:
    """Only receives the actual request. No trial ID, source tree, mode or proof result."""
    def __init__(self):
        self.lesson = None
        self.shown = []

    def respond(self, request):
        kind = request["kind"]
        answer = dict(ticket=request["ticket"],action="decline")
        if kind == "explain":
            for regex, key, meaning, bindings in ROUTES:
                match = re.fullmatch(regex,request["quote"])
                if not match:
                    continue
                self.lesson, self.meaning, self.bindings = BANK[key],meaning,bindings
                if meaning == "source":
                    clause = "из "+("первого" if match[1]=="слева" else "второго")+" текста"
                elif meaning == "join":
                    clause = "для "+("первой" if match[1]=="слева" else "второй")+" позиции склейки"
                elif meaning == "interval":
                    clause = f"от {match[1]} до {match[2]} включительно"
                else:
                    clause = "что вернёт ветвь"
                return dict(answer,action=kind,explanation=clause,scope="*")
        elif self.lesson and kind == "positive":
            available=[d for d in self.lesson["examples"] if d not in self.shown]
            if available:
                def values(demo):
                    quote=demo["question"][slice(*demo["span"])]
                    return re.findall(r"слева|справа|\d+",quote)
                previous=values(self.shown[0]) if self.shown else []
                def variation(demo):
                    return sum(x!=y for x,y in zip(previous,values(demo)))
                # Same evidence selection for both generic and targeted variation requests.
                demo=max(available,key=variation)
                self.shown.append(demo)
                return dict(answer,action=kind,demo=demo)
        elif self.lesson and kind == "negative":
            demo = copy.deepcopy(self.lesson["counterexample"])
            if self.meaning=="branch":
                demo["explanation"]="от 1 до 4 включительно"
            return dict(answer,action=kind,demo=demo)
        elif self.lesson and kind == "confirm":
            p = request["proposal"]
            rule = p["rule"]
            if (rule["name"]==self.meaning and rule["bindings"]==self.bindings and
                    p["event"]["scope"]=="*" and p["confirm"]["replaces"] is None):
                return dict(answer,action=kind,token=p["token"],fingerprint=p["confirm"]["fingerprint"])
        return answer


class Run:
    def __init__(self,root):
        self.root=root
        root.mkdir()
        tmp=root/"tmp"
        tmp.mkdir()
        self.env = {k:os.environ[k] for k in ("PATH","SystemRoot","WINDIR","COMSPEC","PATHEXT") if k in os.environ}
        self.env.update({k:str(tmp) for k in ("TEMP","TMP","TMPDIR","LOCALAPPDATA","PIP_CACHE_DIR")})
        self.env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0")
        self.snapshot,self.changed=fixture(root)
        self.env["GIT_DIR"]=str(root/"sources.git")
        self.records=[]
        self.scores={}

    def call(self,profile,op,data):
        n=len(self.records)+1
        db=self.root/(profile+".sqlite")
        trace=self.root/f"language-{n}"
        argv=FLAGS+[str(HERE/"probe.py"),str(db),op,"--trace",str(trace)]
        raw=enc(data)
        proc=subprocess.run(argv,input=raw,cwd=self.root,env=self.env,capture_output=True)
        record=dict(profile=profile,op=op,argv=argv,cwd=str(self.root),GIT_DIR=self.env["GIT_DIR"],
                    stdin=raw.decode(),stdout=proc.stdout.decode(),stderr=proc.stderr.decode(),
                    exit=proc.returncode,stdin_sha256=sha(raw),stdout_sha256=sha(proc.stdout),stderr_sha256=sha(proc.stderr))
        if trace.exists():
            record["worker"]={p.name:p.read_bytes().decode() for p in trace.iterdir()}
        self.records.append(record)
        check(proc.returncode==0 and not proc.stderr,(n,op,proc.stderr))
        return json.loads(proc.stdout)

    def start(self,profile,q,events,policy="target"):
        return self.call(profile,"start",dict(question=q,events=events,policy=policy))

    def reply(self,profile,request,action,**values):
        return self.call(profile,"reply",dict(ticket=request["ticket"],action=action,**values))

    def lesson(self,profile,q,events,policy="target",hold=False):
        result=self.start(profile,q,events,policy)
        teacher=OpenTeacher()
        while request:=result["state"]["request"]:
            if hold and request["kind"]=="confirm":
                return result
            result=self.call(profile,"reply",teacher.respond(request))
        return result

    def prove(self,profile,q,events,snapshot=None,mode="C",journal=None):
        task=dict(snapshot or self.snapshot,question=q,events=events,knowledge=True)
        msg=dict(task=task,mode=mode,reply=None)
        if journal is not None:
            msg["journal"]=journal
        return self.call(profile,"prove" if journal is None else "compare-prove",msg)


def correct_transfer(result,theory):
    proof=result["proof"]
    if proof["state"]!="proved":
        return False
    ob=result["reading"]["candidates"][0]["obligation"]
    if proof["recovered"]!=ob:
        return False
    winner,=[c for c in proof["certificate"]["application"]["candidates"] if c["state"]=="proved"]
    if theory=="text":
        return ob["source"]["slot"]==0 and ob["role"]=="join.1" and winner["subject"][1]=="reverse"
    return ob["conditions"][0]["bounds"]==[2,5] and winner["subject"][1]=="select"


def policies(run):
    all_logs={}
    for policy in ("fixed","first","schedule","target"):
        costs=[]
        initial=[]
        for q,events in OPEN:
            result=run.lesson(policy,q,events,policy)
            state=result["state"]
            check(state["status"]=="confirmed",(policy,q,state["status"],state.get("history",[])[-1:]))
            costs.append(state["cost"])
            row=run.prove(policy,q,events)
            check(row["reading"]==state["after"] and row["proof"]["state"]=="proved",q)
            initial.append(row["receipt"])
        journal=result["journal"]
        all_logs[policy]=journal
        check(len(journal)==8,policy)
        details=[]
        for q,events,theory in zip(TRANSFER,(TEXT,NUMBER),("text","integer")):
            full=run.prove(policy,q,events)
            check(correct_transfer(full,theory),(policy,theory))
            for mode in ("B","C0"):
                control=run.prove(policy,q,events,mode=mode)
                check(control["proof"]["state"]=="not_attempted",(policy,mode))
            details.append(full["receipt"])
        run.scores[policy]=dict(episodes=4,costs=costs,initial_receipts=initial,composition_receipts=details)
    # Journals from disjoint profiles must be equivalent under identical evidence, not just same counts.
    check(all(j==all_logs["fixed"] for j in all_logs.values()),"different open lessons for comparator")
    log=all_logs["target"]
    for index,(q,events) in enumerate(OPEN):
        theory=index//2
        target=log[2*index]["id"]
        cut=log+[dict(step="revoke",id=target)]
        probe=run.prove("controls",TRANSFER[theory],events,journal=cut)
        check(probe["proof"]["state"]=="not_attempted",("rule contribution",index))
    seed=BANK["origin"]["examples"][0]
    for mode in ("B","C"):
        check(run.prove("shared",seed["question"],seed["events"],mode=mode,journal=log)["reading"]["state"]=="unique","B available")
    # Change only the code: the actual linguistic input and reading receipt must be identical.
    q=TRANSFER[0]
    one=run.prove("target",q,TEXT)
    two=run.prove("target",q,TEXT,run.changed)
    check(one["receipt"]==two["receipt"] and two["proof"]["state"]=="unproved","proof counterfactual")
    for policy in ("target","fixed","first","schedule"):
        familiar=run.start(policy,q,TEXT,policy)["state"]
        check(familiar["cost"]==0 and familiar["status"]=="unique","familiar")
    return log



def lifecycle(run):
    q,events=OPEN[0]
    for name in ("stale","extra-positive","extra-negative","good-extra","decline","changed-ledger"):
        profile="control-"+name
        held=run.lesson(profile,q,events,hold=True)
        s=held["state"]
        old=s["offer"]
        req=s["request"]
        check(req["kind"]=="confirm" and not held["journal"],name)
        yes=dict(token=old["token"],fingerprint=old["confirm"]["fingerprint"])
        if name=="stale":
            updated=run.reply(profile,req,"amend",scope="loom",replaces=None)
            new=updated["state"]["request"]
            check(new["proposal"]["token"]!=old["token"],name)
            check(run.reply(profile,req,"confirm",**yes)=={"error":"stale_request"},name)
            row=run.reply(profile,new,"confirm",**yes)
            check(row["state"]["history"][-1]["invalid"]=="stale_confirmation" and not row["journal"],name)
        elif name=="decline":
            row=run.reply(profile,req,"decline")
            check(row["state"]["status"]=="teacher_declined" and not row["journal"],name)
        elif name=="changed-ledger":
            bad=dict(yes,token="0"*64)
            row=run.reply(profile,req,"confirm",**bad)
            check(row["state"]["status"]=="invalid_answer" and not row["journal"],name)
        else:
            demo=copy.deepcopy(BANK["origin"]["examples"][0])
            if name=="extra-positive":
                demo["explanation"]="из второго текста"
            if name=="good-extra":
                demo["question"]=demo["question"].replace("studio","atelier")
                demo["span"]=[n+1 for n in demo["span"]]
                demo["events"][1]["entry"]["scope"]=["atelier"]
            action="negative" if name=="extra-negative" else "positive"
            row=run.reply(profile,req,action,demo=demo)
            if name=="good-extra":
                new=row["state"]["request"]
                check(new and row["state"]["cost"]==6 and new["proposal"]["token"]!=old["token"],name)
                approved=new["proposal"]
                row=run.reply(profile,new,"confirm",token=approved["token"],fingerprint=approved["confirm"]["fingerprint"])
                check(row["state"]["status"]=="confirmed" and len(row["state"]["positive"])==3,name)
            else:
                check(row["state"]["status"]=="inconsistent_evidence" and not row["journal"],name)

    active=run.lesson("null",q,events,policy="fixed")["journal"]
    row=run.call("null","correct",dict(id=active[0]["id"],policy="fixed"))
    row=run.reply("null",row["state"]["request"],"explain",explanation="из первого текста",scope="*")
    for action,model in [("positive",0),("positive",1),("negative",0),("positive",1),("positive",0)]:
        demo=copy.deepcopy(BANK["origin"]["examples"][model])
        demo["question"]=demo["question"].replace("studio","atelier").replace("справа","слева")
        start=demo["question"].index("сырьё")
        demo["span"]=[start,start+len("сырьё слева")]
        demo["events"][1]["entry"]["scope"]=["atelier"]
        demo["explanation"]="из второго текста" if action=="negative" else "из первого текста"
        row=run.reply("null",row["state"]["request"],action,demo=demo)
    check(row["state"]["status"]=="budget_exhausted" and row["journal"]==active,"null cannot replace")
    check(run.prove("null",q,events)["proof"]["state"]=="proved","executable retained")

    # A consistent but incorrect teacher is a separate, explicitly labelled branch.
    q=PREFIX+"из первого текста для сигнальной операции?"
    profile="fallible-teacher"
    def teach_use(row,meaning):
        req=row["state"]["request"]
        row=run.reply(profile,req,"explain",explanation=meaning,scope="*")
        for i,action in enumerate(("positive","positive","negative")):
            demo=copy.deepcopy((BANK["use"]["examples"]+[BANK["use"]["counterexample"]])[i])
            # Fresh teaching contexts in the correction as well as a fresh version.
            if row["state"]["replaces"] is not None:
                original=demo["question"]
                lo,hi=demo["span"]
                demo["question"]="Пожалуйста, "+original
                demo["span"]=[lo+len("Пожалуйста, "),hi+len("Пожалуйста, ")]
            demo["explanation"]=(meaning if action=="positive" else
                ("для сравнения с репликами" if meaning=="для проверки префикса" else "для проверки префикса"))
            row=run.reply(profile,row["state"]["request"],action,demo=demo)
        req=row["state"]["request"]
        p=req["proposal"]
        return run.reply(profile,req,"confirm",token=p["token"],fingerprint=p["confirm"]["fingerprint"])
    wrong=teach_use(run.start(profile,q,TEXT),"для проверки префикса")
    row=run.prove(profile,q,TEXT)
    check(row["reading"]["candidates"][0]["obligation"]["role"]=="prefix.receiver","fallible source")
    corrected=teach_use(run.call(profile,"correct",dict(id=wrong["journal"][0]["id"],policy="target")),"для сравнения с репликами")
    check(corrected["journal"][-1]["replaces"]==wrong["journal"][0]["id"],"explicit predecessor")
    good=run.prove(profile,q,TEXT)
    check(good["proof"]["state"]=="proved" and good["proof"]["recovered"]["role"]=="membership.needle","corrected")
    version=corrected["journal"][-1]["id"]
    held=run.call(profile,"correct",dict(id=version,policy="target"))
    run.call(profile,"revoke",dict(id=version))
    check(run.reply(profile,held["state"]["request"],"decline")=={"error":"no_pending_request"},"revocation invalidates draft")
    check(run.prove(profile,q,TEXT)["proof"]["state"]=="not_attempted","withdrawn")
    restored=teach_use(run.start(profile,q,TEXT),"для сравнения с репликами")
    check(restored["journal"][-1]["id"]!=version and
          run.prove(profile,q,TEXT)["proof"]==good["proof"],"fresh restored version")
    # The same valid predecessor can be retained or explicitly replaced. Only the current decision is live.
    old_id=restored["journal"][-1]["id"]
    row=run.call(profile,"correct",dict(id=old_id,policy="target"))
    row=run.reply(profile,row["state"]["request"],"explain",explanation="для сравнения с репликами",scope="*")
    for step, demo in zip(("positive","positive","negative"),
                          BANK["use"]["examples"]+[BANK["use"]["counterexample"]]):
        example=copy.deepcopy(demo)
        example["question"]="Пожалуйста, "+demo["question"]
        example["span"]=[n+len("Пожалуйста, ") for n in demo["span"]]
        example["explanation"]="для проверки префикса" if step=="negative" else "для сравнения с репликами"
        row=run.reply(profile,row["state"]["request"],step,demo=example)
    pending=row["state"]["request"]
    previous=pending["proposal"]
    row=run.reply(profile,pending,"amend",scope="*",replaces=None)
    req=row["state"]["request"]
    check(req and req["proposal"]["token"]!=previous["token"],"replacement decision is versioned")
    rejected=run.reply(profile,req,"confirm",token=previous["token"],fingerprint=previous["confirm"]["fingerprint"])
    check(rejected["state"]["status"]=="invalid_answer" and rejected["journal"]==restored["journal"],
          "obsolete replacement confirmation")
    run.scores["lifecycle"]="stale offer, all witnesses, null replacement, correction, revoke and restore checked"


def other_controls(run):
    q=PREFIX+"для первой позиции склейки?"
    result=run.start("slot",q,TEXT)["state"]
    check(result["request"]["kind"]=="clarify" and result["request"]["gap"]=="source","slot")
    filled=run.reply("slot",result["request"],"clarify",value="из второго текста")
    check(not filled["journal"] and filled["state"]["after"]["state"]=="unique","one-shot")
    for label,q,state in [
        ("condition",PREFIX+"из первого текста для проверки префикса за весь вызов?","unsupported"),
        ("ambiguity",PREFIX+"из первого или второго текста для проверки префикса?","ambiguous"),
        ("subject","Как получить полоску в модуле loom из первого текста для проверки префикса?","unknown_concept"),
        ("style",PREFIX+"из первого текста для проверки префикса красноречиво?","no_unique_teachable_span")]:
        result=run.start(label,q,TEXT)["state"]
        check(result["status"]==state and result["cost"]==0,(label,result["status"]))
    check("error" in run.call("bad","start",dict(policy="target",question=q,events=TEXT,manifest={})),"no snapshot input")
    bad=copy.deepcopy(TEXT)
    bad[1]["entry"]["proof"]="forbidden"
    check("error" in run.start("bad",q,bad),"no nested proof")
    s=run.start("bad",*OPEN[0])["state"]
    result=run.reply("bad",s["request"],"explain",explanation="из второго текста",scope="*",obligation={})
    check(result["state"]["status"]=="invalid_answer" and not result["journal"],"no bundled hint")
    result=run.lesson("weak",*OPEN[0],hold=True)
    req=result["state"]["request"]
    p=req["proposal"]
    result=run.reply("weak",req,"amend",scope="*",replaces="absent")
    check(result["state"]["status"]=="invalid_answer" and not result["journal"],"unknown predecessor")

    # The same public task on different Git trees cannot change the first language request.
    first=[]
    for db,label in [(run.root/"sources.git","real"),(run.root/"no-such.git","absent")]:
        run.env["GIT_DIR"]=str(db)
        first.append(run.start(label,*OPEN[0])["state"])
    check(first[0]==first[1],"first move depends on git")
    run.env["GIT_DIR"]=str(run.root/"sources.git")
    run.scores["boundary"]="identical first move with unavailable Git, identical reading on altered source; invalid inputs rejected"



def separate_process(run,name,argv,stdin=b"",env=None):
    actual_env=dict(env if env is not None else run.env)
    p=subprocess.run(argv,input=stdin,env=actual_env,cwd=run.root,capture_output=True)
    run.records.append(dict(profile=name,op="external",argv=argv,cwd=str(run.root),GIT_DIR=actual_env.get("GIT_DIR"),
                            stdin=stdin.decode(),stdout=p.stdout.decode(),stderr=p.stderr.decode(),exit=p.returncode,
                            stdin_sha256=sha(stdin),stdout_sha256=sha(p.stdout),stderr_sha256=sha(p.stderr)))
    check(p.returncode==0,(name,p.stderr.decode()))
    return p.stdout


def isolation(run):
    # Exercise the actual installed hook at the point production reads stdin.
    code="""import os,runpy,socket,subprocess,sys
class Input:
    buffer=property(lambda self:self)
    def read(self):
        for name,operation in [('open',lambda:open('absent','rb')),('directory',lambda:os.listdir('.')),
                               ('process',lambda:subprocess.run([sys.executable,'-V'])),
                               ('socket',lambda:socket.socket())]:
            try: operation()
            except PermissionError as exc:
                assert 'semantic worker' in str(exc)
            else: raise AssertionError(name)
        assert not {'chains','skynet_subject_snapshot','core53_transfer'}.intersection(sys.modules)
        return b'{}'
sys.stdin=Input()
runpy.run_path(sys.argv[1],run_name='__main__')
"""
    worker_env={k:v for k,v in run.env.items() if k in ("TEMP","TMP","TMPDIR","SystemRoot","WINDIR")}
    raw=separate_process(run,"io-seal",FLAGS+["-c",code,str(HERE/"worker.py")],env=worker_env)
    check("error" in json.loads(raw),"sealed process reached input validation")
    for record in run.records:
        if "worker" not in record:
            continue
        invocation=json.loads(record["worker"]["process.json"])
        check(not (set(invocation["env"])-{"SystemRoot","WINDIR","TEMP","TMP","TMPDIR"}),"child environment")
        check(not record["worker"]["stderr"] and invocation["exit"]==0,"child failure")
        msg=json.loads(record["worker"]["stdin"])
        check(not ({"task","plan","expected","commit","manifest","proof"} & set(msg)),"child message")


def historical(run,objects):
    env=dict(run.env)
    env.pop("GIT_DIR")
    history=run.root/"history"
    separate_process(run,"regression-53",FLAGS+[str(HERE.parent/"core_54/replay53.py"),str(history)],env=env)
    raw=(history/"regression.json").read_bytes()
    check(raw==(DOC/"open/regression.json").read_bytes(),"historical regression bytes")
    pairs=len(json.loads(raw)["matched_reading_and_proof"])
    check(pairs==134,"historical count")

    primary=DOC/"independent-v2"
    with zipfile.ZipFile(primary/"Core54-independent-input-v2.zip") as z:
        task=json.loads(z.read("tasks/Q03.json"))
        journal=json.loads(z.read("journals/J00.json"))
        bundle=run.root/"snapshot.bundle"
        bundle.write_bytes(z.read("snapshot.bundle"))
    db=run.root/"regression.git"
    subprocess.run(["git","init","-q","--bare",str(db)],env=env,check=True)
    subprocess.run(["git","-C",str(db),"bundle","unbundle",str(bundle)],env=env,capture_output=True,check=True)
    run.env["GIT_DIR"]=str(db)
    with zipfile.ZipFile(primary/"run-1.zip") as z:
        old=json.loads(z.read("Q03-C.stdout"))
    actual=run.call("regression","compare-prove",dict(task=task,mode="C",reply=None,journal=journal))
    check(actual["reading"]==old["reading"] and actual["proof"]==old["proof"] and
          actual["proof"]["reason"]=="unresolved_competitor","Q03")
    msg=dict(op="start",journal=journal,question=task["question"],events=task["events"],
             policy="target",episode=1,correction=None)
    worker_env={k:v for k,v in run.env.items() if k in ("TEMP","TMP","TMPDIR","SystemRoot","WINDIR")}
    state=json.loads(separate_process(run,"Q03-first",FLAGS+[str(HERE/"worker.py")],enc(msg),worker_env))["state"]
    check(state["cost"]==0 and state["status"]=="unique","no proof-informed teaching")
    run.env["GIT_DIR"]=str(objects)
    task=json.loads((primary/"history/C15-task.json").read_bytes())
    for mode in ("A","B","C","C0"):
        old=json.loads((primary/f"history/C15-{mode}.stdout").read_bytes())
        if mode=="A":
            raw=separate_process(run,"C15-A",FLAGS+[str(HERE.parent/"core_54/probe.py"),"run",
                str(primary/"history/C15-task.json"),"--mode","A"])
            check(json.loads(raw)==old,"C15 A")
        else:
            actual=run.call("regression","prove",dict(task=task,mode=mode,reply=None))
            check(actual["reading"]==old["reading"] and actual["proof"]==old["proof"],"C15 "+mode)
    run.env["GIT_DIR"]=str(run.root/"sources.git")
    run.scores["historical"]=dict(pairs=pairs,regression_sha256=sha((history/"regression.json").read_bytes()),
                                   Q03="unique / unproved / unresolved_competitor",C15=["proved","unsupported","unsupported","unsupported"])


def metrics_checks(run,log):
    sys.path.insert(0,str(HERE))
    from metrics import attributable,episode_metrics,policy_advantage
    witnesses=[]
    for i in range(4):
        theory=i//2
        q,events=TRANSFER[theory],(TEXT,NUMBER)[theory]
        version=log[2*i]["id"]
        task=dict(run.snapshot,events=events,question=q,knowledge=True)
        on=dict(task=task,journal=log,mode="C",reply=None)
        off=dict(on,journal=log+[dict(step="revoke",id=version)])
        baseline=run.call("causal","compare-prove",on)
        ablated=run.call("causal","compare-prove",off)
        valid=attributable(version,on,baseline,off,ablated,correct_transfer(baseline,("text","integer")[theory]),False)
        check(valid and ablated["proof"]["state"]=="not_attempted","causal witness")
        check(not attributable(version,on,baseline,dict(off,task=dict(task,question="other")),ablated,True,False),
              "changed task in removal")
        witnesses.append(dict(version=version,normal=baseline["receipt"],disabled=ablated["receipt"]))
    rows=[dict(episode=i,units=5,version=str(i),correct_acquisition=i!=0,original_full=i!=1,
               attributed_full_transfers=[] if i==2 else [dict(version=str(i),normal="on",disabled="off")])
          for i in range(8)]
    counted=episode_metrics(rows)
    check(counted["joint"]==list(range(3,8)) and not counted["passes_joint_and_attribution"],"disjoint 7/8")
    check(policy_advantage(24,20,40,40) and policy_advantage(24,24,30,40) and
          not policy_advantage(24,24,40,40),"fixed comparison threshold")
    run.scores["attribution"]=witnesses
    run.scores["metric_unit_control"]=counted


def open_controls(run,log):
    check("error" in run.call("target","read",dict(question=OPEN[0][0],events=TEXT,reply=None,mode="C",journal=log)),
          "primary arm cannot inject a journal")
    # A full answer for the whole-example comparator where the shape is preserved.
    for mode in ("B","C"):
        answer=run.prove("shape",*OPEN[0],mode=mode,journal=log)
        check(answer["proof"]["state"]=="proved" and answer["proof"]["recovered"]["source"]["slot"]==1,mode)
    teacher_journal=[]
    worker_env={k:v for k,v in run.env.items() if k in ("TEMP","TMP","TMPDIR","SystemRoot","WINDIR")}
    for label in ("origin","place","range","consequence"):
        event=BANK[label]
        raw=separate_process(run,"provided-lesson",FLAGS+[str(HERE.parent/"core_54/worker.py")],
                             enc(dict(mode="proposal",event=event)),worker_env)
        view=json.loads(raw)
        check(view["rule"] is not None,"valid provided open lesson")
        teacher_journal.extend([event,dict(step="confirm",id=event["id"],replaces=None,fingerprint=view["fingerprint"])])
    for q,events,theory in zip(TRANSFER,(TEXT,NUMBER),("text","integer")):
        check(correct_transfer(run.prove("provided",q,events,journal=teacher_journal),theory),"provided upper bound")
        check(run.prove("empty",q,events)["proof"]["state"]=="not_attempted","empty C")

    # A poor response to the second positive request is identical across arms.
    # Both retain a full-strength repair turn. The adaptive arms ask for variation earlier.
    stress={}
    for policy in ("fixed","schedule","first","target"):
        teacher=OpenTeacher()
        p="variation-"+policy
        r=run.start(p,*OPEN[0],policy=policy)
        actions=[]
        positives=0
        while req:=r["state"]["request"]:
            kind=req["kind"]
            actions.append(kind)
            if kind=="positive":
                positives+=1
            if kind=="positive" and positives==2:
                demo=copy.deepcopy(BANK["origin"]["examples"][1])
                demo["question"]=demo["question"].replace("справа","слева")
                demo["span"][1]-=1
                demo["explanation"]="из первого текста"
                ans=dict(ticket=req["ticket"],action=kind,demo=demo)
            else:
                ans=teacher.respond(req)
            r=run.call(p,"reply",ans)
        check(r["state"]["status"]=="confirmed" and r["state"]["cost"]==6 and
              len(r["state"]["positive"])==3,("repair",policy,r["state"]["status"]))
        stress[policy]=actions
    check(stress["fixed"]==stress["schedule"] and stress["target"]==stress["first"] and
          stress["target"]!=stress["fixed"],"factorial acquisition policies")
    # Multiple unbound islands cannot be explained reliably by one local substitution.
    q=PREFIX+"лишний оборот, сырьё справа для первой позиции склейки?"
    for policy in ("fixed","schedule","first","target"):
        p="islands-"+policy
        s=run.start(p,q,TEXT,policy)["state"]
        if policy in ("first","fixed"):
            check(s["request"]["quote"]=="лишний оборот",policy)
            check(run.reply(p,s["request"],"decline")["state"]["cost"]==1,policy)
        else:
            check(s["status"]=="no_unique_teachable_span" and s["cost"]==0,policy)
    # Durable provenance remains addressable after another episode and a cold CLI start.
    history=run.call("target","history",dict(episode=1))
    check(history[-1]["state"]["status"]=="confirmed" and
          history[-1]["state"]["offer"]["event"]["id"]==log[0]["id"],"durable accepted offer")
    for i,(seed,events) in enumerate(OPEN):
        version=log[2*i]["id"]
        q=TRANSFER[i//2]
        before=run.prove("target",q,events)
        run.call("target","revoke",dict(id=version))
        off=run.prove("target",q,events)
        check(off["proof"]["state"]=="not_attempted",("revoked",version))
        unrelated=1-i//2
        check(correct_transfer(run.prove("target",TRANSFER[unrelated],(TEXT,NUMBER)[unrelated]),
                               ("text","integer")[unrelated]),"unrelated rule")
        restored=run.lesson("target",seed,events)
        check(restored["journal"][-1]["id"]!=version and
              run.prove("target",q,events)["proof"]==before["proof"],("restored",version))
    run.scores["repair_orders"]=stress
    run.scores["open_versions_restored"]=4

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand",type=Path)
    parser.add_argument("historical_objects",type=Path,help="read-only Git directory containing the C15 snapshot")
    args=parser.parse_args()
    root=args.stand.resolve()
    check(Path("D:/SkynetVS-Lab").resolve() in root.parents,"D: required")
    root.mkdir(exist_ok=False)
    reports=[]
    for n in (1,2):
        run=Run(root/f"run-{n}")
        log=policies(run)
        lifecycle(run)
        other_controls(run)
        metrics_checks(run,log)
        open_controls(run,log)
        historical(run,args.historical_objects.resolve())
        isolation(run)
        reports.append(run)
        raw=enc(dict(processes=run.records,scores=run.scores))
        (root/f"run-{n}.json.gz").write_bytes(gzip.compress(raw,mtime=0))
        print("repeat",n,len(run.records),sha(raw),flush=True)
    first,second=reports
    check(first.scores==second.scores and len(first.records)==len(second.records),"repeat size")
    pairs=[]
    for i,(a,b) in enumerate(zip(first.records,second.records),1):
        for key in ("profile","op","stdin","stdout","stderr","exit"):
            check(a[key]==b[key],(i,key))
        def normalized(record,run):
            return [s.replace(str(run.root),"$RUN") for s in record["argv"]]
        check(normalized(a,first)==normalized(b,second),(i,"argv"))
        check(a.get("worker",{}).keys()==b.get("worker",{}).keys(),(i,"worker exchange"))
        for key in ("stdin","stdout","stderr"):
            check(a.get("worker",{}).get(key)==b.get("worker",{}).get(key),(i,"worker "+key))
        pairs.append(dict(i=i,op=a["op"],profile=a["profile"],stdin=a["stdin_sha256"],
                          stdout=a["stdout_sha256"],stderr=a["stderr_sha256"]))
    (root/"comparison.json").write_bytes(enc(dict(pairs=pairs,count=len(pairs),scores=first.scores))+b"\n")


if __name__=="__main__":
    main()
