"""Independent replay assertions over the stored traces. No imports from the assistant."""
import ast
import gzip
import json
from hashlib import sha256
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
E = ROOT/"docs/foundation/evidence"
P = E/"package"
sys.path.insert(0,str(HERE))
from scenarios import NAMES,CASES


def check(ok,why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return sha256(data).hexdigest()


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def inventory():
    return {f.relative_to(ROOT).as_posix():sha(f.read_bytes())
            for root in (HERE,ROOT/"src",ROOT/"ops",E)
            for f in sorted(root.rglob("*")) if f.is_file() and f!=E/"sha256.json"
            and "__pycache__" not in f.parts}


def layers():
    allowed = {"argparse","contextlib","copy","dataclasses","enum","hashlib","hmac","io","json",
               "math","msvcrt","os","pathlib","re","secrets","socket","sqlite3","sys","threading",
               "time","tkinter","typing","wave","__future__","skynet","weakref"}
    files = list((ROOT/"src").rglob("*.py"))
    for f in files:
        for node in ast.walk(ast.parse(f.read_bytes())):
            if isinstance(node,ast.ImportFrom):
                if node.level:
                    continue
                names = [node.module]
            elif isinstance(node,ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            for name in names:
                check(name.split(".")[0] in allowed,f"{f}: {name}")
                if f.stem in ("knowledge","workspace","intents","language"):
                    check(name.split(".")[0] not in ("sqlite3","os","socket","tkinter","msvcrt"),"domain")
    return files


def runtime(a):
    rows = a["lessons"]
    check([r["name"] for r in rows]==NAMES and len(rows)==40,"population")
    for i,r in enumerate(rows):
        goal = ["notepad","calc","editor","browser"][i%4] if i<20 else str(61+7*i)
        check(r["empty"]==["missing"]*2 and r["value"]==goal and r["control"]==55,"controls")
        check(all(r[k]=="missing" for k in ("off","draft","other","deleted")),"leakage")
        check(len({t["text"] for t in r["tasks"]})==2,"tasks")
        for t in r["tasks"]:
            check(t["operation"]=="SUCCEEDED" and t["observed"]==t["exact"]==goal and
                  t["composition"]==[["OPEN_APP" if i<20 else "SET_TIMER",goal]],"binding")
    matrix = a["matrix"]
    check([[k,t] for k,t,_ in matrix]==[[g["intent"],t] for g in read(HERE/"intents.json")["intents"]
                                         for t in g["examples"]],"population")
    check(all(k==v or v=="DENY" for k,t,v in matrix) and len(matrix)==799,"routes")
    check([r["skill"] for r in a["skills"]]==list(CASES),"coverage")
    for r in a["skills"]:
        k = r["skill"]
        _,text,key,value = CASES[k]
        b,w = r["before"],r["after"]
        check(w["revision"]==b["revision"]+1 and w["state"]=={**b["state"],key:value}
              and text==r["text"] and k in r["reply"],"effect")
        check(r["denial"]==("ASK" if b["state"]["dictation"] else "DENIED"),"negative")
        check(set(r["faults"])=={"dispatch","written","changed"},"fault set")
        for point,f in r["faults"].items():
            check(f["reply"]=="UNKNOWN" and f["recovery"]==("SUCCEEDED" if point=="written" else "UNKNOWN")
                  and f["observed"]==(w if point=="written" else b if point=="dispatch" else
                                      dict(b,revision=b["revision"]+1)),"fault")
    check(a["race"]["alerts"]==["Таймер истёк","кофе"] and a["race"]["changed"]["status"]=="DENIED","race")
    check(a["race"]["before_call"]==["UNKNOWN","UNKNOWN",0] and
          a["race"]["receipt_before_commit"]==["UNKNOWN","SUCCEEDED",1],"timer faults")
    for k in ("громче","поставь таймер на пять минут"):
        check(a["race"][k]==["REPLAY"]*15+["SUCCEEDED"],"duplicate")
    check(len(a["voice"])==9 and a["voice"]["confirmed"]==[True,"SUCCEEDED",1] and
          all(v[1:]==[None,0] for k,v in a["voice"].items() if k!="confirmed"),"audio gate")
    print("lessons",len(rows),"actions",len(CASES),"grammar",sum(v==k for k,t,v in matrix),"/",len(matrix))


def packages(files,archives):
    from nacl.signing import VerifyKey
    public = VerifyKey((P/"test.pub").read_bytes())
    manifests = {}
    for version in (1,2):
        stem = "slot-"+str(version)
        raw = (P/(stem+".json")).read_bytes()
        public.verify(raw,(P/(stem+".sig")).read_bytes())
        m = manifests[version] = json.loads(raw)
        expected = {}
        for file in files:
            data = file.read_bytes()
            if version==1 and file.name=="profile.py":
                data = data.replace(b"SCHEMA = 2",b"SCHEMA = 1")
            expected[file.relative_to(ROOT/"src").as_posix()] = sha(data)
        check(m["version"]==version and m["inputs"]==expected,"source")
        if archives:
            path = Path(archives)/(stem+".zip")
            check(sha(path.read_bytes())==m["archive"],"zip")
            with zipfile.ZipFile(path) as z:
                check(sorted(z.namelist())==sorted(m["files"]) and
                      all(sha(z.read(k))==v for k,v in m["files"].items()),"resources")
    print("signed manifests",len(manifests),"archives",bool(archives))
    return manifests


def release(b,manifests):
    check(len(b["cycles"])==2 and len(b["skills"])==len(CASES),"cycles")
    for trace in b["cycles"]:
        first,a,second,u,back,prior,p,next_,timer,live,blocked,old,again,deny,ui = trace
        for line,v in ((first,1),(second,2),(prior,1),(next_,2)):
            check(line==dict(slot=v,sha=manifests[v]["files"]["SkynetLab.exe"]),"slot")
        check([r["format"]["version"] for r in (a,u,p,live,again)]==[1,2,1,2,2],"schema")
        check(a["knowledge"]==u["knowledge"]==p["knowledge"] and len(p["knowledge"])==1,"old")
        check(not back["exit"] and blocked["exit"] and old["exit"] and not ui["exit"],"guards")
        check(not live["knowledge"] and live["epoch"]==8 and dict(live,epoch=0)==again and
              live["timer"]==timer["observed"] and
              timer["status"]=="SUCCEEDED" and live["workspace"][2]["reminder"]["body"]=="проба"
              and deny["status"]=="DENIED","post-crash")
    for (name,before,no,r,after),k in zip(b["skills"],CASES):
        _,_,key,value = CASES[k]
        check(name==k==r["skill"] and r["status"]=="SUCCEEDED" and no["status"]!="SUCCEEDED","exe")
        if key=="reminder" and value:
            check(after[2][key]["body"]=="проба","body")
            value = after[2][key]
        check(after[2]=={**before[2],key:value} and after[0]==before[0]+1 and
              after[1]==r["operation"] and k in r["message"],"exe readback")
    check(len(b["lessons"])==40,"exe lessons")
    for i,(source,rows,off) in enumerate(b["lessons"]):
        check(source["name"]==NAMES[i].replace("ё","е") and len(rows)==2 and off["code"]=="missing","lesson")
        for preview,receipt,observed in rows:
            check(preview["evidence"]==[source["id"]] and source["value"]==observed
                  and receipt["status"]=="SUCCEEDED","exe fact")
            if i>=20:
                check(receipt["at"]-5<=receipt["deadline"]-int(observed)<=receipt["at"],"duration")
    rows = b["lockdown"]
    check([i for i,r in rows]==[i for i,t in read(HERE/"a1.json.gz")] and len(rows)==958 and
          all(r["status"] in ("DENIED","ANSWER") for i,r in rows),"lockdown")
    check(len(b["audio"])==10 and [r["index"] for r in b["audio"] if "review" in r["proposal"]]
          ==[0,2,4,6,7] and all(not r["revision"] for r in b["audio"]),"wav")
    for row in b["audio"]:
        if row["reviewed"]:
            check(row["raw"]["text"]==row["expected"] and
                  row["reviewed"]["status"]==row["typed"]["status"] in ("SUCCEEDED","ANSWER"),"pair")
        else:
            check(row["typed"]["status"]=="DENIED" and "review" not in row["proposal"],"voice negative")
    check(not any(m.split(".")[0] in ("desktop","modules","skynet_v2","skynet_nlu","vosk","numpy","torch")
                  for m in b["imports"]),"closure")
    print("cycles",len(b["cycles"]),"lockdown",len(rows),"WAV",len(b["audio"]))


def main():
    args = sys.argv[1:]
    if args[:1]==["--seal"]:
        with (E/"sha256.json").open("x",encoding="utf-8",newline="\n") as f:
            f.write(json.dumps(inventory(),indent=2,sort_keys=True)+"\n")
        args.pop(0)
    check(read(E/"sha256.json")==inventory(),"manifest")
    runs = [E/f"run-{i}.json.gz" for i in (1,2)]
    check(runs[0].read_bytes()==runs[1].read_bytes(),"repeat")
    runtime(read(runs[0]))
    for i in (1,2):
        times = read(E/f"latency-{i}.json")
        check(len(times)==120 and min(times)>0,"timing")
        print("p95 ms",sorted(times)[113]/1e6)
    release(read(E/"release.json.gz"),packages(layers(),args[0] if args else None))
    print("verified",sha((E/"sha256.json").read_bytes()))


if __name__=="__main__":
    main()
