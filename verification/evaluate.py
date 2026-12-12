"""Three grouped open folds. No production model loader, diagnostic files or persistent fitting."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys
import gzip

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC
from sklearn.calibration import CalibratedClassifierCV
from sklearn.pipeline import make_pipeline

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from skynet.language import normalize
from skynet.profile import check,LAB


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.is_relative_to(LAB),"stand")
    groups = json.loads((ROOT/"verification/intents.json").read_bytes())["intents"]
    xs,ys,folds = [],[],{}
    for item in groups:
        rows = sorted(set(map(normalize,item["examples"])),key=lambda t:sha256(t.encode()).digest())
        for i,s in enumerate(rows):
            xs.append(s)
            ys.append(item["intent"])
            folds.setdefault(s,i%3)
    records = []
    for fold in range(3):
        train = [i for i,x in enumerate(xs) if folds[x]!=fold]
        test = [i for i,x in enumerate(xs) if folds[x]==fold]
        check(not {xs[i] for i in train}&{xs[i] for i in test},"leak")
        estimator = make_pipeline(TfidfVectorizer(analyzer="char_wb",ngram_range=(3,5)),
                    CalibratedClassifierCV(LinearSVC(class_weight="balanced",random_state=42),cv=2))
        estimator.fit([xs[i] for i in train],[ys[i] for i in train])
        prob = estimator.predict_proba([xs[i] for i in test])
        for i,p in zip(test,prob):
            records.append([fold,i,ys[i],str(estimator.classes_[p.argmax()]),round(float(max(p)),7)])
    print("open grouped top1",sum(y==v for _,_,y,v,_ in records),len(records))
    with (directory/sys.argv[2]).open("xb") as f:
        f.write(gzip.compress(json.dumps(records).encode(),mtime=0))


if __name__=="__main__":
    main()
