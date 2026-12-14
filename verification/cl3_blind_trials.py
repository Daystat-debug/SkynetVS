"""Exercise both sv commands with independently pinned, exclusively open fixtures."""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl3_blind import ARMS,SOURCES,file_hash
from cl3_course import HERE,TEST,check
from cl3_trials import curriculum
from cognitive_trials import local,save

BASE = "../docs/desktop/evidence/cognitive-v3-2.json"


def main():
    root = local(Path(sys.argv[1]))
    folder = root/("cl3-open-"+sys.argv[2])
    folder.mkdir()
    def write(name,obj):
        p = folder/(name+".json")
        with p.open("xb") as f:
            f.write((json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
        return p
    def run(mode,path,book=None,bad=None,fail=False):
        cmd = [sys.executable,"-I","-B","-X","utf8",str(HERE.parent/"sv.py"),"--stand",str(root),
               "cognitive-v3-"+mode,"--teacher" if mode=="teach" else "--review",str(path),
               "--sha256","0"*64 if bad=="file" else file_hash(path)]
        if book:
            cmd.extend(["--sessions",str(book),"--sessions-sha256","0"*64 if bad=="book" else file_hash(book)])
        p = subprocess.run(cmd,capture_output=True,timeout=90)
        if fail:
            check(p.returncode and b"Invalid CL3" in p.stderr)
            return p.returncode
        check(p.returncode==0)
        pin,out = p.stdout.decode("utf8").strip().split(" ",1)
        dst = local(Path(out))
        check(file_hash(dst)==pin)
        return dst

    courses = curriculum()[0][:2]
    for c in courses:
        for t in c["tasks"]:
            del t["group"]
    courses.append(dict(id="refusal",tasks=[dict(courses[0]["tasks"][0],consent=False)]))
    teacher = write("teacher",dict(courses=courses))
    book = run("teach",teacher)
    sessions = json.loads(book.read_bytes())
    review = [dict(course=c["id"],name=t["name"],pairs=[[17,17^k] for k in TEST])
              for c in reversed(courses) for t in reversed(c["tasks"])]
    query = write("review",dict(review=review))
    out = run("review",query,book)
    predictions = json.loads(out.read_bytes())
    baseline = json.loads((HERE/BASE).read_bytes())["rows"]
    matched = 0
    denied = 0
    it = iter(predictions["rows"])
    for ci,c in enumerate(sessions["courses"]):
        for j,group in enumerate(c["lessons"]):
            check(len(group)==len(ARMS)+int(j>0))
            for s in group:
                r = next(it)
                check(r["session"]==s["pin"] and len(r["answers"])==8)
                if ci==2:
                    check(r["answers"]==[None]*8 and not r["approved"])
                    denied += 1
                else:
                    ref = baseline[ci*6+j]
                    key = r["mode"]+"-"+str(r["limit"])
                    if key in ref["answers"]:
                        check(s in ref["sessions"] and r["answers"]==ref["answers"][key])
                        matched += 1
    check(next(it,None) is None and (matched,denied)==(114,11))
    mixed = write("mixed",dict(courses=courses,review=review))
    dup = write("duplicate",dict(courses=courses+courses[:1]))
    leak = write("leak",dict(review=[dict(r,label=True) for r in review]))
    overlap = write("overlap",dict(review=[dict(r,pairs=[[1,1]]) for r in review]))
    altered = deepcopy(sessions)
    altered["courses"][0]["lessons"][0][0]["card"]["value"] ^= 1
    tampered = write("altered",altered)
    failures = dict(teacher=run("teach",teacher,bad="file",fail=True),
                    review=run("review",query,book,bad="file",fail=True),
                    sessions=run("review",query,book,bad="book",fail=True),
                    mixed=run("teach",mixed,fail=True),duplicate=run("teach",dup,fail=True),
                    gold=run("review",leak,book,fail=True),overlap=run("review",overlap,book,fail=True),
                    changed=run("review",query,tampered,fail=True))
    summary = dict(matched=matched,denied=denied,negative=len(failures),sessions=len(predictions["rows"]),
                   predictions=sum(len(r["answers"]) for r in predictions["rows"]))
    save("v3-4",SOURCES+["cl3_blind.py","cl3_trials.py","cl3_blind_trials.py",BASE],
         dict(courses=courses,review=review,book=sessions,output=predictions,sha256=file_hash(out),
              failures=failures,summary=summary))


if __name__=="__main__":
    main()
