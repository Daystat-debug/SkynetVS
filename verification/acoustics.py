"""Cross-voice comparison for dictation. Synthetic audio in memory, no action or microphone."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import vosk

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from skynet.language import dictated
from skynet.sound import Speech
from skynet.voice import pcm
from skynet.assets import Assets
from skynet.profile import check


forms = ["ввод","энтер","новая строка","перенос строки","нажми энтер","таб","нажми таб",
         "вставь таб","вставь табуляцию","удали символ","сотри последний символ","выключи диктовку",
         "выключи режим диктовки","заверши диктовку","останови диктовку","прекрати печать"]
controls = ["вот","взвод","ввод данных","вывод","нажми там","вставь этап","новая стройка",
            "запиши новую строку","не удали символ","не выключи диктовку","буквально выключи диктовку",
            "буквально ввод","закрываем печать","отключение режима","доброе утро","код товара"]
protect=["не","буквально","не надо","если","и","или","пример","[unk]"]

challenge=["ввод пароля","энтропия","новая строка таблицы","без переноса строки",
           "нажми центр","там","нажми так","вставь таблицу","добавь табуляцию",
           "не удаляй символ","сотри последний символ потом","я выключил диктовку",
           "не выключай режим диктовки","буквально заверши диктовку","остановили запись","продолжи печать"]
voices=[("irina",100),("pavel",100),("irina",85),("pavel",115)]
TEXT="APPEND_DRAFT"


def features(data):
    """16 kHz, 25 ms windows, 20 ms stride, 24 mel bands and non-DC cepstrum."""
    x = np.frombuffer(data,"<i2").astype(float)
    frames = np.lib.stride_tricks.sliding_window_view(x,400)[::320]
    energy = (frames**2).sum(axis=1)
    active = np.where(energy>energy.max()*.0004)[0]
    frames = frames[max(0,active[0]-2):active[-1]+3]
    spectra = np.abs(np.fft.rfft((frames[:,1:]-.97*frames[:,:-1])*np.hanning(399),512))**2
    hz = np.geomspace(780,8300,26)-700
    ramps = (np.fft.rfftfreq(512,1/16000)[None,:]-hz[:,None])
    gaps = np.diff(hz)[:,None]
    mel = np.maximum(0,np.minimum(ramps[:-2]/gaps[:-1],-ramps[2:]/gaps[1:]))
    dct = np.cos(np.pi*(np.arange(24)+.5)[:,None]*np.arange(1,14)/24)
    z = np.log(1+spectra@mel.T)@dct
    z -= z.mean(axis=0)
    return z/np.maximum(np.linalg.norm(z,axis=1,keepdims=True),1e-8)


def distance(a,b):
    # Dynamic time warping, a diagonal step consumes two frames.
    costs = (1-a@b.T).tolist()
    n,m = len(a),len(b)
    prev = [0]+[float("inf")]*m
    for i,row in enumerate(costs,1):
        curr = [float("inf")]*(m+1)
        for j,cost in enumerate(row,1):
            curr[j] = cost+min(prev[j-1]+cost,prev[j],curr[j-1])
        prev = curr
    return prev[m]/(n+m)


def compare(speech,word,voice,speed):
    wav = speech.render(word,voice,speed)
    data = pcm(wav)
    stream = data+bytes(48000)
    blocks = [stream[i:i+1600] for i in range(0,len(stream),1600)]
    raw = speech.utterance(iter(blocks))
    rec = vosk.KaldiRecognizer(speech.model,16000,json.dumps(forms+protect,ensure_ascii=False))
    constrained = ""
    for block in blocks:
        if rec.AcceptWaveform(block):
            constrained = json.loads(rec.Result())["text"].strip()
            if constrained:
                break
    return dict(word=word,wav=sha256(wav).hexdigest(),raw=raw,limited=constrained),features(data)


def trial(stand):
    check(all(dictated(x).skill==TEXT for x in controls+challenge),"control label")
    check(all(dictated(x).skill!=TEXT for x in forms),"command label")
    speech = Speech(Assets(stand/"assets"))
    speech.load("small")
    samples = [[compare(speech,x,*v) for x in forms+(controls if i<2 else challenge)]
               for i,v in enumerate(voices)]
    rows = []
    for i,group in enumerate(samples):
        train = 1-i%2
        for row,x in group:
            scores = {w:round(distance(x,t),6) for w,(_,t) in zip(forms,samples[train][:len(forms)],strict=True)}
            winner = min(scores,key=scores.get)
            near = min(scores[w] for w in forms if dictated(w).skill!=dictated(winner).skill)
            # Fixed before the challenge. Require another decoder to agree on the operation.
            hint = winner if (dictated(row["limited"]).skill==dictated(winner).skill and
                              scores[winner]<=.85*near) else ""
            rows.append(dict(**row,voice=voices[i][0],speed=voices[i][1],reference=voices[train][0],
                             scores=scores,winner=winner,hint=hint))
    return dict(numpy=np.__version__,grammar=forms+protect,rows=rows)


if __name__=="__main__":
    d = Path(sys.argv[1])
    out = d/("acoustics-"+sys.argv[2]+".json")
    report = trial(d)
    with out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(out)
