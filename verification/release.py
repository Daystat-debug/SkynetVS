"""Exercise the actual packaged processes in new slots. No production boot paths."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import time

from nacl.exceptions import BadSignatureError
from PyInstaller.archive.readers import CArchiveReader

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent/"ops")]
from package import switch,install,sha,check,LAB
from client import Client,suggest
from scenarios import CASES,NAMES


def cycle(work,root,key,n):
    name = root.name+"-c"+str(n)
    slots = root/str(n)
    record = []
    def use(version):
        path = switch(work,slots,version,key)
        check((slots/"active").read_text()==str(version),"switch")
        record.append({"slot":version,"sha":sha(path)})
        return path
    def run(exe,arg,reason=None):
        p = subprocess.run([exe,"--profile",name,arg],input=b"",capture_output=True,timeout=12)
        check((p.returncode!=0 and reason.encode() in p.stderr) if reason else p.returncode==0,arg)
        record.append({"command":arg,"exit":p.returncode,"reason":reason})

    v1 = use(1)
    with Client(v1,name,True) as c:
        check(c.start["schema"]==1,"format")
        uid = c("approve",c("teach","alias","дом","calc")["nonce"])["id"]
        c("save")
        old = c("inspect")
        record.append(old)
    v2 = use(2)
    with Client(v2,name) as c:
        upgraded = c("inspect")
        check(upgraded["format"]["version"]==2 and upgraded["knowledge"]==old["knowledge"],"migration")
        record.append(upgraded)
    run(v2,"--rollback-format")
    with Client(use(1),name) as c:
        prior = c("inspect")
        check(prior["knowledge"]==old["knowledge"] and prior["format"]["version"]==1,"rollback")
        record.append(prior)
    with Client(use(2),name) as c:
        proposal = c("text","открой моё дом")
        check(c("approve",proposal["nonce"])["status"]=="SUCCEEDED","alias")
        c("revoke",uid)
        c("erase",uid)
        c("restore")
        result = c("text","поставь таймер на пять минут","","single")
        check(result["status"]=="SUCCEEDED","timer")
        r = c("text","напомни через 3 минуты проба")
        check(c("approve",r["nonce"])["status"]=="SUCCEEDED","reminder")
        state = c("inspect")
        check(not state["knowledge"] and state["workspace"][2]["windows"]==["calc"] and
              state["timer"]["deadline"]==result["deadline"],"applied")
        record.extend([result,state])
        c.p.kill()
        check(c.p.wait(timeout=10)!=0,"kill")
    run(v2,"--rollback-format","writes_since_upgrade")
    run(v1,"--pipe","newer_schema")
    exe = switch(work,root/("restore"+str(n)),2,key)
    with Client(exe,name) as c:
        recovered = c("inspect")
        check(recovered["workspace"]==state["workspace"] and recovered["timer"]==state["timer"]
              and recovered["scope"]==old["scope"] and not recovered["knowledge"],"recover")
        deny = c("text","поставь таймер на пять минут","","single")
        check(deny["status"]=="DENIED" and c("inspect")["timer"]==state["timer"],"duplicate")
        check(c("text","открой моё дом")["code"]=="missing","resurrection")
        record.extend([recovered,deny])
    run(exe,"--check-ui")
    return exe,record


def acoustics(exe,name,model,audio):
    rows = []
    with Client(exe,name,True) as c:
        for i in range(10):
            path = audio/f"{i}.wav"
            before = c("inspect")
            row,r = suggest(c,model,path.read_bytes())
            after = c("inspect")
            check(all(after[k]==before[k] for k in ("workspace","timer","knowledge")),"voice effect")
            c("cancel")
            if "review" in r:
                check(c("review",r["review"])["status"]=="DENIED","late review")
            rows.append(dict(index=i,wav=sha(path),proposal=r,raw=row,revision=after["workspace"][0]))
        try:
            suggest(c,model,b"broken")
            raise AssertionError("bad wav")
        except subprocess.CalledProcessError:
            pass
        check(c("text","привет")["status"]=="ANSWER","survival")
    phrases = ("поставь таймер на пять минут","не ставь таймер на пять минут",
               "открой блокнот","он сказал открой блокнот","отмени таймер","таймер установлен",
               "привет","выключи звук","не выключай звук","это пример закрой окно")
    with Client(exe,name+"-text",True) as text, Client(exe,name+"-wav",True) as voice:
        for i,(expected,item) in enumerate(zip(phrases,rows)):
            typed = text("text",expected)
            w = voice("listen")
            offered = voice("final",w["id"],item["raw"]["text"])
            accepted = None
            if i in (0,2,4,6,7):
                check(item["raw"]["text"]==expected and "review" in offered,"mismatch")
                accepted = voice("review",offered["review"])
                check(accepted["status"]==typed["status"] and
                      accepted.get("action",accepted.get("skill"))==typed.get("action",typed.get("skill")),
                      "channel equivalence")
            else:
                check(typed["status"]=="DENIED" and "review" not in offered,"negative")
            tx,wx = text("inspect"),voice("inspect")
            check(tx["workspace"][2]==wx["workspace"][2] and
                  tx["timer"]["state"]==wx["timer"]["state"],"divergence")
            item.update(expected=expected,typed=typed,reviewed=accepted)
    return rows


def lessons(exe,name):
    out = []
    for i,word in enumerate(NAMES):
        profile = name+"-l"+str(i)
        kind = "alias" if i<20 else "duration"
        goal = ["notepad","calc","editor","browser"][i%4] if i<20 else str(61+7*i)
        prompts = [s+word for s in (("открой моё ","открой моё приложение ") if i<20 else
                                     ("поставь таймер режим ","запусти таймер режим "))]
        with Client(exe,profile,True) as c:
            check(c("text",prompts[0])["code"]=="missing","absence")
            uid = c("approve",c("teach",kind,word,goal)["nonce"])["id"]
            c("save")
        with Client(exe,profile) as c:
            source, = c("inspect")["knowledge"]
            check(source["id"]==uid and source["value"]==goal,"binding")
            rows = []
            for t in prompts:
                preview = c("text",t)
                check(preview["preview"]["evidence"]==[uid],"provenance")
                result = c("approve",preview["nonce"])
                state = c("inspect")
                observed = state["workspace"][2]["windows"][0] if i<20 else preview["preview"]["target"]
                if i>=20:
                    check(result["at"]-5<=state["timer"]["deadline"]-int(goal)<=result["at"],"deadline")
                check(observed==goal and result["status"]=="SUCCEEDED","application")
                rows.append([preview["preview"],result,observed])
                clear = c("text","закрой окно" if i<20 else "отмени таймер")
                if clear["status"]=="ASK":
                    clear = c("approve",clear["nonce"])
                check(clear["status"]=="SUCCEEDED","clear")
            c("revoke",uid)
            c("restore")
            off = c("text",prompts[1])
            check(off["code"]=="missing","restored revoked")
            out.append([source,rows,off])
    return out


def exercise(exe,name):
    results = []
    for i,(skill,(prep,text,field,value)) in enumerate(CASES.items()):
        with Client(exe,name+"-s"+str(i),True) as c:
            def tell(t):
                r = c("text",t)
                return c("approve",r["nonce"]) if r["status"]=="ASK" else r
            for t in prep:
                check(tell(t)["status"]=="SUCCEEDED","setup")
            before = c("inspect")["workspace"]
            negative = c("text","не "+text)
            check(negative["status"] in ("DENIED","ASK") and c("inspect")["workspace"]==before,"negative")
            c("cancel")
            r = tell(text)
            after = c("inspect")["workspace"]
            expected = value
            if skill=="CREATE_REMINDER":
                expected = dict(after[2]["reminder"])
                check(expected["body"]=="проба" and 170<=expected["deadline"]-time.time()<=181,"deadline")
            check(r["status"]=="SUCCEEDED" and r["skill"]==skill and after[0]==before[0]+1
                  and after[2]=={**before[2],field:expected},"effect")
            results.append([skill,before,negative,r,after])
    return results


def lockdown(exe,name):
    rows = []
    with Client(exe,name,True) as c:
        for k in [*CASES,"SET_TIMER","CANCEL_TIMER"]:
            check(c("disable",k)["status"]=="UPDATED","off")
        before = c("inspect")
        for uid,t in json.loads(gzip.decompress((HERE/"a1.json.gz").read_bytes())):
            r = c("text",t)
            if r["status"]=="ASK" and r["code"] in ("action","replace"):
                r = c("approve",r["nonce"])
            check(r["status"] in ("ANSWER","DENIED"),"fallback")
            rows.append([uid,r])
        after = c("inspect")
        check(all(before[k]==after[k] for k in ("workspace","timer","knowledge","disabled","alerts")),"bypass")
    return rows


def main():
    work,root,model,audio = map(Path,sys.argv[1:5])
    key = (work/"test.pub").read_bytes()
    check(sha(work/"test.pub")==sys.argv[5] and root.resolve().is_relative_to(LAB.resolve()),"pin")
    root.mkdir()
    try:
        install(work,root/"bad",2,bytes([key[0]^1])+key[1:])
        raise AssertionError("signature")
    except BadSignatureError:
        pass
    cycles = []
    for n in (1,2):
        exe,rows = cycle(work,root,key,n)
        cycles.append(rows)
        print("cycle",n,flush=True)
    names = sorted(CArchiveReader(str(exe)).open_embedded_archive("PYZ.pyz").toc)
    check(not any(m.split(".")[0] in ("skynet_v2","skynet_nlu","desktop","modules","vosk","torch","numpy")
                  for m in names),"imports")
    result = dict(cycles=cycles,imports=names,skills=exercise(exe,root.name),
                  lessons=lessons(exe,root.name),
                  lockdown=lockdown(exe,root.name+"-off"),
                  audio=acoustics(exe,root.name+"-voice",model,audio))
    data = json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2).encode()
    (root/"release.json.gz").write_bytes(gzip.compress(data,mtime=0))
    print("ok",len(data),[r["raw"]["text"] for r in result["audio"]])


if __name__=="__main__":
    main()
