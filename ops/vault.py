"""Append-only catalogue. Read published inputs, never open a serialized owner model."""
from pathlib import Path
import json
import gzip
import hashlib
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"ops"),str(ROOT/"src")]
from skynet.assets import sha,tree,verified

STORE = ROOT/"models"
HISTORY = "54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61"
LAB = Path("D:/SkynetVS-Lab")
DESKTOP = LAB/"desktop-089/delivery/SkynetVS-Desktop-Lab-0.8.9.zip"
PIN = "8659daefff1c6e74e1969688bc50adc8920cbcccbb016a4e81dd3cb64e3d4d93"
REGISTRY = STORE/"registry"


def add(path,blob):
    if not path.is_relative_to(STORE) or path.resolve()!=path or ".." in path.parts:
        raise ValueError("model boundary")
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        with path.open("xb") as f:
            f.write(blob)
    if path.read_bytes()!=blob:
        raise ValueError("different bytes already exist: "+path.name)


def freeze(obj):
    return json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True).encode()+b"\n"


def bootstrap():
    if STORE.resolve()!=Path("C:/Project/SkynetVS/models"):
        raise ValueError("use the primary model store")
    rows = []
    def register(group,path,source,role,status,training=None):
        checksum = tree(STORE/path)
        rows.append(dict(group=group,path=path,version=checksum[:16],sha256=checksum,source=source,
                         role=role,status=status,training=training))
    register("own","nlu_intent.joblib","owner","NLU","archive only, never deserialized",
             "historical trainer at 069cee29, exact run unverified")
    for mode in ("small","large"):
        register("vendor","model_"+mode,"Vosk","STT","local, replaceable")
    if sha(DESKTOP)!=PIN:
        raise ValueError("0.8.9 ZIP")
    with zipfile.ZipFile(DESKTOP) as z:
        prefix = "SkynetVS/_internal/"
        for f in z.namelist():
            if f.startswith(prefix+"voice/") and not f.endswith("/"):
                add(STORE/"vendor/piper-089"/f.removeprefix(prefix+"voice/"),z.read(f))
        add(STORE/"own/desktop-089/nlu.joblib",z.read(prefix+"models/nlu_intent.joblib"))
    register("vendor","vendor/piper-089","Piper/Ruslan "+PIN,"TTS","optional, replaceable")
    register("own","own/desktop-089/nlu.joblib",PIN,"NLU","archive only","069cee29:train/train_nlu.py")
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=ROOT)
    files = git("ls-tree","-r","--name-only",HISTORY,"docs/maintenance").decode().splitlines()
    for f in files:
        if f.endswith(("/weights.json.gz","architecture_a3/model.json","core_19/weights.json",
                       "core_20/models.json")):
            data = git("show",HISTORY+":"+f)
            dest = "experiments/"+f.removeprefix("docs/maintenance/")
            add(STORE/dest,data)
            register("experiments",dest,HISTORY+":"+f,"research","isolated",HISTORY+":"+f.rsplit("/",1)[0])
    for d in LAB.iterdir():
        name = d.name.lower()
        if not name.startswith(("a3-","architecture-a3")) or any(s in name for s in
                    ("pilot","diagnostic","postmortem","closed","private")) or d.is_junction():
            continue
        for pattern in ("weights.json.gz","model.json"):
            for p in d.rglob(pattern):
                if p.resolve()!=p or not p.is_file():
                    continue
                dest = "experiments/open/"+sha(p)+"/"+p.name
                add(STORE/dest,p.read_bytes())
                register("experiments",dest,str(p),"research","open lab archive",HISTORY)
    blob = freeze(sorted(rows,key=lambda row:row["source"]))
    add(REGISTRY/("inventory-"+hashlib.sha256(blob).hexdigest()[:16]+".json"),blob)
    for r in rows:
        print(r["group"],r["path"],r["sha256"][:12])
    return rows


def train_new():
    from fit import train
    from skynet.classifier import Classifier
    corpus,recipe = (ROOT/"verification"/name for name in ("intents.json","nlu_recipe.json"))
    pipeline = train(corpus,recipe)
    vec,clf = pipeline.steps[0][1],pipeline.steps[1][1]
    folds = []
    for c in clf.calibrated_classifiers_:
        folds.append([[float(b),float(cal.a_),float(cal.b_),w.tolist()] for b,cal,w in
                      zip(c.estimator.intercept_,c.calibrators,c.estimator.coef_)])
    doc = dict(format="sv-char-1",classes=list(pipeline.classes_),folds=folds,
               features=list(zip(vec.get_feature_names_out().tolist(),vec.idf_.tolist())))
    raw = gzip.compress(json.dumps(doc,separators=(",",":"),ensure_ascii=False).encode(),mtime=0)
    model = Classifier(raw)
    examples = [(s,r["intent"]) for r in json.loads(corpus.read_bytes())["intents"] for s in r["examples"]]
    proba = pipeline.predict_proba([s for s,_ in examples])
    diff = 0
    correct = 0
    for (s,label),p in zip(examples,proba):
        ranking = model.rank(s)
        correct += ranking[0][0]==label
        diff = max(diff,max(abs(v-dict(ranking)[k]) for k,v in zip(model.labels,p)))
    if diff>1e-8:
        raise ValueError("export")
    fingerprint = hashlib.sha256(raw).hexdigest()
    dest = "own/char-svm/"+fingerprint+"/classifier.json.gz"
    add(STORE/dest,raw)
    import sklearn
    row = dict(group="own",path=dest,sha256=fingerprint,version=fingerprint[:16],role="NLU",
               status="candidate",source="fit from scratch",training="ops/fit.py",sklearn=sklearn.__version__,
               corpus=sha(corpus),recipe=sha(recipe),trainer=sha(ROOT/"ops/fit.py"),
               fit_top1=correct,examples=len(examples),export_max_abs_error=diff)
    add(REGISTRY/("train-"+fingerprint+".json"),freeze(row))
    print(json.dumps(row))


def verify():
    files = sorted(REGISTRY.glob("*.json"))
    if not files:
        raise ValueError("no local inventory")
    for path in files:
        data = json.loads(path.read_bytes())
        for item in data if isinstance(data,list) else [data]:
            verified(STORE,item)
            print(item["role"],item["status"],item["path"],item["sha256"])
    print("verified",len(files),"local manifests")


if __name__=="__main__":
    {"inventory":bootstrap,"train":train_new,"verify":verify}[sys.argv[1]]()
