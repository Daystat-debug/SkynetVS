"""Portable inference for our calibrated character SVM. No pickle loader."""
from collections import Counter
import gzip
import json
import math


def grams(text):
    for word in text.lower().split():
        w = " "+word+" "
        for n in (3,4,5):
            for i in range(max(1,len(w)-n+1)):
                yield w[i:i+n]
            if n>=len(w):
                break


class Classifier:
    def __init__(self,data):
        d = json.loads(gzip.decompress(data))
        if d["format"]!="sv-char-1" or len(d["classes"])!=51 or len(d["folds"])!=3:
            raise ValueError("model format")
        self.labels = d["classes"]
        self.features = {name:(i,idf) for i,(name,idf) in enumerate(d["features"])}
        self.folds = d["folds"]

    def supports_words(self,text,label):
        """Conservative evidence for paraphrasing, not an action score.

        The shared positive TF-IDF norm does not affect a term's direction.
        Test its signed contribution before the sigmoid, excluding the intercept.
        """
        if not text.split() or label not in self.labels:
            return False
        index = self.labels.index(label)
        for word in text.split():
            parts = [self.features.get(key) for key in grams(word)]
            if not all(parts):
                return False
            votes = 0
            for fold in self.folds:
                _,scale,_,weights = fold[index]
                direction = -scale*sum(weights[i]*idf for i,idf in parts)
                votes += int(direction>0)
            if votes*2<=len(self.folds):
                return False
        return True

    def rank(self,text):
        x = [(i,n*idf) for g,n in Counter(grams(text)).items() if g in self.features
             for i,idf in [self.features[g]]]
        norm = math.sqrt(sum(v*v for _,v in x))
        if not norm:
            return []
        y = [0.0]*len(self.labels)
        for fold in self.folds:
            p = []
            for bias,scale,shift,weights in fold:
                decision = bias+sum(weights[i]*v for i,v in x)/norm
                p.append(1/(1+math.exp(min(700,scale*decision+shift))))
            total = sum(p)
            for i,value in enumerate(p):
                y[i] += value/(total*len(self.folds))
        return sorted(zip(self.labels,y),key=lambda pair:-pair[1])
